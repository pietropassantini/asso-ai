"""P10 — frozen protocol, reserved seeds and the preregistered schedule."""

from __future__ import annotations

import dataclasses
import os
import stat
from collections import Counter
from pathlib import Path

import pytest

from asso.bench import (
    OFFICIAL_PROTOCOL,
    OFFICIAL_PROTOCOL_DIGEST,
    BenchError,
    BenchProtocol,
    base_deal,
    clone_seatings,
    mixed_seatings,
    mixed_tables,
    require_official,
    rotated_deal,
)
from asso.bench.protocol import DEVELOPMENT_SEED_BASE, DEVELOPMENT_SEED_SPAN, HOLDOUT_SEED_BIT
from asso.bench.schedule import all_tables
from asso.bench.seeds import (
    deal_seed,
    development_seed,
    generate_key,
    holdout_commitment,
    holdout_seed,
    is_reserved,
    read_key,
    write_key,
)
from asso.engine import RULES_VERSION, dealer_for_hand, state_digest
from asso.protocol import PROTOCOL_VERSION

# -- protocol -------------------------------------------------------------------


def test_official_protocol_digest_is_pinned() -> None:
    """Regression: any change to a preregistered choice changes the digest."""
    assert OFFICIAL_PROTOCOL.digest() == OFFICIAL_PROTOCOL_DIGEST
    require_official(OFFICIAL_PROTOCOL)


def test_protocol_freezes_prd_section_5_choices() -> None:
    p = OFFICIAL_PROTOCOL
    assert p.rules_version == RULES_VERSION and p.protocol_version == PROTOCOL_VERSION
    assert p.primary_unit == "team_point_diff_per_hand"
    assert p.analysis_block == "distribution"
    assert p.plays_per_distribution == 8
    assert (p.confidence_level, p.alpha, p.pilot_distributions) == (0.95, 0.05, 1000)
    assert p.elo_draw_score == 0.5
    assert (p.cores_per_worker, p.memory_mib, p.decision_ms, p.max_model_mib) == (1, 512, 100, 20)


@pytest.mark.parametrize(
    "change",
    [
        {"bootstrap_resamples": 1999},
        {"min_relevant_diff": 0.5},
        {"decision_ms": 200},
        {"analysis_seed": 1},
    ],
)
def test_any_altered_protocol_is_not_official(change: dict[str, object]) -> None:
    altered = dataclasses.replace(OFFICIAL_PROTOCOL, **change)  # type: ignore[arg-type]
    assert altered.digest() != OFFICIAL_PROTOCOL_DIGEST
    with pytest.raises(BenchError, match="not the frozen official"):
        require_official(altered)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"confidence_level": 1.0},
        {"alpha": 0.0},
        {"power": 1.5},
        {"min_relevant_diff": 0.0},
        {"bootstrap_resamples": 0},
        {"forfeit_margin": -1},
        {"decision_ms": True},
        {"rotations": 2},
        {"multiple_comparisons": "bonferroni"},
    ],
)
def test_protocol_rejects_invalid_fields(kwargs: dict[str, object]) -> None:
    with pytest.raises(BenchError):
        BenchProtocol(**kwargs)  # type: ignore[arg-type]


def test_protocol_round_trips_through_its_dict() -> None:
    assert BenchProtocol(**OFFICIAL_PROTOCOL.to_dict()).digest() == OFFICIAL_PROTOCOL_DIGEST


# -- seeds ----------------------------------------------------------------------


def test_development_seeds_are_public_and_above_lab_seeds() -> None:
    assert development_seed(0) == DEVELOPMENT_SEED_BASE == 1_000_000_000
    assert development_seed(999) == DEVELOPMENT_SEED_BASE + 999
    assert not is_reserved(development_seed(DEVELOPMENT_SEED_SPAN - 1))
    with pytest.raises(BenchError):
        development_seed(DEVELOPMENT_SEED_SPAN)
    with pytest.raises(BenchError):
        development_seed(-1)


def test_holdout_seeds_are_reserved_keyed_and_reproducible() -> None:
    key = bytes(range(32))
    other = bytes(range(1, 33))
    seeds = [holdout_seed(key, index) for index in range(200)]
    assert all(seed >= HOLDOUT_SEED_BIT and is_reserved(seed) for seed in seeds)
    assert len(set(seeds)) == 200
    assert seeds == [holdout_seed(key, index) for index in range(200)]
    assert not set(seeds) & {holdout_seed(other, index) for index in range(200)}
    # Regression: the derivation is frozen.
    assert seeds[:2] == [17860246672752422122, 10714087991764893524]
    assert deal_seed("holdout", 3, key) == seeds[3]


def test_namespace_rules_fail_closed() -> None:
    key = generate_key()
    with pytest.raises(BenchError, match="no key"):
        deal_seed("development", 0, key)
    with pytest.raises(BenchError, match="key is required"):
        deal_seed("holdout", 0)
    with pytest.raises(BenchError, match="unknown namespace"):
        deal_seed("test", 0)  # type: ignore[arg-type]
    with pytest.raises(BenchError):
        holdout_seed(b"short", 0)


