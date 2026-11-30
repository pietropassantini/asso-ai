"""Development comparison of an exported model against the baselines (P07).

CP07 asks for a "confronto con Random e Classic": this wraps the P04
development paired harness (:func:`asso.sdk.compare_paired`,
``asso-paired-dev-0.2.0``) around an exported ``.asso`` model. Every number
is descriptive only — the official statistical protocol (confidence
intervals, permutation tests, frozen budgets, reserved seeds) is P10, and
nothing here claims or measures playing strength.
"""

from __future__ import annotations

from collections.abc import Sequence

from asso.sdk import BASELINE_NAMES, PairedComparison, baseline_factory, compare_paired

from .errors import LabError
from .export import package_agent_factory


def development_comparison(
    model_bytes: bytes,
    opponent: str,
    *,
    seeds: Sequence[int],
    opponent_seed: int = 0,
    name: str = "model",
) -> PairedComparison:
    """Play the model against one baseline on development seeds (descriptive).

    The model team plays seats 1/3 first and 2/4 second on every deal (the
    documented ``asso-paired-dev`` orientation scheme); the opponent factory
    is a frozen baseline, optionally re-seeded.
    """
    if opponent not in BASELINE_NAMES:
        raise LabError(f"unknown opponent {opponent!r}; expected {list(BASELINE_NAMES)}")
    if not isinstance(opponent_seed, int) or opponent_seed < 0:
        raise LabError("opponent_seed must be a non-negative int")
    if not isinstance(name, str) or not name:
        raise LabError("name must be a non-empty string")
    model = package_agent_factory(model_bytes)
    other = baseline_factory(opponent, seed=opponent_seed)
    return compare_paired(model, other, seeds=seeds, name_a=name, name_b=opponent)
