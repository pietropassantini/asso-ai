"""Export a trained network to a validated ``.asso`` package (P07).

The export path is the P05 builder: the trained weights become the
versioned :func:`asso.runtime.builder.mlp_model` graph, and
:func:`asso.runtime.write_package` packs, validates and re-loads the
archive — an exported model is, by construction, a package the runtime
accepts (same graph, same parity guarantees, deterministic bytes for the
same weights).

The model card and the manifest's ``declared`` block carry the training
provenance (trainer + version, dataset digest, split, config, final
metrics, weights digest, timing). Declared metadata is **not** a certified
result (ADR-0007): no playing strength is claimed or implied anywhere in
this module.

:func:`trusted_teaching_agent_factory` builds an **in-process** agent from
exported bytes (official encoder pipeline + didactic NumPy backend). It
carries no isolation or budget boundary and is meant only for packages you
built yourself (Academy notebooks, unit tests). Everything that consumes a
supplied ``.asso`` file — the development comparison, ``asso match``, the
REST server — goes through the isolated worker (P05 ``IsolatedScorer``,
review B2).
"""

from __future__ import annotations

from typing import Final

import numpy as np

from asso.engine import RULES_VERSION
from asso.protocol import PROTOCOL_VERSION
from asso.runtime import (
    DEFAULT_LIMITS,
    NumpyBackend,
    RuntimeLimits,
    load_model,
    load_package,
    mlp_model,
    model_bytes,
    model_factory,
    write_package,
)
from asso.sdk import AgentFactory
from asso.sdk.encoder import ENCODER_NAME, ENCODER_VERSION, FEATURE_DIM

from .train import TrainResult

MAX_DECLARED_KEYS: Final[int] = 32
_NAME_HINT: Final[str] = "name must match [A-Za-z0-9._-]{1,64} (the .asso manifest contract)"


def export_package(
    result: TrainResult,
    *,
    name: str,
    decision_ms: int = 100,
    memory_mib: int = 512,
    model_card_extra: str = "",
) -> bytes:
    """Build the ``.asso`` archive (validated, deterministic) for `result`."""
    if not isinstance(name, str) or not name:
        raise ValueError(_NAME_HINT)
    layers = tuple(
        (
            np.ascontiguousarray(weight, dtype=np.float32),
            np.ascontiguousarray(bias, dtype=np.float32),
        )
        for weight, bias in result.layers
    )
    model = mlp_model(layers, activation=result.config.activation)
    data = write_package(
        model_bytes(model),
        name=name,
        model_card=model_card(result, name=name, extra=model_card_extra),
        declared=declared_metadata(result),
        decision_ms=decision_ms,
        memory_mib=memory_mib,
    )
    return data


def declared_metadata(result: TrainResult) -> dict[str, str | int | float | bool]:
    """Scalar provenance for the manifest ``declared`` block (<= 32 entries).

    Values are scalars only (the manifest contract). Timing fields
    (``elapsed_s``, ``stopped_early``) are deliberately **excluded**: the
    archive must be byte-deterministic for a given (weights, config, run)
    and wall-clock data lives in the training log. ``None`` metrics of a
    zero-epoch run are omitted instead of being faked.
    """
    entries: dict[str, str | int | float | bool] = {
        "trainer": result.trainer,
        "trainer_version": result.trainer_version,
        "dataset_sha256": result.dataset_digest,
        "weights_sha256": result.weights_sha256,
        "train_seed": result.config.seed,
        "split_seed": result.config.split_seed,
        "val_fraction": float(result.config.val_fraction),
        "hidden": ",".join(str(width) for width in result.config.hidden),
        "activation": result.config.activation,
        "learning_rate": float(result.config.learning_rate),
        "batch_decisions": result.config.batch_decisions,
        "epochs": result.config.epochs,
        "epochs_run": result.epochs_run,
        "train_hands": len(result.train_hand_keys),
        "val_hands": len(result.val_hand_keys),
    }
    if result.final_train_loss is not None:
        entries["final_train_loss"] = float(result.final_train_loss)
    if result.final_val_loss is not None:
        entries["final_val_loss"] = float(result.final_val_loss)
    if result.final_val_accuracy is not None:
        entries["val_accuracy"] = float(result.final_val_accuracy)
    if len(entries) > MAX_DECLARED_KEYS:
        raise ValueError(  # pragma: no cover - 20 entries max by construction
            f"declared metadata exceeds the {MAX_DECLARED_KEYS}-entry manifest limit"
        )
    return entries


