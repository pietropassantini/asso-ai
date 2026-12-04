"""Backup, verification and restore of an Arena installation (P13, ADR-0015).

A bundle is a directory::

    asso-backup-<UTC>/
      manifest.json      versions, parts, sizes, SHA-256
      SHA256SUMS         `sha256sum -c` compatible
      database.dump      pg_dump custom format   (PostgreSQL)
      database.sqlite    sqlite3 online backup   (local/dev databases)
      storage.tar.gz     arena storage: per-edition ledgers and holdout keys
      workspaces.tar.gz  learner workspaces (optional)

The bundle contains the **holdout keys**, which are secrets: the directory is
created ``0700`` and every file ``0600``; keep bundles off shared media.
Restore refuses a bundle whose checksums do not match, never overwrites a
non-empty target without ``--force``, and extracts archives with the same
hostile-member rules as the ``.asso`` reader (no absolute paths, ``..``,
links or devices). Passwords reach ``pg_dump``/``pg_restore`` through the
``PGPASSWORD`` environment variable, never on the command line.

CLI::

    python -m infra.tools.backup create  --database-url URL --storage-dir D --out DIR
    python -m infra.tools.backup verify  BUNDLE
    python -m infra.tools.backup restore BUNDLE --database-url URL --storage-dir D
    python -m infra.tools.backup drill   BUNDLE
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit

BACKUP_FORMAT = "asso-backup-0.1.0"
MAX_RESTORE_BYTES = 8 * 1024**3
"""Decompressed-size cap of one archive (zip-bomb guard)."""

Runner = Callable[[Sequence[str], Mapping[str, str]], str]
"""Runs a command, returns its stdout; raises :class:`BackupError` on failure."""


class BackupError(Exception):
    """A backup, verify or restore step failed closed."""


# --- helpers ---------------------------------------------------------------


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _private_file(path: Path) -> None:
    with contextlib.suppress(OSError):
        path.chmod(0o600)


def _default_runner(args: Sequence[str], env: Mapping[str, str]) -> str:
    try:
        done = subprocess.run(
            list(args), check=True, env={**os.environ, **env}, capture_output=True
        )
        return done.stdout.decode("utf-8", "replace")
    except FileNotFoundError as exc:
        raise BackupError(f"{args[0]} not found: install the PostgreSQL client tools") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", "replace").strip()[:500]
        raise BackupError(f"{args[0]} failed (exit {exc.returncode}): {detail}") from exc


def database_kind(url: str) -> str:
    scheme = urlsplit(url).scheme.split("+")[0]
    if scheme in ("postgresql", "postgres"):
        return "postgresql"
    if scheme == "sqlite":
        return "sqlite"
    raise BackupError(f"unsupported database URL scheme {scheme!r}")


def pg_environment(url: str) -> dict[str, str]:
    """libpq environment for ``url``: the password never appears in argv."""
    parts = urlsplit(url)
    env = {"PGDATABASE": parts.path.lstrip("/")}
    if parts.hostname:
        env["PGHOST"] = parts.hostname
    if parts.port:
        env["PGPORT"] = str(parts.port)
    if parts.username:
        env["PGUSER"] = unquote(parts.username)
    if parts.password:
        env["PGPASSWORD"] = unquote(parts.password)
    if not env["PGDATABASE"]:
        raise BackupError("the database URL has no database name")
    return env


def sqlite_path(url: str) -> Path:
    """File of a SQLAlchemy SQLite URL: ``///rel.db`` is relative, ``////abs.db`` absolute."""
    path = unquote(urlsplit(url).path)[1:]
    if not path or path == ":memory:":
        raise BackupError("an in-memory SQLite database cannot be backed up")
    return Path(path)


# --- archives --------------------------------------------------------------


def pack_directory(source: Path, target: Path) -> int:
    """tar.gz of regular files and directories; symlinks are refused, not followed."""
    count = 0
    with tarfile.open(target, "w:gz") as archive:
        for path in sorted(source.rglob("*")):
            if path.is_symlink():
                raise BackupError(f"refusing to archive the symlink {path}")
            if path.name.endswith(".lock"):
                # A ledger lock means an official run is active (or crashed): the
                # archive would not be a consistent recovery point. Quiesce first.
                raise BackupError(
                    f"{path} exists: an official run holds or abandoned the ledger lock; "
                    "stop the runner (and remove a stale lock after checking) before a backup"
                )
            if path.is_dir() or path.is_file():
                archive.add(path, arcname=path.relative_to(source).as_posix(), recursive=False)
                count += 1
    return count


