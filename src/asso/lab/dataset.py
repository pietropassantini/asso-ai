"""Imitation datasets generated from the frozen baselines (PRD §4 P07).

A dataset is a set of *hands* (smazzate) played by a baseline teacher; for
every decision of every seat it stores the canonical encoder rows of **all
legal actions** (in canonical order, exactly what a runtime model receives)
plus the index of the action the teacher actually chose. That is the
imitation-learning target: a scorer that ranks the teacher's move above the
other legal moves.

Data provenance (PRD §2): the teacher plays through the real SDK path
(:class:`~asso.sdk.MultiAgentAdapter` + :func:`asso.sdk.seat_observations`),
so samples contain **only the acting seat's observation** — other seats'
hands never enter the rows (ADR-0005 non-interference). Dealing uses the
versioned :class:`~asso.sdk.BaselineRandom` stream, so dataset digests are
platform- and CPython-version independent.

Identity and versioning: the whole generation contract is frozen as
:data:`DATASET_VERSION` ``asso-imitation-0.3.0``; the on-disk container is
:data:`DATASET_FILE_VERSION` ``asso-dataset-0.3.0``. The digest covers
versions (rules, protocol, encoder, baselines), the generation config, every
sample's action ids/target and the exact float32 row bytes.

Deal identity (review B1): a hand is identified by the **physical deal** —
:func:`deal_identity` hashes the canonical 40-card partition and the dealer —
not by its label. The frozen baseline RNG normalises its state modulo
``2**64`` (ADR-0006), so a seed outside :data:`MAX_SEED` would silently alias
another deal; the config therefore rejects it, and every hand must prove its
provenance: its seed must be one of the generation seeds, its hand number
must be that seed's position ``+ 1``, and its declared deal id must equal the
one its seed really deals. Two hands can never carry the same deal id, so a
renamed clone cannot smuggle a duplicated smazzata into a dataset and the
splits compare deal ids, not labels.

Metadata consistency is not enough (review re-check, B1 remaining):
:func:`verify_hand_trace` additionally binds the **recorded samples** to the
claimed deal by replaying the teacher's actions from that deal, rebuilding
each observation and re-encoding it, and demanding byte-identical rows and
candidate ids. It runs in :class:`DatasetHand` construction, so it covers
generation, public construction, the container reader and (because splits
reuse verified hand objects) the trainers. A hand whose samples were copied
from another deal cannot exist, whatever its metadata says. Cost: one extra
replay+encode pass per hand (~0.07 s/hand on the development laptop).

On-disk format (deterministic ZIP, fixed 1980-01-01 timestamps, sorted
names, deflate): ``dataset.json`` (header + digest) plus six ``.npy``
members (``rows/offsets/targets/seats/moves/hands``). The container is a
*local* artifact, not an untrusted exchange format like ``.asso`` — but it
is still read strictly: exact member set, no directories, no encryption,
bounded sizes, exact dtypes/shapes, recomputed digest, and full structural
revalidation of every sample.

Split per smazzata (CP07 "zero overlap fra split"): :meth:`split` shuffles
the hand order with a seeded :class:`~asso.sdk.BaselineRandom` stream and
slices; the split unit is the **hand**, and disjointness is checked on the
canonical **deal identity**, so no deal — under any label — appears on both
sides. Datasets never repeat a deal seed (rejected at config validation),
which is what makes hand-level disjointness meaningful.
"""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

import numpy as np
import numpy.typing as npt

from asso.engine import (
    MOVES_PER_HAND,
    POSITIONS,
    RULES_VERSION,
    GameState,
    apply_action,
    deal_hand,
)
from asso.protocol import PROTOCOL_VERSION, PublicMove, observe, parse_action_id
from asso.sdk import (
    BASELINE_NAMES,
    BASELINES_VERSION,
    AgentLifetimeGuard,
    MultiAgentAdapter,
    baseline_factory,
    encode_batch,
    seat_observations,
    verify_record,
)
from asso.sdk.baselines import BaselineRandom
from asso.sdk.encoder import ENCODER_NAME, ENCODER_VERSION, FEATURE_DIM

from .errors import DatasetError

DATASET_VERSION: Final[str] = "asso-imitation-0.3.0"
"""Frozen identity of the imitation-dataset generation contract."""

DATASET_FILE_VERSION: Final[str] = "asso-dataset-0.3.0"
"""Frozen identity of the on-disk dataset container."""

MAX_SEED: Final[int] = 1 << 64
"""Exclusive upper bound of a deal seed (review B1).

:class:`asso.sdk.BaselineRandom` keeps ``seed & (2**64 - 1)`` as its state
(ADR-0006), so two seeds that differ by a multiple of ``2**64`` deal the
exactly identical smazzata. The documented seed domain is therefore
``0 <= seed < 2**64`` and a config outside it is rejected instead of
generating a silently duplicated deal.
"""