def test_key_files_and_commitment(tmp_path: Path) -> None:
    key = generate_key()
    assert len(key) == 32 and generate_key() != key
    path = tmp_path / "holdout.key"
    commitment = write_key(path, key)
    assert commitment == holdout_commitment(key) and len(commitment) == 64
    assert key.hex() not in commitment
    assert read_key(path) == key
    with pytest.raises(BenchError, match="overwrite"):
        write_key(path, generate_key())
    bad = tmp_path / "bad.key"
    bad.write_text("zz", encoding="ascii")
    with pytest.raises(BenchError):
        read_key(bad)
    with pytest.raises(BenchError):
        read_key(tmp_path / "missing.key")


POSIX = os.name == "posix"


@pytest.mark.skipif(not POSIX, reason="POSIX permission bits")
@pytest.mark.parametrize("umask", [0o022, 0o002, 0o000])
def test_key_file_is_owner_only_whatever_the_umask(tmp_path: Path, umask: int) -> None:
    """Review B3: created exclusively with mode 0600, never inheriting the umask."""
    previous = os.umask(umask)
    try:
        path = tmp_path / "holdout.key"
        write_key(path, generate_key())
    finally:
        os.umask(previous)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.skipif(not POSIX, reason="POSIX permission bits")
def test_group_or_world_readable_keys_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "holdout.key"
    key = generate_key()
    write_key(path, key)
    path.chmod(0o644)
    with pytest.raises(BenchError, match="group/others"):
        read_key(path)
    path.chmod(0o600)
    assert read_key(path) == key


def test_key_creation_is_exclusive_even_for_empty_files(tmp_path: Path) -> None:
    """No check-then-write: any existing path (even empty) is refused atomically."""
    path = tmp_path / "holdout.key"
    path.touch()
    with pytest.raises(BenchError, match="overwrite"):
        write_key(path, generate_key())
    assert path.read_bytes() == b""
    with pytest.raises(BenchError, match="cannot create"):
        write_key(tmp_path / "missing-dir" / "holdout.key", generate_key())


# -- schedule -------------------------------------------------------------------


def test_rotation_zero_is_the_distribution() -> None:
    base = base_deal(development_seed(0))
    assert state_digest(rotated_deal(base, 0)) == state_digest(base)
    assert base.hand.dealer == 4 and base.match.hand_number == 1


@pytest.mark.parametrize("rotation", [1, 2, 3])
def test_rotation_moves_hands_and_dealer_together(rotation: int) -> None:
    base = base_deal(development_seed(5))
    state = rotated_deal(base, rotation)
    state.validate()
    for seat in range(1, 5):
        moved = (seat - 1 + rotation) % 4 + 1
        assert state.hand.hand_of(moved) == base.hand.hand_of(seat)
    assert state.hand.dealer == (base.hand.dealer - 1 + rotation) % 4 + 1
    assert state.hand.dealer == dealer_for_hand(state.match.hand_number)
    assert state.hand.turn == state.hand.dealer % 4 + 1


def test_rotations_cover_four_dealers() -> None:
    base = base_deal(development_seed(1))
    assert sorted(rotated_deal(base, r).hand.dealer for r in range(4)) == [1, 2, 3, 4]


def test_rotation_refuses_bad_inputs() -> None:
    base = base_deal(development_seed(0))
    with pytest.raises(BenchError):
        rotated_deal(base, 4)
    with pytest.raises(BenchError, match="freshly dealt"):
        rotated_deal(rotated_deal(base, 1), 1)


def test_clone_seatings_balance_hand_pairs_and_teams() -> None:
    seatings = clone_seatings("X", "Y")
    assert len(seatings) == 8
    assert len({(s.rotation, s.swap) for s in seatings}) == 8
    # Which original hand pair (seats 1/3 = 0, seats 2/4 = 1) X holds, and on which team.
    held: Counter[tuple[int, int]] = Counter()
    for seating in seatings:
        team_x = 0 if seating.seats[0] == "X" else 1
        pair = (team_x - seating.rotation) % 2
        held[(pair, team_x)] += 1
    assert held == {(0, 0): 2, (0, 1): 2, (1, 0): 2, (1, 1): 2}


def test_mixed_tables_are_complete_balanced_and_seeded() -> None:
    names = ("a", "b", "c", "d", "e")
    tables = all_tables(names)
    assert len(tables) == 15
    schedule = mixed_tables(names, 30, OFFICIAL_PROTOCOL.analysis_seed)
    assert Counter(schedule) == dict.fromkeys(tables, 2)
    assert schedule == mixed_tables(names, 30, OFFICIAL_PROTOCOL.analysis_seed)
    assert schedule != mixed_tables(names, 30, OFFICIAL_PROTOCOL.analysis_seed + 1)
    with pytest.raises(BenchError, match="multiple of 15"):
        mixed_tables(names, 16, 0)
    with pytest.raises(BenchError, match="at least four"):
        all_tables(("a", "b", "c"))


def test_mixed_seatings_keep_partners_together() -> None:
    for seating in mixed_seatings((("a", "b"), ("c", "d"))):
        seats = seating.seats
        assert {seats[0], seats[2]} in ({"a", "b"}, {"c", "d"})
        assert {seats[1], seats[3]} in ({"a", "b"}, {"c", "d"})
