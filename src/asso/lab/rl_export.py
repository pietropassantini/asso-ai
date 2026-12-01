"""Export a DQN run to a validated ``.asso`` package (P08).

Same path as the supervised export (ADR-0009): the trained Q-network becomes
the versioned :func:`asso.runtime.builder.mlp_model` graph and
:func:`asso.runtime.write_package` packs, checks and re-loads it, so an
exported DQN is by construction a package the runtime accepts and its
greedy policy is the runtime decision rule (first maximal Q in canonical
order).

The manifest ``declared`` block and the model card carry the RL provenance
(trainer + versions, reward and transition contracts, config, episodes,
updates, the initial and final development evaluation). Declared metadata is
**not** a certified result (ADR-0007) and no strength or improvement is
claimed: timing lives in the training log, not in this deterministic file.
"""

from __future__ import annotations

from typing import Final

import numpy as np

from asso.engine import RULES_VERSION
from asso.protocol import PROTOCOL_VERSION
from asso.runtime import mlp_model, model_bytes, write_package
from asso.sdk.encoder import ENCODER_NAME, ENCODER_VERSION, FEATURE_DIM

from .dqn import REWARD_VERSION, DqnResult
from .replay_buffer import TRANSITION_VERSION

MAX_DECLARED_KEYS: Final[int] = 32


def export_dqn_package(
    result: DqnResult,
    *,
    name: str,
    decision_ms: int = 100,
    memory_mib: int = 512,
) -> bytes:
    """Build the deterministic, validated ``.asso`` archive of a DQN run."""
    if not isinstance(name, str) or not name:
        raise ValueError("name must match [A-Za-z0-9._-]{1,64} (the .asso manifest contract)")
    layers = tuple(
        (
            np.ascontiguousarray(weight, dtype=np.float32),
            np.ascontiguousarray(bias, dtype=np.float32),
        )
        for weight, bias in result.layers
    )
    model = mlp_model(layers, activation=result.config.activation)
    return write_package(
        model_bytes(model),
        name=name,
        model_card=dqn_model_card(result, name=name),
        declared=dqn_declared_metadata(result),
        decision_ms=decision_ms,
        memory_mib=memory_mib,
    )


def dqn_declared_metadata(result: DqnResult) -> dict[str, str | int | float | bool]:
    """Scalar provenance for the manifest ``declared`` block (no timing)."""
    config = result.config
    entries: dict[str, str | int | float | bool] = {
        "trainer": result.trainer,
        "trainer_version": result.trainer_version,
        "reward_version": REWARD_VERSION,
        "transition_version": TRANSITION_VERSION,
        "weights_sha256": result.weights_sha256,
        "run_sha256": result.digest(),
        "train_seed": config.seed,
        "opponent": config.opponent,
        "deal_seed_base": config.deal_seed_base,
        "episodes": config.episodes,
        "episodes_run": result.episodes_run,
        "updates": result.updates,
        "hidden": ",".join(str(width) for width in config.hidden),
        "activation": config.activation,
        "learning_rate": float(config.learning_rate),
        "gamma": float(config.gamma),
        "batch_transitions": config.batch_transitions,
        "buffer_capacity": config.buffer_capacity,
        "target_sync_updates": config.target_sync_updates,
        "epsilon_end": float(config.epsilon_end),
    }
    final = result.final_evaluation
    if final is not None:
        entries["dev_eval_opponent"] = final.opponent
        entries["dev_eval_mean_diff"] = float(final.mean_diff)
    if len(entries) > MAX_DECLARED_KEYS:  # pragma: no cover - 22 entries by construction
        raise ValueError(f"declared metadata exceeds {MAX_DECLARED_KEYS} entries")
    return entries


def dqn_model_card(result: DqnResult, *, name: str) -> str:
    """``model-card.md``: provenance, development curve and honest limits."""
    config = result.config
    lines = [
        f"# {name}",
        "",
        "Reinforcement-learning (DQN over candidate actions) model trained with",
        "the ASSO lab (P08).",
        "",
        "## Provenance",
        "",
        f"- Trainer: `{result.trainer_version}`; reward `{REWARD_VERSION}` (terminal",
        "  team hand-point difference, shared by both partners); transitions",
        f"  `{TRANSITION_VERSION}` (same seat's next decision)",
        f"- Training seed: {config.seed}; deals {config.deal_seed_base}.."
        f"{config.deal_seed_base + config.episodes - 1} (one hand per episode)",
        f"- Frozen opponent: `{config.opponent}` (seed {config.opponent_seed})",
        f"- Architecture: {config.activation} MLP {config.hidden!r} on {FEATURE_DIM} "
        "canonical features, one Q-value per candidate",
        f"- Optimiser: plain SGD lr={config.learning_rate}, Huber delta={config.huber_delta}, "
        f"gamma={config.gamma}, batch={config.batch_transitions} transitions, "
        f"buffer={config.buffer_capacity}, target sync every {config.target_sync_updates} "
        "updates",
        f"- Exploration: epsilon {config.epsilon_start} -> {config.epsilon_end} over "
        f"{config.epsilon_decay_episodes} episodes",
        f"- Episodes run: {result.episodes_run}/{config.episodes}; updates: {result.updates}",
        f"- Weights SHA-256: `{result.weights_sha256}`",
        f"- Versions: rules `{RULES_VERSION}`, protocol `{PROTOCOL_VERSION}`, "
        f"encoder `{ENCODER_NAME}@{ENCODER_VERSION}`",
        "",
        "## Development evaluation (greedy, paired, seeds disjoint from training)",
        "",
        "| after episode | opponent | hands | W/D/L | mean diff |",
        "|---|---|---|---|---|",
    ]
    for record in result.evaluations:
        lines.append(
            f"| {record.episode} | {record.opponent} | {record.hands_played} | "
            f"{record.wins}/{record.draws}/{record.losses} | {record.mean_diff:.4f} |"
        )
    lines += [
        "",
        "## Limits and disclaimers",
        "",
        "- These are **development** measurements on a small set of seeds; they",
        "  are not certified results and do not claim any playing strength or",
        "  improvement (the official statistical protocol is P10).",
        "- Declared metadata in `manifest.json` is provenance, not a certified",
        "  result (ADR-0007).",
    ]
    return "\n".join(lines) + "\n"


__all__ = ["dqn_declared_metadata", "dqn_model_card", "export_dqn_package"]
