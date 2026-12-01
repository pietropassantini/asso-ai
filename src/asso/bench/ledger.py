"""Frozen run plans and the append-only holdout ledger (no tuning on holdout).

A :class:`BenchPlan` fixes, **before** any holdout evaluation, the official
protocol digest, the mode, the number of distributions (sized from a
development pilot), the holdout key commitment and every entrant's frozen
hash. The plan digest is recorded in a hash-chained ledger
(``asso-bench-ledger-0.1.0``, JSON lines); a holdout run is only accepted
for a plan already in the ledger, and is then recorded too.

Rules enforced by :class:`HoldoutLedger` (fail closed):

- the chain must verify (each entry hashes the previous one): an edited or
  truncated-in-the-middle ledger is refused;
- a plan must use the frozen official protocol and the holdout namespace;
- **one shot per model**: an entrant hash already evaluated on holdout under
  a key commitment can never enter another plan under that commitment — so
  a model cannot be tuned against holdout results and re-tested, and a
  re-run of the same plan is refused;
- a holdout run must match its plan (entrants, hashes, distributions, key).

Development runs need no ledger: the development namespace is public and
exists for tuning.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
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


@dataclass(frozen=True, slots=True)
class BenchPlan:
    protocol_digest: str
    mode: Mode
    distributions: int
    key_commitment: str
    entrants: tuple[tuple[str, str], ...]
    """(name, sha256) in schedule order."""
    sizing_reference: str
    """Digest of the development pilot report that justified `distributions`."""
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
        if not isinstance(self.distributions, int) or self.distributions < 1:
            raise BenchError("plan distributions must be an int >= 1")
        names = [name for name, _sha in self.entrants]
        hashes = [sha for _name, sha in self.entrants]
        if len(set(names)) != len(names) or len(set(hashes)) != len(hashes):
            raise BenchError("plan entrants must have unique names and hashes")
        if len(self.entrants) < (2 if self.mode == "clone" else 4):
            raise BenchError("not enough entrants for the plan mode")
        for value in (self.protocol_digest, self.key_commitment, self.sizing_reference, *hashes):
            if len(value) != 64:
                raise BenchError("plan digests and hashes are SHA-256 hex strings")

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "protocol_digest": self.protocol_digest,
            "mode": self.mode,
            "namespace": self.namespace,
            "start": self.start,
            "distributions": self.distributions,
            "key_commitment": self.key_commitment,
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
                key_commitment=data["key_commitment"],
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
    """Append-only, hash-chained JSON-lines ledger (see module docstring)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.entries: list[dict[str, Any]] = []
        if path.exists():
            self._load()

    def _load(self) -> None:
        previous = GENESIS
        for number, line in enumerate(self.path.read_text(encoding="utf-8").splitlines()):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as exc:
                raise BenchError(f"ledger line {number + 1} is not JSON") from exc
            body = {k: v for k, v in entry.items() if k != "hash"}
            if (
                entry.get("version") != LEDGER_VERSION
                or entry.get("seq") != len(self.entries)
                or entry.get("prev") != previous
                or sha256_json(body) != entry.get("hash")
            ):
                raise BenchError(f"ledger chain broken at line {number + 1}")
            previous = entry["hash"]
            self.entries.append(entry)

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
        self.entries.append(entry)
        return entry

    def _events(self, event: str) -> list[dict[str, Any]]:
        return [entry["payload"] for entry in self.entries if entry["event"] == event]

    def plan_registered(self, plan_digest: str) -> bool:
        return any(p["plan_digest"] == plan_digest for p in self._events("plan_frozen"))

    def plan_run(self, plan_digest: str) -> bool:
        return any(p["plan_digest"] == plan_digest for p in self._events("holdout_run"))

    def evaluated_hashes(self, key_commitment: str) -> set[str]:
        frozen = {p["plan_digest"]: p for p in self._events("plan_frozen")}
        hashes: set[str] = set()
        for run in self._events("holdout_run"):
            plan = frozen[run["plan_digest"]]
            if plan["key_commitment"] == key_commitment:
                hashes.update(e["sha256"] for e in plan["entrants"])
        return hashes

    def freeze_plan(self, plan: BenchPlan) -> str:
        """Record `plan` before evaluation; return its digest."""
        if plan.protocol_digest != OFFICIAL_PROTOCOL_DIGEST:
            raise BenchError("a holdout plan must use the frozen official protocol")
        digest = plan.digest()
        if self.plan_registered(digest):
            raise BenchError(f"plan {digest} is already frozen")
        used = self.evaluated_hashes(plan.key_commitment) & {sha for _n, sha in plan.entrants}
        if used:
            raise BenchError(
                f"entrants already evaluated on this holdout (one shot per model): {sorted(used)}"
            )
        self._append("plan_frozen", {"plan_digest": digest, **plan.to_dict()})
        return digest

    def authorize_run(self, plan: BenchPlan) -> str:
        """Check that `plan` may be run on holdout now; return its digest."""
        digest = plan.digest()
        if not self.plan_registered(digest):
            raise BenchError(f"plan {digest} was not frozen in the ledger before evaluation")
        if self.plan_run(digest):
            raise BenchError(f"plan {digest} was already run on holdout (no re-runs)")
        return digest

    def record_run(self, plan: BenchPlan, report: Mapping[str, Any]) -> None:
        digest = self.authorize_run(plan)
        if report.get("plan_digest") != digest:
            raise BenchError("the report was not produced for this plan")
        self._append(
            "holdout_run",
            {"plan_digest": digest, "results_digest": report["results_digest"]},
        )


__all__ = ["GENESIS", "BenchPlan", "HoldoutLedger"]