DATASET_JSON: Final[str] = "dataset.json"
ROWS_MEMBER: Final[str] = "rows.npy"
OFFSETS_MEMBER: Final[str] = "offsets.npy"
TARGETS_MEMBER: Final[str] = "targets.npy"
SEATS_MEMBER: Final[str] = "seats.npy"
MOVES_MEMBER: Final[str] = "moves.npy"
HANDS_MEMBER: Final[str] = "hands.npy"
MEMBER_NAMES: Final[tuple[str, ...]] = (
    ROWS_MEMBER,
    OFFSETS_MEMBER,
    TARGETS_MEMBER,
    SEATS_MEMBER,
    MOVES_MEMBER,
    HANDS_MEMBER,
)
_HEADER_KEYS: Final[frozenset[str]] = frozenset(
    {
        "file_version",
        "dataset_version",
        "rules_version",
        "protocol_version",
        "baselines_version",
        "encoder",
        "config",
        "hands",
        "sha256",
    }
)
_MAX_HEADER_KEYS: Final[int] = 9

_ZIP_EPOCH: Final[tuple[int, int, int, int, int, int]] = (1980, 1, 1, 0, 0, 0)
_MAX_TEXT_BYTES: Final[int] = 64 * 1024 * 1024
_MAX_ARRAY_BYTES: Final[int] = 384 * 1024 * 1024
_MAX_FILE_BYTES: Final[int] = 512 * 1024 * 1024
_MAX_HAND_KEY_LEN: Final[int] = 128

Rows = npt.NDArray[np.float32]
IndexArray = npt.NDArray[np.int64]


# ---------------------------------------------------------------------------
# Deal identity (review B1)
# ---------------------------------------------------------------------------


def deal_identity(state: GameState) -> str:
    """Canonical identity of the physical deal behind a hand state.

    SHA-256 over the canonical JSON of ``{"dealer", "hands"}``: the 40-card
    partition per position (already sorted by the engine, rules §3) plus the
    dealer. Two hands are the same smazzata exactly when their ids match,
    whatever their labels or seeds claim. ``match`` data (scores, hand
    number) is deliberately excluded: the identity is the deal, not the
    session.
    """
    payload = {
        "dealer": state.hand.dealer,
        "hands": [[card.id for card in cards] for cards in state.hand.hands],
    }
    return hashlib.sha256(_canonical(payload).encode("ascii")).hexdigest()


@lru_cache(maxsize=8192)
def _deal_identity_cached(seed: int, hand_number: int) -> str:
    return deal_identity(deal_hand(BaselineRandom(seed), hand_number=hand_number))


@lru_cache(maxsize=1024)
def _dealt_state(seed: int, hand_number: int) -> GameState:
    """The seeded initial state of a hand (pure, cached, never mutated)."""
    return deal_hand(BaselineRandom(seed), hand_number=hand_number)


def deal_identity_for(seed: int, hand_number: int) -> str:
    """Deal id that `seed`/`hand_number` really produce (cached, pure)."""
    if not isinstance(seed, int) or isinstance(seed, bool) or not 0 <= seed < MAX_SEED:
        raise DatasetError(f"seed must be an int in 0..2**64-1, got {seed!r}")
    if not isinstance(hand_number, int) or isinstance(hand_number, bool) or hand_number < 1:
        raise DatasetError(f"hand_number must be a positive int, got {hand_number!r}")
    return _deal_identity_cached(seed, hand_number)


