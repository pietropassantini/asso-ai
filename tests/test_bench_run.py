"""P10 — bench runs: symmetry, balance, forfeits, digests, recomputation and replay."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from contextlib import ExitStack
from typing import Any

import pytest

from asso.bench import (
    OFFICIAL_PROTOCOL,
    BenchError,
    BenchProtocol,
    Entrant,
    analyse,
    baseline_entrant,
    build_report,
    custom_entrant,
    generate_key,
    holdout_commitment,
    open_package_entrant,
    run_bench,
    verify_report,
)
from asso.protocol import Observation
from asso.runtime import IsolationUnavailable
from asso.sdk import Agent, AgentFactory, SeatContext
from tests.runtime_support import LINUX, demo_package

FAST = BenchProtocol(bootstrap_resamples=50, permutation_resamples=99, rating_resamples=10)


class FirstLegal(Agent):
    def act(self, observation: Observation) -> str:
        return observation.legal_action_ids[0]


class LastLegal(Agent):
    def act(self, observation: Observation) -> str:
        return observation.legal_action_ids[-1]


def first_factory(_context: SeatContext) -> Agent:
    return FirstLegal()


def last_factory(_context: SeatContext) -> Agent:
    return LastLegal()


def entrant(name: str, factory: AgentFactory = first_factory) -> Entrant:
    return custom_entrant(name, factory, identity=f"test:{name}")


def roundtrip(report: dict[str, Any]) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(json.dumps(report))
    return loaded


def clone_report(
    first: Entrant, second: Entrant, distributions: int = 2, **kwargs: Any
) -> dict[str, Any]:
    run = run_bench(
        [first, second],
        mode="clone",
        namespace="development",
        distributions=distributions,
        protocol=FAST,
        **kwargs,
    )
    return build_report(run)


# -- CP10: symmetry -------------------------------------------------------------


def test_identical_agents_give_exactly_zero_on_every_block() -> None:
    report = clone_report(entrant("a"), entrant("b"), distributions=3)
    pair = report["results"]["pairs"][0]
    assert pair["mean_diff_per_hand"] == 0.0
    assert pair["block_summary"]["ci"] == [0.0, 0.0]
    assert pair["p_value"] == 1.0
    assert pair["verdict"].startswith("inconclusive")
    ratings = report["results"]["ratings"]["values"]
    assert ratings["a"]["rating"] == ratings["b"]["rating"] == 1500.0


def test_swapping_the_entrants_negates_every_result() -> None:
    forward = clone_report(entrant("x", first_factory), entrant("y", last_factory))
    backward = clone_report(entrant("y", last_factory), entrant("x", first_factory))
    f, b = forward["results"]["pairs"][0], backward["results"]["pairs"][0]
    assert f["mean_diff_per_hand"] == -b["mean_diff_per_hand"]
    assert (f["wins"], f["draws"], f["losses"]) == (b["losses"], b["draws"], b["wins"])
    assert f["p_value"] == b["p_value"]
    assert forward["deal_digests"] == backward["deal_digests"]


def test_each_side_plays_both_teams_on_every_distribution() -> None:
    report = clone_report(entrant("x", first_factory), entrant("y", last_factory))
    for d in (0, 1):
        plays = [p for p in report["plays"] if p["d"] == d]
        assert len(plays) == 8
        assert sum(1 for p in plays if p["seats"][0] == "x") == 4
        assert sorted({(p["r"], p["s"]) for p in plays}) == [
            (r, s) for r in range(4) for s in (0, 1)
        ]


# -- reproducibility, digest, recomputation, replay -----------------------------


def test_runs_are_reproducible_and_verifiable() -> None:
    first = clone_report(baseline_entrant("greedy"), entrant("f"))
    second = clone_report(baseline_entrant("greedy"), entrant("f"))
    assert first["results_digest"] == second["results_digest"]
    check = verify_report(roundtrip(first))
    assert check["ok"] and check["replay"] == "replayed" and check["plays_replayed"] == 16
    assert first["certification"]["claimed"] is False
    assert check["certified"] is False and check["registration"].startswith("none")
    assert first["certification"]["official_protocol"] is False  # FAST protocol


def test_seed_range_changes_the_deals() -> None:
    a = clone_report(entrant("a"), entrant("b", last_factory))
    b = clone_report(entrant("a"), entrant("b", last_factory), start=10)
    assert a["deal_digests"] != b["deal_digests"]
    assert verify_report(roundtrip(b))["ok"]


def _tamper(report: dict[str, Any], edit: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
    altered = copy.deepcopy(roundtrip(report))
    edit(altered)
    return altered


@pytest.fixture(scope="module")
def reference() -> dict[str, Any]:
    return clone_report(entrant("x", first_factory), entrant("y", last_factory))


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda r: r["plays"][0].__setitem__("points", [0, 0]), "results digest"),
        (lambda r: r["plays"].reverse(), "preregistered schedule"),
        (lambda r: r["plays"].pop(), "fewer plays|schedule"),
        (lambda r: r["deal_digests"].__setitem__(0, "0" * 64), "results digest"),
        (lambda r: r["results"]["pairs"][0].__setitem__("p_value", 0.001), "results digest"),
        (lambda r: r["protocol"].__setitem__("alpha", 0.1), "protocol digest"),
        (lambda r: r.__setitem__("report_version", "x"), "report_version"),
        (lambda r: r["entrants"].reverse(), "schedule"),
    ],
)
def test_tampered_reports_are_refused(
    reference: dict[str, Any], edit: Callable[[dict[str, Any]], None], message: str
) -> None:
    with pytest.raises(BenchError, match=message):
        verify_report(_tamper(reference, edit))


def test_consistent_forgery_fails_recomputation_or_replay(reference: dict[str, Any]) -> None:
    from asso.bench.protocol import sha256_json
    from asso.bench.report import _results_core

    forged = _tamper(reference, lambda r: r["plays"][0].__setitem__("points", [11, 0]))
    forged["results_digest"] = sha256_json(_results_core(forged))
    with pytest.raises(BenchError, match="recomputation"):
        verify_report(forged)
    # Recompute the results too: only the replay can catch it now.
    forged["results"] = analyse(FAST, "clone", ["x", "y"], forged["plays"])
    forged["results_digest"] = sha256_json(_results_core(forged))
    with pytest.raises(BenchError, match="replay mismatch"):
        verify_report(forged)
    altered_log = _tamper(reference, lambda r: r["plays"][1].__setitem__("actions", "x"))
    with pytest.raises(BenchError, match="log hash"):
        verify_report(altered_log)


@pytest.mark.parametrize(
    "edit",
    [
        lambda r: r.pop("plays"),
        lambda r: r["plays"][0].pop("seats"),
        lambda r: r.__setitem__("entrants", None),
        lambda r: r["plays"][2].__setitem__("actions", "zz"),
    ],
)
def test_malformed_reports_fail_closed(
    reference: dict[str, Any], edit: Callable[[dict[str, Any]], None]
) -> None:
    with pytest.raises(BenchError):
        verify_report(_tamper(reference, edit))


def test_bogus_but_hashed_log_fails_replay(reference: dict[str, Any]) -> None:
    import hashlib

    def edit(r: dict[str, Any]) -> None:
        r["plays"][0]["actions"] = "zz"
        r["plays"][0]["log_sha256"] = hashlib.sha256(b"zz").hexdigest()

    forged = _tamper(reference, edit)
    from asso.bench.protocol import sha256_json
    from asso.bench.report import _results_core

    forged["results_digest"] = sha256_json(_results_core(forged))
    with pytest.raises(BenchError, match=r"malformed|replay"):
        verify_report(forged)


def test_reports_without_logs_are_recomputed_but_not_replayed() -> None:
    run = run_bench(
        [entrant("a"), entrant("b", last_factory)],
        mode="clone",
        namespace="development",
        distributions=1,
        protocol=FAST,
    )
    report = build_report(run, logs=False)
    assert "actions" not in report["plays"][0]
    assert build_report(run, logs=True)["results_digest"] == report["results_digest"]
    check = verify_report(roundtrip(report))
    assert check["replay"].startswith("not replayed") and check["numerical"] == "recomputed"


# -- holdout --------------------------------------------------------------------


def test_holdout_runs_need_the_key_to_replay() -> None:
    key = generate_key()
    run = run_bench(
        [entrant("a"), entrant("b", last_factory)],
        mode="clone",
        namespace="holdout",
        distributions=1,
        key=key,
        protocol=FAST,
    )
    report = roundtrip(build_report(run))
    assert report["holdout_commitment"] == holdout_commitment(key)
    assert key.hex() not in json.dumps(report)
    assert verify_report(report)["replay"] == "not replayed: holdout key not supplied"
    assert verify_report(report, key=key)["plays_replayed"] == 8
    with pytest.raises(BenchError, match="commitment"):
        verify_report(report, key=generate_key())
    assert report["certification"]["holdout_namespace"] is True
    assert report["certification"]["claimed"] is False  # no plan, uncertified entrants


def test_holdout_without_key_is_refused_before_play() -> None:
    with pytest.raises(BenchError, match="key is required"):
        run_bench(
            [entrant("a"), entrant("b")],
            mode="clone",
            namespace="holdout",
            distributions=1,
            protocol=FAST,
        )


# -- forfeits and state separation ----------------------------------------------


class Illegal(Agent):
    def act(self, observation: Observation) -> str:
        return "not-an-action"


class Crashing(Agent):
    def act(self, observation: Observation) -> str:
        raise RuntimeError("boom")


@pytest.mark.parametrize("bad", [Illegal, Crashing])
def test_protocol_breaks_are_technical_forfeits_without_fallback(bad: type[Agent]) -> None:
    def factory(_context: SeatContext) -> Agent:
        return bad()

    report = clone_report(entrant("good"), entrant("bad", factory), distributions=1)
    margin = FAST.forfeit_margin
    assert all(play["forfeit"]["entrant"] == "bad" for play in report["plays"])
    assert all(play["points"] is None for play in report["plays"])
    pair = report["results"]["pairs"][0]
    assert pair["mean_diff_per_hand"] == margin and pair["wins"] == 8
    assert report["results"]["entrants"]["bad"]["forfeits_caused"] == 8
    audit = report["operational"]["forfeit_audit"]
    assert len(audit) == 8 and {entry["entrant"] for entry in audit} == {"bad"}
    check = verify_report(roundtrip(report))
    assert check["ok"] and check["forfeits_not_replayed"] == 8
    assert check["replay"].startswith("partially replayed")
    # Without logs replay is skipped; forfeits are still counted from the plays.
    run = run_bench(
        [entrant("good"), entrant("bad", factory)],
        mode="clone",
        namespace="development",
        distributions=1,
        protocol=FAST,
    )
    no_logs = verify_report(roundtrip(build_report(run, logs=False)))
    assert no_logs["replay"] == "not replayed: action logs not included"
    assert no_logs["forfeits_not_replayed"] == 8 and no_logs["plays_replayed"] == 0


def test_reused_agent_objects_forfeit() -> None:
    """State separation: an entrant re-issuing an agent object forfeits every play."""
    shared = FirstLegal()

    def reuse(_context: SeatContext) -> Agent:
        return shared

    report = clone_report(entrant("a"), entrant("b", reuse), distributions=1)
    forfeits = [play["forfeit"] for play in report["plays"]]
    assert all(f is not None and f["entrant"] == "b" for f in forfeits)
    assert any("re-issued" in f["reason"] for f in forfeits if f is not None)


# -- entrant field checks -------------------------------------------------------


def test_field_validation() -> None:
    a, b = entrant("a"), entrant("b")
    with pytest.raises(BenchError, match="at least 2"):
        run_bench([a], mode="clone", namespace="development", distributions=1, protocol=FAST)
    with pytest.raises(BenchError, match="unique"):
        run_bench(
            [a, custom_entrant("a", first_factory, identity="other")],
            mode="clone",
            namespace="development",
            distributions=1,
            protocol=FAST,
        )
    with pytest.raises(BenchError, match="same frozen hash"):
        run_bench(
            [a, custom_entrant("c", first_factory, identity="test:a")],
            mode="clone",
            namespace="development",
            distributions=1,
            protocol=FAST,
        )
    with pytest.raises(BenchError, match="at least 4"):
        run_bench(
            [a, b, entrant("c")],
            mode="mixed",
            namespace="development",
            distributions=3,
            protocol=FAST,
        )
    with pytest.raises(BenchError):
        run_bench(
            [a, b],
            mode="swiss",  # type: ignore[arg-type]
            namespace="development",
            distributions=1,
            protocol=FAST,
        )
    with pytest.raises(BenchError):
        run_bench([a, b], mode="clone", namespace="development", distributions=0, protocol=FAST)
    with pytest.raises(BenchError):
        baseline_entrant("expert")
    with pytest.raises(BenchError):
        custom_entrant("a,b", first_factory, identity="x")


def test_baseline_identity_is_frozen() -> None:
    assert baseline_entrant("classic").sha256 == baseline_entrant("classic").sha256
    assert baseline_entrant("random", seed=1).sha256 != baseline_entrant("random").sha256
    assert baseline_entrant("classic").certified


# -- mixed ----------------------------------------------------------------------


def test_mixed_run_is_balanced_rated_and_verifiable() -> None:
    names = ["a", "b", "c", "d"]
    factories = [first_factory, last_factory, first_factory, last_factory]
    run = run_bench(
        [entrant(n, f) for n, f in zip(names, factories, strict=True)],
        mode="mixed",
        namespace="development",
        distributions=3,
        protocol=FAST,
    )
    report = build_report(run)
    results = report["results"]
    assert results["mode"] == "mixed" and results["blocks"] == 3
    assert results["ratings"]["pool"] == "mixed"
    assert all(results["entrants"][n]["block_summary"]["blocks"] == 3 for n in names)
    assert [row["rank"] for row in results["leaderboard"]] == [1, 2, 3, 4]
    tables = {
        frozenset(map(frozenset, ((p["seats"][0], p["seats"][2]), (p["seats"][1], p["seats"][3]))))
        for p in report["plays"]
    }
    assert len(tables) == 3
    assert verify_report(roundtrip(report))["plays_replayed"] == 24
    with pytest.raises(BenchError, match="multiple of 3"):
        run_bench(
            [entrant(n) for n in names],
            mode="mixed",
            namespace="development",
            distributions=2,
            protocol=FAST,
        )


# -- packages -------------------------------------------------------------------


def test_trusted_package_entrant_is_frozen_by_archive_hash() -> None:
    data = demo_package(seed=3)
    with ExitStack() as stack:
        model = open_package_entrant(
            data, "demo", stack, isolation="trusted", protocol=OFFICIAL_PROTOCOL
        )
        report = clone_report(model, baseline_entrant("greedy"), distributions=1)
    import hashlib

    assert model.sha256 == hashlib.sha256(data).hexdigest()
    assert model.execution["certified"] is False
    assert model.execution["budget"]["decision_ms"] <= OFFICIAL_PROTOCOL.decision_ms
    assert report["operational"]["latency"]["demo"]["decisions"] == 160
    assert verify_report(roundtrip(report))["ok"]


def test_package_entrant_rejects_bad_isolation_and_archives() -> None:
    with ExitStack() as stack:
        with pytest.raises(BenchError):
            open_package_entrant(demo_package(), "m", stack, isolation="none")  # type: ignore[arg-type]
        with pytest.raises(Exception, match=r"(?i)zip|archive"):
            open_package_entrant(b"not a zip", "m", stack, isolation="trusted")


@pytest.mark.skipif(LINUX, reason="strict isolation is available on Linux")
def test_strict_package_entrant_fails_closed_without_containment() -> None:
    with ExitStack() as stack, pytest.raises(IsolationUnavailable):
        open_package_entrant(demo_package(), "m", stack, isolation="strict")


@pytest.mark.skipif(not LINUX, reason="certified isolation is Linux-only (ADR-0007)")
def test_strict_package_entrant_is_certified_on_linux() -> None:  # pragma: no cover - Linux CI
    with ExitStack() as stack:
        model = open_package_entrant(demo_package(), "m", stack, isolation="strict")
        report = clone_report(model, baseline_entrant("greedy"), distributions=1)
    assert model.certified
    assert verify_report(roundtrip(report))["ok"]


def test_official_protocol_analysis_on_a_small_run() -> None:
    run = run_bench(
        [baseline_entrant("greedy"), entrant("f")],
        mode="clone",
        namespace="development",
        distributions=2,
    )
    report = build_report(run)
    assert report["certification"]["official_protocol"] is True
    assert report["results"]["pairs"][0]["permutation"] == "exact"
    assert verify_report(roundtrip(report))["ok"]
