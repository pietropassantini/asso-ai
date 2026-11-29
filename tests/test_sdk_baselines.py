"""P04 — baseline agents: documented heuristics, controlled seeds, legality.

CP04 mapping:

- **tutte mosse legali**: the conformance kit plays seeded hands with every
  baseline on every seat (the adapter rejects any illegal/raising agent) and
  `test_every_action_of_every_baseline_is_legal` re-walks the recorded logs
  through the protocol; the crafted-position tests assert exact documented
  choices;
- **riproducibilità**: the same factory + seed replays identical action
  streams (pinned digests), `derive_seed` follows the documented formula and
  Random passes `require_deterministic`;
- **nessuna forza presunta**: nothing here asserts who wins; strength
  comparisons are P10's frozen protocol (see `test_sdk_paired.py`).

Regression pins: the action-stream digests freeze the heuristics and the
RNG; any change to weights, tie-breaks, seeding or the LCG must bump
`asso-baselines-0.1.0` and record a new ADR.
"""

from __future__ import annotations

import hashlib

import pytest

from asso.engine import Action, apply_action, deal_hand, primiera_value
from asso.protocol import Observation, PublicMove, observe, parse_action_id
from asso.sdk import (
    BASELINE_NAMES,
    BASELINES_VERSION,
    CLASSIC_WEIGHTS,
    AgentFactory,
    BaselineRandom,
    ClassicAgent,
    GreedyAgent,
    MultiAgentAdapter,
    RandomAgent,
    SeatContext,
    baseline_factory,
    check_agent,
    classic_factory,
    derive_seed,
    greedy_factory,
    random_factory,
)
from tests.baselines_support import crafted_position

STREAM_HANDS = 20
STREAM_DIGESTS: dict[str, str] = {
    "greedy": "def46f319cbbb23911344f7b09f3ade6dffa2e7c0f8623dbd9f249b41b73dfd0",
    "classic": "ff61895d451d3dff461db8492c9eeb7f21412c0447b5365b71e4b603e308f389",
    "random-seed-0": "54b1652127359c00bc08b11cec65610d30f2766c281065860a3cd976d18a4778",
}


def _stream_digest(factory: AgentFactory, *, base_seed: int = 1000) -> str:
    """Digest of the action logs of STREAM_HANDS seeded hands (clone setup)."""
    hasher = hashlib.sha256()
    for hand_number, offset in enumerate(range(STREAM_HANDS), start=1):
        state = deal_hand(BaselineRandom(base_seed + offset), hand_number=hand_number)
        record = MultiAgentAdapter.clone(factory).play_hand(state)
        hasher.update("\n".join(record.action_ids).encode("ascii"))
        hasher.update(b"\0")
    return hasher.hexdigest()


def _action(observation: Observation, action_id: str) -> Action:
    for action in observation.legal_actions:
        if action.action_id == action_id:
            return action
    raise AssertionError(f"action {action_id!r} is not legal in this observation")


# ---------------------------------------------------------------------------
# Conformance: legality + reproducibility (CP04)
# ---------------------------------------------------------------------------


def test_greedy_and_classic_pass_conformance_deterministic_and_stateless() -> None:
    for factory in (greedy_factory(), classic_factory()):
        report = check_agent(factory, seeds=range(4))
        assert report.passed, report.failures
        assert report.hands_played == 4 and report.decisions == 4 * 40
        stateless = check_agent(factory, seeds=range(2), require_stateless=True)
        assert stateless.passed, stateless.failures


def test_random_passes_conformance_with_controlled_seed() -> None:
    report = check_agent(random_factory(7), seeds=range(4))
    assert report.passed, report.failures
    assert report.hands_played == 4 and report.decisions == 4 * 40