def verify_hand_trace(hand: DatasetHand) -> None:
    """Bind the recorded samples to the deal the hand claims (review B1).

    Replays the teacher's recorded actions from the seeded deal, rebuilds every
    observation with :func:`asso.protocol.observe`, re-encodes it with the
    official encoder and requires **byte-identical** rows and candidate ids for
    each decision, in the exact order the hand was played (each acting seat
    consumes its own decisions in chronological order).

    This is the link between *data* and *provenance*: a hand whose rows were
    copied from another deal fails on its first decision, however consistent
    its ``seed``/``hand_number``/``deal_id`` metadata is. Only the rows of the
    claimed deal's real play can pass, so a duplicated smazzata cannot be
    relabelled into a split.

    Raises :class:`DatasetError` on any mismatch (missing/extra decisions,
    wrong seat or move, different candidates, different rows).
    """
    if not isinstance(hand, DatasetHand):
        raise DatasetError("verify_hand_trace expects a DatasetHand")
    by_seat: dict[int, list[DecisionSample]] = {seat: [] for seat in POSITIONS}
    seen: set[tuple[int, int]] = set()
    for sample in hand.samples:
        by_seat[sample.seat].append(sample)
        key = (sample.seat, sample.move_number)
        if key in seen:
            raise DatasetError(
                f"hand {hand.hand_key!r}: two decisions of pos{sample.seat} at move "
                f"{sample.move_number}"
            )
        seen.add(key)
    for seat, samples in by_seat.items():
        moves = [sample.move_number for sample in samples]
        if moves != sorted(moves):
            raise DatasetError(f"hand {hand.hand_key!r}: pos{seat} decisions are not in play order")

    current = _dealt_state(hand.seed, hand.hand_number)
    history: list[PublicMove] = []
    pointers: dict[int, int] = dict.fromkeys(POSITIONS, 0)
    decisions = 0
    while not current.hand.hand_over:
        mover = current.hand.turn
        if mover is None:  # pragma: no cover - hand_over covers it
            break
        index = pointers[mover]
        bucket = by_seat[mover]
        if index >= len(bucket):
            raise DatasetError(
                f"hand {hand.hand_key!r}: missing the decision of pos{mover} at move "
                f"{current.hand.move_number} (samples do not cover the deal)"
            )
        sample = bucket[index]
        pointers[mover] = index + 1
        observation = observe(current, mover, history)
        batch = encode_batch(observation)
        if sample.move_number != observation.move_number:
            raise DatasetError(
                f"hand {hand.hand_key!r}: sample claims move {sample.move_number} but the "
                f"deal has pos{mover} at move {observation.move_number}"
            )
        if sample.action_ids != batch.action_ids:
            raise DatasetError(
                f"hand {hand.hand_key!r}: candidate moves of pos{mover} at move "
                f"{observation.move_number} do not match the deal (rows copied?)"
            )
        expected = np.asarray(batch.rows, dtype=np.float32)
        if not np.array_equal(sample.rows, expected):
            raise DatasetError(
                f"hand {hand.hand_key!r}: encoded rows of pos{mover} at move "
                f"{observation.move_number} are not this deal's observations "
                "(samples must be the recorded play of the claimed deal)"
            )
        action = parse_action_id(sample.action_ids[sample.target])
        result = apply_action(current, action)
        history.append(PublicMove.from_event(result.event))
        current = result.state
        decisions += 1

    for seat in POSITIONS:
        if pointers[seat] != len(by_seat[seat]):
            extra = len(by_seat[seat]) - pointers[seat]
            raise DatasetError(
                f"hand {hand.hand_key!r}: pos{seat} carries {extra} extra decision(s) "
                "after the deal ended"
            )
    if decisions != MOVES_PER_HAND:  # pragma: no cover - engine invariant
        raise DatasetError(
            f"hand {hand.hand_key!r}: replayed {decisions} decisions, expected {MOVES_PER_HAND}"
        )


def _require_deal_id(value: object, context: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(char not in "0123456789abcdef" for char in value)
    ):
        raise DatasetError(f"{context}: deal_id must be a 64-char lowercase hex digest")
    return value


# ---------------------------------------------------------------------------
# Structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, eq=False)
class DecisionSample:
    """One decision: the teacher's observation encoded as candidate rows.

    ``rows`` is float32 ``[n_candidates, FEATURE_DIM]`` in canonical
    legal-action order and **must be treated as read-only** (the dataclass is
    frozen, but NumPy arrays are inherently mutable). ``target`` is the
    index, in that same order, of the action the teacher chose. Equality is
    identity on purpose (arrays); use :meth:`row_bytes` / the dataset digest
    to compare content.
    """

    hand_key: str
    seat: int
    move_number: int
    rows: Rows
    action_ids: tuple[str, ...]
    target: int

    def __post_init__(self) -> None:
        if not isinstance(self.hand_key, str) or not self.hand_key or len(self.hand_key) > 128:
            raise DatasetError(f"hand_key must be a non-empty string (<= {_MAX_HAND_KEY_LEN})")
        if self.seat not in POSITIONS:
            raise DatasetError(f"seat must be one of {list(POSITIONS)}, got {self.seat!r}")
        if not 1 <= self.move_number <= MOVES_PER_HAND:
            raise DatasetError(f"move_number must be 1..{MOVES_PER_HAND}, got {self.move_number!r}")
        if not isinstance(self.rows, np.ndarray) or self.rows.dtype != np.float32:
            raise DatasetError("rows must be a float32 ndarray")
        if self.rows.ndim != 2 or self.rows.shape[1] != FEATURE_DIM:
            raise DatasetError(f"rows must have shape [n, {FEATURE_DIM}], got {self.rows.shape}")
        if self.rows.shape[0] < 1:
            raise DatasetError("a decision needs at least one candidate row")
        if not np.all(np.isfinite(self.rows)):
            raise DatasetError("rows contain non-finite values")
        if not isinstance(self.action_ids, tuple) or len(self.action_ids) != self.rows.shape[0]:
            raise DatasetError(f"action_ids must be a tuple of {self.rows.shape[0]} ids")
        if any(not isinstance(a, str) or not a for a in self.action_ids):
            raise DatasetError("action ids must be non-empty strings")
        if len(set(self.action_ids)) != len(self.action_ids):
            raise DatasetError("duplicate action ids in one decision")
        if not isinstance(self.target, int) or isinstance(self.target, bool):
            raise DatasetError(f"target must be an int, got {self.target!r}")
        if not 0 <= self.target < len(self.action_ids):
            raise DatasetError(f"target {self.target} out of range 0..{len(self.action_ids) - 1}")

    @property
    def n_candidates(self) -> int:
        return int(self.rows.shape[0])

    def row_bytes(self) -> bytes:
        """Exact float32 C-order bytes of the candidate rows."""
        return np.ascontiguousarray(self.rows, dtype=np.float32).tobytes()


