"""Standard-library deployment checks; run in the API image, never as an API route."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4


def ordinary_path(path: Path, *, exists: bool = True) -> Path:
    path = path.absolute()
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError("Database paths must not traverse symlinks")
    if exists and not path.is_file():
        raise ValueError("Expected an existing regular file")
    if not path.parent.is_dir():
        raise ValueError("Parent directory does not exist")
    return path


def file_hash(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def fsync_directory(path: Path) -> None:
    if os.name != "nt":
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def metadata(path: Path, expected_schema: int | None = None) -> dict:
    path = ordinary_path(path)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10)) as connection:
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed")
        if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("SQLite foreign key check failed")
        schema = connection.execute("PRAGMA user_version").fetchone()[0]
        if expected_schema is not None and schema != expected_schema:
            raise ValueError("SQLite schema does not match the target image")
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        ]
        counts = {
            name: connection.execute(
                'SELECT count(*) FROM "' + name.replace('"', '""') + '"'
            ).fetchone()[0]
            for name in tables
        }
    return {
        "schema": schema,
        "sha256": file_hash(path),
        "size": path.stat().st_size,
        "rows": counts,
    }


def backup(source: Path, target: Path) -> dict:
    source = ordinary_path(source)
    target = ordinary_path(target, exists=False)
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(descriptor)
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=10)) as src:
            with closing(sqlite3.connect(target, timeout=10)) as dst:
                src.backup(dst, pages=256, sleep=0.05)
                dst.execute("PRAGMA journal_mode=DELETE")
        result = metadata(target)
        with target.open("r+b") as file:
            os.fsync(file.fileno())
        fsync_directory(target.parent)
        return result
    except BaseException:
        # A failed snapshot is never a valid restore candidate.
        target.unlink(missing_ok=True)
        raise


def restore(database: Path, stream: BinaryIO, expected_schema: int, expected_sha: str) -> dict:
    database = ordinary_path(database, exists=False)
    if not re.fullmatch(r"[a-f0-9]{64}", expected_sha):
        raise ValueError("Invalid expected backup checksum")
    stage = database.with_name(".restore-" + uuid4().hex + ".sqlite3")
    try:
        descriptor = os.open(stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as target:
            while chunk := stream.read(1024 * 1024):
                target.write(chunk)
            target.flush()
            os.fsync(target.fileno())
        if file_hash(stage) != expected_sha:
            raise ValueError("Backup checksum mismatch; database was not changed")
        result = metadata(stage, expected_schema)
        # The Bash orchestrator must stop all volume writers before this call.
        if database.exists():
            ordinary_path(database)
            with closing(sqlite3.connect(database, timeout=10)) as current:
                if current.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] != 0:
                    raise ValueError("Database still has active readers/writers")
                current.execute("PRAGMA journal_mode=DELETE")
        for suffix in ("-wal", "-shm"):
            sidecar = database.with_name(database.name + suffix)
            ordinary_path(sidecar, exists=False)
            sidecar.unlink(missing_ok=True)
        # Old WAL is gone before replacing the main file, so it cannot replay
        # against the new snapshot after an interruption.
        os.replace(stage, database)
        fsync_directory(database.parent)
        return result
    finally:
        stage.unlink(missing_ok=True)


def check_config(configuration: dict, tag: str) -> dict:
    if configuration.get("name") != "fsm":
        raise ValueError("Compose project must be fsm")
    services = configuration["services"]
    if set(services) != {"api", "web"}:
        raise ValueError("Unexpected Compose service")
    for service, memory, cpu in (("api", 640 * 1024**2, 1.5), ("web", 128 * 1024**2, 0.5)):
        item = services[service]
        if item["image"] != f"fsm-{service}:{tag}" or item.get("build"):
            raise ValueError("Compose image tags must match the release")
        if int(item["mem_limit"]) != memory or float(item["cpus"]) != cpu:
            raise ValueError("Compose resource limits do not match the deployment plan")
        if item.get("user") != "10001:10001" or item.get("read_only") is not True:
            raise ValueError("Compose must use the non-root user and read-only root")
    if services["api"].get("ports"):
        raise ValueError("API must not publish host ports")
    if services["api"]["environment"]["DATABASE_PATH"] != "/data/fsm.sqlite3":
        raise ValueError("Unexpected database path")
    if configuration["volumes"]["fsm_data"]["name"] != "fsm_data":
        raise ValueError("Unexpected persistent volume")
    mounts = [item for item in services["api"]["volumes"] if item["target"] == "/data"]
    if len(mounts) != 1 or mounts[0].get("source") != "fsm_data":
        raise ValueError("API must mount the fixed SQLite volume")
    return {"configuration": "valid", "tag": tag}


def check_containers(containers: list[dict], expected_images: list[str]) -> dict:
    if len(containers) != 2:
        raise ValueError("Expected exactly two containers")
    for item, service, memory, cpu, image in zip(
        containers,
        ("api", "web"),
        (640 * 1024**2, 128 * 1024**2),
        (1500000000, 500000000),
        expected_images,
        strict=True,
    ):
        host = item["HostConfig"]
        if item["Image"] != image or item["State"]["Health"]["Status"] != "healthy":
            raise ValueError("Running image or health does not match the release")
        if item["Config"]["Labels"].get("com.docker.compose.project") != "fsm":
            raise ValueError("Unexpected running project")
        if item["Config"]["Labels"].get("com.docker.compose.service") != service:
            raise ValueError("Unexpected service order")
        if host["Memory"] != memory or host["NanoCpus"] != cpu:
            raise ValueError("Actual resource limits differ from the plan")
        if item["Config"]["User"] != "10001:10001" or not host["ReadonlyRootfs"]:
            raise ValueError("Actual runtime permissions differ from the plan")
        log = host["LogConfig"]
        if (
            log["Type"] != "json-file"
            or log["Config"].get("max-size") != "10m"
            or log["Config"].get("max-file") != "3"
        ):
            raise ValueError("Log rotation differs from the plan")
        if service == "api":
            if any((host.get("PortBindings") or {}).values()):
                raise ValueError("API publishes host ports")
            mounts = [mount for mount in item["Mounts"] if mount["Destination"] == "/data"]
            if len(mounts) != 1 or mounts[0].get("Name") != "fsm_data" or not mounts[0]["RW"]:
                raise ValueError("API has an unexpected persistent volume")
            command = item["Config"]["Cmd"]
            if "--reload" in command or command[command.index("--workers") + 1] != "1":
                raise ValueError("API must use one worker without reload")
    return {"containers": "healthy", "resources": "verified"}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "command", choices=["inspect", "backup", "restore", "remove", "config", "containers"]
    )
    parser.add_argument("arguments", nargs="*")
    options = parser.parse_args()
    args = options.arguments
    if options.command == "inspect":
        result = metadata(Path(args[0]), int(args[1]) if len(args) > 1 else None)
    elif options.command == "backup":
        result = backup(Path(args[0]), Path(args[1]))
    elif options.command == "restore":
        result = restore(Path(args[0]), sys.stdin.buffer, int(args[1]), args[2])
    elif options.command == "remove":
        path = ordinary_path(Path(args[0]))
        if path.parent != Path("/data") or not re.fullmatch(
            r"\.backup-[a-f0-9]+\.sqlite3", path.name
        ):
            raise ValueError("Only an exact temporary backup may be removed")
        path.unlink()
        result = {"removed": path.name}
    elif options.command == "config":
        result = check_config(json.load(sys.stdin), args[0])
    else:
        result = check_containers(json.load(sys.stdin), args)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, IndexError, OSError, sqlite3.Error) as exc:
        # Do not echo stdin/configuration, which can carry production secrets.
        print(f"Deployment check failed: {type(exc).__name__}", file=sys.stderr)
        raise SystemExit(1) from None
