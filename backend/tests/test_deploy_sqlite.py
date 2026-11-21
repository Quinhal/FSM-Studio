"""Real SQLite recovery checks; no Docker or remote host is used by these tests."""

import hashlib
import io
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from deploy.sqlite_admin import backup, metadata, ordinary_path, restore

from backend.app.db.repository import Repository


def contents(path: Path) -> list:
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute("SELECT value FROM samples ORDER BY value").fetchall()


def sample(path: Path, value: str, schema: int = 1) -> None:
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute("CREATE TABLE samples (value TEXT NOT NULL)")
            connection.execute("INSERT INTO samples VALUES (?)", (value,))
            connection.execute(f"PRAGMA user_version={schema}")


def test_backup_includes_committed_wal_data_and_is_standalone(tmp_path):
    source, snapshot = tmp_path / "source.sqlite3", tmp_path / "snapshot.sqlite3"
    with closing(sqlite3.connect(source)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA wal_autocheckpoint=0")
        connection.execute("CREATE TABLE samples (value TEXT NOT NULL)")
        connection.execute("PRAGMA user_version=1")
        connection.execute("INSERT INTO samples VALUES ('committed-in-wal')")
        connection.commit()
        assert source.with_name(source.name + "-wal").stat().st_size > 0
        result = backup(source, snapshot)
        assert result["schema"] == 1
        assert result["rows"] == {"samples": 1}
        assert contents(snapshot) == [("committed-in-wal",)]
        assert result["sha256"] == hashlib.sha256(snapshot.read_bytes()).hexdigest()
    assert not snapshot.with_name(snapshot.name + "-wal").exists()
    assert contents(snapshot) == [("committed-in-wal",)]


def test_backup_refuses_existing_target_and_never_creates_missing_source(tmp_path):
    source, target = tmp_path / "source.sqlite3", tmp_path / "backup.sqlite3"
    sample(source, "original")
    target.write_bytes(b"preserve-existing")
    with pytest.raises(FileExistsError):
        backup(source, target)
    assert target.read_bytes() == b"preserve-existing"
    with pytest.raises(ValueError, match="existing regular"):
        backup(tmp_path / "missing.sqlite3", tmp_path / "new.sqlite3")
    assert not (tmp_path / "missing.sqlite3").exists()


@pytest.mark.parametrize("failure", ["checksum", "schema", "corrupt"])
def test_invalid_restore_preserves_original_database(tmp_path, failure):
    source, database = tmp_path / "backup.sqlite3", tmp_path / "database.sqlite3"
    sample(source, "snapshot", schema=2 if failure == "schema" else 1)
    sample(database, "keep-current")
    before = database.read_bytes()
    payload = b"not-a-database" if failure == "corrupt" else source.read_bytes()
    checksum = "0" * 64 if failure == "checksum" else hashlib.sha256(payload).hexdigest()
    with pytest.raises((ValueError, sqlite3.DatabaseError)):
        restore(database, io.BytesIO(payload), 1, checksum)
    assert database.read_bytes() == before
    assert contents(database) == [("keep-current",)]
    assert list(tmp_path.glob(".restore-*.sqlite3")) == []


def test_restore_returns_exact_snapshot_after_checkpoint_and_replacement(tmp_path):
    source, database = tmp_path / "snapshot.sqlite3", tmp_path / "live.sqlite3"
    sample(source, "restored")
    sample(database, "later-write")
    payload = source.read_bytes()
    checksum = hashlib.sha256(payload).hexdigest()
    restored = restore(database, io.BytesIO(payload), 1, checksum)
    assert restored["sha256"] == checksum
    assert contents(database) == [("restored",)]
    assert database.read_bytes() == payload
    assert not database.with_name(database.name + "-wal").exists()
    assert not database.with_name(database.name + "-shm").exists()


def test_real_repository_backup_preserves_models_sessions_and_trace(tmp_path):
    source, snapshot, target = (
        tmp_path / name for name in ("fsm.sqlite3", "backup.sqlite3", "restored.sqlite3")
    )
    repository = Repository(source)
    repository.initialize()
    models = repository.list_models()
    traffic = next(item for item in models["items"] if item["seed_key"] == "traffic_light")
    repository.confirm_model(traffic["id"], traffic["latest_version_id"], True)
    trace = repository.create_simulation(traffic["latest_version_id"])
    # Add a committed session without exposing or depending on application secrets.
    with closing(sqlite3.connect(source)) as connection:
        with connection:
            connection.execute("INSERT INTO sessions VALUES ('test-hash', 9999999999)")
    result = backup(source, snapshot)
    assert result["rows"]["models"] == 3
    assert result["rows"]["traces"] == 1
    assert result["rows"]["sessions"] == 1
    restore(target, io.BytesIO(snapshot.read_bytes()), 1, result["sha256"])
    assert Repository(target).get_trace(trace["trace_id"]) == trace
    assert Repository(target).list_models() == repository.list_models()


def test_metadata_rejects_foreign_key_violation(tmp_path):
    database = tmp_path / "invalid.sqlite3"
    with closing(sqlite3.connect(database)) as connection:
        with connection:
            connection.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
            connection.execute("CREATE TABLE child (parent_id REFERENCES parent(id))")
            connection.execute("INSERT INTO child VALUES (99)")
    with pytest.raises(ValueError, match="foreign key"):
        metadata(database)


def test_path_guard_rejects_linked_file_or_parent_without_following_it(tmp_path, monkeypatch):
    path = tmp_path / "fsm.sqlite3"
    sample(path, "safe")
    original = Path.is_symlink
    for link in (path, tmp_path):
        monkeypatch.setattr(
            Path,
            "is_symlink",
            lambda candidate, link=link: candidate == link or original(candidate),
        )
        with pytest.raises(ValueError, match="symlinks"):
            ordinary_path(path)
