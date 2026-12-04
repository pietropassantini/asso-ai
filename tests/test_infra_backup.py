"""P13 — backup, verify, restore drill; hostile archives; password hygiene."""

from __future__ import annotations

import io
import json
import os
import sqlite3
import tarfile
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest

from asso.bench import (
    OFFICIAL_PROTOCOL,
    BenchPlan,
    HoldoutLedger,
    baseline_entrant,
    generate_key,
    holdout_commitment,
)
from infra.tools import backup
from infra.tools.backup import (
    BackupError,
    create_backup,
    drill,
    pg_environment,
    restore_backup,
    safe_extract,
    verify_backup,
)

NOW = datetime(2027, 1, 15, 3, 0, 0, tzinfo=UTC)


def _make_installation(root: Path) -> tuple[str, Path]:
    db = root / "arena.db"
    connection = sqlite3.connect(db)
    connection.execute("CREATE TABLE entrants (id TEXT PRIMARY KEY, label TEXT)")
    connection.executemany("INSERT INTO entrants VALUES (?, ?)", [("e1", "ada"), ("e2", "alan")])
    connection.commit()
    connection.close()
    storage = root / "storage"
    edition = storage / "editions" / "ed1"
    edition.mkdir(parents=True)
    (edition / "holdout.key").write_bytes(generate_key())
    key = (edition / "holdout.key").read_bytes()
    ledger = HoldoutLedger(edition / "holdout-ledger.jsonl")
    ledger.freeze_plan(
        BenchPlan(
            protocol_digest=OFFICIAL_PROTOCOL.digest(),
            mode="clone",
            distributions=1,
            holdout_commitment=holdout_commitment(key),
            entrants=tuple((n, baseline_entrant(n).sha256) for n in ("greedy", "random")),
            sizing_reference="a" * 64,
        )
    )
    return f"sqlite+aiosqlite:///{db.as_posix()}", storage


def test_roundtrip_restores_database_storage_and_workspaces(tmp_path: Path) -> None:
    url, storage = _make_installation(tmp_path)
    workspaces = tmp_path / "workspaces"
    (workspaces / "ada").mkdir(parents=True)
    (workspaces / "ada" / "notes.md").write_text("journal", encoding="utf-8")

    bundle = create_backup(
        database_url=url,
        storage_dir=storage,
        out_dir=tmp_path / "backups",
        workspaces_dir=workspaces,
        now=NOW,
    )
    assert bundle.name == "asso-backup-20270115T030000Z"
    assert verify_backup(bundle)["format"] == backup.BACKUP_FORMAT

    new_db = tmp_path / "restored" / "arena.db"
    restored = restore_backup(
        bundle,
        database_url=f"sqlite+aiosqlite:///{new_db.as_posix()}",
        storage_dir=tmp_path / "restored" / "storage",
        workspaces_dir=tmp_path / "restored" / "workspaces",
    )
    assert restored["storage_files"] == 2  # key + ledger
    assert sqlite3.connect(new_db).execute("SELECT COUNT(*) FROM entrants").fetchone() == (2,)
    assert (tmp_path / "restored" / "workspaces" / "ada" / "notes.md").read_text() == "journal"
    original = (storage / "editions" / "ed1" / "holdout-ledger.jsonl").read_bytes()
    copied = tmp_path / "restored" / "storage" / "editions" / "ed1" / "holdout-ledger.jsonl"
    assert copied.read_bytes() == original


def test_drill_reverifies_ledger_chain_keys_and_database(tmp_path: Path) -> None:
    url, storage = _make_installation(tmp_path)
    bundle = create_backup(database_url=url, storage_dir=storage, out_dir=tmp_path / "b", now=NOW)
    report = drill(bundle)
    assert report["ok"] is True
    assert report["holdout_keys"] == 1
    assert report["ledgers"]["ed1"]["entries"] == 1  # type: ignore[index]
    assert report["tables"] == {"entrants": 2}


def test_drill_refuses_a_tampered_ledger(tmp_path: Path) -> None:
    """Negative: a corrupt hash chain must fail the drill, not be restored quietly."""
    url, storage = _make_installation(tmp_path)
    ledger = storage / "editions" / "ed1" / "holdout-ledger.jsonl"
    entry = json.loads(ledger.read_text(encoding="utf-8").splitlines()[0])
    entry["payload"] = {"tampered": True}
    ledger.write_text(json.dumps(entry) + "\n", encoding="utf-8")
    bundle = create_backup(database_url=url, storage_dir=storage, out_dir=tmp_path / "b", now=NOW)
    with pytest.raises(Exception, match="chain broken"):
        drill(bundle)