def model_card(result: TrainResult, *, name: str, extra: str = "") -> str:
    """The ``model-card.md`` text: provenance, metrics and honest disclaimers."""
    epochs = result.epochs
    lines = [
        f"# {name}",
        "",
        "Supervised (imitation) model trained with the ASSO lab (P07).",
        "",
        "## Provenance",
        "",
        f"- Trainer: `{result.trainer}` (`{result.trainer_version}`)",
        f"- Dataset digest: `{result.dataset_digest}`",
        f"- Split: {len(result.train_hand_keys)} train / "
        f"{len(result.val_hand_keys)} validation hands "
        f"(val_fraction={result.config.val_fraction}, "
        f"split_seed={result.config.split_seed}, zero hand overlap)",
        f"- Train seed: {result.config.seed}",
        f"- Architecture: {result.config.activation} MLP "
        f"{result.config.hidden!r} on {FEATURE_DIM} canonical features",
        "- Optimiser: "
        + ("plain SGD" if result.trainer == "numpy" else "Adam")
        + f" (learning_rate={result.config.learning_rate}, "
        f"batch={result.config.batch_decisions} decisions)",
        f"- Epochs: {result.epochs_run}/{result.config.epochs} (soft budget "
        f"{result.config.time_budget_s} s; timing and early-stop outcome are "
        "recorded in the training log, not in this deterministic artifact)",
        f"- Weights SHA-256: `{result.weights_sha256}`",
        f"- Versions: rules `{RULES_VERSION}`, protocol `{PROTOCOL_VERSION}`, "
        f"encoder `{ENCODER_NAME}@{ENCODER_VERSION}`",
        "",
        "## Metrics (development only)",
        "",
        "| epoch | train loss | val loss | val accuracy |",
        "|---|---|---|---|",
    ]
    for record in epochs:
        lines.append(
            f"| {record.epoch} | {record.train_loss:.6f} | "
            f"{record.val_loss:.6f} | {record.val_accuracy:.4f} |"
        )
    lines += [
        "",
        "## Limits and disclaimers",
        "",
        "- The metrics above are **development** measurements recorded during",
        "  training on the split described above; they are not certified",
        "  results and imply nothing about playing strength.",
        "- Declared metadata in `manifest.json` is provenance, not a",
        "  certified result (ADR-0007).",
        "- No comparison with the baselines is part of this package; the",
        "  development paired comparison and the official statistical",
        "  protocol live in the lab and in P10 respectively.",
    ]
    if extra:
        lines += ["", extra.strip()]
    return "\n".join(lines) + "\n"


def trusted_teaching_agent_factory(
    data: bytes, *, limits: RuntimeLimits = DEFAULT_LIMITS
) -> AgentFactory:
    """**Trusted, in-process** agent from ``.asso`` bytes (NumPy backend).

    Review B2: this helper deliberately does **not** create an isolation or
    budget boundary — the graph runs in the caller. Use it only for packages
    you produced yourself (Academy notebooks, unit tests, parity checks).
    Any supplied/untrusted ``.asso`` file must go through the isolated
    worker (:func:`asso.lab.compare.development_comparison`, ``asso match``
    or the REST server). The name says so on purpose.
    """
    package = load_package(data, limits)
    model = load_model(package.model_bytes, limits)
    scorer = NumpyBackend(model)
    return model_factory(package.pipeline, scorer)