def check_archive(archive_path: Path) -> int:
    """Validate every member of a tar.gz without extracting; returns the file count."""
    total = 0
    files = 0
    with tarfile.open(archive_path, "r:gz") as archive:
        for member in archive.getmembers():
            name = member.name
            if name.startswith(("/", "\\")) or ".." in Path(name).parts or ":" in name:
                raise BackupError(f"unsafe archive member name {name!r}")
            if not (member.isfile() or member.isdir()):
                raise BackupError(f"archive member {name!r} is not a regular file or directory")
            total += member.size
            files += int(member.isfile())
            if total > MAX_RESTORE_BYTES:
                raise BackupError("archive exceeds the restore size limit")
    return files


def safe_extract(archive_path: Path, destination: Path) -> int:
    """Extract ``archive_path`` into ``destination`` or raise, extracting nothing hostile."""
    check_archive(archive_path)
    root = destination.resolve()
    count = 0
    with tarfile.open(archive_path, "r:gz") as archive:
        members = archive.getmembers()
        for member in members:
            if not (root / member.name).resolve().is_relative_to(root):
                raise BackupError(f"archive member {member.name!r} escapes the target")
        for member in members:
            target = root / member.name
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                raise BackupError(f"cannot read member {member.name!r}")
            with source, target.open("wb") as out:
                shutil.copyfileobj(source, out)
            _private_file(target)
            count += 1
    return count


# --- create ----------------------------------------------------------------


def create_backup(
    *,
    database_url: str,
    storage_dir: Path,
    out_dir: Path,
    workspaces_dir: Path | None = None,
    runner: Runner = _default_runner,
    now: datetime | None = None,
) -> Path:
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    bundle = out_dir / f"asso-backup-{stamp}"
    if bundle.exists():
        raise BackupError(f"{bundle} already exists")
    kind = database_kind(database_url)
    if not storage_dir.is_dir():
        raise BackupError(f"storage directory {storage_dir} does not exist")
    for lock in sorted(storage_dir.rglob("*.lock")):
        raise BackupError(
            f"{lock} exists: an official run holds or abandoned the ledger lock; "
            "stop the runner (and remove a stale lock after checking) before a backup"
        )
    bundle.mkdir(parents=True, mode=0o700)
    try:
        return _write_bundle(bundle, kind, database_url, storage_dir, workspaces_dir, runner, now)
    except BaseException:
        shutil.rmtree(bundle, ignore_errors=True)  # never leave a bundle that looks usable
        raise