def test_verify_detects_tampering_missing_and_extra_files(tmp_path: Path) -> None:
    url, storage = _make_installation(tmp_path)
    bundle = create_backup(database_url=url, storage_dir=storage, out_dir=tmp_path / "b", now=NOW)
    (bundle / "storage.tar.gz").write_bytes((bundle / "storage.tar.gz").read_bytes() + b"x")
    with pytest.raises(BackupError, match="checksum mismatch"):
        verify_backup(bundle)
    (bundle / "storage.tar.gz").unlink()
    with pytest.raises(BackupError, match="missing"):
        verify_backup(bundle)


def test_extra_file_in_bundle_is_refused(tmp_path: Path) -> None:
    url, storage = _make_installation(tmp_path)
    bundle = create_backup(database_url=url, storage_dir=storage, out_dir=tmp_path / "b", now=NOW)
    (bundle / "surprise.sh").write_text("rm -rf /", encoding="utf-8")
    with pytest.raises(BackupError, match="unexpected files"):
        verify_backup(bundle)


def test_manifest_part_cannot_point_outside_the_bundle(tmp_path: Path) -> None:
    url, storage = _make_installation(tmp_path)
    bundle = create_backup(database_url=url, storage_dir=storage, out_dir=tmp_path / "b", now=NOW)
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    manifest["parts"]["storage"]["file"] = "../storage.tar.gz"
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(BackupError):
        verify_backup(bundle)


def test_restore_refuses_non_empty_targets_without_force(tmp_path: Path) -> None:
    url, storage = _make_installation(tmp_path)
    bundle = create_backup(database_url=url, storage_dir=storage, out_dir=tmp_path / "b", now=NOW)
    with pytest.raises(BackupError, match="not empty"):
        restore_backup(bundle, database_url=url, storage_dir=storage)
    with pytest.raises(BackupError, match="exists"):
        restore_backup(bundle, database_url=url, storage_dir=tmp_path / "fresh")
    restore_backup(bundle, database_url=url, storage_dir=storage, force=True)


def test_restore_refuses_a_database_kind_mismatch(tmp_path: Path) -> None:
    url, storage = _make_installation(tmp_path)
    bundle = create_backup(database_url=url, storage_dir=storage, out_dir=tmp_path / "b", now=NOW)
    with pytest.raises(BackupError, match="sqlite dump, target is postgresql"):
        restore_backup(
            bundle,
            database_url="postgresql://u:p@h/db",
            storage_dir=tmp_path / "x",
            runner=lambda a, e: "0",
        )


def _tar(path: Path, build: Callable[[tarfile.TarFile], None]) -> None:
    with tarfile.open(path, "w:gz") as archive:
        build(archive)


def _file(name: str, data: bytes = b"x") -> tuple[tarfile.TarInfo, io.BytesIO]:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    return info, io.BytesIO(data)


@pytest.mark.parametrize("name", ["../evil", "/abs/evil", "a/../../evil", "C:/evil", "\\evil"])
def test_hostile_member_names_are_refused(tmp_path: Path, name: str) -> None:
    archive = tmp_path / "bad.tar.gz"
    _tar(archive, lambda t: t.addfile(*_file(name)))
    with pytest.raises(BackupError, match="unsafe"):
        safe_extract(archive, tmp_path / "out")
    assert not (tmp_path / "evil").exists()


@pytest.mark.parametrize(
    "kind", [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.CHRTYPE, tarfile.FIFOTYPE]
)
def test_links_and_devices_are_refused(tmp_path: Path, kind: bytes) -> None:
    archive = tmp_path / "bad.tar.gz"

    def build(t: tarfile.TarFile) -> None:
        info = tarfile.TarInfo("thing")
        info.type = kind
        info.linkname = "/etc/passwd"
        t.addfile(info)

    _tar(archive, build)
    with pytest.raises(BackupError, match="regular file"):
        safe_extract(archive, tmp_path / "out")


def test_bomb_guard_counts_declared_sizes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backup, "MAX_RESTORE_BYTES", 10)
    archive = tmp_path / "big.tar.gz"
    _tar(archive, lambda t: t.addfile(*_file("big", b"x" * 100)))
    with pytest.raises(BackupError, match="size limit"):
        safe_extract(archive, tmp_path / "out")