@dataclass(frozen=True, slots=True, eq=False)
class DatasetHand:
    """All decisions of one played hand (smazzata), verified against its deal.

    ``deal_id`` is the canonical identity of the physical deal
    (:func:`deal_identity`) and ``seed``/``hand_number`` are its provenance.
    Metadata consistency is *not* enough (review B1, re-check): the samples
    themselves are bound to the deal by :func:`verify_hand_trace`, which
    replays the recorded actions from the seeded deal, re-encodes every
    decision with the official encoder and requires byte-identical rows and
    candidate ids. A hand whose rows were copied from another deal therefore
    never constructs — whatever it claims in its metadata — and the same
    check runs on load, so the container cannot carry it either.
    """

    hand_key: str
    seed: int
    hand_number: int
    deal_id: str
    samples: tuple[DecisionSample, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.seed, int) or isinstance(self.seed, bool) or self.seed < 0:
            raise DatasetError(f"seed must be a non-negative int, got {self.seed!r}")
        if self.seed >= MAX_SEED:
            raise DatasetError(
                f"seed must be < 2**64, got {self.seed!r}: the baseline RNG normalises "
                "seeds modulo 2**64, so a larger seed would alias another deal"
            )
        if not isinstance(self.hand_number, int) or self.hand_number < 1:
            raise DatasetError(f"hand_number must be >= 1, got {self.hand_number!r}")
        _require_deal_id(self.deal_id, f"hand {self.hand_key!r}")
        if not self.samples:
            raise DatasetError(f"hand {self.hand_key!r} has no samples")
        for sample in self.samples:
            if sample.hand_key != self.hand_key:
                raise DatasetError(
                    f"sample of hand {sample.hand_key!r} stored in hand {self.hand_key!r}"
                )
        verify_hand_trace(self)


@dataclass(frozen=True, slots=True)
class DatasetConfig:
    """Generation config: which teacher, which deal seeds."""

    seeds: tuple[int, ...]
    teacher: str = "classic"
    teacher_seed: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.seeds, tuple):
            raise DatasetError("seeds must be a tuple of ints")
        if not self.seeds:
            raise DatasetError("a dataset needs at least one deal seed")
        for seed in self.seeds:
            if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
                raise DatasetError(f"seeds must be non-negative ints, got {seed!r}")
            if seed >= MAX_SEED:
                raise DatasetError(
                    f"seed must be < 2**64, got {seed!r}: the baseline RNG normalises "
                    "seeds modulo 2**64 (ADR-0006), so a larger seed would silently "
                    "duplicate the deal of ``seed - 2**64``"
                )
        if len(set(self.seeds)) != len(self.seeds):
            raise DatasetError(
                "duplicate deal seeds: every hand must be a distinct deal (split hygiene)"
            )
        if self.teacher not in BASELINE_NAMES:
            raise DatasetError(
                f"unknown teacher {self.teacher!r}; expected one of {list(BASELINE_NAMES)}"
            )
        if not isinstance(self.teacher_seed, int) or isinstance(self.teacher_seed, bool):
            raise DatasetError(f"teacher_seed must be an int, got {self.teacher_seed!r}")
        if self.teacher_seed < 0:
            raise DatasetError("teacher_seed must be >= 0")

    def to_dict(self) -> dict[str, Any]:
        return {
            "seeds": list(self.seeds),
            "teacher": self.teacher,
            "teacher_seed": self.teacher_seed,
        }


