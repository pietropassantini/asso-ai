"""Concurrency scenario for the pilot class (PRD CP13: 12 learners).

Library plus CLI: it drives any ``httpx.AsyncClient`` (the in-process ASGI app
in the test-suite, a real ``base_url`` against a deployed stack with
``python -m infra.tools.loadtest --base-url ...``).

CP13 (full capacity) needs **12 distinct student identities and 12 distinct
packages**: Arena deduplicates on package SHA-256, so a shared package would
prove one ingestion, not twelve. The CLI refuses anything else. After the
concurrent phase the teacher's view is audited: every package ingested exactly
once under its label, and (with an admin token) one validation job per entrant.
The 429 back-pressure scenario is separate (``--allow-rejections``).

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
import hashlib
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
    reads_ok: int = 0
    reads_total: int = 0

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
    reads_ok: int = 0
    reads_total: int = 0
    distinct_ingested: int = 0
    validation_jobs: int | None = None
    """``None`` when no admin token was given (jobs not audited)."""

    def verdict(
        self,
        *,
        p95_budget_s: float,
        uploads: int,
        require_all_accepted: bool = False,
        min_students: int = 1,
    ) -> list[str]:
        problems: list[str] = []
        if self.students < min_students:
            problems.append(f"{self.students} student(s), at least {min_students} required")
        if self.reads_ok != self.reads_total:
            problems.append(f"only {self.reads_ok}/{self.reads_total} student reads succeeded")
        if require_all_accepted:
            if self.uploaded != uploads:
                problems.append(f"{self.uploaded}/{uploads} uploads accepted (429 not allowed)")
            if self.distinct_ingested != uploads:
                problems.append(
                    f"{self.distinct_ingested} distinct ingested package(s), expected {uploads}"
                )
            if self.validation_jobs is not None and self.validation_jobs < uploads:
                problems.append(f"{self.validation_jobs} validation job(s) for {uploads} entrants")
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
        me = samples.record(await client.get("/api/v1/me", headers=headers), started)
        started = time.monotonic()
        tournaments = samples.record(
            await client.get(
                "/api/v1/tournaments", params={"edition_id": edition_id}, headers=headers
            ),
            started,
        )
        samples.reads_total += 2
        samples.reads_ok += int(me.status_code == 200) + int(tournaments.status_code == 200)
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


async def audit(
    client: httpx.AsyncClient,
    coach_token: str,
    admin_token: str | None,
    edition_id: str,
    labels: set[str],
) -> tuple[int, int | None]:
    """Distinct ingested packages (by SHA-256) and, if possible, their validation jobs."""
    listing = await client.get(
        "/api/v1/entrants",
        params={"edition_id": edition_id, "limit": 200},
        headers=_auth(coach_token),
    )
    if listing.status_code != 200:
        return 0, None
    entrants = [item for item in listing.json()["items"] if item["label"] in labels]
    seen_labels = {item["label"] for item in entrants}
    distinct = len({item["package_sha256"] for item in entrants}) if seen_labels == labels else 0
    if admin_token is None:
        return distinct, None
    ids = {item["id"] for item in entrants}
    jobs = await client.get(
        "/api/v1/jobs",
        params={"job_type": "validation", "limit": 200},
        headers=_auth(admin_token),
    )
    if jobs.status_code != 200:
        return distinct, 0
    return distinct, len({job["entity_id"] for job in jobs.json()["items"]} & ids)


def load_packages(directory: Path, learners: list[str]) -> dict[str, bytes]:
    """One ``<learner>.asso`` per learner; every package must be a distinct file content."""
    packages: dict[str, bytes] = {}
    for learner in learners:
        path = directory / f"{learner}.asso"
        if not path.is_file():
            raise SystemExit(f"missing package {path}")
        packages[learner] = path.read_bytes()
    digests = {hashlib.sha256(data).hexdigest() for data in packages.values()}
    if len(digests) != len(packages):
        raise SystemExit(
            "packages are not distinct: Arena deduplicates on SHA-256, a shared package "
            "proves one ingestion, not one per learner"
        )
    return packages


async def run_class(
    client: httpx.AsyncClient,
    *,
    student_tokens: dict[str, str],
    coach_token: str,
    edition_id: str,
    packages: dict[str, bytes],
    admin_token: str | None = None,
) -> LoadReport:
    """Run every student and every teacher upload at the same time, then audit."""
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
    distinct, validation_jobs = await audit(
        client, coach_token, admin_token, edition_id, set(packages)
    )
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
        reads_ok=samples.reads_ok,
        reads_total=samples.reads_total,
        distinct_ingested=distinct,
        validation_jobs=validation_jobs,
    )


async def _main(args: argparse.Namespace) -> int:
    document = json.loads(args.tokens_file.read_text(encoding="utf-8"))
    students: dict[str, str] = document["students"]
    if len(students) < args.min_students:
        raise SystemExit(f"{len(students)} students: at least {args.min_students} are required")
    packages = load_packages(args.packages_dir, sorted(students))
    async with httpx.AsyncClient(base_url=args.base_url, timeout=30.0) as client:
        report = await run_class(
            client,
            student_tokens=students,
            coach_token=document["coach"],
            edition_id=args.edition_id,
            packages=packages,
            admin_token=document.get("admin"),
        )
    problems = report.verdict(
        p95_budget_s=args.p95_budget,
        uploads=len(packages),
        require_all_accepted=not args.allow_rejections,
        min_students=args.min_students,
    )
    print(
        json.dumps(
            {
                "students": report.students,
                "requests": report.requests,
                "reads_ok": f"{report.reads_ok}/{report.reads_total}",
                "uploaded": report.uploaded,
                "rejected": report.rejected,
                "distinct_ingested": report.distinct_ingested,
                "validation_jobs": report.validation_jobs,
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
        help='JSON {"coach": token, "admin": token (optional), "students": {learner: token}}',
    )
    parser.add_argument("--edition-id", required=True)
    parser.add_argument(
        "--packages-dir",
        type=Path,
        required=True,
        help="directory with one distinct <learner>.asso per student",
    )
    parser.add_argument("--min-students", type=int, default=12, help="CP13 class size")
    parser.add_argument(
        "--allow-rejections",
        action="store_true",
        help="quota scenario: 429 on upload is expected back-pressure, not a failure",
    )
    parser.add_argument("--p95-budget", type=float, default=2.0)
    return asyncio.run(_main(parser.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
