"""P10 — frozen plans and the holdout ledger: claims, no re-runs, one shot per model.

R1 regressions for the independent review: B1 (overlapping preregistered
plans, two ledger instances, claim before play, lock) and B2 (registration
evidence, contradictory certification claims).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from asso.bench import (
    OFFICIAL_PROTOCOL,
    BenchError,
    BenchPlan,
    Entrant,
    HoldoutLedger,
    baseline_entrant,
    build_report,
    custom_entrant,
    generate_key,
    holdout_commitment,
    run_bench,
    run_holdout,
    verify_report,
)
from asso.bench.protocol import sha256_json
from asso.bench.report import _results_core
from asso.protocol import Observation
from asso.sdk import Agent, SeatContext

SIZING = "a" * 64


def make_plan(key: bytes, names: tuple[str, ...] = ("greedy", "random"), **kw: Any) -> BenchPlan:
    fields: dict[str, Any] = {
        "protocol_digest": OFFICIAL_PROTOCOL.digest(),
        "mode": "clone",
        "distributions": 1,
        "holdout_commitment": holdout_commitment(key),
        "entrants": tuple((n, baseline_entrant(n).sha256) for n in names),
        "sizing_reference": SIZING,
    }
    fields.update(kw)
    return BenchPlan(**fields)


def baselines(*names: str) -> list[Entrant]:
    return [baseline_entrant(name) for name in names]


def roundtrip(report: dict[str, Any]) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(json.dumps(report))
    return loaded


def test_registered_plan_runs_once_and_is_certified_only_when_verified(tmp_path: Path) -> None:
    key = generate_key()
    path = tmp_path / "ledger.jsonl"
    ledger = HoldoutLedger(path)
    plan = make_plan(key)
    digest = ledger.freeze_plan(plan)
    report = roundtrip(run_holdout(plan, baselines("greedy", "random"), key=key, ledger=ledger))
    assert report["registration"]["plan_digest"] == digest
    assert report["certification"]["claimed"] is True
    assert [e["event"] for e in ledger.entries] == ["plan_frozen", "holdout_claimed", "holdout_run"]
    full = verify_report(report, key=key, ledger=HoldoutLedger(path))
    assert full["registration"] == "verified against the holdout ledger"
    assert full["replay"] == "replayed" and full["plays_replayed"] == 8
    assert full["certified"] is True
    # Distinct outcomes: no ledger, or no key, is never "certified".
    no_ledger = verify_report(report, key=key)
    assert no_ledger["registration"].startswith("not verified") and not no_ledger["certified"]
    no_key = verify_report(report, ledger=ledger)
    assert no_key["replay"].startswith("not replayed") and not no_key["certified"]
    # A different ledger does not confirm it.
    with pytest.raises(BenchError, match="no frozen/claimed/recorded run"):
        verify_report(report, key=key, ledger=HoldoutLedger(tmp_path / "other.jsonl"))
    # No re-run of the same plan, from a fresh instance on the same file.
    with pytest.raises(BenchError, match="already run"):
        run_holdout(plan, baselines("greedy", "random"), key=key, ledger=HoldoutLedger(path))
    # One shot per model at freeze time...
    with pytest.raises(BenchError, match="one shot"):
        ledger.freeze_plan(make_plan(key, ("greedy", "classic")))
    # ...but a fresh holdout key (a new edition) may evaluate it again.
    ledger.freeze_plan(make_plan(generate_key(), ("greedy", "classic")))


class CountingAgent(Agent):
    calls = 0

    def act(self, observation: Observation) -> str:
        CountingAgent.calls += 1
        return observation.legal_action_ids[0]


def counting_factory(_context: SeatContext) -> Agent:
    return CountingAgent()


@pytest.mark.parametrize("separate_instances", [False, True])
def test_overlapping_preregistered_plans_cannot_both_run(
    tmp_path: Path, separate_instances: bool
) -> None:
    """Review B1: both plans frozen before either runs; the second is refused before play."""
    key = generate_key()
    path = tmp_path / "ledger.jsonl"
    first_ledger = HoldoutLedger(path)
    plan_a = make_plan(key, ("greedy", "random"))
    plan_b = make_plan(key, ("greedy", "classic"))
    first_ledger.freeze_plan(plan_a)
    second_ledger = HoldoutLedger(path) if separate_instances else first_ledger
    second_ledger.freeze_plan(plan_b)  # overlap allowed at freeze: nothing consumed yet
    # A third overlapping plan whose other entrant is a spy proves no play happens.
    spy = custom_entrant("spy", counting_factory, identity="spy")
    greedy = baseline_entrant("greedy")
    plan_spy = make_plan(
        key, ("greedy",), entrants=(("greedy", greedy.sha256), ("spy", spy.sha256))
    )
    second_ledger.freeze_plan(plan_spy)
    run_holdout(plan_a, baselines("greedy", "random"), key=key, ledger=first_ledger)

    CountingAgent.calls = 0
    with pytest.raises(BenchError, match="one shot"):
        run_holdout(plan_spy, [greedy, spy], key=key, ledger=second_ledger)
    assert CountingAgent.calls == 0
    with pytest.raises(BenchError, match="one shot"):
        run_holdout(plan_b, baselines("greedy", "classic"), key=key, ledger=second_ledger)
    events = [e["event"] for e in HoldoutLedger(path).entries]
    assert events.count("holdout_claimed") == 1 and events.count("holdout_run") == 1


def test_claim_happens_before_play_and_survives_an_aborted_run(tmp_path: Path) -> None:
    key = generate_key()
    ledger = HoldoutLedger(tmp_path / "ledger.jsonl")
    plan = make_plan(key)
    ledger.freeze_plan(plan)
    registration = ledger.claim(plan)
    assert ledger.entries[-1]["hash"] == registration["claim_hash"]
    # The run never completed: the plan and its models stay consumed.
    with pytest.raises(BenchError, match="already run"):
        run_holdout(plan, baselines("greedy", "random"), key=key, ledger=ledger)
    with pytest.raises(BenchError, match="one shot"):
        ledger.freeze_plan(make_plan(key, ("random", "classic")))


def test_a_held_lock_serializes_callers(tmp_path: Path) -> None:
    key = generate_key()
    ledger = HoldoutLedger(tmp_path / "ledger.jsonl")
    plan = make_plan(key)
    ledger.freeze_plan(plan)
    ledger.lock_path.write_text("12345\n", encoding="ascii")  # another run holds the lock
    with pytest.raises(BenchError, match="locked"):
        run_holdout(plan, baselines("greedy", "random"), key=key, ledger=HoldoutLedger(ledger.path))
    with pytest.raises(BenchError, match="locked"):
        ledger.freeze_plan(make_plan(key, ("random", "classic")))
    ledger.lock_path.unlink()
    run_holdout(plan, baselines("greedy", "random"), key=key, ledger=ledger)
    assert not ledger.lock_path.exists()


def test_unregistered_or_mismatched_runs_are_refused(tmp_path: Path) -> None:
    key = generate_key()
    ledger = HoldoutLedger(tmp_path / "ledger.jsonl")
    plan = make_plan(key)
    entrants = baselines("greedy", "random")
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


# -- B2: registration evidence --------------------------------------------------


def _holdout_run(key: bytes) -> Any:
    return run_bench(
        baselines("greedy", "random"),
        mode="clone",
        namespace="holdout",
        distributions=1,
        key=key,
    )


@pytest.mark.parametrize(
    "registration",
    [
        "f" * 64,
        {"plan_digest": "f" * 64},
        {"ledger_version": "x", "plan": {}, "plan_digest": "f" * 64, "claim_hash": "0" * 64},
    ],
)
def test_build_report_refuses_arbitrary_registrations(registration: Any) -> None:
    """Review B2: an arbitrary plan digest can no longer mark a report registered."""
    with pytest.raises(BenchError):
        build_report(_holdout_run(generate_key()), registration=registration)


def test_registration_must_describe_the_run(tmp_path: Path) -> None:
    key = generate_key()
    ledger = HoldoutLedger(tmp_path / "ledger.jsonl")
    other = make_plan(key, distributions=2)
    ledger.freeze_plan(other)
    registration = ledger.claim(other)
    with pytest.raises(BenchError, match="does not describe this run"):
        build_report(_holdout_run(key), registration=registration)


def test_unledgered_self_consistent_registration_is_not_certified(tmp_path: Path) -> None:
    """A registration taken from one ledger cannot certify a run that ledger never recorded."""
    key = generate_key()
    path = tmp_path / "ledger.jsonl"
    ledger = HoldoutLedger(path)
    plan = make_plan(key)
    ledger.freeze_plan(plan)
    registration = ledger.claim(plan)  # claimed, but this run is never recorded
    report = roundtrip(build_report(_holdout_run(key), registration=registration))
    assert report["certification"]["claimed"] is True
    check = verify_report(report, key=key)
    assert check["certified"] is False and check["plays_replayed"] == 8
    with pytest.raises(BenchError, match="no frozen/claimed/recorded run"):
        verify_report(report, key=key, ledger=HoldoutLedger(path))


@pytest.mark.parametrize(
    "edit",
    [
        lambda r: r["certification"].__setitem__("claimed", True),
        lambda r: r["certification"].__setitem__("all_entrants_certified", True),
        lambda r: r["certification"].__setitem__("registration_claimed", True),
    ],
)
def test_contradictory_certification_claims_are_refused(edit: Any) -> None:
    """Review B2: flipping a certification flag alone no longer verifies."""
    from contextlib import ExitStack

    from asso.bench import open_package_entrant
    from tests.runtime_support import demo_package

    with ExitStack() as stack:
        trusted = open_package_entrant(demo_package(), "m", stack, isolation="trusted")
        run = run_bench(
            [trusted, baseline_entrant("greedy")],
            mode="clone",
            namespace="development",
            distributions=1,
        )
    report = roundtrip(build_report(run))
    assert report["certification"]["claimed"] is False
    forged = copy.deepcopy(report)
    edit(forged)
    with pytest.raises(BenchError, match="contradicts"):
        verify_report(forged)
    # Flipping the entrant's execution flag as well breaks the results digest...
    forged["entrants"][0]["execution"]["certified"] = True
    with pytest.raises(BenchError):
        verify_report(forged)
    # ...and a fully re-digested forgery is still never "certified" (no ledger, dev seeds).
    forged["certification"] = copy.deepcopy(report["certification"])
    forged["certification"]["all_entrants_certified"] = True
    forged["results_digest"] = sha256_json(_results_core(forged))
    assert verify_report(forged)["certified"] is False


def test_plans_must_use_the_official_protocol(tmp_path: Path) -> None:
    ledger = HoldoutLedger(tmp_path / "ledger.jsonl")
    with pytest.raises(BenchError, match="official protocol"):
        ledger.freeze_plan(make_plan(generate_key(), protocol_digest="b" * 64))


@pytest.mark.parametrize(
    "kw",
    [
        {"mode": "swiss"},
        {"distributions": 0},
        {"distributions": True},
        {"namespace": "development"},
        {"start": 5},
        {"version": "x"},
        {"sizing_reference": "short"},
        {"sizing_reference": "z" * 64},
        {"sizing_reference": "A" * 64},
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


def test_record_run_needs_the_claimed_plan_report(tmp_path: Path) -> None:
    ledger = HoldoutLedger(tmp_path / "ledger.jsonl")
    plan = make_plan(generate_key())
    ledger.freeze_plan(plan)
    with pytest.raises(BenchError, match="never claimed"):
        ledger.record_run(plan, {"registration": None, "results_digest": "0" * 64})
    ledger.claim(plan)
    with pytest.raises(BenchError, match="not produced for this plan"):
        ledger.record_run(
            plan, {"registration": {"plan_digest": "f" * 64}, "results_digest": "0" * 64}
        )


# -- recheck R2: certification needs full replay coverage ----------------------


class TimeoutAgent(Agent):
    def act(self, observation: Observation) -> str:
        raise TimeoutError("decision budget exceeded")


def _forfeiting_greedy(fail_hands: set[int] | None) -> Entrant:
    """The Greedy baseline identity (certified) whose agent times out on `fail_hands`.

    ``None`` = every hand. Simulates the reviewer's injected decision timeouts
    on a certified entrant.
    """
    greedy = baseline_entrant("greedy")

    def factory(context: SeatContext) -> Agent:
        if fail_hands is None or context.hand_number in fail_hands:
            return TimeoutAgent()
        return greedy.factory(context)

    return Entrant(
        name="greedy",
        kind="baseline",
        sha256=greedy.sha256,
        factory=factory,
        execution=dict(greedy.execution),
    )


@pytest.mark.parametrize(
    ("fail_hands", "forfeits"),
    [(None, 8), ({2}, 2)],  # all plays forfeited / rotation 1 only (hand number 2)
)
def test_forfeited_plays_block_certification(
    tmp_path: Path, fail_hands: set[int] | None, forfeits: int
) -> None:
    key = generate_key()
    path = tmp_path / "ledger.jsonl"
    ledger = HoldoutLedger(path)
    plan = make_plan(key)
    ledger.freeze_plan(plan)
    entrants = [_forfeiting_greedy(fail_hands), baseline_entrant("random")]
    report = roundtrip(run_holdout(plan, entrants, key=key, ledger=ledger))
    assert report["certification"]["claimed"] is True  # certified entrants, registered plan
    assert sum(play["forfeit"] is not None for play in report["plays"]) == forfeits
    pair = report["results"]["pairs"][0]
    assert pair["hands"] == 8  # forfeit scores are kept numerically
    if fail_hands is None:
        assert pair["mean_diff_per_hand"] == -OFFICIAL_PROTOCOL.forfeit_margin
    check = verify_report(report, key=key, ledger=HoldoutLedger(path))
    assert check["registration"] == "verified against the holdout ledger"
    assert check["plays_replayed"] == 8 - forfeits
    assert check["forfeits_not_replayed"] == forfeits
    assert check["replay"].startswith("partially replayed")
    assert check["replay_coverage"] == f"{8 - forfeits}/8"
    assert check["certified"] is False
    # Review follow-up: with the ledger but no key, replay is skipped, yet the
    # forfeit counter still comes from the recorded plays.
    skipped = verify_report(report, ledger=HoldoutLedger(path))
    assert skipped["replay"] == "not replayed: holdout key not supplied"
    assert skipped["plays_replayed"] == 0 and skipped["replay_coverage"] == "0/8"
    assert skipped["forfeits_not_replayed"] == forfeits
    assert skipped["certified"] is False


def test_full_replay_coverage_is_certified(tmp_path: Path) -> None:
    key = generate_key()
    path = tmp_path / "ledger.jsonl"
    ledger = HoldoutLedger(path)
    plan = make_plan(key)
    ledger.freeze_plan(plan)
    entrants = [_forfeiting_greedy(set()), baseline_entrant("random")]  # never fails
    report = roundtrip(run_holdout(plan, entrants, key=key, ledger=ledger))
    check = verify_report(report, key=key, ledger=HoldoutLedger(path))
    assert (check["plays_replayed"], check["forfeits_not_replayed"]) == (8, 0)
    assert check["replay_coverage"] == "full" and check["replay"] == "replayed"
    assert check["certified"] is True