@dataclass(frozen=True, slots=True, eq=False)
class ImitationDataset:
    """An immutable imitation dataset: hands of decision samples."""

    config: DatasetConfig
    hands: tuple[DatasetHand, ...]
    version: str = DATASET_VERSION

    def __post_init__(self) -> None:
        if self.version != DATASET_VERSION:
            raise DatasetError(f"unsupported dataset version {self.version!r}")
        if not isinstance(self.config, DatasetConfig):
            raise DatasetError("config must be a DatasetConfig")
        if not self.hands:
            raise DatasetError("a dataset needs at least one hand")
        keys = [hand.hand_key for hand in self.hands]
        if len(set(keys)) != len(keys):
            raise DatasetError("duplicate hand keys in dataset")
        self._check_deal_provenance()

    def _check_deal_provenance(self) -> None:
        """Every hand must prove which deal it is and where it came from.

        Review B1: unique labels are not enough. Each hand must (1) carry a
        unique canonical deal id — a renamed duplicate is rejected —, (2)
        have its seed in the generation config, (3) have the hand number of
        that seed's position (``index + 1``), and (4) declare the deal id
        that its seed really deals.
        """
        positions = {seed: index for index, seed in enumerate(self.config.seeds)}
        deal_ids = [hand.deal_id for hand in self.hands]
        duplicates = sorted({deal for deal in deal_ids if deal_ids.count(deal) > 1})
        if duplicates:
            raise DatasetError(
                "duplicate deal identity: the same smazzata appears more than once "
                f"({duplicates}); a renamed clone is not a new deal"
            )
        for hand in self.hands:
            position = positions.get(hand.seed)
            if position is None:
                raise DatasetError(
                    f"hand {hand.hand_key!r} has seed {hand.seed}, which is not in the "
                    "generation config"
                )
            if hand.hand_number != position + 1:
                raise DatasetError(
                    f"hand {hand.hand_key!r} claims hand_number {hand.hand_number} but "
                    f"its seed is position {position + 1} of the generation config"
                )
            expected = deal_identity_for(hand.seed, hand.hand_number)
            if hand.deal_id != expected:
                raise DatasetError(
                    f"hand {hand.hand_key!r} declares deal {hand.deal_id} but seed "
                    f"{hand.seed} / hand {hand.hand_number} deals {expected}"
                )

    @property
    def hand_keys(self) -> tuple[str, ...]:
        return tuple(hand.hand_key for hand in self.hands)

    @property
    def deal_ids(self) -> tuple[str, ...]:
        """Canonical identities of the deals in this dataset, in hand order."""
        return tuple(hand.deal_id for hand in self.hands)

    @property
    def samples(self) -> tuple[DecisionSample, ...]:
        return tuple(sample for hand in self.hands for sample in hand.samples)

    @property
    def n_decisions(self) -> int:
        return sum(len(hand.samples) for hand in self.hands)

    @property
    def n_rows(self) -> int:
        return sum(sample.n_candidates for sample in self.samples)

    def digest(self) -> str:
        """SHA-256 over the header JSON (versions, config, action ids) + array bytes."""
        header = _header_dict(self)
        payload = _canonical(header).encode("utf-8")
        arrays = _dataset_arrays(self)
        for name in MEMBER_NAMES:
            payload += _array_bytes(arrays[name])
        return hashlib.sha256(payload).hexdigest()

    def save(self, path: str | Path) -> bytes:
        """Write the dataset to `path`; returns the deterministic file bytes."""
        header = _header_dict(self)
        header["sha256"] = self.digest()
        members: dict[str, bytes] = {
            DATASET_JSON: (_pretty(header)).encode("utf-8"),
        }
        arrays = _dataset_arrays(self)
        for name in MEMBER_NAMES:
            members[name] = _array_bytes(arrays[name])
        data = _pack(members)
        Path(path).write_bytes(data)
        return data

    @classmethod
    def load(cls, path: str | Path) -> ImitationDataset:
        """Read and fully re-verify a dataset file (digest included)."""
        source = Path(path)
        try:
            data = source.read_bytes()
        except OSError as exc:
            raise DatasetError(f"cannot read dataset file {source}: {exc}") from exc
        return _from_bytes(data)

    def split(self, *, val_fraction: float, seed: int) -> DatasetSplit:
        """Split by hand: no deal (hence no decision) appears on both sides."""
        return DatasetSplit.build(self, val_fraction=val_fraction, seed=seed)


@dataclass(frozen=True, slots=True, eq=False)
class DatasetSplit:
    """A train/validation split of one dataset, cut on hand boundaries."""

    train: ImitationDataset
    validation: ImitationDataset
    val_fraction: float
    seed: int

    def __post_init__(self) -> None:
        if not 0.0 < self.val_fraction < 1.0:
            raise DatasetError(f"val_fraction must be in (0, 1), got {self.val_fraction!r}")
        if not isinstance(self.seed, int) or isinstance(self.seed, bool) or self.seed < 0:
            raise DatasetError(f"seed must be a non-negative int, got {self.seed!r}")
        if not self.train.hands or not self.validation.hands:
            raise DatasetError("both sides of a split need at least one hand")
        shared = set(self.train.hand_keys) & set(self.validation.hand_keys)
        if shared:
            raise DatasetError(f"split overlap on hands {sorted(shared)}")
        shared_deals = set(self.train.deal_ids) & set(self.validation.deal_ids)
        if shared_deals:
            raise DatasetError(f"split overlap on deals {sorted(shared_deals)}")

    @classmethod
    def build(cls, dataset: ImitationDataset, *, val_fraction: float, seed: int) -> DatasetSplit:
        """Shuffle hands with the seeded BaselineRandom stream, then slice."""
        n_hands = len(dataset.hands)
        if n_hands < 2:
            raise DatasetError("splitting needs at least two hands")
        if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
            raise DatasetError(f"seed must be a non-negative int, got {seed!r}")
        if not isinstance(val_fraction, int | float) or isinstance(val_fraction, bool):
            raise DatasetError("val_fraction must be a number")
        fraction = float(val_fraction)
        if not np.isfinite(fraction):
            raise DatasetError("val_fraction must be finite")
        val_hands = max(1, round(n_hands * fraction))
        val_hands = min(val_hands, n_hands - 1)
        order = _shuffled_indices(BaselineRandom(seed), n_hands)
        val_indices = set(order[:val_hands])
        train_hands = tuple(h for i, h in enumerate(dataset.hands) if i not in val_indices)
        val_hand_list = tuple(h for i, h in enumerate(dataset.hands) if i in val_indices)
        return cls(
            train=ImitationDataset(config=dataset.config, hands=train_hands),
            validation=ImitationDataset(config=dataset.config, hands=val_hand_list),
            val_fraction=fraction,
            seed=seed,
        )


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------


