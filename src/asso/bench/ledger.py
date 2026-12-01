"""Frozen run plans and the append-only holdout ledger (no tuning on holdout).

A :class:`BenchPlan` fixes, **before** any holdout evaluation, the official
protocol digest, the mode, the number of distributions (sized from a
development pilot), the holdout key commitment and every entrant's frozen
hash. Ledger ``asso-bench-ledger-0.1.0`` is a hash-chained JSON-lines file
with three events:

- ``plan_frozen`` — the plan, recorded before evaluation;
- ``holdout_claimed`` — written **before the first play** of a holdout run:
  it consumes the plan and its entrant hashes, even if the run then aborts;
- ``holdout_run`` — the results digest of the completed run, bound to its
  claim.

Rules enforced by :class:`HoldoutLedger` (fail closed):

- the chain must verify (each entry hashes the previous one);
- a plan must use the frozen official protocol and the holdout namespace;
- every mutation holds an exclusive lock file and reloads the ledger from
  disk first, so concurrent callers on the same file are serialized (R1, B1);
- **one shot per model**: an entrant hash consumed by a claim under a
  holdout commitment can never be claimed again under it — checked at
  freeze **and again at claim time**, so overlapping preregistered plans
  cannot both run (R1, B1); a re-run of the same plan is refused;
- a report is registered only if its plan, claim and results digest match
  the ledger (:meth:`HoldoutLedger.verify_registration`, R1, B2).

Development runs need no ledger: the development namespace is public and
exists for tuning.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from .errors import BenchError
from .protocol import (
    LEDGER_VERSION,
    OFFICIAL_PROTOCOL_DIGEST,
    PLAN_VERSION,
    canonical_json,
    sha256_json,
)
from .runner import Entrant, Mode

GENESIS: Final[str] = "0" * 64
EVENTS: Final[frozenset[str]] = frozenset({"plan_frozen", "holdout_claimed", "holdout_run"})
_HEX: Final[frozenset[str]] = frozenset("0123456789abcdef")


def is_sha256_hex(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and set(value) <= _HEX


@dataclass(frozen=True, slots=True)
class BenchPlan:
    protocol_digest: str
    mode: Mode
    distributions: int
    holdout_commitment: str
    entrants: tuple[tuple[str, str], ...]
    """(name, sha256) in schedule order."""
    sizing_reference: str
    """``results_digest`` of the development pilot report that justified
    `distributions`. The CLI only accepts it from a pilot report it verified
    (official protocol, development namespace); the adequacy of the size
    remains a human-gate decision (see ADR-0012)."""
    version: str = PLAN_VERSION
    namespace: str = "holdout"
    start: int = 0

    def __post_init__(self) -> None:
        if self.version != PLAN_VERSION:
            raise BenchError(f"unsupported plan version {self.version!r}")
        if self.namespace != "holdout" or self.start != 0:
            raise BenchError("a plan always targets the holdout namespace from index 0")
        if self.mode not in ("clone", "mixed"):
            raise BenchError(f"plan mode must be clone|mixed, got {self.mode!r}")
        if (
            not isinstance(self.distributions, int)
            or isinstance(self.distributions, bool)
            or self.distributions < 1
        ):
            raise BenchError("plan distributions must be an int >= 1")
        names = [name for name, _sha in self.entrants]
        hashes = [sha for _name, sha in self.entrants]
        if len(set(names)) != len(names) or len(set(hashes)) != len(hashes):
            raise BenchError("plan entrants must have unique names and hashes")
        if len(self.entrants) < (2 if self.mode == "clone" else 4):
            raise BenchError("not enough entrants for the plan mode")
        for value in (
            self.protocol_digest,
            self.holdout_commitment,
            self.sizing_reference,
            *hashes,
        ):
            if not is_sha256_hex(value):
                raise BenchError("plan digests and hashes are lowercase SHA-256 hex strings")

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "protocol_digest": self.protocol_digest,
            "mode": self.mode,
            "namespace": self.namespace,
            "start": self.start,
            "distributions": self.distributions,
            "holdout_commitment": self.holdout_commitment,
            "entrants": [{"name": name, "sha256": sha} for name, sha in self.entrants],
            "sizing_reference": self.sizing_reference,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> BenchPlan:
        try:
            return cls(
                version=data["version"],
                protocol_digest=data["protocol_digest"],
                mode=data["mode"],
                namespace=data["namespace"],
                start=data["start"],
                distributions=data["distributions"],
                holdout_commitment=data["holdout_commitment"],
                entrants=tuple((e["name"], e["sha256"]) for e in data["entrants"]),
                sizing_reference=data["sizing_reference"],
            )
        except (KeyError, TypeError) as exc:
            raise BenchError(f"invalid plan: {exc}") from exc

    def digest(self) -> str:
        return sha256_json(self.to_dict())

    def check_entrants(self, entrants: Sequence[Entrant]) -> None:
        """The loaded entrants must be exactly the frozen ones, by hash and order."""
        loaded = tuple((entrant.name, entrant.sha256) for entrant in entrants)
        if loaded != self.entrants:
            raise BenchError(
                "loaded entrants do not match the frozen plan (name/hash/order): "
                f"{list(loaded)} != {list(self.entrants)}"
            )


class HoldoutLedger:
    """Append-only, hash-chained JSON-lines ledger (see module docstring).

    Every mutation runs under an exclusive lock file (``<ledger>.lock``,
    created with ``O_CREAT | O_EXCL``) and first **reloads the ledger from
    disk**, so callers holding different instances on the same file are
    serialized and see each other's entries. A leftover lock (crashed
    process) is refused, never broken silently: the operator removes it after
    checking that no run is active.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self.entries: list[dict[str, Any]] = []
        self._reload()

    @property
    def lock_path(self) -> Path:
        return self.path.with_name(self.path.name + ".lock")

    @contextmanager
    def _locked(self) -> Iterator[None]:
        try:
            fd = os.open(self.lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise BenchError(
                f"ledger is locked by another run ({self.lock_path}); remove the lock only "
                "after checking that no holdout run is active"
            ) from exc
        try:
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
            os.close(fd)
            self._reload()
            yield
        finally:
            self.lock_path.unlink(missing_ok=True)

    def _reload(self) -> None:
        entries: list[dict[str, Any]] = []
        if self.path.exists():
            previous = GENESIS
            text = self.path.read_text(encoding="utf-8")
            for number, line in enumerate(text.splitlines()):
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise BenchError(f"ledger line {number + 1} is not JSON") from exc
                body = {k: v for k, v in entry.items() if k != "hash"}
                if (
                    entry.get("version") != LEDGER_VERSION
                    or entry.get("seq") != len(entries)
                    or entry.get("prev") != previous
                    or entry.get("event") not in EVENTS
                    or sha256_json(body) != entry.get("hash")
                ):
                    raise BenchError(f"ledger chain broken at line {number + 1}")
                previous = entry["hash"]
                entries.append(entry)
        self.entries = entries

    @property
    def head(self) -> str:
        return self.entries[-1]["hash"] if self.entries else GENESIS

    def _append(self, event: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = {
            "version": LEDGER_VERSION,
            "seq": len(self.entries),
            "prev": self.head,
            "event": event,
            "payload": payload,
        }
        entry = {**body, "hash": sha256_json(body)}
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(canonical_json(entry) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self.entries.append(entry)
        return entry

    def _find(self, event: str, plan_digest: str) -> dict[str, Any] | None:
        for entry in self.entries:
            if entry["event"] == event and entry["payload"]["plan_digest"] == plan_digest:
                return entry
        return None

    def plan_registered(self, plan_digest: str) -> bool:
        return self._find("plan_frozen", plan_digest) is not None

    def plan_claimed(self, plan_digest: str) -> bool:
        return self._find("holdout_claimed", plan_digest) is not None

    def consumed_hashes(self, holdout_commitment: str) -> set[str]:
        """Entrant hashes of every plan **claimed** (started) under this commitment."""
        hashes: set[str] = set()
        for entry in self.entries:
            if entry["event"] != "holdout_claimed":
                continue
            frozen = self._find("plan_frozen", entry["payload"]["plan_digest"])
            if frozen is None:  # pragma: no cover - claim() requires a frozen plan
                raise BenchError("ledger claim without a frozen plan")
            plan = frozen["payload"]
            if plan["holdout_commitment"] == holdout_commitment:
                hashes.update(e["sha256"] for e in plan["entrants"])
        return hashes

    def _refuse_consumed(self, plan: BenchPlan) -> None:
        used = self.consumed_hashes(plan.holdout_commitment) & {sha for _n, sha in plan.entrants}
        if used:
            raise BenchError(
                f"entrants already evaluated on this holdout (one shot per model): {sorted(used)}"
            )

    def freeze_plan(self, plan: BenchPlan) -> str:
        """Record `plan` before evaluation; return its digest."""
        if plan.protocol_digest != OFFICIAL_PROTOCOL_DIGEST:
            raise BenchError("a holdout plan must use the frozen official protocol")
        digest = plan.digest()
        with self._locked():
            if self.plan_registered(digest):
                raise BenchError(f"plan {digest} is already frozen")
            self._refuse_consumed(plan)
            self._append("plan_frozen", {"plan_digest": digest, **plan.to_dict()})
        return digest

    def claim(self, plan: BenchPlan) -> dict[str, Any]:
        """Consume `plan` **before** any play; return its registration record.

        Under the lock: the plan must be frozen and never claimed, and none of
        its entrant hashes may belong to a plan already claimed under the same
        holdout commitment (of overlapping preregistered plans only the first
        to start may run). A claim is permanent: an aborted run still
        consumes the plan and its models.
        """
        digest = plan.digest()
        with self._locked():
            if not self.plan_registered(digest):
                raise BenchError(f"plan {digest} was not frozen in the ledger before evaluation")
            if self.plan_claimed(digest):
                raise BenchError(f"plan {digest} was already run on holdout (no re-runs)")
            self._refuse_consumed(plan)
            entry = self._append("holdout_claimed", {"plan_digest": digest})
        return {
            "ledger_version": LEDGER_VERSION,
            "plan": plan.to_dict(),
            "plan_digest": digest,
            "claim_hash": entry["hash"],
        }

    def record_run(self, plan: BenchPlan, report: Mapping[str, Any]) -> None:
        """Close a claimed plan with the results digest of its report."""
        digest = plan.digest()
        with self._locked():
            claim = self._find("holdout_claimed", digest)
            if claim is None:
                raise BenchError(f"plan {digest} was never claimed")
            if self._find("holdout_run", digest) is not None:
                raise BenchError(f"plan {digest} already has a recorded run")
            registration = report.get("registration") or {}
            if (
                registration.get("plan_digest") != digest
                or registration.get("claim_hash") != claim["hash"]
            ):
                raise BenchError("the report was not produced for this plan's claim")
            self._append(
                "holdout_run",
                {
                    "plan_digest": digest,
                    "claim_hash": claim["hash"],
                    "results_digest": report["results_digest"],
                },
            )

    def verify_registration(self, report: Mapping[str, Any]) -> None:
        """Raise unless `report` is the recorded run of a frozen, claimed plan."""
        registration = report.get("registration")
        if not isinstance(registration, Mapping):
            raise BenchError("the report carries no registration")
        self._reload()
        digest = str(registration.get("plan_digest"))
        frozen = self._find("plan_frozen", digest)
        claim = self._find("holdout_claimed", digest)
        run = self._find("holdout_run", digest)
        if frozen is None or claim is None or run is None:
            raise BenchError(f"plan {digest} has no frozen/claimed/recorded run in this ledger")
        frozen_plan = {k: v for k, v in frozen["payload"].items() if k != "plan_digest"}
        if frozen_plan != dict(registration.get("plan") or {}):
            raise BenchError("the report's plan differs from the plan frozen in the ledger")
        if registration.get("claim_hash") != claim["hash"]:
            raise BenchError("the report's claim does not match the ledger claim")
        payload = run["payload"]
        if payload["claim_hash"] != claim["hash"] or payload["results_digest"] != report.get(
            "results_digest"
        ):
            raise BenchError("the ledger recorded a different result for this plan")


__all__ = ["EVENTS", "GENESIS", "BenchPlan", "HoldoutLedger", "is_sha256_hex"]
