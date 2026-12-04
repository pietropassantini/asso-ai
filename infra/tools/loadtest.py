"""Concurrency scenario for the pilot class (PRD CP13: 12 learners).

Library plus CLI: it drives any ``httpx.AsyncClient`` (the in-process ASGI app
in the test-suite, a real ``base_url`` against a deployed stack with
``python -m infra.tools.loadtest --base-url ...``).

Roles follow ADR-0013: learners hold the ``student`` role (read-only), the
teacher (``coach``) uploads the models. All of this happens at the same time:

* every student: ``GET /me``, ``GET /tournaments``, an attempted upload and an
  attempted entrant listing (both must be refused with 403: students never
  see other learners' packages), then repeated reads;
* the teacher: one upload per student model, concurrently.

The verdict fails on any 5xx, on any response outside the documented set
(200, 202, 403, 429), on a student that was *not* refused on a teacher-only
endpoint (isolation leak), and on a latency p95 above the stated budget.
Quota rejections (429, ``quota_exceeded``) are documented back-pressure: they
are counted, not failures.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

EXPECTED_STATUSES = frozenset({200, 202, 403, 429})
"""429 is the documented quota / rate back-pressure (``quota_exceeded``)."""

READ_ROUNDS = 5


@dataclass
class Samples:
    statuses: list[int] = field(default_factory=list)
    latencies: list[float] = field(default_factory=list)
    leaks: int = 0
    uploaded: int = 0
    rejected: int = 0

    def record(self, response: httpx.Response, started: float) -> httpx.Response:
        self.statuses.append(response.status_code)
        self.latencies.append(time.monotonic() - started)
        return response


@dataclass(frozen=True)
class LoadReport:
    students: int
    requests: int
    server_errors: int
    unexpected: int
    leaks: int
    uploaded: int
    rejected: int
    p50_s: float
    p95_s: float

    def verdict(self, *, p95_budget_s: float, uploads: int) -> list[str]:
        problems: list[str] = []
        if self.server_errors:
            problems.append(f"{self.server_errors} server error(s)")
        if self.unexpected:
            problems.append(f"{self.unexpected} response(s) outside 200/202/403/429")
        if self.leaks:
            problems.append(f"{self.leaks} student(s) reached a teacher-only endpoint")
        if self.p95_s > p95_budget_s:
            problems.append(f"p95 {self.p95_s:.2f}s above the {p95_budget_s:.2f}s budget")
        if self.uploaded + self.rejected != uploads:
            problems.append("some uploads got neither 202 nor a documented 429")
        return problems


def quantile(values: list[float], q: float) -> float:
    """Nearest-rank quantile (the same convention as the P06 metrics)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _post_package(
    client: httpx.AsyncClient, token: str, edition_id: str, label: str, package: bytes
) -> httpx.Response:
    return await client.post(
        "/api/v1/entrants",
        headers=_auth(token),
        files={"file": (f"{label}.asso", package, "application/octet-stream")},
        data={"edition_id": edition_id, "label": label},
    )


async def run_student(
    client: httpx.AsyncClient, samples: Samples, *, token: str, edition_id: str, package: bytes
) -> None:
    headers = _auth(token)
    for _ in range(READ_ROUNDS):
        started = time.monotonic()
        samples.record(await client.get("/api/v1/me", headers=headers), started)
        started = time.monotonic()
        samples.record(
            await client.get(
                "/api/v1/tournaments", params={"edition_id": edition_id}, headers=headers
            ),
            started,
        )
    started = time.monotonic()
    listing = samples.record(
        await client.get("/api/v1/entrants", params={"edition_id": edition_id}, headers=headers),
        started,
    )
    started = time.monotonic()
    upload = samples.record(
        await _post_package(client, token, edition_id, "intruder", package),
        started,
    )
    if listing.status_code != 403:
        samples.leaks += 1
    if upload.status_code != 403:
        samples.leaks += 1


async def run_upload(
    client: httpx.AsyncClient,
    samples: Samples,
    *,
    token: str,
    edition_id: str,
    label: str,
    package: bytes,
) -> None:
    started = time.monotonic()
    response = samples.record(
        await _post_package(client, token, edition_id, label, package),
        started,
    )
    if response.status_code == 202:
        samples.uploaded += 1
    elif response.status_code == 429:
        samples.rejected += 1


async def run_class(
    client: httpx.AsyncClient,
    *,
    student_tokens: dict[str, str],
    coach_token: str,
    edition_id: str,
    packages: dict[str, bytes],
) -> LoadReport:
    """Run every student and every teacher upload at the same time."""
    samples = Samples()
    jobs = [
        run_student(client, samples, token=token, edition_id=edition_id, package=packages[learner])
        for learner, token in sorted(student_tokens.items())
    ]
    jobs += [
        run_upload(
            client,
            samples,
            token=coach_token,
            edition_id=edition_id,
            label=learner,
            package=package,
        )
        for learner, package in sorted(packages.items())
    ]
    await asyncio.gather(*jobs)
    return LoadReport(
        students=len(student_tokens),
        requests=len(samples.statuses),
        server_errors=sum(1 for code in samples.statuses if code >= 500),
        unexpected=sum(1 for code in samples.statuses if code not in EXPECTED_STATUSES),
        leaks=samples.leaks,
        uploaded=samples.uploaded,
        rejected=samples.rejected,
        p50_s=quantile(samples.latencies, 0.50),
        p95_s=quantile(samples.latencies, 0.95),
    )


async def _main(args: argparse.Namespace) -> int:
    document = json.loads(args.tokens_file.read_text(encoding="utf-8"))
    package = args.package.read_bytes()
    packages = {learner: package for learner in document["students"]}
    async with httpx.AsyncClient(base_url=args.base_url, timeout=30.0) as client:
        report = await run_class(
            client,
            student_tokens=document["students"],
            coach_token=document["coach"],
            edition_id=args.edition_id,
            packages=packages,
        )
    problems = report.verdict(p95_budget_s=args.p95_budget, uploads=len(packages))
    print(
        json.dumps(
            {
                "students": report.students,
                "requests": report.requests,
                "uploaded": report.uploaded,
                "rejected": report.rejected,
                "p50_s": round(report.p50_s, 4),
                "p95_s": round(report.p95_s, 4),
                "problems": problems,
            },
            indent=2,
        )
    )
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="loadtest")
    parser.add_argument("--base-url", required=True)
    parser.add_argument(
        "--tokens-file",
        type=Path,
        required=True,
        help='JSON {"coach": token, "students": {learner: token}}',
    )
    parser.add_argument("--edition-id", required=True)
    parser.add_argument("--package", type=Path, required=True, help="a valid .asso file")
    parser.add_argument("--p95-budget", type=float, default=2.0)
    return asyncio.run(_main(parser.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
