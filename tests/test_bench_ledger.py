"""P10 — frozen plans and the holdout ledger: no re-runs, one shot per model."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from asso.bench import (
    OFFICIAL_PROTOCOL,
    BenchError,
    BenchPlan,
    HoldoutLedger,
    baseline_entrant,
    generate_key,
    key_commitment,
    run_holdout,
    verify_report,
)

SIZING = "a" * 64


def make_plan(key: bytes, names: tuple[str, ...] = ("greedy", "random"), **kw: object) -> BenchPlan:
    fields: dict[str, object] = {
        "protocol_digest": OFFICIAL_PROTOCOL.digest(),
        "mode": "clone",
        "distributions": 1,
        "key_commitment": key_commitment(key),
        "entrants": tuple((n, baseline_entrant(n).sha256) for n in names),
        "sizing_reference": SIZING,
    }
    fields.update(kw)
    return BenchPlan(**fields)  # type: ignore[arg-type]


def test_registered_plan_runs_once_and_is_recorded(tmp_path: Path) -> None:
    key = generate_key()
    ledger = HoldoutLedger(tmp_path / "ledger.jsonl")
    plan = make_plan(key)
    digest = ledger.freeze_plan(plan)
    entrants = [baseline_entrant("greedy"), baseline_entrant("random")]
    report = run_holdout(plan, entrants, key=key, ledger=ledger)
    assert report["plan_digest"] == digest
    assert report["certification"] == {
        "official_protocol": True,
        "holdout_namespace": True,
        "registered_plan": True,
        "all_entrants_certified": True,
        "certified": True,
    }
    assert [e["event"] for e in ledger.entries] == ["plan_frozen", "holdout_run"]
    assert verify_report(json.loads(json.dumps(report)), key=key)["plays_replayed"] == 8
    # No re-run of the same plan, and the ledger persists across loads.
    with pytest.raises(BenchError, match="already run"):
        run_holdout(plan, entrants, key=key, ledger=HoldoutLedger(tmp_path / "ledger.jsonl"))
    # One shot per model: a new plan with an evaluated model is refused...
    with pytest.raises(BenchError, match="one shot"):
        ledger.freeze_plan(make_plan(key, ("greedy", "classic")))
    # ...but a fresh holdout key (a new edition) may evaluate it again.
    ledger.freeze_plan(make_plan(generate_key(), ("greedy", "classic")))


def test_unregistered_or_mismatched_runs_are_refused(tmp_path: Path) -> None:
    key = generate_key()
    ledger = HoldoutLedger(tmp_path / "ledger.jsonl")
    plan = make_plan(key)
    entrants = [baseline_entrant("greedy"), baseline_entrant("random")]
    with pytest.raises(BenchError, match="not frozen"):
        run_holdout(plan, entrants, key=key, ledger=ledger)
    ledger.freeze_plan(plan)
    with pytest.raises(BenchError, match="already frozen"):
        ledger.freeze_plan(plan)
    with pytest.raises(BenchError, match="commitment"):
        run_holdout(plan, entrants, key=generate_key(), ledger=ledger)
    with pytest.raises(BenchError, match="do not match the frozen plan"):
        run_holdout(plan, list(reversed(entrants)), key=key, ledger=ledger)
    with pytest.raises(BenchError, match="do not match the frozen plan"):
        run_holdout(plan, [entrants[0], baseline_entrant("random", seed=1)], key=key, ledger=ledger)
    assert [e["event"] for e in ledger.entries] == ["plan_frozen"]


def test_plans_must_use_the_official_protocol(tmp_path: Path) -> None:
    ledger = HoldoutLedger(tmp_path / "ledger.jsonl")
    with pytest.raises(BenchError, match="official protocol"):
        ledger.freeze_plan(make_plan(generate_key(), protocol_digest="b" * 64))


@pytest.mark.parametrize(
    "kw",
    [
        {"mode": "swiss"},
        {"distributions": 0},
        {"namespace": "development"},
        {"start": 5},
        {"version": "x"},
        {"sizing_reference": "short"},
        {"entrants": (("a", "c" * 64), ("a", "d" * 64))},
        {"entrants": (("a", "c" * 64),)},
    ],
)
def test_plan_validation(kw: dict[str, Any]) -> None:
    with pytest.raises(BenchError):
        make_plan(generate_key(), **kw)


def test_plan_round_trip_and_digest() -> None:
    plan = make_plan(generate_key())
    assert BenchPlan.from_dict(json.loads(json.dumps(plan.to_dict()))) == plan
    assert BenchPlan.from_dict(plan.to_dict()).digest() == plan.digest()
    with pytest.raises(BenchError, match="invalid plan"):
        BenchPlan.from_dict({"version": "asso-bench-plan-0.1.0"})


def test_tampered_ledgers_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    ledger = HoldoutLedger(path)
    ledger.freeze_plan(make_plan(generate_key()))
    ledger.freeze_plan(make_plan(generate_key()))
    lines = path.read_text(encoding="utf-8").splitlines()
    edited = json.loads(lines[0])
    edited["payload"]["distributions"] = 999
    path.write_text("\n".join([json.dumps(edited), lines[1]]) + "\n", encoding="utf-8")
    with pytest.raises(BenchError, match="chain broken at line 1"):
        HoldoutLedger(path)
    path.write_text(lines[1] + "\n", encoding="utf-8")  # first entry deleted
    with pytest.raises(BenchError, match="chain broken"):
        HoldoutLedger(path)
    path.write_text("not json\n", encoding="utf-8")
    with pytest.raises(BenchError, match="not JSON"):
        HoldoutLedger(path)


def test_record_run_needs_the_plan_report(tmp_path: Path) -> None:
    ledger = HoldoutLedger(tmp_path / "ledger.jsonl")
    plan = make_plan(generate_key())
    ledger.freeze_plan(plan)
    with pytest.raises(BenchError, match="not produced for this plan"):
        ledger.record_run(plan, {"plan_digest": "f" * 64, "results_digest": "0" * 64})