def test_random_is_not_stateless_and_the_kit_reports_it() -> None:
    """Random is a seed-controlled stream, not a pure function of the view.

    Every stateless probe creates a fresh agent with the same (seat, hand)
    seed, so all probes return the same first draw while the recorded hand
    moved on: the kit must report the divergence (not a strength claim).
    """
    report = check_agent(random_factory(0), seeds=range(2), require_stateless=True)
    assert not report.passed
    assert any("stateless" in failure for failure in report.failures)


def test_every_action_of_every_baseline_is_legal_on_seeded_hands() -> None:
    for name in BASELINE_NAMES:
        factory = baseline_factory(name, seed=11)
        for seed in (3, 4):
            state = deal_hand(BaselineRandom(seed), hand_number=seed)
            record = MultiAgentAdapter.clone(factory).play_hand(state)
            assert len(record.action_ids) == 40
            current = state
            history: list[PublicMove] = []
            for action_id in record.action_ids:
                turn = current.hand.turn
                assert turn is not None
                observation = observe(current, turn, history)
                assert action_id in observation.legal_action_ids
                result = apply_action(current, parse_action_id(action_id))
                history.append(PublicMove.from_event(result.event))
                current = result.state


def test_agents_raise_when_no_legal_action_exists() -> None:
    state = deal_hand(BaselineRandom(3))
    record = MultiAgentAdapter.clone(classic_factory()).play_hand(state)
    final = observe(record.final_state, 1, record.history)
    assert final.move_number == 41 and final.legal_actions == ()
    for agent in (RandomAgent(0), GreedyAgent(), ClassicAgent()):
        with pytest.raises(ValueError):
            agent.act(final)


# ---------------------------------------------------------------------------
# Seed control (CP04: riproducibilità)
# ---------------------------------------------------------------------------


def test_derive_seed_follows_the_documented_formula() -> None:
    for seed in (0, 1, 42):
        for seat in (1, 2, 3, 4):
            for hand_number in (1, 2, 17):
                text = f"{BASELINES_VERSION}:random:{seed}:{seat}:{hand_number}"
                expected = int.from_bytes(hashlib.sha256(text.encode("ascii")).digest()[:8], "big")
                assert derive_seed(seed, seat=seat, hand_number=hand_number) == expected


def test_derive_seed_streams_are_independent_per_seat_and_hand() -> None:
    streams = {
        (seat, hand): derive_seed(0, seat=seat, hand_number=hand)
        for seat in (1, 2, 3, 4)
        for hand in (1, 2)
    }
    assert len(set(streams.values())) == 8  # all distinct


def test_derive_seed_rejects_invalid_arguments() -> None:
    with pytest.raises(ValueError):
        derive_seed(0, seat=5, hand_number=1)
    with pytest.raises(ValueError):
        derive_seed(0, seat=1, hand_number=0)
    with pytest.raises(ValueError):
        derive_seed(-1, seat=1, hand_number=1)


def test_same_seed_replays_the_same_hand_stream_identically() -> None:
    assert _stream_digest(random_factory(5)) == _stream_digest(random_factory(5))


def test_baseline_factory_registry() -> None:
    for name in BASELINE_NAMES:
        agent = baseline_factory(name, seed=3)(SeatContext(seat=2, team="team_b", hand_number=1))
        assert agent is not None
    with pytest.raises(ValueError, match="unknown baseline"):
        baseline_factory("deep-blue")
    with pytest.raises(ValueError):
        random_factory(-1)


def test_baseline_random_rejects_bad_arguments() -> None:
    with pytest.raises(ValueError):
        BaselineRandom(-1)
    with pytest.raises(ValueError):
        BaselineRandom(1).randrange(0)


def test_baseline_random_matches_the_documented_lcg_recurrence() -> None:
    mask = (1 << 64) - 1
    multiplier = 6364136223846793005
    increment = 1442695040888963407
    state = 0
    rng = BaselineRandom(0)
    for _ in range(8):
        state = (state * multiplier + increment) & mask
        assert rng.next_u64() == state


# ---------------------------------------------------------------------------
# Documented heuristics on crafted positions
# ---------------------------------------------------------------------------


