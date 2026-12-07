"""PostgreSQL records for the private managed task protocol."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import asyncpg

from podium.ids import new_session_id, new_turn_id
from podium.provider_checkpoint import CheckpointReference

ACTIVE_STATES = ("accepted", "running", "waiting_input", "checkpointing")
TERMINAL_STATES = ("completed", "failed", "cancelled", "incomplete")


class ManagedConflict(Exception):
    """An expected managed protocol conflict."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class ManagedIdentity:
    enterprise_id: UUID
    instance_id: UUID
    boot_id: UUID


def request_hash(value: object) -> bytes:
    """Return a stable SHA-256 digest for one JSON request."""
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).digest()


class ManagedStore:
    """Own managed operation records and serialize admission in PostgreSQL."""

    def __init__(self, pool: asyncpg.Pool, identity: ManagedIdentity, capacity: int) -> None:
        self._pool = pool
        self.identity = identity
        self.capacity = capacity

    @classmethod
    async def connect(
        cls, database_url: str, identity: ManagedIdentity, capacity: int
    ) -> ManagedStore:
        async def initialize(connection: asyncpg.Connection) -> None:
            await connection.execute("SET search_path TO podium_runtime, public")
            await connection.execute(
                "SELECT set_config('podium.enterprise_id', $1, false),"
                " set_config('podium.instance_id', $2, false),"
                " set_config('podium.boot_id', $3, false),"
                " set_config('podium.owner_site_session_id', '', false),"
                " set_config('podium.owner_epoch', '', false)",
                str(identity.enterprise_id),
                str(identity.instance_id),
                str(identity.boot_id),
            )

        pool = await asyncpg.create_pool(
            database_url,
            min_size=1,
            max_size=5,
            setup=initialize,
        )
        store = cls(pool, identity, capacity)
        await store.init_schema()
        return store

    async def close(self) -> None:
        await self._pool.close()

    async def init_schema(self) -> None:
        """Create the C2 protocol records and its native session/turn parents."""
        async with self._pool.acquire() as conn:
            await conn.execute(
                """
                CREATE SCHEMA IF NOT EXISTS podium_runtime;
                CREATE TABLE IF NOT EXISTS podium_runtime.sessions (
                    enterprise_id UUID NOT NULL,
                    session_id TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    default_provider TEXT,
                    default_workdir TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    default_model TEXT,
                    title_source TEXT NOT NULL DEFAULT 'derived',
                    PRIMARY KEY (enterprise_id, session_id)
                );
                CREATE TABLE IF NOT EXISTS podium_runtime.turns (
                    enterprise_id UUID NOT NULL,
                    turn_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    provider TEXT,
                    agent TEXT,
                    thought_level TEXT,
                    workdir TEXT NOT NULL,
                    prompt_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    stop_reason TEXT,
                    exit_code BIGINT,
                    baton_instance TEXT,
                    baton_version TEXT,
                    agent_session_id TEXT,
                    error_code TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    finished_at TEXT,
                    duration_ms BIGINT,
                    usage_json TEXT,
                    prompt_summary TEXT,
                    open_tool_calls_json TEXT,
                    mode TEXT NOT NULL DEFAULT 'single',
                    template_name TEXT,
                    template_version BIGINT,
                    template_json TEXT,
                    response_text TEXT,
                    resumed_from TEXT,
                    model TEXT,
                    auto_choose_enabled BIGINT NOT NULL DEFAULT 0,
                    input_source TEXT,
                    original_requirement_turn_id TEXT,
                    timing_state_json TEXT,
                    timing_json TEXT,
                    PRIMARY KEY (enterprise_id, turn_id),
                    FOREIGN KEY (enterprise_id, session_id)
                        REFERENCES podium_runtime.sessions (enterprise_id, session_id)
                );
                CREATE INDEX IF NOT EXISTS turns_enterprise_session_created
                    ON podium_runtime.turns (enterprise_id, session_id, created_at);
                CREATE TABLE IF NOT EXISTS podium_runtime.managed_sessions (
                    enterprise_id UUID NOT NULL,
                    site_session_id UUID NOT NULL,
                    podium_session_id TEXT,
                    last_session_seq BIGINT NOT NULL DEFAULT 0,
                    provider_home TEXT NOT NULL,
                    workdir TEXT NOT NULL,
                    PRIMARY KEY (enterprise_id, site_session_id),
                    UNIQUE (enterprise_id, podium_session_id)
                );
                CREATE TABLE IF NOT EXISTS podium_runtime.managed_operations (
                    enterprise_id UUID NOT NULL,
                    operation_id UUID NOT NULL,
                    site_session_id UUID,
                    session_seq BIGINT,
                    request_hash BYTEA,
                    request_body JSONB,
                    instance_id UUID NOT NULL,
                    boot_id UUID NOT NULL,
                    session_id TEXT,
                    turn_id TEXT,
                    owner_epoch BIGINT,
                    state TEXT NOT NULL,
                    phase TEXT,
                    ever_spawned BOOLEAN NOT NULL DEFAULT FALSE,
                    processes_reaped BOOLEAN NOT NULL DEFAULT FALSE,
                    deadline_at TIMESTAMPTZ,
                    waiting_revision UUID,
                    waiting_answer_id UUID,
                    waiting JSONB,
                    response TEXT,
                    pending_result JSONB,
                    error_code TEXT,
                    error_message TEXT,
                    cancel_reason TEXT,
                    checkpoint_generation UUID,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    PRIMARY KEY (enterprise_id, operation_id),
                    CHECK (state IN ('accepted','running','waiting_input','checkpointing',
                                     'completed','failed','cancelled','incomplete')),
                    CHECK (phase IS NULL OR phase IN ('restoring','executing','checkpointing')),
                    CHECK (owner_epoch IS NULL OR owner_epoch >= 0),
                    CHECK (session_seq IS NULL OR session_seq > 0)
                );
                CREATE INDEX IF NOT EXISTS managed_operations_active_instance
                    ON podium_runtime.managed_operations (enterprise_id, instance_id, state)
                    WHERE state IN ('accepted','running','waiting_input','checkpointing');
                CREATE UNIQUE INDEX IF NOT EXISTS managed_operations_active_session
                    ON podium_runtime.managed_operations (enterprise_id, site_session_id)
                    WHERE site_session_id IS NOT NULL
                      AND state IN ('accepted','running','waiting_input','checkpointing');
                CREATE TABLE IF NOT EXISTS podium_runtime.managed_answers (
                    enterprise_id UUID NOT NULL,
                    answer_id UUID NOT NULL,
                    operation_id UUID NOT NULL,
                    waiting_revision UUID NOT NULL,
                    request_hash BYTEA NOT NULL,
                    result_json JSONB NOT NULL,
                    delivery_boot_id UUID,
                    delivery_token UUID,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                    PRIMARY KEY (enterprise_id, answer_id),
                    FOREIGN KEY (enterprise_id, operation_id)
                        REFERENCES podium_runtime.managed_operations
                        (enterprise_id, operation_id)
                );
                """
            )
            await conn.execute(
                """ALTER TABLE podium_runtime.managed_operations
                       ADD COLUMN IF NOT EXISTS waiting_answer_id UUID"""
            )
            await conn.execute(
                """ALTER TABLE podium_runtime.managed_answers
                       ADD COLUMN IF NOT EXISTS delivery_boot_id UUID"""
            )
            await conn.execute(
                """ALTER TABLE podium_runtime.managed_answers
                       ADD COLUMN IF NOT EXISTS delivery_token UUID"""
            )
            await conn.execute(
                """
                UPDATE podium_runtime.managed_operations AS operation
                   SET waiting_answer_id=(
                       SELECT answer.answer_id
                         FROM podium_runtime.managed_answers AS answer
                        WHERE answer.enterprise_id=operation.enterprise_id
                          AND answer.operation_id=operation.operation_id
                          AND answer.waiting_revision=operation.waiting_revision
                          AND answer.result_json->>'accepted' IS NULL
                        ORDER BY answer.created_at,answer.answer_id
                        LIMIT 1
                   )
                 WHERE operation.waiting_answer_id IS NULL
                   AND operation.state='waiting_input'
                   AND EXISTS (
                       SELECT 1
                         FROM podium_runtime.managed_answers AS answer
                        WHERE answer.enterprise_id=operation.enterprise_id
                          AND answer.operation_id=operation.operation_id
                          AND answer.waiting_revision=operation.waiting_revision
                          AND answer.result_json->>'accepted' IS NULL
                   )
                """
            )
            await conn.execute(
                """
                UPDATE podium_runtime.managed_answers AS answer
                   SET delivery_boot_id=operation.boot_id
                  FROM podium_runtime.managed_operations AS operation
                 WHERE answer.enterprise_id=operation.enterprise_id
                   AND answer.operation_id=operation.operation_id
                   AND answer.delivery_boot_id IS NULL
                """
            )
            await conn.execute(
                """ALTER TABLE podium_runtime.managed_answers
                       ALTER COLUMN delivery_boot_id SET NOT NULL"""
            )

    async def _lock_instance(
        self, conn: asyncpg.Connection, *, require_active: bool = True
    ) -> None:
        row = await conn.fetchrow(
            """
            SELECT boot_id, admission_state
              FROM enterprise_runtime_instances
             WHERE enterprise_id=$1 AND id=$2
             FOR UPDATE
            """,
            self.identity.enterprise_id,
            self.identity.instance_id,
        )
        if row is None or str(row["boot_id"]) != str(self.identity.boot_id):
            raise ManagedConflict("instance_restarted", "the instance boot identifier changed")
        if require_active and row["admission_state"] != "active":
            raise ManagedConflict("admission_stopped", "the instance is not accepting new work")

    async def _lock_owner(
        self, conn: asyncpg.Connection, site_session_id: str, owner_epoch: int
    ) -> None:
        row = await conn.fetchrow(
            """
            SELECT owner_instance_id, owner_boot_id, owner_epoch
              FROM enterprise_agent_sessions
             WHERE enterprise_id=$1 AND id=$2
             FOR UPDATE
            """,
            self.identity.enterprise_id,
            UUID(site_session_id),
        )
        if (
            row is None
            or str(row["owner_instance_id"]) != str(self.identity.instance_id)
            or str(row["owner_boot_id"]) != str(self.identity.boot_id)
            or row["owner_epoch"] != owner_epoch
        ):
            raise ManagedConflict("stale_session_owner", "the session owner or epoch changed")
        await self._set_owner_context(conn, site_session_id, owner_epoch)

    async def _set_owner_context(
        self, conn: asyncpg.Connection, site_session_id: str | UUID, owner_epoch: int
    ) -> None:
        """Set the owner values required by runtime table write triggers."""

        await conn.execute(
            "SELECT set_config('podium.owner_site_session_id', $1, true),"
            " set_config('podium.owner_epoch', $2, true)",
            str(site_session_id),
            str(owner_epoch),
        )

    async def _lock_turn_then_operation(
        self, conn: asyncpg.Connection, operation_id: UUID
    ) -> asyncpg.Record | None:
        """Lock a managed turn before its operation to match the terminal trigger."""

        reference = await conn.fetchrow(
            """SELECT turn_id FROM podium_runtime.managed_operations
                WHERE enterprise_id=$1 AND operation_id=$2""",
            self.identity.enterprise_id,
            operation_id,
        )
        if reference is None:
            return None
        if reference["turn_id"] is not None:
            await conn.fetchrow(
                """SELECT turn_id FROM podium_runtime.turns
                    WHERE enterprise_id=$1 AND turn_id=$2 FOR UPDATE""",
                self.identity.enterprise_id,
                reference["turn_id"],
            )
        return await conn.fetchrow(
            """SELECT * FROM podium_runtime.managed_operations
                WHERE enterprise_id=$1 AND operation_id=$2 FOR UPDATE""",
            self.identity.enterprise_id,
            operation_id,
        )

    async def _lock_owned_result_operation(
        self,
        conn: asyncpg.Connection,
        operation_id: UUID,
        owner_epoch: int,
    ) -> asyncpg.Record | None:
        """Lock a result's turn, Site session, and operation in trigger order."""

        reference = await conn.fetchrow(
            """SELECT turn_id,site_session_id FROM podium_runtime.managed_operations
                WHERE enterprise_id=$1 AND operation_id=$2""",
            self.identity.enterprise_id,
            operation_id,
        )
        if reference is None:
            return None
        if reference["turn_id"] is not None:
            await conn.fetchrow(
                """SELECT turn_id FROM podium_runtime.turns
                    WHERE enterprise_id=$1 AND turn_id=$2 FOR UPDATE""",
                self.identity.enterprise_id,
                reference["turn_id"],
            )
        await self._lock_owner(conn, str(reference["site_session_id"]), owner_epoch)
        return await conn.fetchrow(
            """SELECT * FROM podium_runtime.managed_operations
                WHERE enterprise_id=$1 AND operation_id=$2 FOR UPDATE""",
            self.identity.enterprise_id,
            operation_id,
        )

    async def admit(
        self,
        operation_id: str,
        body: dict[str, Any],
        digest: bytes,
        owner_epoch: int,
    ) -> tuple[dict[str, Any], bool]:
        """Atomically replay or admit one operation."""
        operation_uuid = UUID(operation_id)
        session_uuid = UUID(body["site_session_id"])
        async with self._pool.acquire() as conn, conn.transaction():
            existing = await conn.fetchrow(
                """SELECT * FROM podium_runtime.managed_operations
                    WHERE enterprise_id=$1 AND operation_id=$2 FOR UPDATE""",
                self.identity.enterprise_id,
                operation_uuid,
            )
            if existing is not None:
                if (
                    existing["request_hash"] is not None
                    and bytes(existing["request_hash"]) != digest
                ):
                    raise ManagedConflict(
                        "operation_conflict", "operation ID has different content"
                    )
                # A cancellation record intentionally has no request hash. A delayed PUT
                # returns it and cannot create a session or reserve capacity.
                return dict(existing), False

            await self._lock_instance(conn)
            await self._lock_owner(conn, str(session_uuid), owner_epoch)

            expired = await conn.fetchval(
                "SELECT $1::text::timestamptz <= now()", body["deadline_at"]
            )

            safe_body = dict(body)
            safe_body["llm"] = {**body["llm"], "api_key": "[redacted]"}
            if expired:
                row = await conn.fetchrow(
                    """
                    INSERT INTO podium_runtime.managed_operations
                        (enterprise_id,operation_id,site_session_id,request_hash,request_body,
                         instance_id,boot_id,owner_epoch,state,processes_reaped,deadline_at,
                         cancel_reason,error_code)
                    VALUES ($1,$2,$3,$4,$5,$6,$7,$8,'cancelled',TRUE,
                            $9::text::timestamptz,'deadline_exceeded','deadline_exceeded')
                    RETURNING *
                    """,
                    self.identity.enterprise_id,
                    operation_uuid,
                    session_uuid,
                    digest,
                    json.dumps(safe_body),
                    self.identity.instance_id,
                    self.identity.boot_id,
                    owner_epoch,
                    body["deadline_at"],
                )
                return dict(row), True

            admitted = await conn.fetchval(
                """
                SELECT count(*) FROM podium_runtime.managed_operations
                 WHERE enterprise_id=$1 AND instance_id=$2
                   AND state = ANY($3::text[])
                """,
                self.identity.enterprise_id,
                self.identity.instance_id,
                list(ACTIVE_STATES),
            )
            if admitted >= self.capacity:
                raise ManagedConflict("capacity_full", "the instance has no admission capacity")

            active = await conn.fetchval(
                """
                SELECT operation_id FROM podium_runtime.managed_operations
                 WHERE enterprise_id=$1 AND site_session_id=$2
                   AND state = ANY($3::text[]) LIMIT 1
                """,
                self.identity.enterprise_id,
                session_uuid,
                list(ACTIVE_STATES),
            )
            if active is not None:
                raise ManagedConflict("session_busy", "the session already has an active operation")

            managed_session = await conn.fetchrow(
                """SELECT * FROM podium_runtime.managed_sessions
                    WHERE enterprise_id=$1 AND site_session_id=$2 FOR UPDATE""",
                self.identity.enterprise_id,
                session_uuid,
            )
            if managed_session is not None:
                if body["session_seq"] <= managed_session["last_session_seq"]:
                    raise ManagedConflict("sequence_conflict", "session sequence did not increase")
                if (
                    managed_session["provider_home"] != body["provider_home"]
                    or managed_session["workdir"] != body["workdir"]
                    or (
                        body.get("podium_session_id") is not None
                        and managed_session["podium_session_id"] is not None
                        and body["podium_session_id"] != managed_session["podium_session_id"]
                    )
                ):
                    raise ManagedConflict(
                        "session_contract_conflict", "session directories cannot change"
                    )
                await conn.execute(
                    """UPDATE podium_runtime.managed_sessions
                           SET last_session_seq=$3
                         WHERE enterprise_id=$1 AND site_session_id=$2""",
                    self.identity.enterprise_id,
                    session_uuid,
                    body["session_seq"],
                )
                podium_session_id = managed_session["podium_session_id"]
                if podium_session_id is None:
                    podium_session_id = body.get("podium_session_id") or new_session_id()
                    await conn.execute(
                        """UPDATE podium_runtime.managed_sessions SET podium_session_id=$3
                            WHERE enterprise_id=$1 AND site_session_id=$2""",
                        self.identity.enterprise_id,
                        session_uuid,
                        podium_session_id,
                    )
            else:
                podium_session_id = body.get("podium_session_id") or new_session_id()
                await conn.execute(
                    """
                    INSERT INTO podium_runtime.managed_sessions
                        (enterprise_id,site_session_id,podium_session_id,last_session_seq,
                         provider_home,workdir)
                    VALUES ($1,$2,$3,$4,$5,$6)
                    """,
                    self.identity.enterprise_id,
                    session_uuid,
                    podium_session_id,
                    body["session_seq"],
                    body["provider_home"],
                    body["workdir"],
                )

            podium_turn_id = new_turn_id()
            created_at = await conn.fetchval("SELECT now()::text")
            await conn.execute(
                """
                INSERT INTO podium_runtime.sessions
                    (enterprise_id,session_id,title,default_provider,default_workdir,
                     created_at,updated_at,default_model)
                VALUES ($1,$2,$3,$4,$5,$6,$6,$7)
                ON CONFLICT (enterprise_id,session_id) DO NOTHING
                """,
                self.identity.enterprise_id,
                podium_session_id,
                body["text"][:50],
                body["provider"],
                body["workdir"],
                created_at,
                body["model"],
            )
            await conn.execute(
                """
                INSERT INTO podium_runtime.turns
                    (enterprise_id,turn_id,session_id,provider,agent,thought_level,
                     workdir,prompt_json,status,created_at,model,input_source)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8,'pending',$9,$10,'user')
                """,
                self.identity.enterprise_id,
                podium_turn_id,
                podium_session_id,
                body["provider"],
                body.get("agent"),
                body.get("thought_level"),
                body["workdir"],
                json.dumps([{"type": "text", "text": body["text"]}], ensure_ascii=False),
                created_at,
                body["model"],
            )
            row = await conn.fetchrow(
                """
                INSERT INTO podium_runtime.managed_operations
                    (enterprise_id,operation_id,site_session_id,session_seq,request_hash,
                     request_body,instance_id,boot_id,owner_epoch,state,processes_reaped,
                     deadline_at,cancel_reason,error_code,session_id,turn_id)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12::text::timestamptz,
                        $13,$14,$15,$16)
                RETURNING *
                """,
                self.identity.enterprise_id,
                operation_uuid,
                session_uuid,
                body["session_seq"],
                digest,
                json.dumps(safe_body),
                self.identity.instance_id,
                self.identity.boot_id,
                owner_epoch,
                "accepted",
                False,
                body["deadline_at"],
                None,
                None,
                podium_session_id,
                podium_turn_id,
            )
            return dict(row), True

    async def get(self, operation_id: str) -> dict[str, Any] | None:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(
                """SELECT * FROM podium_runtime.managed_operations
                    WHERE enterprise_id=$1 AND operation_id=$2""",
                self.identity.enterprise_id,
                UUID(operation_id),
            )
        return dict(row) if row is not None else None

    async def mark_spawned(self, operation_id: str, owner_epoch: int) -> dict[str, Any]:
        """Write the at-most-once marker before execution can create a process."""
        operation_uuid = UUID(operation_id)
        async with self._pool.acquire() as conn, conn.transaction():
            await self._lock_instance(conn, require_active=False)
            row = await self._lock_turn_then_operation(conn, operation_uuid)
            if row is None:
                raise ManagedConflict("not_found", "operation not found")
            await self._lock_owner(conn, str(row["site_session_id"]), owner_epoch)
            if row["state"] == "cancelled":
                raise ManagedConflict("operation_cancelled", "operation was cancelled")
            if row["ever_spawned"]:
                raise ManagedConflict("operation_already_started", "operation already started")
            expired = await conn.fetchval("SELECT $1::timestamptz <= now()", row["deadline_at"])
            if expired:
                updated = await conn.fetchrow(
                    """
                    UPDATE podium_runtime.managed_operations
                       SET state='cancelled',processes_reaped=TRUE,
                           cancel_reason=COALESCE(cancel_reason,'deadline_exceeded'),
                           error_code=CASE WHEN cancel_reason IS NULL
                                           THEN 'deadline_exceeded' ELSE error_code END,
                           updated_at=now()
                     WHERE enterprise_id=$1 AND operation_id=$2
                     RETURNING *
                    """,
                    self.identity.enterprise_id,
                    operation_uuid,
                )
                await conn.execute(
                    """
                    UPDATE podium_runtime.turns
                       SET status='cancelled',error_code='deadline_exceeded',
                           finished_at=now()::text
                     WHERE enterprise_id=$1 AND turn_id=$2
                    """,
                    self.identity.enterprise_id,
                    row["turn_id"],
                )
                return dict(updated)
            updated = await conn.fetchrow(
                """
                UPDATE podium_runtime.managed_operations
                   SET ever_spawned=TRUE,state='running',phase='executing',
                       instance_id=$4,boot_id=$5,updated_at=now()
                 WHERE enterprise_id=$1 AND operation_id=$2 AND owner_epoch=$3
                 RETURNING *
                """,
                self.identity.enterprise_id,
                operation_uuid,
                owner_epoch,
                self.identity.instance_id,
                self.identity.boot_id,
            )
            if updated is None:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            await conn.execute(
                """
                UPDATE podium_runtime.turns
                   SET status='running',started_at=COALESCE(started_at,now()::text)
                 WHERE enterprise_id=$1 AND turn_id=$2
                """,
                self.identity.enterprise_id,
                updated["turn_id"],
            )
            return dict(updated)

    async def update_operation(
        self,
        operation_id: str,
        owner_epoch: int,
        *,
        state: str,
        processes_reaped: bool,
        response: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
        waiting_revision: str | None = None,
        waiting: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Update one operation only while its recorded owner epoch is current."""
        operation_uuid = UUID(operation_id)
        async with self._pool.acquire() as conn, conn.transaction():
            row = await self._lock_turn_then_operation(conn, operation_uuid)
            if row is None:
                raise ManagedConflict("not_found", "operation not found")
            await self._lock_owner(conn, str(row["site_session_id"]), owner_epoch)
            if row["state"] in TERMINAL_STATES:
                return dict(
                    await conn.fetchrow(
                        """SELECT * FROM podium_runtime.managed_operations
                            WHERE enterprise_id=$1 AND operation_id=$2""",
                        self.identity.enterprise_id,
                        operation_uuid,
                    )
                )
            updated = await conn.fetchrow(
                """
                UPDATE podium_runtime.managed_operations
                   SET state=$4,processes_reaped=$5,response=$6,error_code=$7,
                       error_message=$8,
                       waiting_answer_id=CASE
                           WHEN waiting_revision IS DISTINCT FROM $9 THEN NULL
                           ELSE waiting_answer_id
                       END,
                       waiting_revision=$9,waiting=$10,updated_at=now()
                 WHERE enterprise_id=$1 AND operation_id=$2 AND owner_epoch=$3
                 RETURNING *
                """,
                self.identity.enterprise_id,
                operation_uuid,
                owner_epoch,
                state,
                processes_reaped,
                response,
                error_code,
                error_message,
                UUID(waiting_revision) if waiting_revision is not None else None,
                json.dumps(waiting) if waiting is not None else None,
            )
            if updated is None:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            turn_status = {
                "accepted": "pending",
                "running": "running",
                "waiting_input": "running",
                "checkpointing": "running",
            }.get(state, state)
            await conn.execute(
                """
                UPDATE podium_runtime.turns
                   SET status=$3,response_text=$4,error_code=$5,error_message=$6,
                       finished_at=CASE WHEN $3=ANY($7::text[]) THEN now()::text
                                        ELSE finished_at END
                 WHERE enterprise_id=$1 AND turn_id=$2
                """,
                self.identity.enterprise_id,
                row["turn_id"],
                turn_status,
                response,
                error_code,
                error_message,
                list(TERMINAL_STATES),
            )
            return dict(updated)

    async def stage_result(
        self,
        operation_id: str,
        owner_epoch: int,
        *,
        state: str,
        response: str | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
        finished_at: str | None = None,
    ) -> dict[str, Any]:
        """Keep a finished process result pending until checkpoint confirmation."""

        if state not in TERMINAL_STATES:
            raise ValueError("a pending result requires a terminal state")
        operation_uuid = UUID(operation_id)
        async with self._pool.acquire() as conn, conn.transaction():
            row = await self._lock_owned_result_operation(
                conn,
                operation_uuid,
                owner_epoch,
            )
            if row is None:
                raise ManagedConflict("not_found", "operation not found")
            if row["owner_epoch"] != owner_epoch:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            if row["state"] in TERMINAL_STATES:
                return dict(row)
            pending_result = {
                "state": state,
                "response": response,
                "error": (
                    {"code": error_code, "message": error_message}
                    if error_code is not None or error_message is not None
                    else None
                ),
                "finished_at": finished_at or await conn.fetchval("SELECT now()::text"),
            }
            updated = await conn.fetchrow(
                """
                UPDATE podium_runtime.managed_operations
                   SET state='checkpointing',phase='checkpointing',processes_reaped=TRUE,
                       waiting_revision=NULL,waiting_answer_id=NULL,waiting=NULL,
                       pending_result=COALESCE(pending_result,$4::jsonb),updated_at=now()
                 WHERE enterprise_id=$1 AND operation_id=$2 AND owner_epoch=$3
                 RETURNING *
                """,
                self.identity.enterprise_id,
                operation_uuid,
                owner_epoch,
                json.dumps(pending_result),
            )
            if updated is None:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            return dict(updated)

    async def mark_checkpoint_processes_reaped(
        self,
        operation_id: str,
        owner_epoch: int,
    ) -> dict[str, Any]:
        """Confirm process cleanup without replacing the trigger-staged result."""

        operation_uuid = UUID(operation_id)
        async with self._pool.acquire() as conn, conn.transaction():
            row = await self._lock_owned_result_operation(conn, operation_uuid, owner_epoch)
            if row is None:
                raise ManagedConflict("not_found", "operation not found")
            if row["owner_epoch"] != owner_epoch:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            if row["state"] in TERMINAL_STATES or row["processes_reaped"]:
                return dict(row)
            if row["state"] != "checkpointing" or row["pending_result"] is None:
                raise ManagedConflict(
                    "checkpoint_not_ready", "operation has no pending checkpoint result"
                )
            updated = await conn.fetchrow(
                """
                UPDATE podium_runtime.managed_operations
                   SET processes_reaped=TRUE,updated_at=now()
                 WHERE enterprise_id=$1 AND operation_id=$2 AND owner_epoch=$3
                 RETURNING *
                """,
                self.identity.enterprise_id,
                operation_uuid,
                owner_epoch,
            )
            if updated is None:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            return dict(updated)

    async def set_phase(
        self,
        operation_id: str,
        owner_epoch: int,
        phase: str,
    ) -> dict[str, Any]:
        """Record a non-terminal managed execution phase under the current owner."""

        if phase not in ("restoring", "executing", "checkpointing"):
            raise ValueError("managed operation phase is invalid")
        operation_uuid = UUID(operation_id)
        async with self._pool.acquire() as conn, conn.transaction():
            row = await self._lock_owned_result_operation(conn, operation_uuid, owner_epoch)
            if row is None:
                raise ManagedConflict("not_found", "operation not found")
            if row["owner_epoch"] != owner_epoch:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            if row["state"] in TERMINAL_STATES:
                return dict(row)
            updated = await conn.fetchrow(
                """
                UPDATE podium_runtime.managed_operations
                   SET phase=$4,updated_at=now()
                 WHERE enterprise_id=$1 AND operation_id=$2 AND owner_epoch=$3
                 RETURNING *
                """,
                self.identity.enterprise_id,
                operation_uuid,
                owner_epoch,
                phase,
            )
            if updated is None:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            return dict(updated)

    async def checkpoint_reference(
        self, operation_id: str, owner_epoch: int
    ) -> CheckpointReference:
        """Read the current checkpoint pointer and execution-image identity."""

        operation_uuid = UUID(operation_id)
        async with self._pool.acquire() as conn, conn.transaction():
            operation = await self._lock_owned_result_operation(conn, operation_uuid, owner_epoch)
            if operation is None:
                raise ManagedConflict("not_found", "operation not found")
            if operation["owner_epoch"] != owner_epoch:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            context = await conn.fetchrow(
                """
                SELECT session.checkpoint_generation,
                       session.checkpoint_manifest_sha256,
                       session.checkpoint_bindings,
                       COALESCE(image.base_image_id,image.id) AS base_image_id,
                       image.provider_versions
                  FROM enterprise_agent_sessions AS session
                  JOIN enterprise_runtime_clusters AS cluster
                    ON cluster.enterprise_id=session.enterprise_id
                   AND cluster.id=session.cluster_id
                  JOIN enterprise_images AS image ON image.id=cluster.image_id
                 WHERE session.enterprise_id=$1 AND session.id=$2
                """,
                self.identity.enterprise_id,
                operation["site_session_id"],
            )
            if context is None or context["base_image_id"] is None:
                raise ManagedConflict(
                    "session_state_unavailable", "session image metadata is unavailable"
                )
            prior_execution = await conn.fetchval(
                """
                SELECT EXISTS (
                    SELECT 1 FROM podium_runtime.managed_operations
                     WHERE enterprise_id=$1 AND site_session_id=$2
                       AND operation_id<>$3 AND ever_spawned=TRUE
                )
                """,
                self.identity.enterprise_id,
                operation["site_session_id"],
                operation_uuid,
            )
        try:
            bindings = self._json_value(context["checkpoint_bindings"], default=[])
            provider_versions = self._json_value(context["provider_versions"], default={})
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ManagedConflict(
                "session_state_unavailable", "session checkpoint metadata is invalid"
            ) from exc
        if (
            not isinstance(bindings, list)
            or any(not isinstance(binding, dict) for binding in bindings)
            or not isinstance(provider_versions, dict)
            or any(
                not isinstance(key, str) or not key or not isinstance(value, str) or not value
                for key, value in provider_versions.items()
            )
        ):
            raise ManagedConflict(
                "session_state_unavailable", "session checkpoint metadata is invalid"
            )
        return CheckpointReference(
            generation=(
                str(context["checkpoint_generation"])
                if context["checkpoint_generation"] is not None
                else None
            ),
            manifest_sha256=context["checkpoint_manifest_sha256"],
            bindings=tuple(dict(binding) for binding in bindings),
            base_image_id=str(context["base_image_id"]),
            provider_versions=dict(provider_versions),
            has_prior_execution=bool(prior_execution),
        )

    @staticmethod
    def _json_value(value: Any, *, default: Any) -> Any:
        if value is None:
            return default
        if isinstance(value, str):
            return json.loads(value)
        return value

    async def restore_checkpoint_bindings(
        self,
        operation_id: str,
        owner_epoch: int,
        *,
        generation: str | None,
        manifest_sha256: str | None,
        bindings: tuple[dict[str, str], ...],
    ) -> None:
        """Replace runtime bindings only if the restored pointer is still current."""

        operation_uuid = UUID(operation_id)
        async with self._pool.acquire() as conn, conn.transaction():
            operation = await self._lock_owned_result_operation(conn, operation_uuid, owner_epoch)
            if operation is None:
                raise ManagedConflict("not_found", "operation not found")
            if operation["owner_epoch"] != owner_epoch:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            session = await conn.fetchrow(
                """
                SELECT checkpoint_generation,checkpoint_manifest_sha256
                  FROM enterprise_agent_sessions
                 WHERE enterprise_id=$1 AND id=$2
                """,
                self.identity.enterprise_id,
                operation["site_session_id"],
            )
            current_generation = (
                str(session["checkpoint_generation"])
                if session is not None and session["checkpoint_generation"] is not None
                else None
            )
            if (
                session is None
                or current_generation != generation
                or session["checkpoint_manifest_sha256"] != manifest_sha256
            ):
                raise ManagedConflict(
                    "stale_session_owner", "checkpoint pointer changed during restore"
                )
            await conn.execute(
                """DELETE FROM podium_runtime.bindings
                    WHERE enterprise_id=$1 AND session_id=$2""",
                self.identity.enterprise_id,
                operation["session_id"],
            )
            for binding in bindings:
                await conn.execute(
                    """
                    INSERT INTO podium_runtime.bindings
                        (enterprise_id,session_id,provider,agent_session_id,
                         updated_at,conversation)
                    VALUES ($1,$2,$3,$4,now()::text,$5)
                    """,
                    self.identity.enterprise_id,
                    operation["session_id"],
                    binding["provider"],
                    binding["agent_session_id"],
                    binding["conversation"],
                )

    async def commit_checkpoint(
        self,
        operation_id: str,
        owner_epoch: int,
        *,
        generation: str,
        manifest_sha256: str,
        bindings: tuple[dict[str, str], ...],
    ) -> dict[str, Any]:
        """Commit checkpoint metadata and the staged terminal result together."""

        operation_uuid = UUID(operation_id)
        generation_uuid = UUID(generation)
        async with self._pool.acquire() as conn, conn.transaction():
            operation = await self._lock_owned_result_operation(conn, operation_uuid, owner_epoch)
            if operation is None:
                raise ManagedConflict("not_found", "operation not found")
            if operation["owner_epoch"] != owner_epoch:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            if operation["state"] in TERMINAL_STATES:
                return dict(operation)
            if (
                operation["state"] != "checkpointing"
                or not operation["processes_reaped"]
                or operation["pending_result"] is None
            ):
                raise ManagedConflict(
                    "checkpoint_not_ready", "operation is not ready for checkpoint commit"
                )
            pending = self._json_value(operation["pending_result"], default={})
            state = pending.get("state") if isinstance(pending, dict) else None
            if state not in TERMINAL_STATES:
                raise ManagedConflict("checkpoint_not_ready", "pending terminal result is invalid")
            error = pending.get("error") if isinstance(pending, dict) else None
            error_code = error.get("code") if isinstance(error, dict) else None
            error_message = error.get("message") if isinstance(error, dict) else None
            await conn.execute(
                """
                UPDATE enterprise_agent_sessions
                   SET checkpoint_generation=$3,
                       checkpoint_manifest_sha256=$4,
                       checkpoint_bindings=$5::jsonb,
                       updated_at=now()
                 WHERE enterprise_id=$1 AND id=$2
                """,
                self.identity.enterprise_id,
                operation["site_session_id"],
                generation_uuid,
                manifest_sha256,
                json.dumps(list(bindings)),
            )
            updated = await conn.fetchrow(
                """
                UPDATE podium_runtime.managed_operations
                   SET state=$4,phase=NULL,checkpoint_generation=$5,
                       response=$6,error_code=$7,error_message=$8,
                       waiting_revision=NULL,waiting_answer_id=NULL,waiting=NULL,
                       pending_result=NULL,updated_at=now()
                 WHERE enterprise_id=$1 AND operation_id=$2 AND owner_epoch=$3
                 RETURNING *
                """,
                self.identity.enterprise_id,
                operation_uuid,
                owner_epoch,
                state,
                generation_uuid,
                pending.get("response"),
                error_code,
                error_message,
            )
            if updated is None:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            pending_jobs = pending.get("jobs")
            if isinstance(pending_jobs, dict) and pending_jobs:
                await conn.execute(
                    """
                    UPDATE podium_runtime.jobs AS job
                       SET status=snapshot.value->>'status',
                           stop_reason=snapshot.value->>'stop_reason',
                           exit_code=(snapshot.value->>'exit_code')::bigint,
                           error_code=snapshot.value->>'error_code',
                           error_message=snapshot.value->>'error_message',
                           usage_json=snapshot.value->>'usage_json',
                           duration_ms=(snapshot.value->>'duration_ms')::bigint,
                           finished_at=snapshot.value->>'finished_at',
                           wait_kind=snapshot.value->>'wait_kind',
                           waiting_request_json=snapshot.value->>'waiting_request_json',
                           waiting_revision=snapshot.value->>'waiting_revision',
                           output_failed=COALESCE(
                               (snapshot.value->>'output_failed')::bigint, 0
                           )
                      FROM jsonb_each($3::jsonb) AS snapshot
                     WHERE job.enterprise_id=$1
                       AND job.turn_id=$2
                       AND job.job_id=snapshot.key
                    """,
                    self.identity.enterprise_id,
                    operation["turn_id"],
                    json.dumps(pending_jobs),
                )
            pending_turn = pending.get("turn")
            if isinstance(pending_turn, dict):
                await conn.execute(
                    """
                    UPDATE podium_runtime.turns
                       SET status=$3,
                           stop_reason=$4,
                           exit_code=$5,
                           error_code=$6,
                           error_message=$7,
                           finished_at=$8,
                           duration_ms=$9,
                           usage_json=$10,
                           response_text=$11
                     WHERE enterprise_id=$1 AND turn_id=$2
                    """,
                    self.identity.enterprise_id,
                    operation["turn_id"],
                    pending_turn.get("status"),
                    pending_turn.get("stop_reason"),
                    pending_turn.get("exit_code"),
                    pending_turn.get("error_code"),
                    pending_turn.get("error_message"),
                    pending_turn.get("finished_at"),
                    pending_turn.get("duration_ms"),
                    pending_turn.get("usage_json"),
                    pending_turn.get("response_text"),
                )
            else:
                await conn.execute(
                    """
                    UPDATE podium_runtime.turns
                       SET status=$3,response_text=$4,error_code=$5,error_message=$6,
                           finished_at=$7
                     WHERE enterprise_id=$1 AND turn_id=$2
                    """,
                    self.identity.enterprise_id,
                    operation["turn_id"],
                    state,
                    pending.get("response"),
                    error_code,
                    error_message,
                    pending.get("finished_at"),
                )
            return dict(updated)

    async def mark_checkpoint_failed(
        self,
        operation_id: str,
        owner_epoch: int,
        message: str,
    ) -> dict[str, Any]:
        """Keep the staged result active while the same owner can retry saving."""

        operation_uuid = UUID(operation_id)
        async with self._pool.acquire() as conn, conn.transaction():
            operation = await self._lock_owned_result_operation(conn, operation_uuid, owner_epoch)
            if operation is None:
                raise ManagedConflict("not_found", "operation not found")
            if operation["owner_epoch"] != owner_epoch:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            if operation["state"] in TERMINAL_STATES:
                return dict(operation)
            updated = await conn.fetchrow(
                """
                UPDATE podium_runtime.managed_operations
                   SET state='checkpointing',phase='checkpointing',
                       error_code='provider_state_checkpoint_failed',
                       error_message=$4,updated_at=now()
                 WHERE enterprise_id=$1 AND operation_id=$2 AND owner_epoch=$3
                 RETURNING *
                """,
                self.identity.enterprise_id,
                operation_uuid,
                owner_epoch,
                message,
            )
            if updated is None:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            return dict(updated)

    async def cancel(self, operation_id: str, reason: str) -> tuple[dict[str, Any], bool]:
        """Persist cancellation, including a tombstone when DELETE arrives first."""
        operation_uuid = UUID(operation_id)
        async with self._pool.acquire() as conn, conn.transaction():
            existing = await self._lock_turn_then_operation(conn, operation_uuid)
            if existing is not None:
                if existing["state"] in TERMINAL_STATES:
                    return dict(existing), False
                if existing["site_session_id"] is None or existing["owner_epoch"] is None:
                    raise ManagedConflict("stale_session_owner", "operation has no session owner")
                await self._lock_owner(
                    conn, str(existing["site_session_id"]), existing["owner_epoch"]
                )
                if (
                    existing["state"] == "checkpointing"
                    and existing["processes_reaped"]
                    and existing["pending_result"] is not None
                ):
                    return dict(existing), False
                state = "cancelled" if not existing["ever_spawned"] else existing["state"]
                reaped = not existing["ever_spawned"]
                row = await conn.fetchrow(
                    """
                    UPDATE podium_runtime.managed_operations
                       SET state=$3,processes_reaped=processes_reaped OR $4,
                           cancel_reason=COALESCE(cancel_reason,$5),
                           error_code=CASE WHEN cancel_reason IS NULL AND $5='deadline_exceeded'
                                           THEN 'deadline_exceeded' ELSE error_code END,
                           updated_at=now()
                     WHERE enterprise_id=$1 AND operation_id=$2 RETURNING *
                    """,
                    self.identity.enterprise_id,
                    operation_uuid,
                    state,
                    reaped,
                    reason,
                )
                if row["turn_id"] is not None:
                    await conn.execute(
                        """
                        UPDATE podium_runtime.turns
                           SET status='cancelled',error_code=$3,finished_at=now()::text
                         WHERE enterprise_id=$1 AND turn_id=$2 AND $4::boolean
                        """,
                        self.identity.enterprise_id,
                        row["turn_id"],
                        row["error_code"],
                        row["state"] == "cancelled",
                    )
                return dict(row), True

            # The Site task is the authority for an unknown operation cancel.
            task = await conn.fetchrow(
                """
                SELECT t.session_id,t.owner_epoch,s.owner_instance_id,s.owner_boot_id
                  FROM enterprise_agent_tasks t
                  JOIN enterprise_agent_sessions s
                    ON s.enterprise_id=t.enterprise_id AND s.id=t.session_id
                 WHERE t.enterprise_id=$1 AND t.id=$2
                 FOR UPDATE OF t,s
                """,
                self.identity.enterprise_id,
                operation_uuid,
            )
            if (
                task is None
                or str(task["owner_instance_id"]) != str(self.identity.instance_id)
                or str(task["owner_boot_id"]) != str(self.identity.boot_id)
            ):
                raise ManagedConflict("stale_session_owner", "task is not owned by this instance")
            row = await conn.fetchrow(
                """
                INSERT INTO podium_runtime.managed_operations
                    (enterprise_id,operation_id,site_session_id,instance_id,boot_id,
                     owner_epoch,state,processes_reaped,cancel_reason,error_code)
                VALUES ($1,$2,$3,$4,$5,$6,'cancelled',TRUE,$7,$8)
                RETURNING *
                """,
                self.identity.enterprise_id,
                operation_uuid,
                task["session_id"],
                self.identity.instance_id,
                self.identity.boot_id,
                task["owner_epoch"],
                reason,
                "deadline_exceeded" if reason == "deadline_exceeded" else None,
            )
            return dict(row), True

    async def accept_answer(
        self,
        operation_id: str,
        answer_id: str,
        waiting_revision: str,
        answer: dict[str, Any],
        owner_epoch: int,
    ) -> tuple[dict[str, Any], str | None]:
        """Validate the wait version and record an answer exactly once."""
        digest = request_hash(answer)
        operation_uuid = UUID(operation_id)
        answer_uuid = UUID(answer_id)
        waiting_uuid = UUID(waiting_revision)
        async with self._pool.acquire() as conn, conn.transaction():
            operation = await conn.fetchrow(
                """SELECT * FROM podium_runtime.managed_operations
                    WHERE enterprise_id=$1 AND operation_id=$2 FOR UPDATE""",
                self.identity.enterprise_id,
                operation_uuid,
            )
            if operation is None:
                raise ManagedConflict("not_found", "operation not found")
            await self._lock_owner(conn, str(operation["site_session_id"]), owner_epoch)
            if operation["owner_epoch"] != owner_epoch:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            duplicate = await conn.fetchrow(
                """SELECT * FROM podium_runtime.managed_answers
                    WHERE enterprise_id=$1 AND answer_id=$2 FOR UPDATE""",
                self.identity.enterprise_id,
                answer_uuid,
            )
            if duplicate is not None:
                if (
                    duplicate["operation_id"] != operation_uuid
                    or duplicate["waiting_revision"] != waiting_uuid
                    or bytes(duplicate["request_hash"]) != digest
                ):
                    raise ManagedConflict("answer_conflict", "answer ID has different content")
                duplicate_result = duplicate["result_json"]
                if isinstance(duplicate_result, str):
                    duplicate_result = json.loads(duplicate_result)
                if duplicate_result.get("accepted") is not None:
                    return dict(duplicate_result), None
                if (
                    duplicate["delivery_boot_id"] == self.identity.boot_id
                    and duplicate["delivery_token"] is not None
                ):
                    return dict(duplicate_result), None
                delivery_token = uuid4()
                await conn.execute(
                    """UPDATE podium_runtime.managed_answers
                           SET delivery_boot_id=$3,delivery_token=$4
                         WHERE enterprise_id=$1 AND answer_id=$2""",
                    self.identity.enterprise_id,
                    answer_uuid,
                    self.identity.boot_id,
                    delivery_token,
                )
                return dict(duplicate_result), str(delivery_token)
            if (
                operation["state"] != "waiting_input"
                or operation["waiting_revision"] != waiting_uuid
            ):
                raise ManagedConflict("not_waiting", "the waiting revision is no longer current")
            if operation["waiting_answer_id"] is not None:
                result = {
                    "accepted": False,
                    "code": "not_waiting",
                    "message": "the waiting revision already has an answer",
                }
                await conn.execute(
                    """
                    INSERT INTO podium_runtime.managed_answers
                        (enterprise_id,answer_id,operation_id,waiting_revision,request_hash,
                         result_json,delivery_boot_id,delivery_token)
                    VALUES ($1,$2,$3,$4,$5,$6,$7,NULL)
                    """,
                    self.identity.enterprise_id,
                    answer_uuid,
                    operation_uuid,
                    waiting_uuid,
                    digest,
                    json.dumps(result),
                    self.identity.boot_id,
                )
                return result, None
            result = {"accepted": None, "operation_id": operation_id}
            delivery_token = uuid4()
            await conn.execute(
                """UPDATE podium_runtime.managed_operations
                       SET waiting_answer_id=$3,updated_at=now()
                     WHERE enterprise_id=$1 AND operation_id=$2""",
                self.identity.enterprise_id,
                operation_uuid,
                answer_uuid,
            )
            await conn.execute(
                """
                INSERT INTO podium_runtime.managed_answers
                    (enterprise_id,answer_id,operation_id,waiting_revision,request_hash,
                     result_json,delivery_boot_id,delivery_token)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
                """,
                self.identity.enterprise_id,
                answer_uuid,
                operation_uuid,
                waiting_uuid,
                digest,
                json.dumps(result),
                self.identity.boot_id,
                delivery_token,
            )
            return result, str(delivery_token)

    async def finish_answer(
        self,
        answer_id: str,
        *,
        owner_epoch: int,
        delivery_token: str,
        accepted: bool,
        code: str | None = None,
        message: str | None = None,
    ) -> None:
        """Persist the result of advancing the local waiting operation."""
        result = {"accepted": accepted, "code": code, "message": message}
        async with self._pool.acquire() as conn, conn.transaction():
            operation = await conn.fetchrow(
                """
                SELECT o.site_session_id,o.owner_epoch
                  FROM podium_runtime.managed_answers a
                  JOIN podium_runtime.managed_operations o
                    ON o.enterprise_id=a.enterprise_id AND o.operation_id=a.operation_id
                 WHERE a.enterprise_id=$1 AND a.answer_id=$2
                 FOR UPDATE OF o
                """,
                self.identity.enterprise_id,
                UUID(answer_id),
            )
            if operation is None:
                raise ManagedConflict("not_found", "answer not found")
            await self._lock_owner(conn, str(operation["site_session_id"]), owner_epoch)
            if operation["owner_epoch"] != owner_epoch:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            updated = await conn.execute(
                """UPDATE podium_runtime.managed_answers
                       SET result_json=$3,delivery_token=NULL
                     WHERE enterprise_id=$1 AND answer_id=$2 AND delivery_token=$4""",
                self.identity.enterprise_id,
                UUID(answer_id),
                json.dumps(result),
                UUID(delivery_token),
            )
            if updated == "UPDATE 0":
                raise ManagedConflict("answer_delivery_changed", "answer delivery changed")
            if not accepted:
                await conn.execute(
                    """
                    UPDATE podium_runtime.managed_operations AS operation
                       SET waiting_answer_id=NULL,updated_at=now()
                      FROM podium_runtime.managed_answers AS answer
                     WHERE answer.enterprise_id=$1 AND answer.answer_id=$2
                       AND operation.enterprise_id=answer.enterprise_id
                       AND operation.operation_id=answer.operation_id
                       AND operation.waiting_revision=answer.waiting_revision
                       AND operation.waiting_answer_id=answer.answer_id
                    """,
                    self.identity.enterprise_id,
                    UUID(answer_id),
                )

    async def release_answer(
        self, answer_id: str, *, owner_epoch: int, delivery_token: str
    ) -> None:
        """Release an unfinished answer delivery so the same boot can retry it."""
        async with self._pool.acquire() as conn, conn.transaction():
            operation = await conn.fetchrow(
                """
                SELECT o.site_session_id,o.owner_epoch
                  FROM podium_runtime.managed_answers a
                  JOIN podium_runtime.managed_operations o
                    ON o.enterprise_id=a.enterprise_id AND o.operation_id=a.operation_id
                 WHERE a.enterprise_id=$1 AND a.answer_id=$2
                 FOR UPDATE OF a,o
                """,
                self.identity.enterprise_id,
                UUID(answer_id),
            )
            if operation is None:
                raise ManagedConflict("not_found", "answer not found")
            await self._lock_owner(conn, str(operation["site_session_id"]), owner_epoch)
            if operation["owner_epoch"] != owner_epoch:
                raise ManagedConflict("stale_session_owner", "operation epoch changed")
            await conn.execute(
                """UPDATE podium_runtime.managed_answers SET delivery_token=NULL
                    WHERE enterprise_id=$1 AND answer_id=$2 AND delivery_token=$3
                      AND result_json->>'accepted' IS NULL""",
                self.identity.enterprise_id,
                UUID(answer_id),
                UUID(delivery_token),
            )

    async def recover_boot(self) -> int:
        """Finish started old-boot operations after Site records the new owner boot."""
        recovered = 0
        async with self._pool.acquire() as conn, conn.transaction():
            await self._lock_instance(conn, require_active=False)
            operation_ids = await conn.fetch(
                """
                SELECT operation_id
                  FROM podium_runtime.managed_operations
                 WHERE enterprise_id=$1 AND instance_id=$2 AND boot_id<>$3
                   AND ever_spawned=TRUE AND state=ANY($4::text[])
                 ORDER BY created_at
                """,
                self.identity.enterprise_id,
                self.identity.instance_id,
                self.identity.boot_id,
                list(ACTIVE_STATES),
            )
            for candidate in operation_ids:
                operation = await self._lock_turn_then_operation(conn, candidate["operation_id"])
                if operation is None or operation["state"] not in ACTIVE_STATES:
                    continue
                owner = await conn.fetchrow(
                    """
                    SELECT owner_instance_id,owner_boot_id,owner_epoch
                      FROM enterprise_agent_sessions
                     WHERE enterprise_id=$1 AND id=$2
                     FOR UPDATE
                    """,
                    self.identity.enterprise_id,
                    operation["site_session_id"],
                )
                if (
                    owner is None
                    or owner["owner_instance_id"] != self.identity.instance_id
                    or owner["owner_boot_id"] != self.identity.boot_id
                    or owner["owner_epoch"] < operation["owner_epoch"]
                ):
                    continue
                await self._set_owner_context(
                    conn,
                    operation["site_session_id"],
                    owner["owner_epoch"],
                )
                await conn.execute(
                    """
                    UPDATE podium_runtime.managed_operations
                       SET state='incomplete',phase=NULL,processes_reaped=TRUE,
                           error_code=CASE WHEN state='checkpointing'
                               THEN 'provider_state_checkpoint_failed'
                               ELSE 'server_restarted' END,
                           error_message=CASE WHEN state='checkpointing'
                               THEN 'the previous instance boot lost unsaved provider state'
                               ELSE 'the previous instance boot stopped during execution' END,
                           updated_at=now()
                     WHERE enterprise_id=$1 AND operation_id=$2
                    """,
                    self.identity.enterprise_id,
                    operation["operation_id"],
                )
                if operation["turn_id"] is not None:
                    await conn.execute(
                        """
                        UPDATE podium_runtime.jobs
                           SET status='incomplete',
                               error_code=CASE WHEN $3::boolean
                                   THEN 'provider_state_checkpoint_failed'
                                   ELSE 'server_restarted' END,
                               error_message=CASE WHEN $3::boolean
                                   THEN 'the previous instance boot lost unsaved provider state'
                                   ELSE 'the previous instance boot stopped during execution' END,
                               finished_at=now()::text,wait_kind=NULL,
                               waiting_request_json=NULL,waiting_revision=NULL
                         WHERE enterprise_id=$1 AND turn_id=$2
                           AND status IN ('pending','running','waiting_human')
                        """,
                        self.identity.enterprise_id,
                        operation["turn_id"],
                        operation["state"] == "checkpointing",
                    )
                    await conn.execute(
                        """
                        UPDATE podium_runtime.turns
                           SET status='incomplete',
                               error_code=CASE WHEN $3::boolean
                                   THEN 'provider_state_checkpoint_failed'
                                   ELSE 'server_restarted' END,
                               error_message=CASE WHEN $3::boolean
                                   THEN 'the previous instance boot lost unsaved provider state'
                                   ELSE 'the previous instance boot stopped during execution' END,
                               finished_at=now()::text
                         WHERE enterprise_id=$1 AND turn_id=$2
                        """,
                        self.identity.enterprise_id,
                        operation["turn_id"],
                        operation["state"] == "checkpointing",
                    )
                recovered += 1
        return recovered

    async def runtime_counts(self) -> dict[str, int]:
        async with self._pool.acquire() as conn:
            admitted = await conn.fetchval(
                """SELECT count(*) FROM podium_runtime.managed_operations
                    WHERE enterprise_id=$1 AND instance_id=$2
                      AND state=ANY($3::text[])""",
                self.identity.enterprise_id,
                self.identity.instance_id,
                list(ACTIVE_STATES),
            )
        return {"admitted_turns": admitted}