def test_symlink_in_storage_is_refused_at_backup_time(tmp_path: Path) -> None:
    url, storage = _make_installation(tmp_path)
    try:
        os.symlink(tmp_path / "arena.db", storage / "link")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this platform")
    with pytest.raises(BackupError, match="symlink"):
        create_backup(database_url=url, storage_dir=storage, out_dir=tmp_path / "b", now=NOW)


def test_postgres_commands_keep_the_password_out_of_argv(tmp_path: Path) -> None:
    calls: list[tuple[list[str], dict[str, str]]] = []

    def runner(args: Sequence[str], env: Mapping[str, str]) -> str:
        calls.append((list(args), dict(env)))
        if args[0] == "pg_dump":
            Path(args[args.index("--file") + 1]).write_bytes(b"PGDMP-fake")
        return "0\n"  # psql: the target database holds no user tables

    storage = tmp_path / "storage"
    storage.mkdir()
    (storage / "f").write_text("x", encoding="utf-8")
    url = "postgresql+asyncpg://asso:s3cr%40t@db:5432/asso_arena"
    bundle = create_backup(
        database_url=url, storage_dir=storage, out_dir=tmp_path / "b", runner=runner, now=NOW
    )
    restore_backup(bundle, database_url=url, storage_dir=tmp_path / "r", runner=runner)

    assert [call[0][0] for call in calls] == ["pg_dump", "psql", "pg_restore"]
    for args, env in calls:
        assert not any("s3cr" in part for part in args), "password leaked into argv"
        assert env["PGPASSWORD"] == "s3cr@t"
        assert env["PGHOST"] == "db" and env["PGUSER"] == "asso"
        assert env["PGDATABASE"] == "asso_arena"
    restore = calls[2][0]
    assert "--single-transaction" in restore, "a failed restore must roll back, not half-apply"
    assert "--clean" not in restore, "an empty target needs no destructive clean"
    assert (bundle / "database.dump").read_bytes() == b"PGDMP-fake"


def test_failing_pg_dump_leaves_no_complete_bundle_claim(tmp_path: Path) -> None:
    def runner(args: Sequence[str], env: Mapping[str, str]) -> str:
        raise BackupError("pg_dump failed (exit 1): connection refused")

    storage = tmp_path / "storage"
    storage.mkdir()
    with pytest.raises(BackupError, match="connection refused"):
        create_backup(
            database_url="postgresql://u:p@h/db",
            storage_dir=storage,
            out_dir=tmp_path / "b",
            runner=runner,
        )
    assert not list((tmp_path / "b").glob("*/manifest.json"))


def test_unsupported_and_in_memory_urls_are_refused(tmp_path: Path) -> None:
    storage = tmp_path / "s"
    storage.mkdir()
    with pytest.raises(BackupError, match="unsupported"):
        create_backup(database_url="mysql://x/y", storage_dir=storage, out_dir=tmp_path / "b")
    with pytest.raises(BackupError, match="in-memory"):
        create_backup(
            database_url="sqlite+aiosqlite:///:memory:", storage_dir=storage, out_dir=tmp_path / "c"
        )
    with pytest.raises(BackupError, match="no database name"):
        pg_environment("postgresql://u:p@h/")


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_bundle_is_private(tmp_path: Path) -> None:
    url, storage = _make_installation(tmp_path)
    bundle = create_backup(database_url=url, storage_dir=storage, out_dir=tmp_path / "b", now=NOW)
    assert bundle.stat().st_mode & 0o077 == 0
    for item in bundle.iterdir():
        assert item.stat().st_mode & 0o077 == 0


def test_sqlite_url_forms() -> None:
    """Regression: `////abs.db` (POSIX absolute) broke the read-only URI on Linux CI."""
    from infra.tools.backup import sqlite_path

    assert sqlite_path("sqlite+aiosqlite:////tmp/a.db") == Path("/tmp/a.db")
    assert sqlite_path("sqlite+aiosqlite:///var/a.db") == Path("var/a.db")
    assert sqlite_path("sqlite+aiosqlite:///C:/x/a.db") == Path("C:/x/a.db")


class _FakePostgres:
    """Records commands; ``tables`` is what the target database already holds."""

    def __init__(self, tables: int) -> None:
        self.tables = tables
        self.commands: list[list[str]] = []

    def __call__(self, args: Sequence[str], env: Mapping[str, str]) -> str:
        self.commands.append(list(args))
        if args[0] == "pg_dump":
            Path(args[args.index("--file") + 1]).write_bytes(b"PGDMP-fake")
        if args[0] == "psql":
            return f"{self.tables}\n"
        return ""


