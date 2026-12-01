"""Bench report ``asso-bench-report-0.1.0``: analysis, digests and replay verification.

:func:`analyse` is a pure function of the protocol, the mode, the entrant
names and the plays, so :func:`verify_report` can recompute every number
from the recorded plays. Two digests:

- ``results_digest`` — canonical JSON of the protocol digest, design
  (mode, namespace, key commitment, distribution range), entrants and hashes,
  deal digests, plays and results: identical runs give identical digests;
- the operational section (latency, elapsed time, worker facts) is outside it
  because wall-clock timings are not reproducible.

Replay: with action logs (``logs=True``) every completed play is rebuilt from
its distribution seed, rotation and action ids, and its final state digest
and points are checked. Holdout replays need the holdout key (its
commitment must match the report).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any

from asso.engine import EngineError, finish_hand, state_digest
from asso.protocol import ProtocolError
from asso.runtime.quantiles import nearest_rank_percentile
from asso.sdk import record_from_actions

from .errors import BenchError
from .ledger import BenchPlan, HoldoutLedger, is_sha256_hex
from .protocol import (
    LEDGER_VERSION,
    OFFICIAL_PROTOCOL_DIGEST,
    REPORT_VERSION,
    BenchProtocol,
    canonical_json,
    sha256_json,
)
from .runner import BenchRun, Mode
from .schedule import base_deal, clone_seatings, mixed_seatings, mixed_tables, rotated_deal
from .seeds import deal_seed, holdout_commitment
from .stats import (
    TeamGame,
    analysis_rng,
    elo_ratings,
    holm,
    mean,
    rating_intervals,
    required_blocks,
    score_from_sum,
    sign_flip_test,
    summarize_blocks,
    win_draw_loss,
)

Row = tuple[int, tuple[str, str, str, str], int, tuple[int, int] | None, str | None]
"""(distribution, seats, team-A difference, points or None, forfeiting entrant)."""

NOTES = (
    "Primary unit: team point difference per hand; blocks = distributions "
    "(8 correlated plays each), never treated as independent hands.",
    "Ratings are Elo on block outcomes (draw = 0.5), computed in schedule order; "
    "clone and mixed ratings are separate pools and never merged.",
    "A scientific report: separate from any show tournament. Points and "
    "uncertainty are always reported next to the ratings.",
    "Development-namespace runs may be used for tuning; only holdout runs of a "
    "plan frozen and claimed in the holdout ledger, with certified entrants and "
    "every play replayed, are certified (see verify_report).",
)


def _rows(plays: Sequence[Mapping[str, Any]], margin: int) -> list[Row]:
    rows: list[Row] = []
    for play in plays:
        seats = tuple(play["seats"])
        if len(seats) != 4:
            raise BenchError("a play needs four seats")
        forfeit = play["forfeit"]
        if forfeit is not None:
            diff_a = -margin if forfeit["team"] == 0 else margin
            rows.append((play["d"], seats, diff_a, None, forfeit["entrant"]))
        else:
            points = play["points"]
            rows.append((play["d"], seats, points[0] - points[1], (points[0], points[1]), None))
    return rows


def _side(seats: tuple[str, ...], name: str) -> int:
    in_a = name in (seats[0], seats[2])
    in_b = name in (seats[1], seats[3])
    if in_a == in_b:
        raise BenchError(f"{name!r} must sit on exactly one team in {list(seats)}")
    return 0 if in_a else 1


def _entrant_summary(rows: Sequence[Row], name: str) -> dict[str, Any]:
    diffs: list[int] = []
    points: list[int] = []
    forfeits = 0
    for _d, seats, diff_a, pts, offender in rows:
        if name not in seats:
            continue
        side = _side(seats, name)
        diffs.append(diff_a if side == 0 else -diff_a)
        if pts is not None:
            points.append(pts[side])
        if offender == name:
            forfeits += 1
    return {
        "hands": len(diffs),
        **win_draw_loss(diffs),
        "mean_team_points": mean(points) if points else None,
        "forfeits_caused": forfeits,
    }


def _ratings(
    protocol: BenchProtocol,
    games: Sequence[TeamGame],
    names: Sequence[str],
    blocks: Sequence[int],
    label: str,
) -> dict[str, Any]:
    values = elo_ratings(
        games, names, initial=protocol.elo_initial, k=protocol.elo_k, scale=protocol.elo_scale
    )
    intervals = rating_intervals(
        games,
        names,
        blocks=blocks,
        level=protocol.confidence_level,
        resamples=protocol.rating_resamples,
        rng=analysis_rng(protocol.analysis_seed, "ratings:" + label),
        initial=protocol.elo_initial,
        k=protocol.elo_k,
        scale=protocol.elo_scale,
    )
    return {
        "system": "elo",
        "pool": label,
        "initial": protocol.elo_initial,
        "k": protocol.elo_k,
        "scale": protocol.elo_scale,
        "draw_score": protocol.elo_draw_score,
        "games": len(games),
        "values": {name: {"rating": values[name], "ci": list(intervals[name])} for name in names},
    }


def _analyse_clone(
    protocol: BenchProtocol, names: Sequence[str], rows: Sequence[Row]
) -> dict[str, Any]:
    plays_per = protocol.plays_per_distribution
    pairs = [(names[i], names[j]) for i in range(len(names)) for j in range(i + 1, len(names))]
    blocks = sorted({row[0] for row in rows})
    pair_results: list[dict[str, Any]] = []
    games: list[TeamGame] = []
    block_sums_by_pair: dict[tuple[str, str], dict[int, int]] = {}
    for first, second in pairs:
        sums: dict[int, int] = {}
        counts: dict[int, list[int]] = {}
        for d, seats, diff_a, _pts, _off in rows:
            if set(seats) != {first, second}:
                continue
            side = _side(seats, first)
            sums[d] = sums.get(d, 0) + (diff_a if side == 0 else -diff_a)
            counts.setdefault(d, [0, 0])[side] += 1
        if sorted(sums) != blocks or any(c != [plays_per // 2] * 2 for c in counts.values()):
            raise BenchError(f"pair {first} vs {second} is not balanced on every distribution")
        block_sums_by_pair[(first, second)] = sums
    for d in blocks:  # distribution-major order for the sequential ratings
        for pair in pairs:
            total = block_sums_by_pair[pair][d]
            games.append(
                TeamGame(d, (pair[0],), (pair[1],), score_from_sum(total, protocol.elo_draw_score))
            )
    p_values: list[float] = []
    for first, second in pairs:
        sums = block_sums_by_pair[(first, second)]
        block_sums = [sums[d] for d in blocks]
        block_means = [total / plays_per for total in block_sums]
        label = f"clone:{first}|{second}"
        summary = summarize_blocks(
            block_means,
            level=protocol.confidence_level,
            resamples=protocol.bootstrap_resamples,
            rng=analysis_rng(protocol.analysis_seed, "bootstrap:" + label),
        )
        p_value, method = sign_flip_test(
            block_sums,
            resamples=protocol.permutation_resamples,
            exact_max=protocol.exact_permutation_max_blocks,
            rng=analysis_rng(protocol.analysis_seed, "permutation:" + label),
        )
        p_values.append(p_value)
        hand_diffs = [
            (diff_a if _side(seats, first) == 0 else -diff_a)
            for _d, seats, diff_a, _p, _o in rows
            if set(seats) == {first, second}
        ]
        family = max(1, len(pairs))
        pair_results.append(
            {
                "first": first,
                "second": second,
                "hands": len(hand_diffs),
                **win_draw_loss(hand_diffs),
                "mean_diff_per_hand": summary["mean"],
                "block_summary": summary,
                "p_value": p_value,
                "permutation": method,
                "required_distributions": required_blocks(
                    summary["sd"],
                    min_diff=protocol.min_relevant_diff,
                    alpha=protocol.alpha / family,
                    power=protocol.power,
                ),
            }
        )
    for result, adjusted in zip(pair_results, holm(p_values), strict=True):
        result["p_holm"] = adjusted
        low, high = result["block_summary"]["ci"]
        detected = adjusted < protocol.alpha and (low > 0 or high < 0)
        result["verdict"] = (
            (
                "difference detected: "
                + (result["first"] if low > 0 else result["second"])
                + " ahead"
            )
            if detected
            else "inconclusive at the preregistered alpha"
        )
    entrant_means: dict[str, float] = {}
    for name in names:
        signed = [
            r["mean_diff_per_hand"] if r["first"] == name else -r["mean_diff_per_hand"]
            for r in pair_results
            if name in (r["first"], r["second"])
        ]
        entrant_means[name] = mean(signed)
    return {
        "mode": "clone",
        "blocks": len(blocks),
        "pairs": pair_results,
        "entrants": {
            name: {**_entrant_summary(rows, name), "mean_diff_over_pairs": entrant_means[name]}
            for name in names
        },
        "ratings": _ratings(protocol, games, names, blocks, "clone"),
    }


def _analyse_mixed(
    protocol: BenchProtocol, names: Sequence[str], rows: Sequence[Row]
) -> dict[str, Any]:
    plays_per = protocol.plays_per_distribution
    blocks = sorted({row[0] for row in rows})
    by_block: dict[int, list[Row]] = {}
    for row in rows:
        by_block.setdefault(row[0], []).append(row)
    games: list[TeamGame] = []
    entrant_blocks: dict[str, list[int]] = {name: [] for name in names}
    for d in blocks:
        block_rows = by_block[d]
        if len(block_rows) != plays_per:
            raise BenchError(f"distribution {d} has {len(block_rows)} plays, expected {plays_per}")
        first_seats = block_rows[0][1]
        team_1 = (first_seats[0], first_seats[2])
        team_2 = (first_seats[1], first_seats[3])
        total_1 = 0
        for _d, seats, diff_a, _pts, _off in block_rows:
            side = _side(seats, team_1[0])
            if _side(seats, team_1[1]) != side:
                raise BenchError(f"distribution {d}: partners changed team between plays")
            total_1 += diff_a if side == 0 else -diff_a
        games.append(TeamGame(d, team_1, team_2, score_from_sum(total_1, protocol.elo_draw_score)))
        for name in team_1:
            entrant_blocks[name].append(total_1)
        for name in team_2:
            entrant_blocks[name].append(-total_1)
    entrants: dict[str, Any] = {}
    for name in names:
        sums = entrant_blocks[name]
        if not sums:
            raise BenchError(f"entrant {name!r} never played")
        summary = summarize_blocks(
            [total / plays_per for total in sums],
            level=protocol.confidence_level,
            resamples=protocol.bootstrap_resamples,
            rng=analysis_rng(protocol.analysis_seed, "bootstrap:mixed:" + name),
        )
        entrants[name] = {**_entrant_summary(rows, name), "block_summary": summary}
    return {
        "mode": "mixed",
        "blocks": len(blocks),
        "entrants": entrants,
        "ratings": _ratings(protocol, games, names, blocks, "mixed"),
    }


def analyse(
    protocol: BenchProtocol,
    mode: Mode,
    names: Sequence[str],
    plays: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Recompute every result of a run from its plays (pure, deterministic)."""
    if not plays:
        raise BenchError("no plays to analyse")
    rows = _rows(plays, protocol.forfeit_margin)
    if mode == "clone":
        results = _analyse_clone(protocol, names, rows)
    elif mode == "mixed":
        results = _analyse_mixed(protocol, names, rows)
    else:
        raise BenchError(f"unknown mode {mode!r}")
    ratings = results["ratings"]["values"]
    order = sorted(names, key=lambda name: (-ratings[name]["rating"], name))
    results["leaderboard"] = [
        {
            "rank": rank,
            "entrant": name,
            "rating": ratings[name]["rating"],
            "rating_ci": ratings[name]["ci"],
            "mean_diff_per_hand": (
                results["entrants"][name]["mean_diff_over_pairs"]
                if mode == "clone"
                else results["entrants"][name]["block_summary"]["mean"]
            ),
            "mean_diff_ci": (
                None if mode == "clone" else results["entrants"][name]["block_summary"]["ci"]
            ),
        }
        for rank, name in enumerate(order, start=1)
    ]
    return results