def _write_bundle(
    bundle: Path,
    kind: str,
    database_url: str,
    storage_dir: Path,
    workspaces_dir: Path | None,
    runner: Runner,
    now: datetime | None,
) -> Path:
    parts: dict[str, dict[str, object]] = {}

    def clock() -> str:
        return (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")

    if kind == "postgresql":
        dump = bundle / "database.dump"
        runner(
            ["pg_dump", "--format=custom", "--no-owner", "--file", str(dump)],
            pg_environment(database_url),
        )
        parts["database"] = {
            "file": dump.name,
            "kind": "pg_dump-custom",
            "taken_utc": clock(),
        }
    else:
        dump = bundle / "database.sqlite"
        source = sqlite3.connect(
            f"{sqlite_path(database_url).resolve().as_uri()}?mode=ro", uri=True
        )
        target = sqlite3.connect(dump)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        parts["database"] = {"file": dump.name, "kind": "sqlite", "taken_utc": clock()}

    storage = bundle / "storage.tar.gz"
    parts["storage"] = {
        "file": storage.name,
        "files": pack_directory(storage_dir, storage),
        "taken_utc": clock(),
    }
    if workspaces_dir is not None and workspaces_dir.is_dir():
        archive = bundle / "workspaces.tar.gz"
        parts["workspaces"] = {
            "file": archive.name,
            "files": pack_directory(workspaces_dir, archive),
            "taken_utc": clock(),
        }

    for entry in parts.values():
        path = bundle / str(entry["file"])
        entry["sha256"] = sha256_file(path)
        entry["bytes"] = path.stat().st_size
        _private_file(path)
    manifest = {
        "format": BACKUP_FORMAT,
        "created_utc": clock(),
        "database_kind": kind,
        "recovery_point": (
            "not atomic: the database is dumped, then the file systems are archived "
            "(taken_utc per part); consistent only with the runner stopped"
        ),
        "contains_secrets": ["holdout keys (storage.tar.gz)"],
        "parts": parts,
    }
    manifest_path = bundle / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", "utf-8")
    sums = "".join(f"{e['sha256']}  {e['file']}\n" for e in parts.values())
    (bundle / "SHA256SUMS").write_text(sums, encoding="utf-8", newline="\n")
    _private_file(manifest_path)
    _private_file(bundle / "SHA256SUMS")
    return bundle


# --- verify / restore ------------------------------------------------------


def load_manifest(bundle: Path) -> dict[str, object]:
    try:
        manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BackupError(f"{bundle} has no readable manifest.json") from exc
    if manifest.get("format") != BACKUP_FORMAT:
        raise BackupError(f"unsupported backup format {manifest.get('format')!r}")
    return dict(manifest)


def verify_backup(bundle: Path) -> dict[str, object]:
    """Recompute every part hash; raise on any mismatch or unlisted file."""
    manifest = load_manifest(bundle)
    parts = manifest["parts"]
    assert isinstance(parts, dict)
    for name, entry in parts.items():
        path = bundle / str(entry["file"])
        if Path(str(entry["file"])).name != entry["file"]:
            raise BackupError(f"part {name} names a path, not a file")
        if not path.is_file():
            raise BackupError(f"part {name} is missing ({entry['file']})")
        if sha256_file(path) != entry["sha256"]:
            raise BackupError(f"checksum mismatch for {entry['file']}")
    known = {str(e["file"]) for e in parts.values()} | {"manifest.json", "SHA256SUMS"}
    extra = sorted(p.name for p in bundle.iterdir() if p.name not in known)
    if extra:
        raise BackupError(f"unexpected files in the bundle: {extra}")
    return manifest


def _require_empty(path: Path, force: bool, what: str) -> None:
    if path.exists() and any(path.iterdir()) and not force:
        raise BackupError(f"{what} {path} is not empty: pass --force to overwrite")


def _pg_has_user_tables(database_url: str, runner: Runner) -> bool:
    out = runner(
        [
            "psql",
            "--no-psqlrc",
            "-tA",
            "-c",
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema NOT IN ('pg_catalog', 'information_schema')",
        ],
        pg_environment(database_url),
    )
    try:
        return int(out.strip() or "0") > 0
    except ValueError as exc:
        raise BackupError(f"cannot read the target database state: {out.strip()[:80]!r}") from exc


def restore_backup(
    bundle: Path,
    *,
    database_url: str,
    storage_dir: Path,
    workspaces_dir: Path | None = None,
    force: bool = False,
    runner: Runner = _default_runner,
) -> dict[str, object]:
    """Restore a bundle. Every check runs before the first change to any target.

    Order: bundle checksums, archive member validation (both archives), file-system
    targets, database target; only then the database restore (one transaction)
    and the extraction. Without ``force`` any existing content refuses the restore.
    """
    manifest = verify_backup(bundle)
    parts = manifest["parts"]
    assert isinstance(parts, dict)
    kind = database_kind(database_url)
    if kind != manifest["database_kind"]:
        raise BackupError(f"bundle holds a {manifest['database_kind']} dump, target is {kind}")
    with_workspaces = workspaces_dir is not None and "workspaces" in parts
    check_archive(bundle / "storage.tar.gz")
    if with_workspaces:
        check_archive(bundle / "workspaces.tar.gz")
    _require_empty(storage_dir, force, "storage directory")
    if with_workspaces and workspaces_dir is not None:
        _require_empty(workspaces_dir, force, "workspaces directory")
    if kind == "postgresql":
        if not force and _pg_has_user_tables(database_url, runner):
            raise BackupError("the target database is not empty: pass --force to overwrite it")
    else:
        target = sqlite_path(database_url)
        if target.exists() and not force:
            raise BackupError(f"database {target} exists: pass --force to overwrite")

    if kind == "postgresql":
        command = ["pg_restore", "--single-transaction", "--no-owner"]
        if force:
            command += ["--clean", "--if-exists"]
        env = pg_environment(database_url)
        runner([*command, "--dbname", env["PGDATABASE"], str(bundle / "database.dump")], env)
    else:
        target = sqlite_path(database_url)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(bundle / "database.sqlite", target)

    storage_dir.mkdir(parents=True, exist_ok=True)
    storage_count = safe_extract(bundle / "storage.tar.gz", storage_dir)
    restored: dict[str, object] = {"storage_files": storage_count}
    if with_workspaces and workspaces_dir is not None:
        workspaces_dir.mkdir(parents=True, exist_ok=True)
        restored["workspace_files"] = safe_extract(bundle / "workspaces.tar.gz", workspaces_dir)
    return restored


def drill(bundle: Path) -> dict[str, object]:
    """Restore into a scratch directory and check the restored data is usable.

    Verifies the bundle, restores storage into a temp directory, re-verifies
    every per-edition holdout ledger hash chain (a corrupt ledger blocks
    official runs) and, for SQLite bundles, runs ``PRAGMA integrity_check``
    and counts rows. A PostgreSQL dump is checked with ``pg_restore --list``
    when the client tools are present; the full database round trip is the
    operator drill described in ``docs/install-cpu.md``.
    """
    from asso.bench.ledger import HoldoutLedger  # lazy: needs the asso package

    manifest = verify_backup(bundle)
    report: dict[str, object] = {"bundle": bundle.name, "database_kind": manifest["database_kind"]}
    with tempfile.TemporaryDirectory(prefix="asso-drill-") as scratch_name:
        scratch = Path(scratch_name)
        safe_extract(bundle / "storage.tar.gz", scratch / "storage")
        ledgers = sorted((scratch / "storage").rglob("holdout-ledger.jsonl"))
        heads = {}
        for ledger_path in ledgers:
            ledger = HoldoutLedger(ledger_path)  # chain verified on load
            heads[ledger_path.parent.name] = {"entries": len(ledger.entries), "head": ledger.head}
        report["ledgers"] = heads
        keys = sorted((scratch / "storage").rglob("holdout.key"))
        report["holdout_keys"] = len(keys)
        if manifest["database_kind"] == "sqlite":
            copy = scratch / "database.sqlite"
            shutil.copyfile(bundle / "database.sqlite", copy)
            connection = sqlite3.connect(copy)
            try:
                integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
                if integrity != "ok":
                    raise BackupError(f"restored database failed integrity_check: {integrity}")
                tables = [
                    row[0]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                    )
                ]
                report["tables"] = {
                    name: connection.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
                    for name in tables
                }
            finally:
                connection.close()
        else:
            _default_runner(["pg_restore", "--list", str(bundle / "database.dump")], {})
            report["pg_restore_list"] = "ok"
    report["ok"] = True
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="backup")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create")
    create.add_argument("--database-url", default=os.environ.get("BACKUP_DATABASE_URL"))
    create.add_argument("--storage-dir", type=Path, required=True)
    create.add_argument("--workspaces-dir", type=Path)
    create.add_argument("--out", type=Path, required=True)
    for name in ("verify", "drill"):
        sub.add_parser(name).add_argument("bundle", type=Path)
    restore = sub.add_parser("restore")
    restore.add_argument("bundle", type=Path)
    restore.add_argument("--database-url", default=os.environ.get("BACKUP_DATABASE_URL"))
    restore.add_argument("--storage-dir", type=Path, required=True)
    restore.add_argument("--workspaces-dir", type=Path)
    restore.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "create":
            if not args.database_url:
                raise BackupError("--database-url or BACKUP_DATABASE_URL is required")
            args.out.mkdir(parents=True, exist_ok=True)
            bundle = create_backup(
                database_url=args.database_url,
                storage_dir=args.storage_dir,
                out_dir=args.out,
                workspaces_dir=args.workspaces_dir,
            )
            print(bundle)
        elif args.command == "verify":
            print(json.dumps(verify_backup(args.bundle), indent=2, sort_keys=True))
        elif args.command == "drill":
            print(json.dumps(drill(args.bundle), indent=2, sort_keys=True))
        else:
            if not args.database_url:
                raise BackupError("--database-url or BACKUP_DATABASE_URL is required")
            print(
                json.dumps(
                    restore_backup(
                        args.bundle,
                        database_url=args.database_url,
                        storage_dir=args.storage_dir,
                        workspaces_dir=args.workspaces_dir,
                        force=args.force,
                    )
                )
            )
    except BackupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
