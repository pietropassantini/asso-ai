"""Protocol error hierarchy.

Every error raised by `asso.protocol` derives from :class:`ProtocolError`
(itself a :class:`ValueError`: protocol errors are caused by malformed or
inconsistent input). Engine errors raised while building a view are wrapped,
so a consumer of the protocol never has to know engine internals.
"""

from __future__ import annotations


class ProtocolError(ValueError):
    """A protocol message, view or action identifier is invalid."""


class ProtocolVersionError(ProtocolError):
    """A message declares a protocol or rules version this code does not speak."""


class ActionIdError(ProtocolError):
    """An action identifier is malformed or not in canonical form."""