def _latency(samples: Sequence[float]) -> dict[str, Any]:
    if not samples:
        return {"decisions": 0, "p50_ms": None, "p95_ms": None, "max_ms": None}
    return {
        "decisions": len(samples),
        "p50_ms": nearest_rank_percentile(list(samples), 0.50),
        "p95_ms": nearest_rank_percentile(list(samples), 0.95),
        "max_ms": float(max(samples)),
    }


def _results_core(report: Mapping[str, Any]) -> dict[str, Any]:
    """Everything the results digest covers (deterministic content + claims)."""
    return {
        "report_version": report["report_version"],
        "protocol_digest": report["protocol_digest"],
        "registration": report["registration"],
        "mode": report["mode"],
        "namespace": report["namespace"],
        "holdout_commitment": report["holdout_commitment"],
        "start": report["start"],
        "distributions": report["distributions"],
        "entrants": [
            {
                "name": entrant["name"],
                "kind": entrant["kind"],
                "sha256": entrant["sha256"],
                "certified": bool(entrant["execution"].get("certified", False)),
            }
            for entrant in report["entrants"]
        ],
        "deal_digests": report["deal_digests"],
        "plays": [{k: v for k, v in play.items() if k != "actions"} for play in report["plays"]],
        "results": report["results"],
    }


