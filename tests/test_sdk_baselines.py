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
import json
from collections import Counter
from itertools import pairwise

import pytest

from asso.engine import (
    CANONICAL_DECK,
    DECK_IDS,
    Action,
    apply_action,
    deal_hand,
    primiera_value,
)
from asso.protocol import Observation, PublicMove, observe, parse_action_id
from asso.sdk import (
    BASELINE_NAMES,
    BASELINES_VERSION,
    CLASSIC_WEIGHTS,
    RNG_VERSION,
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
    safe_classic_weights,
)
from tests.baselines_support import crafted_position

STREAM_HANDS = 20
STREAM_DIGESTS: dict[str, str] = {
    "greedy": "4d7bf51fd4b90c3bd42e3ba8953bf430fd374e53658390b52957e043bc0e4302",
    "classic": "3ee091c2a8d81b0db72a15394ac61ad5db32807d779f1e9dd689276a9c271f7c",
    "random-seed-0": "f1e53cdb794357ea83695c7e432ff3e00b20ae1c4b76ae80bd4853d68a674783",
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
    with pytest.raises(TypeError):
        BaselineRandom(True)
    with pytest.raises(TypeError):
        BaselineRandom("0")  # type: ignore[arg-type]
    rng = BaselineRandom(1)
    with pytest.raises(ValueError):
        rng.randrange(0)
    with pytest.raises(ValueError):
        rng.randrange(-3)
    with pytest.raises(TypeError):
        rng.randrange(2.0)  # type: ignore[arg-type]


def test_rng_version_and_baseline_version_are_frozen() -> None:
    assert BASELINES_VERSION == "asso-baselines-0.2.0"
    assert RNG_VERSION == "asso-splitmix64-1.0.0"
    assert BASELINE_NAMES == ("classic", "greedy", "random")


# --- RNG: versioned reference vectors (asso-splitmix64-1.0.0) ---------------

SPLITMIX64_REFERENCE = {
    0: [
        16294208416658607535,
        7960286522194355700,
        487617019471545679,
        17909611376780542444,
        1961750202426094747,
        6038094601263162090,
        3207296026000306913,
        14232521865600346940,
    ],
    1: [
        10451216379200822465,
        13757245211066428519,
        17911839290282890590,
        8196980753821780235,
        8195237237126968761,
        14072917602864530048,
        16184226688143867045,
        9648886400068060533,
    ],
    42: [
        13679457532755275413,
        2949826092126892291,
        5139283748462763858,
        6349198060258255764,
        701532786141963250,
        16015981125662989062,
        4028864712777624925,
        14769051326987775908,
    ],
}
RANDRANGE_REFERENCE = {
    (0, 2, 16): [1, 0, 0, 1, 0, 0, 0, 1, 0, 1, 0, 1, 1, 1, 1, 1],
    (7, 2, 16): [0, 0, 1, 1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1],
    (0, 6, 10): [5, 2, 0, 5, 0, 1, 1, 4, 1, 5],
    (7, 6, 10): [2, 0, 5, 3, 2, 1, 2, 1, 0, 2],
    (0, 40, 6): [35, 17, 1, 38, 4, 13],
    (7, 40, 6): [15, 0, 36, 23, 18, 9],
}
SHUFFLE_4_REFERENCE = {0: ["3B", "AB", "2B", "4B"], 1: ["AB", "2B", "4B", "3B"]}


def test_baseline_random_reference_vectors() -> None:
    for seed, expected in SPLITMIX64_REFERENCE.items():
        rng = BaselineRandom(seed)
        assert [rng.next_u64() for _ in expected] == expected
    for (seed, stop, draws), expected in RANDRANGE_REFERENCE.items():
        rng = BaselineRandom(seed)
        assert [rng.randrange(stop) for _ in range(draws)] == expected


def test_shuffle_reference_vectors() -> None:
    for seed, expected in SHUFFLE_4_REFERENCE.items():
        cards = list(CANONICAL_DECK[:4])
        BaselineRandom(seed).shuffle(cards)
        assert [card.id for card in cards] == expected


# --- B1 regression: the raw-LCG low-bit cycle must be gone ------------------


def test_binary_draws_are_not_forced_to_alternate() -> None:
    """B1 regression: `% 2` on the raw LCG state alternated on every call.

    With mixed output a 12-draw binary sequence has zero adjacent repeats
    with probability 2**-11, so across 1000 seeds only about one sequence
    may be repeat-free (observed: 1) and both bits must appear in every
    position. These are deterministic assertions on the frozen generator.
    """
    repeat_free = 0
    ones_by_position = [0] * 12
    for seed in range(1000):
        rng = BaselineRandom(seed)
        draws = [rng.randrange(2) for _ in range(12)]
        if all(first != second for first, second in pairwise(draws)):
            repeat_free += 1
        for index, value in enumerate(draws):
            ones_by_position[index] += value
    assert repeat_free <= 5, f"{repeat_free}/1000 sequences had no adjacent repeat"
    for index, ones in enumerate(ones_by_position):
        assert 400 <= ones <= 600, f"position {index}: {ones}/1000 ones"


def test_random_agent_draws_are_not_forced_to_alternate() -> None:
    """B1 regression at the agent level: 16 binary choices must repeat sometimes."""
    observation = crafted_position(seat=1, hand=["2D", "3C"])
    assert len(observation.legal_actions) == 2
    for seed in range(200):
        agent = RandomAgent(seed)
        choices = [agent.act(observation) for _ in range(16)]
        assert len(set(choices)) <= 2
        if all(first != second for first, second in pairwise(choices)):
            raise AssertionError(f"seed {seed}: forced alternating policy {choices}")


def test_four_card_shuffle_reaches_all_twenty_four_permutations() -> None:
    """B1 regression: the raw LCG shuffle reached only 12 of 24 permutations."""
    seen = set()
    for seed in range(10_000):
        cards = list(CANONICAL_DECK[:4])
        BaselineRandom(seed).shuffle(cards)
        seen.add(tuple(card.id for card in cards))
    assert len(seen) == 24


DEALT_FIRST_SLOT_COUNTS_SHA256 = "745ebc9f9c6f72eb1540fbc9c7ee63cae1eddd50076ed45d0b8ff9d1414e5f06"


def test_dealt_doubles_first_slot_is_not_skewed() -> None:
    """B1 regression: the raw LCG gave 16/4096 first-slot hits for one card."""
    counts: Counter[str] = Counter()
    for seed in range(4096):
        deck = list(CANONICAL_DECK)
        BaselineRandom(seed).shuffle(deck)
        counts[deck[0].id] += 1
    assert set(counts) == set(DECK_IDS)  # every card can open a deal
    assert min(counts.values()) >= 60, f"skewed first slot: {min(counts.values())}"
    assert max(counts.values()) <= 150, f"skewed first slot: {max(counts.values())}"
    digest = hashlib.sha256(
        json.dumps(sorted(counts.items()), separators=(",", ":")).encode("ascii")
    ).hexdigest()
    assert digest == DEALT_FIRST_SLOT_COUNTS_SHA256


def test_randrange_is_unbiased_and_well_bounded() -> None:
    rng = BaselineRandom(0)
    assert all(rng.randrange(1) == 0 for _ in range(10))
    draws = 30_000
    rng = BaselineRandom(123)
    binary = Counter(rng.randrange(2) for _ in range(draws))
    assert 14_400 <= binary[0] <= 15_600, binary
    six = Counter(rng.randrange(6) for _ in range(draws))
    assert set(six) == set(range(6))
    for face in range(6):
        assert 4_500 <= six[face] <= 5_500, six
    bound = 1_000_000  # a non-divisor of 2**64: the rejection path is exercised
    values = Counter(rng.randrange(bound) for _ in range(30_000))
    assert set(values) <= set(range(bound))
    assert len(values) > 28_000, len(values)  # spread over the whole range
    assert max(values.values()) <= 3, max(values.values())


def test_randrange_documents_and_enforces_its_domain() -> None:
    """The 64-bit stream cannot cover more than 2**64 outcomes uniformly."""
    biggest = 1 << 64
    rng = BaselineRandom(0)
    values = [rng.randrange(biggest) for _ in range(3)]
    assert all(isinstance(value, int) and 0 <= value < biggest for value in values)
    # stop == 2**64 is the identity map on the mixed output (threshold 0).
    rng = BaselineRandom(0)
    reference = BaselineRandom(0)
    assert [rng.randrange(biggest) for _ in range(3)] == [reference.next_u64() for _ in range(3)]
    for bound in (biggest + 1, 2**80):
        with pytest.raises(ValueError, match="2\*\*64"):
            BaselineRandom(0).randrange(bound)


def test_seeds_are_masked_to_64_bits() -> None:
    huge = (1 << 64) + 5
    assert [BaselineRandom(huge).next_u64() for _ in range(3)] == [
        BaselineRandom(5).next_u64() for _ in range(3)
    ]


# --- N1: the frozen weights must stay frozen --------------------------------


def test_classic_weights_are_read_only() -> None:
    with pytest.raises(TypeError):
        CLASSIC_WEIGHTS["scopa"] = 1  # type: ignore[index]
    copy = safe_classic_weights()
    assert copy == dict(CLASSIC_WEIGHTS)
    copy["scopa"] = 999
    assert CLASSIC_WEIGHTS["scopa"] == 200  # the baseline is untouched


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


def test_action_stream_digests_are_pinned() -> None:
    assert _stream_digest(greedy_factory()) == STREAM_DIGESTS["greedy"]
    assert _stream_digest(classic_factory()) == STREAM_DIGESTS["classic"]
    assert _stream_digest(random_factory(0)) == STREAM_DIGESTS["random-seed-0"]


def test_stream_digests_change_with_the_seed() -> None:
    assert _stream_digest(random_factory(0)) != _stream_digest(random_factory(1))
