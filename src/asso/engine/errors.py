"""Engine error hierarchy.

Every error raised by `asso.engine` derives from :class:`EngineError`, so a
consumer can catch engine failures without catching unrelated bugs. Rule
violations also derive from :class:`ValueError` (they are caused by invalid
input), which keeps the public API idiomatic.
"""

from __future__ import annotations


class EngineError(Exception):
    """Base class for every engine-level error."""


class RulesError(EngineError, ValueError):
    """An input violates the `scopone-0.1.0` regulation."""


class InvalidCardError(RulesError):
    """A card identifier is not part of the canonical 40-card deck."""


class InvalidStateError(RulesError):
    """A game state violates a documented invariant (rules §12)."""


class IllegalActionError(RulesError):
    """An action is not legal for the player in turn."""


class HandNotOverError(RulesError):
    """A hand-level operation requires a completed hand."""