def _certification_claim(report: Mapping[str, Any]) -> dict[str, Any]:
    """The certification a report *claims*, derived from its digested content only.

    ``registration_claimed`` means the report carries a ledger registration
    record; whether the ledger confirms it is a separate outcome of
    :func:`verify_report` (``registration`` / ``certified``).
    """
    official = report["protocol_digest"] == OFFICIAL_PROTOCOL_DIGEST
    holdout = report["namespace"] == "holdout"
    registered = report["registration"] is not None
    entrants_ok = all(
        bool(entrant["execution"].get("certified", False)) for entrant in report["entrants"]
    )
    return {
        "official_protocol": official,
        "holdout_namespace": holdout,
        "registration_claimed": registered,
        "all_entrants_certified": entrants_ok,
        "claimed": bool(official and holdout and registered and entrants_ok),
        "note": "a claim: certified only when verify_report confirms the registration "
        "against the holdout ledger and replays every play with the key",
    }


def _check_registration(
    registration: Mapping[str, Any],
    *,
    protocol_digest: str,
    mode: str,
    namespace: str,
    commitment: str | None,
    start: int,
    distributions: int,
    entrants: Sequence[tuple[str, str]],
) -> None:
    """A registration must describe exactly this run (internal consistency)."""
    if set(registration) != {"ledger_version", "plan", "plan_digest", "claim_hash"}:
        raise BenchError("malformed registration record")
    if registration["ledger_version"] != LEDGER_VERSION:
        raise BenchError(f"unsupported ledger version {registration['ledger_version']!r}")
    plan = BenchPlan.from_dict(registration["plan"])
    if plan.digest() != registration["plan_digest"]:
        raise BenchError("registration plan digest does not match its plan")
    if not is_sha256_hex(registration["claim_hash"]):
        raise BenchError("registration claim hash is not a SHA-256")
    if (
        namespace != "holdout"
        or plan.protocol_digest != protocol_digest
        or plan.mode != mode
        or plan.holdout_commitment != commitment
        or plan.start != start
        or plan.distributions != distributions
        or plan.entrants != tuple(entrants)
    ):
        raise BenchError("registration plan does not describe this run")