SCOPA_HAND = ["7D", "10C", "9B", "6S", "5D", "4B", "3C", "2D"]
SCOPA_TABLE = ["5C", "2S"]


def test_classic_and_greedy_take_the_available_scopa() -> None:
    observation = crafted_position(seat=1, hand=SCOPA_HAND, table=SCOPA_TABLE)
    assert "7D:2S+5C" in observation.legal_action_ids
    assert ClassicAgent().act(observation) == "7D:2S+5C"
    assert GreedyAgent().act(observation) == "7D:2S+5C"


def test_greedy_ranks_actions_by_immediate_material() -> None:
    observation = crafted_position(seat=1, hand=SCOPA_HAND, table=SCOPA_TABLE)
    greedy = GreedyAgent()
    keys = {
        action.action_id: greedy.material_key(observation, action)
        for action in observation.legal_actions
    }
    # Cards entering the pile (played + captured; deposits gain none) ...
    assert keys["7D:2S+5C"][0] == -3
    assert keys["5D:5C"][0] == -2
    assert keys["2D:2S"][0] == -2
    assert keys["3C:-"] == (0, 0, 0)
    # ... then Denari (7D, 5D and 2D are all Denari), then the primiera
    # gain, strictly ordered here: the 7 sweep gains more than the 5D
    # capture, which gains more than the 2D capture.
    assert keys["7D:2S+5C"][1] == keys["5D:5C"][1] == keys["2D:2S"][1] == -1
    assert keys["7D:2S+5C"][2] < keys["5D:5C"][2] < keys["2D:2S"][2] < 0


def test_canonical_action_id_breaks_full_material_ties() -> None:
    # 5B:5C and 5S:5C gain the same cards, denari and primiera (15 each: the
    # pile has no B and no S); the smallest canonical id wins for both agents.
    observation = crafted_position(
        seat=1,
        hand=["5B", "5S", "6B", "7C", "8D", "9S", "10B", "2C", "3D"],
        table=["5C"],
        pile_a=["AC", "2D", "6C"],
    )
    greedy = GreedyAgent()
    keys = {
        action.action_id: greedy.material_key(observation, action)
        for action in observation.legal_actions
        if action.card.id in ("5B", "5S")
    }
    assert keys["5B:5C"] == keys["5S:5C"]
    assert GreedyAgent().act(observation) == "5B:5C"
    assert ClassicAgent().act(observation) == "5B:5C"


def test_greedy_and_classic_diverge_on_which_card_to_gift() -> None:
    # Only deposits are legal on an empty table: Greedy's material is all
    # zero and the canonical id wins (2D); Classic's deposit penalty prefers
    # the non-Denaro card (3C).
    observation = crafted_position(seat=1, hand=["2D", "3C"])
    assert observation.legal_action_ids == ("2D:-", "3C:-")
    assert GreedyAgent().act(observation) == "2D:-"
    assert ClassicAgent().act(observation) == "3C:-"


def test_classic_deposit_penalty_is_documented_exactly() -> None:
    observation = crafted_position(seat=1, hand=["2D", "3C"])
    classic = ClassicAgent()
    score_2d = classic.score_action(observation, _action(observation, "2D:-"))
    score_3c = classic.score_action(observation, _action(observation, "3C:-"))
    assert score_2d == (
        CLASSIC_WEIGHTS["deposit_flat"]
        + CLASSIC_WEIGHTS["deposit_capture_value"] * 2
        + CLASSIC_WEIGHTS["deposit_denaro_capture_value"] * 2
    )
    assert score_3c == (
        CLASSIC_WEIGHTS["deposit_flat"] + CLASSIC_WEIGHTS["deposit_capture_value"] * 3
    )


def test_classic_and_greedy_capture_the_settebello() -> None:
    observation = crafted_position(seat=1, hand=["7C", "8B"], table=["7D"])
    assert "7C:7D" in observation.legal_action_ids
    assert "8B:-" in observation.legal_action_ids
    assert ClassicAgent().act(observation) == "7C:7D"
    assert GreedyAgent().act(observation) == "7C:7D"


