"""SQLite snapshots and short atomic writes; safe for calls from worker threads."""

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from backend.app.core.errors import AppError
from backend.app.db.seed import demo_models
from backend.app.domain.fsm import validate_fsm
from backend.app.schemas.fsm import FSMDocument

SCHEMA_VERSION = 1
MAX_DOCUMENT_BYTES = 64 * 1024
MAX_TRACE_BYTES = 1024 * 1024
TRACE_NODE_OVERHEAD = 256
MIGRATION_1 = (
    """CREATE TABLE models (
        id TEXT PRIMARY KEY, seed_key TEXT UNIQUE, latest_version_id TEXT,
        created_at TEXT NOT NULL)""",
    """CREATE TABLE model_versions (
        id TEXT PRIMARY KEY, model_id TEXT NOT NULL REFERENCES models(id),
        version INTEGER NOT NULL, document TEXT NOT NULL, warnings TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('pending', 'confirmed')),
        created_at TEXT NOT NULL, confirmed_at TEXT, UNIQUE(model_id, version))""",
    """CREATE TABLE traces (
        id TEXT PRIMARY KEY, model_version_id TEXT NOT NULL REFERENCES model_versions(id),
        version INTEGER NOT NULL DEFAULT 0, current_node_id TEXT REFERENCES trace_nodes(id),
        current_state TEXT NOT NULL, created_at TEXT NOT NULL)""",
    """CREATE TABLE trace_nodes (
        id TEXT PRIMARY KEY, trace_id TEXT NOT NULL REFERENCES traces(id),
        parent_id TEXT REFERENCES trace_nodes(id), step INTEGER NOT NULL,
        source TEXT NOT NULL, event TEXT NOT NULL, target TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('ACCEPTED', 'REJECTED')))""",
    "CREATE INDEX trace_nodes_trace ON trace_nodes(trace_id)",
    """CREATE TABLE sessions (
        token_hash TEXT PRIMARY KEY, expires_at REAL NOT NULL)""",
    "CREATE INDEX sessions_expiry ON sessions(expires_at)",
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        raise AppError(504, "request_timeout", "请求总期限已到，模型未保存。")


class Repository:
    def __init__(self, path: Path | str, max_trace_steps: int = 500):
        if str(path) == ":memory:":
            raise ValueError("Repository requires a file for independent connection snapshots")
        if max_trace_steps < 1:
            raise ValueError("max_trace_steps must be positive")
        self.path = Path(path)
        self.max_trace_steps = max_trace_steps

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=1.0, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 1000")
            yield connection
        except sqlite3.OperationalError as exc:
            if "locked" in str(exc).lower() or "busy" in str(exc).lower():
                raise AppError(503, "database_busy", "数据库繁忙，请稍后重试。") from exc
            raise
        finally:
            connection.close()

    @contextmanager
    def _transaction(
        self, *, write: bool = False, deadline: float | None = None
    ) -> Iterator[sqlite3.Connection]:
        _check_deadline(deadline)
        with self._connection() as connection:
            if deadline is not None:
                remaining_ms = max(1, min(1000, int((deadline - time.monotonic()) * 1000)))
                connection.execute(f"PRAGMA busy_timeout = {remaining_ms}")
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                _check_deadline(deadline)
                yield connection
                _check_deadline(deadline)
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
        with self._transaction(write=True) as connection:
            current = connection.execute("PRAGMA user_version").fetchone()[0]
            if current > SCHEMA_VERSION:
                raise AppError(503, "schema_version", "数据库版本高于当前程序，请检查部署版本。")
            if current == 0:
                for statement in MIGRATION_1:
                    connection.execute(statement)
                connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            for seed_key, document in demo_models().items():
                if (
                    connection.execute(
                        "SELECT 1 FROM models WHERE seed_key = ?", (seed_key,)
                    ).fetchone()
                    is None
                ):
                    self._insert_model(connection, document, seed_key)

    @staticmethod
    def _validated(document: FSMDocument) -> tuple[FSMDocument, list[dict]]:
        result = validate_fsm(document)
        if not result.can_confirm or result.model is None:
            raise AppError(422, "invalid_model", "模型未通过静态校验。", result.model_dump())
        if len(result.model.model_dump_json().encode("utf-8")) > MAX_DOCUMENT_BYTES:
            raise AppError(422, "model_too_large", "模型文档超过 64 KiB，请简化规则。")
        return result.model, [item.model_dump() for item in result.warnings]

    def _insert_version(
        self, connection: sqlite3.Connection, model_id: str, number: int, document: FSMDocument
    ) -> str:
        document, warnings = self._validated(document)
        version_id = uuid4().hex
        connection.execute(
            """INSERT INTO model_versions
            (id, model_id, version, document, warnings, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?)""",
            (
                version_id,
                model_id,
                number,
                document.model_dump_json(),
                json.dumps(warnings, ensure_ascii=False),
                _now(),
            ),
        )
        connection.execute(
            "UPDATE models SET latest_version_id = ? WHERE id = ?", (version_id, model_id)
        )
        return version_id

    def _insert_model(
        self, connection: sqlite3.Connection, document: FSMDocument, seed_key: str | None = None
    ) -> str:
        model_id = uuid4().hex
        connection.execute(
            "INSERT INTO models (id, seed_key, created_at) VALUES (?, ?, ?)",
            (model_id, seed_key, _now()),
        )
        self._insert_version(connection, model_id, 1, document)
        return model_id

    @staticmethod
    def _version(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "model_id": row["model_id"],
            "version": row["version"],
            "document": json.loads(row["document"]),
            "warnings": json.loads(row["warnings"]),
            "status": row["status"],
            "created_at": row["created_at"],
            "confirmed_at": row["confirmed_at"],
        }

    @staticmethod
    def _find(connection: sqlite3.Connection, table: str, identifier: str) -> sqlite3.Row:
        # Table names are internal literals, never supplied by a request.
        if table not in {"models", "model_versions", "traces"}:
            raise ValueError("Unsupported internal table")
        row = connection.execute(f"SELECT * FROM {table} WHERE id = ?", (identifier,)).fetchone()
        if row is None:
            raise AppError(404, "not_found", "请求的模型、版本或轨迹不存在。")
        return row

    def _get_model(
        self,
        connection: sqlite3.Connection,
        model_id: str,
        version_limit: int = 20,
        version_offset: int = 0,
    ) -> dict:
        if not 1 <= version_limit <= 100 or not 0 <= version_offset <= 2**63 - 1:
            raise AppError(422, "invalid_pagination", "版本分页参数无效。")
        model = self._find(connection, "models", model_id)
        version_total = connection.execute(
            "SELECT count(*) FROM model_versions WHERE model_id = ?", (model_id,)
        ).fetchone()[0]
        versions = connection.execute(
            """SELECT * FROM model_versions WHERE model_id = ?
            ORDER BY version DESC LIMIT ? OFFSET ?""",
            (model_id, version_limit, version_offset),
        ).fetchall()
        return {
            "id": model["id"],
            "seed_key": model["seed_key"],
            "latest_version_id": model["latest_version_id"],
            "created_at": model["created_at"],
            "version_total": version_total,
            "versions": [self._version(row) for row in versions],
        }

    def list_models(self, limit: int = 50, offset: int = 0) -> dict:
        if not 1 <= limit <= 100 or not 0 <= offset <= 2**63 - 1:
            raise AppError(422, "invalid_pagination", "分页参数无效。")
        with self._transaction() as connection:
            total = connection.execute("SELECT count(*) FROM models").fetchone()[0]
            rows = connection.execute(
                """SELECT m.*, v.document, v.status, v.version FROM models m
                JOIN model_versions v ON v.id = m.latest_version_id
                ORDER BY m.created_at DESC, m.id LIMIT ? OFFSET ?""",
                (limit, offset),
            ).fetchall()
            items = [
                {
                    "id": row["id"],
                    "seed_key": row["seed_key"],
                    "latest_version_id": row["latest_version_id"],
                    "created_at": row["created_at"],
                    "scene_name": json.loads(row["document"])["scene_name"],
                    "status": row["status"],
                    "version": row["version"],
                }
                for row in rows
            ]
            return {"items": items, "total": total}

    def get_model(self, model_id: str, version_limit: int = 20, version_offset: int = 0) -> dict:
        with self._transaction() as connection:
            return self._get_model(connection, model_id, version_limit, version_offset)

    def get_version(self, version_id: str) -> dict:
        with self._transaction() as connection:
            return self._version(self._find(connection, "model_versions", version_id))

    def create_model(self, document: FSMDocument, *, deadline: float | None = None) -> dict:
        with self._transaction(write=True, deadline=deadline) as connection:
            return self._get_model(connection, self._insert_model(connection, document))

    def revise_model(
        self,
        model_id: str,
        base_version_id: str,
        document: FSMDocument,
        *,
        deadline: float | None = None,
    ) -> dict:
        with self._transaction(write=True, deadline=deadline) as connection:
            model = self._find(connection, "models", model_id)
            if model["latest_version_id"] != base_version_id:
                raise AppError(409, "version_conflict", "模型已修订，请读取最新版本后重试。")
            base = self._find(connection, "model_versions", base_version_id)
            self._insert_version(connection, model_id, base["version"] + 1, document)
            return self._get_model(connection, model_id)

    def restore_model(self, model_id: str, base_version_id: str, source_version_id: str) -> dict:
        with self._transaction(write=True) as connection:
            model = self._find(connection, "models", model_id)
            if model["latest_version_id"] != base_version_id:
                raise AppError(409, "version_conflict", "案例已更新，请查看最新版本后再回退。")
            base = self._find(connection, "model_versions", base_version_id)
            source = connection.execute(
                "SELECT version, document FROM model_versions WHERE model_id = ? AND id = ?",
                (model_id, source_version_id),
            ).fetchone()
            if source is None:
                raise AppError(404, "not_found", "此案例下没有找到该版本。")
            if source["version"] >= base["version"]:
                raise AppError(409, "not_historical", "请选择早于最新版本的历史版本。")
            document = FSMDocument.model_validate_json(source["document"])
            self._insert_version(connection, model_id, base["version"] + 1, document)
            return self._get_model(connection, model_id)

    def confirm_model(self, model_id: str, version_id: str, accept_defaults: bool) -> dict:
        with self._transaction(write=True) as connection:
            model = self._find(connection, "models", model_id)
            if model["latest_version_id"] != version_id:
                raise AppError(409, "version_conflict", "只能显式确认当前最新版本。")
            version = self._find(connection, "model_versions", version_id)
            document, _ = self._validated(FSMDocument.model_validate_json(version["document"]))
            if document.ambiguities and not accept_defaults:
                raise AppError(409, "ambiguities_pending", "请澄清剩余歧义或明确接受默认假设。")
            connection.execute(
                """UPDATE model_versions SET status = 'confirmed',
                confirmed_at = COALESCE(confirmed_at, ?) WHERE id = ?""",
                (_now(), version_id),
            )
            return self._get_model(connection, model_id)

    def delete_model(self, model_id: str, version_id: str) -> None:
        with self._transaction(write=True) as connection:
            model = self._find(connection, "models", model_id)
            if model["seed_key"] is not None:
                raise AppError(409, "classic_model_protected", "经典案例不能删除。")
            if model["latest_version_id"] != version_id:
                raise AppError(409, "version_conflict", "模型已修订，请核对最新版本后再删除。")

            # A trace points to its current node, and its nodes point back to it.
            # Check the foreign keys together at commit, including discarded branches.
            connection.execute("PRAGMA defer_foreign_keys = ON")
            connection.execute(
                """DELETE FROM trace_nodes WHERE trace_id IN (
                    SELECT t.id FROM traces t
                    JOIN model_versions v ON v.id = t.model_version_id
                    WHERE v.model_id = ?
                )""",
                (model_id,),
            )
            connection.execute(
                """DELETE FROM traces WHERE model_version_id IN (
                    SELECT id FROM model_versions WHERE model_id = ?
                )""",
                (model_id,),
            )
            connection.execute("DELETE FROM model_versions WHERE model_id = ?", (model_id,))
            connection.execute("DELETE FROM models WHERE id = ?", (model_id,))

    def create_simulation(self, model_version_id: str) -> dict:
        with self._transaction(write=True) as connection:
            version = self._find(connection, "model_versions", model_version_id)
            if version["status"] != "confirmed":
                raise AppError(409, "model_unconfirmed", "模型版本尚未人工确认。")
            document, _ = self._validated(FSMDocument.model_validate_json(version["document"]))
            trace_id = uuid4().hex
            connection.execute(
                """INSERT INTO traces (id, model_version_id, current_state, created_at)
                VALUES (?, ?, ?, ?)""",
                (trace_id, model_version_id, document.initial_state, _now()),
            )
            return self._get_trace(connection, trace_id)

    def _get_trace(self, connection: sqlite3.Connection, trace_id: str) -> dict:
        trace = self._find(connection, "traces", trace_id)
        logs = []
        visited: set[str] = set()
        node_id = trace["current_node_id"]
        while node_id is not None:
            node = connection.execute(
                "SELECT * FROM trace_nodes WHERE id = ? AND trace_id = ?", (node_id, trace_id)
            ).fetchone()
            if node is None or node_id in visited:
                raise AppError(500, "trace_integrity", "轨迹数据不完整。")
            visited.add(node_id)
            logs.append(
                {
                    "node_id": node["id"],
                    "step": node["step"],
                    "source": node["source"],
                    "event": node["event"],
                    "target": node["target"],
                    "status": node["status"],
                }
            )
            node_id = node["parent_id"]
        logs.reverse()
        return {
            "trace_id": trace["id"],
            "model_version_id": trace["model_version_id"],
            "version": trace["version"],
            "current_state": trace["current_state"],
            "trace_logs": logs,
        }

    def get_trace(self, trace_id: str) -> dict:
        with self._transaction() as connection:
            return self._get_trace(connection, trace_id)

    @staticmethod
    def _expected(trace: sqlite3.Row, expected_version: int) -> None:
        if trace["version"] != expected_version:
            raise AppError(409, "version_conflict", "轨迹版本冲突，请重新读取真实轨迹。")

    def step(self, trace_id: str, event_id: str, expected_version: int) -> dict:
        with self._transaction(write=True) as connection:
            trace = self._find(connection, "traces", trace_id)
            self._expected(trace, expected_version)
            audit_size = connection.execute(
                """SELECT count(*) AS count, COALESCE(sum(
                    length(CAST(source AS BLOB)) + length(CAST(event AS BLOB))
                    + length(CAST(target AS BLOB)) + ?), 0) AS bytes
                FROM trace_nodes WHERE trace_id = ?""",
                (TRACE_NODE_OVERHEAD, trace_id),
            ).fetchone()
            count = audit_size["count"]
            if count >= self.max_trace_steps:
                raise AppError(409, "trace_limit", "轨迹事件尝试已达上限，请创建新的推演。")
            version = self._find(connection, "model_versions", trace["model_version_id"])
            document = json.loads(version["document"])
            target = trace["current_state"]
            status = "REJECTED"
            for transition in document["transitions"]:
                if transition["source"] == target and transition["event"] == event_id:
                    target = transition["target"]
                    status = "ACCEPTED"
                    break
            node_bytes = TRACE_NODE_OVERHEAD + sum(
                len(value.encode("utf-8")) for value in (trace["current_state"], event_id, target)
            )
            if audit_size["bytes"] + node_bytes > MAX_TRACE_BYTES:
                raise AppError(409, "trace_limit", "轨迹审计数据已达 1 MiB 上限，请创建新的推演。")
            parent = trace["current_node_id"]
            depth = 1
            if parent is not None:
                depth = (
                    connection.execute(
                        "SELECT step FROM trace_nodes WHERE id = ?", (parent,)
                    ).fetchone()[0]
                    + 1
                )
            node_id = uuid4().hex
            connection.execute(
                """INSERT INTO trace_nodes
                (id, trace_id, parent_id, step, source, event, target, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    node_id,
                    trace_id,
                    parent,
                    depth,
                    trace["current_state"],
                    event_id,
                    target,
                    status,
                ),
            )
            connection.execute(
                """UPDATE traces SET version = version + 1, current_node_id = ?, current_state = ?
                WHERE id = ?""",
                (node_id, target, trace_id),
            )
            return self._get_trace(connection, trace_id)

    def undo(self, trace_id: str, expected_version: int) -> dict:
        with self._transaction(write=True) as connection:
            trace = self._find(connection, "traces", trace_id)
            self._expected(trace, expected_version)
            if trace["current_node_id"] is None:
                raise AppError(409, "empty_trace", "当前轨迹没有可撤销的事件。")
            node = connection.execute(
                "SELECT * FROM trace_nodes WHERE id = ?", (trace["current_node_id"],)
            ).fetchone()
            connection.execute(
                """UPDATE traces SET version = version + 1, current_node_id = ?, current_state = ?
                WHERE id = ?""",
                (node["parent_id"], node["source"], trace_id),
            )
            return self._get_trace(connection, trace_id)

    def create_session(self, token_hash: str, expires_at: float) -> None:
        with self._transaction(write=True) as connection:
            connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (time.time(),))
            connection.execute(
                "INSERT INTO sessions (token_hash, expires_at) VALUES (?, ?)",
                (token_hash, expires_at),
            )

    def get_session(self, token_hash: str) -> bool:
        with self._transaction() as connection:
            return (
                connection.execute(
                    "SELECT 1 FROM sessions WHERE token_hash = ? AND expires_at > ?",
                    (token_hash, time.time()),
                ).fetchone()
                is not None
            )

    def delete_session(self, token_hash: str) -> None:
        with self._transaction(write=True) as connection:
            connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
