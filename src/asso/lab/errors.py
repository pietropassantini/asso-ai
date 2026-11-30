"""Errors of the lab package (P07).

The lab sits above engine/protocol/SDK/runtime and adds its own failure
classes so that dataset, training and export problems are reported as
documented, catchable errors — never as silent fallbacks. Errors raised by
the lower layers (engine, protocol, runtime) propagate unchanged: the lab
does not mask them.
"""

from __future__ import annotations

from typing import Final

TORCH_INSTALL_HINT: Final[str] = (
    "the PyTorch trainer requires the optional 'lab' extra; install it with: "
    'pip install "asso[lab]" --extra-index-url https://download.pytorch.org/whl/cpu'
)
"""Documented way to get the CPU-only PyTorch trainer (ADR-0009)."""


class LabError(Exception):
    """Base class of every lab failure."""


class DatasetError(LabError):
    """A dataset is malformed, unverifiable, or its generation config is invalid."""


class TrainingError(LabError):
    """A training run broke its contract (invalid config, non-finite loss)."""


class TorchUnavailable(LabError):
    """The PyTorch trainer was requested but PyTorch is not installed."""
