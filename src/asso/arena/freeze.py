"""Recorded protocol-freeze provenance (ADR-0012, ADR-0013).

The bench protocol digest proves *which* frozen contract a plan uses; it
cannot prove *when* the human sign-off happened. ADR-0012 records that branch
history alone cannot date the freeze before the pilot, so the operator
creates a signed-off annotated tag and records it. The arena keeps that
record in ``protocol_freezes`` (written by :mod:`asso.arena.admin`):

- ``tag`` and ``commit_sha`` — the annotated tag and its commit;
- ``protocol_digest`` — the contract the tag froze (must equal the code's);
- ``approved_by`` / ``frozen_at`` — the human sign-off and its timestamp.

Official admission requires the record and applies the **freeze chronology**
rule: the sizing pilot report and the official tournament must both come
after the recorded freeze. A tag, a commit and a digest are distinct facts
from the digest alone (review recheck of 5218536).
"""

from __future__ import annotations

import re
import subprocess
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from asso.bench.protocol import BENCH_PROTOCOL_VERSION, OFFICIAL_PROTOCOL_DIGEST

from .database import utcnow
from .errors import AdmissionRefused
from .models import ProtocolFreeze

_TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")


def resolve_tag_commit(tag: str, repo_root: Path | None = None) -> str:
    """The commit an **annotated** tag resolves to, read from the git object store.

    This is the trusted release evidence the operator records: the ADR-0012
    freeze is an annotated tag, so :func:`record_freeze` refuses a commit that
    does not match it (a hand-typed SHA is not provenance). The operator runs
    the tool inside a checkout; a missing/an unreadable tag fails closed.
    """
    if not _TAG_RE.match(tag.strip()):
        raise ValueError("tag must be 1-64 chars of letters, digits, dots, dashes or underscores")
    root = repo_root if repo_root is not None else Path.cwd()
    tag_ref = f"refs/tags/{tag.strip()}"

    def git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    kind = git("cat-file", "-t", tag_ref)
    if kind.returncode != 0 or kind.stdout.strip() != "tag":
        raise ValueError(
            f"no annotated tag {tag!r} in {root}: trusted release evidence is unavailable"
        )
    resolved = git("rev-parse", "--verify", f"{tag_ref}^{{commit}}")
    commit = resolved.stdout.strip().lower()
    if resolved.returncode != 0 or not _COMMIT_RE.match(commit):
        raise ValueError(f"the annotated tag {tag!r} does not resolve to a full commit SHA")
    return commit


def _as_utc(value: datetime) -> datetime:
    """SQLite returns naive datetimes; the comparison is always in UTC."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def record_freeze(
    session: AsyncSession,
    *,
    tag: str,
    commit_sha: str,
    approved_by: str,
    trusted_commit: str | None = None,
    protocol_digest: str = OFFICIAL_PROTOCOL_DIGEST,
    frozen_at: datetime | None = None,
) -> ProtocolFreeze:
    """Record the signed-off protocol tag (operator action, idempotent by tag).

    ``trusted_commit`` is the commit the annotated tag resolves to. When it is
    omitted the annotated tag is resolved from the checkout with
    :func:`resolve_tag_commit` (fail closed outside a git checkout); the
    recorded ``commit_sha`` must match it, so a correct tag/digest with a wrong
    commit is refused (review recheck of `bf66c42`).
    """
    tag = tag.strip()
    commit_sha = commit_sha.strip().lower()
    if trusted_commit is None:
        trusted_commit = resolve_tag_commit(tag)
    trusted_commit = trusted_commit.strip().lower()
    protocol_digest = protocol_digest.strip().lower()
    approved_by = approved_by.strip()
    if not _TAG_RE.match(tag):
        raise ValueError("tag must be 1-64 chars of letters, digits, dots, dashes or underscores")
    if not _COMMIT_RE.match(commit_sha):
        raise ValueError("commit_sha must be a full 40-character lowercase hex SHA")
    if not _COMMIT_RE.match(trusted_commit):
        raise ValueError("trusted_commit must be a full 40-character lowercase hex SHA")
    if commit_sha != trusted_commit:
        raise AdmissionRefused(
            f"commit {commit_sha} does not match the approved release evidence "
            f"{trusted_commit} for tag {tag!r}"
        )
    if not _DIGEST_RE.match(protocol_digest):
        raise ValueError("protocol_digest must be a 64-character lowercase hex SHA-256")
    if not approved_by:
        raise ValueError("approved_by must name the human sign-off")
    existing = (
        await session.execute(select(ProtocolFreeze).where(ProtocolFreeze.tag == tag))
    ).scalar_one_or_none()
    if existing is not None:
        if (existing.commit_sha, existing.protocol_digest) != (commit_sha, protocol_digest):
            raise AdmissionRefused(
                f"freeze tag {tag!r} is already recorded with commit "
                f"{existing.commit_sha[:12]}… and digest {existing.protocol_digest[:12]}…"
            )
        return existing
    row = ProtocolFreeze(
        id=str(uuid.uuid4()),
        tag=tag,
        commit_sha=commit_sha,
        protocol_digest=protocol_digest,
        approved_by=approved_by,
        frozen_at=frozen_at or utcnow(),
    )
    session.add(row)
    await session.flush()
    return row


async def require_official_freeze(session: AsyncSession) -> ProtocolFreeze:
    """The recorded freeze for the code's official tag and digest, or refuse."""
    stmt = (
        select(ProtocolFreeze)
        .where(
            ProtocolFreeze.tag == BENCH_PROTOCOL_VERSION,
            ProtocolFreeze.protocol_digest == OFFICIAL_PROTOCOL_DIGEST,
        )
        .order_by(ProtocolFreeze.frozen_at.desc(), ProtocolFreeze.id)
        .limit(1)
    )
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise AdmissionRefused(
            "no recorded freeze provenance for "
            f"{BENCH_PROTOCOL_VERSION} ({OFFICIAL_PROTOCOL_DIGEST[:12]}…); "
            "record the signed-off tag and commit before an official tournament"
        )
    return row


def check_freeze_chronology(
    freeze: ProtocolFreeze,
    *,
    pilot_created_at: datetime,
    tournament_created_at: datetime,
) -> None:
    """ADR-0012: only work created after the recorded freeze counts as official."""
    frozen_at = _as_utc(freeze.frozen_at)
    if _as_utc(pilot_created_at) < frozen_at:
        raise AdmissionRefused(
            f"the sizing pilot predates the recorded freeze of {freeze.tag!r} "
            f"({freeze.commit_sha[:12]}…): freeze chronology violated"
        )
    if _as_utc(tournament_created_at) < frozen_at:
        raise AdmissionRefused(
            f"the tournament predates the recorded freeze of {freeze.tag!r} "
            f"({freeze.commit_sha[:12]}…): freeze chronology violated"
        )


__all__ = [
    "check_freeze_chronology",
    "record_freeze",
    "require_official_freeze",
    "resolve_tag_commit",
]