def generate_dataset(config: DatasetConfig) -> ImitationDataset:
    """Play one seeded hand per config seed with the teacher on every seat.

    The teacher factory is spawned fresh per ``(seat, hand)`` under one
    :class:`~asso.sdk.AgentLifetimeGuard` (state separation, ADR-0005); each
    played hand is re-verified through :func:`~asso.sdk.verify_record`.
    """
    teacher = baseline_factory(config.teacher, seed=config.teacher_seed)
    guard = AgentLifetimeGuard()
    adapter = MultiAgentAdapter.clone(teacher, guard=guard)
    hands: list[DatasetHand] = []
    for hand_number, seed in enumerate(config.seeds, start=1):
        state = deal_hand(BaselineRandom(seed), hand_number=hand_number)
        record = adapter.play_hand(state)
        verify_record(record)
        hand_key = f"{seed}:{hand_number}"
        samples: list[DecisionSample] = []
        for seat in POSITIONS:
            for observation, chosen in seat_observations(record, seat):
                batch = encode_batch(observation)
                rows = np.ascontiguousarray(np.asarray(batch.rows, dtype=np.float32))
                if chosen not in batch.action_ids:
                    raise DatasetError(  # pragma: no cover - adapter guarantees legality
                        f"teacher chose {chosen!r} outside the legal actions at move "
                        f"{observation.move_number}"
                    )
                samples.append(
                    DecisionSample(
                        hand_key=hand_key,
                        seat=seat,
                        move_number=observation.move_number,
                        rows=rows,
                        action_ids=batch.action_ids,
                        target=batch.action_ids.index(chosen),
                    )
                )
        hands.append(
            DatasetHand(
                hand_key=hand_key,
                seed=seed,
                hand_number=hand_number,
                deal_id=deal_identity(state),
                samples=tuple(samples),
            )
        )
    return ImitationDataset(config=config, hands=tuple(hands))


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _pretty(obj: Any) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def _flatten(dataset: ImitationDataset) -> dict[str, Any]:
    samples = dataset.samples
    rows = (
        np.concatenate([sample.rows for sample in samples])
        if samples
        else np.zeros((0, FEATURE_DIM), dtype=np.float32)
    )
    counts = np.asarray([sample.n_candidates for sample in samples], dtype=np.int64)
    offsets = np.zeros((len(samples) + 1,), dtype=np.int64)
    if samples:
        offsets[1:] = np.cumsum(counts)
    targets = np.asarray([sample.target for sample in samples], dtype=np.int64)
    seats = np.asarray([sample.seat for sample in samples], dtype=np.int64)
    moves = np.asarray([sample.move_number for sample in samples], dtype=np.int64)
    key_index = {key: index for index, key in enumerate(dataset.hand_keys)}
    hand_of_sample = np.asarray([key_index[sample.hand_key] for sample in samples], dtype=np.int64)
    return {
        ROWS_MEMBER: rows,
        OFFSETS_MEMBER: offsets,
        TARGETS_MEMBER: targets,
        SEATS_MEMBER: seats,
        MOVES_MEMBER: moves,
        HANDS_MEMBER: hand_of_sample,
    }


def _dataset_arrays(dataset: ImitationDataset) -> dict[str, Any]:
    return _flatten(dataset)


def _array_bytes(array: npt.NDArray[Any]) -> bytes:
    buffer = io.BytesIO()
    np.lib.format.write_array(buffer, np.ascontiguousarray(array), allow_pickle=False)
    return buffer.getvalue()


def _header_dict(dataset: ImitationDataset) -> dict[str, Any]:
    return {
        "file_version": DATASET_FILE_VERSION,
        "dataset_version": dataset.version,
        "rules_version": RULES_VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "baselines_version": BASELINES_VERSION,
        "encoder": f"{ENCODER_NAME}@{ENCODER_VERSION}",
        "config": dataset.config.to_dict(),
        "hands": [
            {
                "hand_key": hand.hand_key,
                "seed": hand.seed,
                "hand_number": hand.hand_number,
                "deal_id": hand.deal_id,
                "samples": [
                    {
                        "seat": sample.seat,
                        "move": sample.move_number,
                        "action_ids": list(sample.action_ids),
                        "target": sample.target,
                    }
                    for sample in hand.samples
                ],
            }
            for hand in dataset.hands
        ],
    }