def build_report(
    run: BenchRun, *, logs: bool = True, registration: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Assemble the report of `run` (results + operational + certification claim).

    `registration` is the record returned by :meth:`HoldoutLedger.claim`; it
    must describe exactly this run (protocol, mode, holdout commitment,
    distributions, entrants by name/hash/order) or the report is refused.
    """
    if registration is not None:
        _check_registration(
            registration,
            protocol_digest=run.protocol.digest(),
            mode=run.mode,
            namespace=run.namespace,
            commitment=run.holdout_commitment,
            start=run.start,
            distributions=run.distributions,
            entrants=[(entrant.name, entrant.sha256) for entrant in run.entrants],
        )
    names = [entrant.name for entrant in run.entrants]
    plays = [play.to_dict(logs=logs) for play in run.plays]
    report: dict[str, Any] = {
        "report_version": REPORT_VERSION,
        "protocol": run.protocol.to_dict(),
        "protocol_digest": run.protocol.digest(),
        "registration": None if registration is None else dict(registration),
        "mode": run.mode,
        "namespace": run.namespace,
        "holdout_commitment": run.holdout_commitment,
        "start": run.start,
        "distributions": run.distributions,
        "entrants": [entrant.describe() for entrant in run.entrants],
        "deal_digests": list(run.deal_digests),
        "plays": plays,
        "logs_included": logs,
        "results": analyse(run.protocol, run.mode, names, plays),
    }
    report["results_digest"] = sha256_json(_results_core(report))
    forfeits = [
        play.forfeit.to_dict() | {"d": play.distribution, "r": play.rotation, "s": play.swap}
        for play in run.plays
        if play.forfeit is not None
    ]
    report["operational"] = {
        "elapsed_s": run.elapsed_s,
        "latency": {name: _latency(run.latency_ms[name]) for name in names},
        "ram": "peak RSS not measured; package workers run under the memory budget "
        "recorded in each entrant's execution facts",
        "forfeit_audit": forfeits,
    }
    report["certification"] = _certification_claim(report)
    report["notes"] = list(NOTES)
    return report


def _expected_seatings(
    protocol: BenchProtocol, mode: str, names: Sequence[str], distributions: int
) -> list[list[tuple[int, int, tuple[str, ...]]]]:
    if mode == "clone":
        pairs = [(names[i], names[j]) for i in range(len(names)) for j in range(i + 1, len(names))]
        one: list[tuple[int, int, tuple[str, ...]]] = [
            (seat.rotation, seat.swap, seat.seats)
            for first, second in pairs
            for seat in clone_seatings(first, second)
        ]
        return [one] * distributions
    tables = mixed_tables(tuple(names), distributions, protocol.analysis_seed)
    return [
        [(seat.rotation, seat.swap, seat.seats) for seat in mixed_seatings(table)]
        for table in tables
    ]


def verify_report(
    report: Mapping[str, Any],
    *,
    key: bytes | None = None,
    ledger: HoldoutLedger | None = None,
) -> dict[str, Any]:
    """Check a report; a malformed or inconsistent one is a :class:`BenchError`.

    Distinct outcomes (review B2):

    - ``numerical`` - schedule, results digest and every result recomputed
      from the plays (always, or the call raises);
    - ``replay`` - every completed play replayed from its seed and log
      (needs the logs, and the key for holdout); forfeited plays keep their
      forfeit score but have no complete log, so a report with any forfeit is
      only ``partially replayed`` (``replay_coverage`` = replayed/plays);
    - ``registration`` - the plan/claim/result confirmed in the supplied
      holdout ledger, or explicitly not verified;
    - ``certification_claim`` - what the report claims (checked consistent
      with its own content);
    - ``certified`` - true only when the claim holds **and** the registration
      was verified against the ledger **and** every play was replayed
      (``plays_replayed == plays``). A run with technical forfeits is
      therefore never certified by this contract: its forfeits go to the
      audit and contestation procedure (ADR-0012), not to replay evidence.
    """
    try:
        return _verify(report, key, ledger)
    except (
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        ValueError,
        ProtocolError,
        EngineError,
    ) as exc:
        raise BenchError(f"malformed report: {exc!r}") from exc


def _verify(
    report: Mapping[str, Any], key: bytes | None, ledger: HoldoutLedger | None
) -> dict[str, Any]:
    if report.get("report_version") != REPORT_VERSION:
        raise BenchError(f"unsupported report_version {report.get('report_version')!r}")
    try:
        protocol = BenchProtocol(**report["protocol"])
    except TypeError as exc:
        raise BenchError(f"invalid protocol block: {exc}") from exc
    if protocol.digest() != report["protocol_digest"]:
        raise BenchError("protocol digest does not match the protocol block")
    names = [entrant["name"] for entrant in report["entrants"]]
    mode = report["mode"]
    distributions = report["distributions"]
    start = report["start"]
    plays = report["plays"]
    namespace = report["namespace"]
    if len(report["deal_digests"]) != distributions:
        raise BenchError("one deal digest per distribution is required")

    expected = _expected_seatings(protocol, mode, names, distributions)
    position = 0
    for offset, seatings in enumerate(expected):
        for rotation, swap, seats in seatings:
            if position >= len(plays):
                raise BenchError("the report has fewer plays than the schedule")
            play = plays[position]
            if (play["d"], play["r"], play["s"], tuple(play["seats"])) != (
                start + offset,
                rotation,
                swap,
                seats,
            ):
                raise BenchError(f"play {position} does not follow the preregistered schedule")
            position += 1
    if position != len(plays):
        raise BenchError("the report has more plays than the schedule")

    if sha256_json(_results_core(report)) != report["results_digest"]:
        raise BenchError("results digest does not match the report contents")
    recomputed = analyse(protocol, mode, names, plays)
    if canonical_json(recomputed) != canonical_json(report["results"]):
        raise BenchError("results do not match a recomputation from the plays")

    registration = report["registration"]
    if registration is not None:
        _check_registration(
            registration,
            protocol_digest=report["protocol_digest"],
            mode=mode,
            namespace=namespace,
            commitment=report["holdout_commitment"],
            start=start,
            distributions=distributions,
            entrants=[(entrant["name"], entrant["sha256"]) for entrant in report["entrants"]],
        )
    claim = _certification_claim(report)
    if canonical_json(claim) != canonical_json(report["certification"]):
        raise BenchError("the certification block contradicts the report content")

    replayed = 0
    forfeits_unreplayable = 0
    # Forfeits are counted from the recorded plays, so the counter is correct
    # even when replay is skipped (no key / no logs) — review follow-up.
    forfeits_recorded = sum(1 for play in plays if play["forfeit"] is not None)
    replay_status: str
    if namespace == "holdout" and key is None:
        replay_status = "not replayed: holdout key not supplied"
    elif not report.get("logs_included"):
        replay_status = "not replayed: action logs not included"
    else:
        if namespace == "holdout" and (
            key is None or holdout_commitment(key) != report["holdout_commitment"]
        ):
            raise BenchError("holdout key does not match the report commitment")
        bases = {}
        for offset in range(distributions):
            seed = deal_seed(namespace, start + offset, key if namespace == "holdout" else None)
            base = base_deal(seed)
            if state_digest(base) != report["deal_digests"][offset]:
                raise BenchError(f"distribution {start + offset} deal digest mismatch")
            bases[start + offset] = base
        for play in plays:
            log = play.get("actions", "")
            if hashlib.sha256(log.encode("ascii")).hexdigest() != play["log_sha256"]:
                raise BenchError(f"play d={play['d']} r={play['r']} s={play['s']} log hash")
            if play["forfeit"] is not None:
                # A forfeited play has no complete action log: its score is the
                # published forfeit rule, kept numerically, but it is NOT replayed
                # and cannot count as replay evidence (review recheck, R2).
                forfeits_unreplayable += 1
                continue
            record = record_from_actions(
                rotated_deal(bases[play["d"]], play["r"]), log.split(" ") if log else []
            )
            points = finish_hand(record.final_state).score.hand_points
            if record.final_digest != play["final_digest"] or list(points) != play["points"]:
                raise BenchError(f"play d={play['d']} r={play['r']} s={play['s']} replay mismatch")
            replayed += 1
        if (
            replayed + forfeits_unreplayable != len(plays)
            or forfeits_unreplayable != forfeits_recorded
        ):  # pragma: no cover - loop invariant
            raise BenchError("replay accounting mismatch")
        replay_status = (
            "replayed"
            if forfeits_unreplayable == 0
            else f"partially replayed: {forfeits_unreplayable} forfeited play(s) have no "
            "complete log and are not replay-verified"
        )
    full_replay = replay_status == "replayed" and replayed == len(plays) > 0

    if registration is None:
        registration_status = "none: no registration claimed"
    elif ledger is None:
        registration_status = "not verified: no holdout ledger supplied"
    else:
        ledger.verify_registration(report)
        registration_status = "verified against the holdout ledger"
    return {
        "ok": True,
        "results_digest": report["results_digest"],
        "schedule": "preregistered",
        "numerical": "recomputed",
        "replay": replay_status,
        "plays_replayed": replayed,
        "plays": len(plays),
        "forfeits_not_replayed": forfeits_recorded,
        "replay_coverage": "full" if full_replay else f"{replayed}/{len(plays)}",
        "registration": registration_status,
        "certification_claim": claim["claimed"],
        "certified": bool(
            claim["claimed"]
            and registration_status == "verified against the holdout ledger"
            and full_replay
        ),
    }


__all__ = ["analyse", "build_report", "verify_report"]