def _pg_bundle(tmp_path: Path) -> tuple[Path, str]:
    storage = tmp_path / "storage"
    storage.mkdir()
    (storage / "f").write_text("x", encoding="utf-8")
    url = "postgresql://asso:pw@db:5432/asso_arena"
    return (
        create_backup(
            database_url=url,
            storage_dir=storage,
            out_dir=tmp_path / "b",
            runner=_FakePostgres(0),
            now=NOW,
        ),
        url,
    )


def test_restore_never_touches_a_populated_database_without_force(tmp_path: Path) -> None:
    """Regression (review B4): a fresh storage path used to bypass the confirmation."""
    bundle, url = _pg_bundle(tmp_path)
    existing = _FakePostgres(tables=12)
    with pytest.raises(BackupError, match="database is not empty"):
        restore_backup(bundle, database_url=url, storage_dir=tmp_path / "fresh", runner=existing)
    assert [c[0] for c in existing.commands] == ["psql"], "pg_restore must not have run"
    assert not (tmp_path / "fresh").exists()


def test_forced_restore_is_one_transaction_with_clean(tmp_path: Path) -> None:
    bundle, url = _pg_bundle(tmp_path)
    existing = _FakePostgres(tables=12)
    restore_backup(
        bundle, database_url=url, storage_dir=tmp_path / "fresh", force=True, runner=existing
    )
    restore = existing.commands[-1]
    assert restore[0] == "pg_restore"
    assert {"--single-transaction", "--clean", "--if-exists"} <= set(restore)
    assert [c[0] for c in existing.commands] == ["pg_restore"], "force skips the guard query"


def test_archives_are_validated_before_the_database_is_touched(tmp_path: Path) -> None:
    """Regression (review B4): a hostile storage archive must fail before pg_restore."""
    bundle, url = _pg_bundle(tmp_path)
    hostile = bundle / "storage.tar.gz"
    _tar(hostile, lambda t: t.addfile(*_file("../evil")))
    manifest_path = bundle / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["parts"]["storage"]["sha256"] = backup.sha256_file(hostile)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    fake = _FakePostgres(tables=0)
    with pytest.raises(BackupError, match="unsafe"):
        restore_backup(bundle, database_url=url, storage_dir=tmp_path / "fresh", runner=fake)
    assert fake.commands == [], "no command (not even the guard query) before validation"


def test_unreadable_guard_output_fails_closed(tmp_path: Path) -> None:
    bundle, url = _pg_bundle(tmp_path)
    with pytest.raises(BackupError, match="cannot read the target database state"):
        restore_backup(
            bundle,
            database_url=url,
            storage_dir=tmp_path / "fresh",
            runner=lambda a, e: "psql: error",
        )


def test_backup_refuses_while_an_official_run_holds_the_ledger_lock(tmp_path: Path) -> None:
    """The dump and the file-system archive are not one recovery point: quiesce first."""
    url, storage = _make_installation(tmp_path)
    lock = storage / "editions" / "ed1" / "holdout-ledger.jsonl.lock"
    lock.write_text("123\n", encoding="utf-8")
    with pytest.raises(BackupError, match="ledger lock"):
        create_backup(database_url=url, storage_dir=storage, out_dir=tmp_path / "b", now=NOW)
    assert not (tmp_path / "b").exists() or not list((tmp_path / "b").iterdir())
    lock.unlink()
    bundle = create_backup(database_url=url, storage_dir=storage, out_dir=tmp_path / "b", now=NOW)
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    assert "not atomic" in manifest["recovery_point"]
    assert {"taken_utc"} <= set(manifest["parts"]["database"])


def test_a_failed_dump_leaves_no_bundle_directory(tmp_path: Path) -> None:
    storage = tmp_path / "storage"
    storage.mkdir()

    def boom(args: Sequence[str], env: Mapping[str, str]) -> str:
        raise BackupError("pg_dump failed")

    with pytest.raises(BackupError):
        create_backup(
            database_url="postgresql://u:p@h/db",
            storage_dir=storage,
            out_dir=tmp_path / "b",
            runner=boom,
            now=NOW,
        )
    assert list((tmp_path / "b").iterdir()) == [] if (tmp_path / "b").exists() else True