def _pack(members: Mapping[str, bytes]) -> bytes:
    """Deterministic ZIP: sorted names, fixed timestamps, deflate 9, mode 0644."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in sorted(members):
            info = zipfile.ZipInfo(name, date_time=_ZIP_EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            info.create_system = 3
            archive.writestr(info, members[name], compresslevel=9)
    return buffer.getvalue()


def _reject_constant(name: str) -> Any:
    raise DatasetError(f"non-finite JSON constant {name} is not allowed in a dataset header")


def _from_bytes(data: bytes) -> ImitationDataset:
    if len(data) > _MAX_FILE_BYTES:
        raise DatasetError(f"dataset file exceeds {_MAX_FILE_BYTES} bytes")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            if len(set(names)) != len(names):
                raise DatasetError("duplicate members in dataset file")
            if set(names) != {DATASET_JSON, *MEMBER_NAMES}:
                raise DatasetError(
                    f"dataset members must be exactly {DATASET_JSON} + "
                    f"{list(MEMBER_NAMES)}, got {sorted(set(names))}"
                )
            for info in infos:
                if info.is_dir():
                    raise DatasetError(f"directory member {info.filename!r} rejected")
                if info.flag_bits & 0x1:
                    raise DatasetError(f"encrypted member {info.filename!r} rejected")
                cap = _MAX_TEXT_BYTES if info.filename == DATASET_JSON else _MAX_ARRAY_BYTES
                if info.file_size > cap:
                    raise DatasetError(
                        f"member {info.filename!r} exceeds {cap} bytes ({info.file_size})"
                    )
                if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise DatasetError(f"unsupported compression on {info.filename!r}")
            raw = {name: archive.read(name) for name in names}
    except zipfile.BadZipFile as exc:
        raise DatasetError(f"dataset file is not a valid ZIP: {exc}") from exc

    try:
        header = json.loads(raw[DATASET_JSON].decode("utf-8"), parse_constant=_reject_constant)
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        raise DatasetError(f"{DATASET_JSON} is not valid JSON: {exc}") from exc
    if not isinstance(header, Mapping) or set(header) != _HEADER_KEYS:
        raise DatasetError(f"{DATASET_JSON} must be an object with keys {sorted(_HEADER_KEYS)}")
    if len(header) > _MAX_HEADER_KEYS:
        raise DatasetError("dataset header has too many keys")  # pragma: no cover - set equality

    if header["file_version"] != DATASET_FILE_VERSION:
        raise DatasetError(f"unsupported dataset file version {header['file_version']!r}")
    if header["dataset_version"] != DATASET_VERSION:
        raise DatasetError(f"unsupported dataset version {header['dataset_version']!r}")
    if header["rules_version"] != RULES_VERSION:
        raise DatasetError(f"rules {header['rules_version']!r} != frozen {RULES_VERSION}")
    if header["protocol_version"] != PROTOCOL_VERSION:
        raise DatasetError(f"protocol {header['protocol_version']!r} != current {PROTOCOL_VERSION}")
    if header["baselines_version"] != BASELINES_VERSION:
        raise DatasetError(
            f"baselines {header['baselines_version']!r} != frozen {BASELINES_VERSION}; "
            "regenerate the dataset with the current teacher version"
        )
    expected_encoder = f"{ENCODER_NAME}@{ENCODER_VERSION}"
    if header["encoder"] != expected_encoder:
        raise DatasetError(f"encoder {header['encoder']!r} != official {expected_encoder}")

    arrays = {name: _read_array(raw[name], name) for name in MEMBER_NAMES}
    body = dict(header)
    recorded = body.pop("sha256")
    if not isinstance(recorded, str) or len(recorded) != 64:
        raise DatasetError("header sha256 must be a 64-char hex digest")
    payload = _canonical(body).encode("utf-8")
    for name in MEMBER_NAMES:
        payload += raw[name]
    if hashlib.sha256(payload).hexdigest() != recorded:
        raise DatasetError("dataset content does not match the recorded digest (tampered?)")

    config_raw = header["config"]
    if not isinstance(config_raw, Mapping) or set(config_raw) != {
        "seeds",
        "teacher",
        "teacher_seed",
    }:
        raise DatasetError("header config must have exactly the documented keys")
    config = DatasetConfig(
        seeds=tuple(config_raw["seeds"]),
        teacher=config_raw["teacher"],
        teacher_seed=config_raw["teacher_seed"],
    )
    return _rebuild(config, header["hands"], arrays)


def _read_array(blob: bytes, name: str) -> npt.NDArray[Any]:
    try:
        array = np.lib.format.read_array(io.BytesIO(blob), allow_pickle=False)
    except Exception as exc:
        raise DatasetError(f"member {name} is not a valid .npy array: {exc}") from exc
    return array


def _rebuild(
    config: DatasetConfig,
    raw_hands: Any,
    arrays: Mapping[str, npt.NDArray[Any]],
) -> ImitationDataset:
    rows = arrays[ROWS_MEMBER]
    offsets = arrays[OFFSETS_MEMBER]
    targets = arrays[TARGETS_MEMBER]
    seats = arrays[SEATS_MEMBER]
    moves = arrays[MOVES_MEMBER]
    hand_of_sample = arrays[HANDS_MEMBER]

    if rows.dtype != np.float32 or rows.ndim != 2 or rows.shape[1] != FEATURE_DIM:
        raise DatasetError(f"{ROWS_MEMBER} must be float32 [n, {FEATURE_DIM}]")
    for name, array in (
        (OFFSETS_MEMBER, offsets),
        (TARGETS_MEMBER, targets),
        (SEATS_MEMBER, seats),
        (MOVES_MEMBER, moves),
        (HANDS_MEMBER, hand_of_sample),
    ):
        if array.dtype != np.int64 or array.ndim != 1:
            raise DatasetError(f"{name} must be a 1-D int64 array")
    n_samples = targets.shape[0]
    if not (
        offsets.shape[0] == n_samples + 1
        and seats.shape[0] == n_samples
        and moves.shape[0] == n_samples
        and hand_of_sample.shape[0] == n_samples
    ):
        raise DatasetError("per-sample arrays have inconsistent lengths")
    if offsets[0] != 0 or np.any(np.diff(offsets) <= 0) or offsets[-1] != rows.shape[0]:
        raise DatasetError("offsets are not a strictly increasing cover of the rows")
    if not np.all((seats >= 1) & (seats <= 4)):
        raise DatasetError("seats outside 1..4")
    if not np.all((moves >= 1) & (moves <= MOVES_PER_HAND)):
        raise DatasetError(f"move numbers outside 1..{MOVES_PER_HAND}")

    if not isinstance(raw_hands, list) or not raw_hands:
        raise DatasetError("header hands must be a non-empty list")
    n_hands = len(raw_hands)
    if not np.all((hand_of_sample >= 0) & (hand_of_sample < n_hands)):
        raise DatasetError("sample hand indices out of range")

    hands: list[DatasetHand] = []
    for hand_index, raw_hand in enumerate(raw_hands):
        if not isinstance(raw_hand, Mapping) or set(raw_hand) != {
            "hand_key",
            "seed",
            "hand_number",
            "deal_id",
            "samples",
        }:
            raise DatasetError("each header hand must have exactly the documented keys")
        raw_samples = raw_hand["samples"]
        if not isinstance(raw_samples, list) or not raw_samples:
            raise DatasetError(f"hand {raw_hand['hand_key']!r} has no samples")
        selector = hand_of_sample == hand_index
        indices = np.flatnonzero(selector)
        if len(indices) != len(raw_samples):
            raise DatasetError(
                f"hand {raw_hand['hand_key']!r} declares {len(raw_samples)} samples "
                f"but the arrays carry {len(indices)}"
            )
        samples: list[DecisionSample] = []
        for position, raw_sample in enumerate(raw_samples):
            if not isinstance(raw_sample, Mapping) or set(raw_sample) != {
                "seat",
                "move",
                "action_ids",
                "target",
            }:
                raise DatasetError("each header sample must have exactly the documented keys")
            action_ids = raw_sample["action_ids"]
            if not isinstance(action_ids, list):
                raise DatasetError("sample action_ids must be a list")
            index = int(indices[position])
            start, end = int(offsets[index]), int(offsets[index + 1])
            if len(action_ids) != end - start:
                raise DatasetError(
                    f"sample {index} declares {len(action_ids)} actions but rows carry "
                    f"{end - start}"
                )
            if int(targets[index]) != raw_sample["target"]:
                raise DatasetError(f"sample {index} target disagrees with the arrays")
            if int(seats[index]) != raw_sample["seat"]:
                raise DatasetError(f"sample {index} seat disagrees with the arrays")
            if int(moves[index]) != raw_sample["move"]:
                raise DatasetError(f"sample {index} move disagrees with the arrays")
            samples.append(
                DecisionSample(
                    hand_key=raw_hand["hand_key"],
                    seat=int(seats[index]),
                    move_number=int(moves[index]),
                    rows=np.ascontiguousarray(rows[start:end]),
                    action_ids=tuple(action_ids),
                    target=int(targets[index]),
                )
            )
        hands.append(
            DatasetHand(
                hand_key=raw_hand["hand_key"],
                seed=int(raw_hand["seed"]),
                hand_number=int(raw_hand["hand_number"]),
                deal_id=_require_deal_id(raw_hand["deal_id"], f"hand {raw_hand['hand_key']!r}"),
                samples=tuple(samples),
            )
        )
    return ImitationDataset(config=config, hands=tuple(hands))


def _shuffled_indices(rng: BaselineRandom, count: int) -> list[int]:
    """Seeded descending Fisher-Yates over ``0..count-1``.

    Same algorithm as :meth:`BaselineRandom.shuffle`, typed for plain
    integers (the SDK shuffle is typed for cards).
    """
    indices = list(range(count))
    for index in range(count - 1, 0, -1):
        other = rng.randrange(index + 1)
        indices[index], indices[other] = indices[other], indices[index]
    return indices


def flatten_samples(
    samples: Sequence[DecisionSample],
) -> tuple[Rows, IndexArray, IndexArray]:
    """Concatenate decision samples into ``(rows, offsets, targets)``.

    ``offsets[i]:offsets[i+1]`` slices the rows of decision ``i``; this is
    the batch layout consumed by both trainers.
    """
    if not samples:
        raise DatasetError("cannot flatten an empty sample list")
    rows = np.concatenate([np.ascontiguousarray(sample.rows) for sample in samples])
    offsets = np.zeros((len(samples) + 1,), dtype=np.int64)
    offsets[1:] = np.cumsum(np.asarray([sample.n_candidates for sample in samples], dtype=np.int64))
    targets = np.asarray([sample.target for sample in samples], dtype=np.int64)
    return rows, offsets, targets