def test_classic_never_scores_a_scopa_on_move_40() -> None:
    """Rules §5: the table-emptying capture on move 40 is not a scopa."""
    observation = crafted_position(seat=4, hand=["7C"], table=["3D", "4C"])
    assert observation.move_number == 40
    capture = _action(observation, "7C:3D+4C")
    pile = observation.pile_of(observation.team)
    expected = (
        CLASSIC_WEIGHTS["card_gained"] * 3  # 7C + 3D + 4C
        + CLASSIC_WEIGHTS["denaro_gained"] * 1  # 3D
        + CLASSIC_WEIGHTS["primiera_point"]
        * (primiera_value((*pile, capture.card, *capture.capture)) - primiera_value(pile))
        + CLASSIC_WEIGHTS["move40_residual_card"] * 0  # the whole table is captured
    )
    assert ClassicAgent().score_action(observation, capture) == expected


def test_classic_scores_the_scopa_bonus_before_move_40() -> None:
    observation = crafted_position(seat=3, hand=["7C"], table=["3D", "4C"])
    assert observation.move_number == 39
    capture = _action(observation, "7C:3D+4C")
    pile = observation.pile_of(observation.team)
    material = (
        CLASSIC_WEIGHTS["card_gained"] * 3
        + CLASSIC_WEIGHTS["denaro_gained"] * 1
        + CLASSIC_WEIGHTS["primiera_point"]
        * (primiera_value((*pile, capture.card, *capture.capture)) - primiera_value(pile))
    )
    assert ClassicAgent().score_action(observation, capture) == material + CLASSIC_WEIGHTS["scopa"]


def test_move_40_greedy_counts_cards_classic_pays_the_denaro() -> None:
    # Three legal captures sum to 10 on {1,2,3,4,5}: the 4-card one has no
    # Denaro, the two 3-card ones take 5D. Every capture sweeps the residuals
    # (rules §6), so Greedy takes the most cards while Classic pays the denaro
    # and the swept residuals.
    observation = crafted_position(seat=4, hand=["10S"], table=["AB", "2C", "3B", "4S", "5D"])
    assert observation.move_number == 40
    assert set(observation.legal_action_ids) == {
        "10S:AB+2C+3B+4S",
        "10S:AB+4S+5D",
        "10S:2C+3B+5D",
    }
    assert GreedyAgent().act(observation) == "10S:AB+2C+3B+4S"
    # The two denaro captures tie at 40 half-points; the canonical id decides.
    assert ClassicAgent().act(observation) == "10S:2C+3B+5D"


def test_crafted_positions_come_from_the_real_protocol_path() -> None:
    observation = crafted_position(seat=1, hand=SCOPA_HAND, table=SCOPA_TABLE)
    assert observation.protocol_version == "asso-protocol-0.1.0"
    assert observation.seat == 1 and observation.turn == 1
    assert observation.history == ()
    assert Observation.from_json(observation.to_json()) == observation


# ---------------------------------------------------------------------------
# Regression pins: the frozen baseline version
# ---------------------------------------------------------------------------


def test_baseline_version_is_frozen() -> None:
    assert BASELINES_VERSION == "asso-baselines-0.1.0"
    assert BASELINE_NAMES == ("classic", "greedy", "random")


def test_action_stream_digests_are_pinned() -> None:
    assert _stream_digest(greedy_factory()) == STREAM_DIGESTS["greedy"]
    assert _stream_digest(classic_factory()) == STREAM_DIGESTS["classic"]
    assert _stream_digest(random_factory(0)) == STREAM_DIGESTS["random-seed-0"]


def test_stream_digests_change_with_the_seed() -> None:
    assert _stream_digest(random_factory(0)) != _stream_digest(random_factory(1))
