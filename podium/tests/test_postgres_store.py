"""PostgreSQL runtime schema and SQL adapter checks."""

from __future__ import annotations

import re
from inspect import getsource
from uuid import uuid4

import pytest

from podium.managed_store import ManagedIdentity, ManagedStore
from podium.postgres_store import (
    _POSTGRES_SCHEMA_SQL,
    _RUNTIME_TABLES,
    _owner_trigger_sql,
    _rls_sql,
    translate_sql,
)
from podium.store import Store


def test_postgres_schema_declares_every_runtime_table_with_enterprise_key() -> None:
    table_names = set(re.findall(r"CREATE TABLE IF NOT EXISTS ([a-z_]+)", _POSTGRES_SCHEMA_SQL))
    assert table_names == set(_RUNTIME_TABLES)
    assert len(table_names) == 29
    for table in table_names:
        declaration = _POSTGRES_SCHEMA_SQL.split(f"CREATE TABLE IF NOT EXISTS {table} (", 1)[
            1
        ].split(");", 1)[0]
        assert "enterprise_id UUID NOT NULL" in declaration
        assert "PRIMARY KEY (enterprise_id" in declaration


def test_postgres_schema_forces_enterprise_policies_and_owner_triggers() -> None:
    rls = _rls_sql()
    for table in _RUNTIME_TABLES:
        assert f"ALTER TABLE podium_runtime.{table} FORCE ROW LEVEL SECURITY" in rls
        assert f"CREATE POLICY {table}_enterprise" in rls
    triggers = _owner_trigger_sql()
    assert "sessions_runtime_owner" in triggers
    assert "turns_runtime_owner" in triggers
    assert "jobs_runtime_owner" in triggers
    assert "job_execution_records_runtime_owner" in triggers
    assert "turns_managed_terminal" in triggers
    assert "turns_managed_terminal BEFORE UPDATE OF status" in triggers
    assert "DROP TRIGGER IF EXISTS turns_managed_terminal" in triggers
    assert "runtime owner session is required" in _POSTGRES_SCHEMA_SQL
    assert "runtime owner epoch is required" in _POSTGRES_SCHEMA_SQL
    assert "UPDATE podium_runtime.managed_operations" in _POSTGRES_SCHEMA_SQL
    assert "FROM podium_runtime.jobs AS job_row" in _POSTGRES_SCHEMA_SQL
    terminal_function = _POSTGRES_SCHEMA_SQL.split(
        "CREATE OR REPLACE FUNCTION podium_runtime.finalize_managed_turn()", 1
    )[1].split("$$;", 1)[0]
    assert "SET state='checkpointing'" in terminal_function
    assert "'turn', to_jsonb(NEW)" in terminal_function
    assert "'jobs', pending_jobs" in terminal_function
    assert "NEW.status := OLD.status" in terminal_function
    assert "processes_reaped=TRUE" not in terminal_function


@pytest.mark.asyncio
async def test_managed_store_locks_turn_before_operation() -> None:
    class RecordingConnection:
        def __init__(self) -> None:
            self.queries: list[str] = []

        async def fetchrow(self, query, *_values):
            self.queries.append(query)
            if "SELECT turn_id FROM podium_runtime.managed_operations" in query:
                return {"turn_id": "tn_managed"}
            if "SELECT turn_id FROM podium_runtime.turns" in query:
                return {"turn_id": "tn_managed"}
            return {"turn_id": "tn_managed", "state": "running"}

    identity = ManagedIdentity(uuid4(), uuid4(), uuid4())
    store = ManagedStore(None, identity, 1)  # type: ignore[arg-type]
    connection = RecordingConnection()

    row = await store._lock_turn_then_operation(  # noqa: SLF001
        connection,  # type: ignore[arg-type]
        uuid4(),
    )

    assert row is not None
    assert "managed_operations" in connection.queries[0]
    assert "FOR UPDATE" not in connection.queries[0]
    assert "turns" in connection.queries[1]
    assert "FOR UPDATE" in connection.queries[1]
    assert "managed_operations" in connection.queries[2]
    assert "FOR UPDATE" in connection.queries[2]


@pytest.mark.asyncio
async def test_managed_result_locks_turn_and_owner_before_operation() -> None:
    enterprise_id = uuid4()
    instance_id = uuid4()
    boot_id = uuid4()
    site_session_id = uuid4()

    class RecordingConnection:
        def __init__(self) -> None:
            self.queries: list[str] = []

        async def fetchrow(self, query, *_values):
            self.queries.append(query)
            if "SELECT turn_id,site_session_id" in query:
                return {
                    "turn_id": "tn_managed",
                    "site_session_id": site_session_id,
                }
            if "FROM enterprise_agent_sessions" in query:
                return {
                    "owner_instance_id": instance_id,
                    "owner_boot_id": boot_id,
                    "owner_epoch": 4,
                }
            return {
                "turn_id": "tn_managed",
                "site_session_id": site_session_id,
                "owner_epoch": 4,
                "state": "running",
            }

        async def execute(self, _query, *_values):
            return None

    store = ManagedStore(
        None,  # type: ignore[arg-type]
        ManagedIdentity(enterprise_id, instance_id, boot_id),
        1,
    )
    connection = RecordingConnection()

    row = await store._lock_owned_result_operation(  # noqa: SLF001
        connection,  # type: ignore[arg-type]
        uuid4(),
        4,
    )

    assert row is not None
    assert "managed_operations" in connection.queries[0]
    assert "FOR UPDATE" not in connection.queries[0]
    assert "turns" in connection.queries[1]
    assert "FOR UPDATE" in connection.queries[1]
    assert "enterprise_agent_sessions" in connection.queries[2]
    assert "FOR UPDATE" in connection.queries[2]
    assert "managed_operations" in connection.queries[3]
    assert "FOR UPDATE" in connection.queries[3]


def test_managed_cancel_never_clears_process_reaping() -> None:
    cancel_source = getsource(ManagedStore.cancel)

    assert "processes_reaped=processes_reaped OR $4" in cancel_source
    assert 'existing["state"] == "checkpointing"' in cancel_source
    assert 'existing["processes_reaped"]' in cancel_source
    assert 'existing["pending_result"] is not None' in cancel_source


def test_checkpoint_commit_updates_pointer_bindings_and_result_in_one_transaction() -> None:
    source = getsource(ManagedStore.commit_checkpoint)

    assert "conn.transaction()" in source
    assert "UPDATE enterprise_agent_sessions" in source
    assert "checkpoint_manifest_sha256" in source
    assert "checkpoint_bindings" in source
    assert "UPDATE podium_runtime.managed_operations" in source
    assert "UPDATE podium_runtime.jobs AS job" in source
    assert "UPDATE podium_runtime.turns" in source
    assert "pending_result=NULL" in source


def test_translate_sql_keeps_quoted_question_marks_and_numbers_parameters() -> None:
    translated = translate_sql(
        "SELECT '?' AS literal FROM turns WHERE turn_id=? AND status IN (?,?)"
    )
    assert translated == ("SELECT '?' AS literal FROM turns WHERE turn_id=$1 AND status IN ($2,$3)")


def test_translate_sql_uses_enterprise_conflicts_and_postgres_json() -> None:
    translated = translate_sql(
        "INSERT INTO bindings(session_id,provider,agent_session_id,updated_at,conversation)"
        " VALUES (?,?,?,?,?) ON CONFLICT(session_id,provider,conversation)"
        " DO UPDATE SET agent_session_id=excluded.agent_session_id"
    )
    assert "ON CONFLICT (enterprise_id, session_id,provider,conversation)" in translated
    assert "VALUES ($1,$2,$3,$4,$5)" in translated

    json_sql = translate_sql(
        "SELECT json_extract(payload_json, '$.data.role') FROM events "
        "WHERE json_type(payload_json, '$.data.message_id') = 'text'"
    )
    assert "payload_json::jsonb #>> '{data,role}'" in json_sql
    assert "jsonb_typeof(payload_json::jsonb #> '{data,message_id}') = 'string'" in json_sql


def test_translate_sql_replaces_sqlite_insert_and_row_order_features() -> None:
    ignored = translate_sql(
        "INSERT OR IGNORE INTO opened_sessions(session_id,opened_at) VALUES (?,?)"
    )
    assert ignored.endswith("ON CONFLICT DO NOTHING")

    replaced = translate_sql(
        "INSERT OR REPLACE INTO provision_ledger(provider,kind,name,last_synced_at)"
        " VALUES (?,?,?,?)"
    )
    assert "INSERT INTO provision_ledger" in replaced
    assert "ON CONFLICT (enterprise_id, provider, kind, name)" in replaced

    ordered = translate_sql("SELECT * FROM turns t ORDER BY t.rowid DESC")
    assert "ORDER BY t._row_id DESC" in ordered


def test_managed_startup_filter_uses_instance_and_boot() -> None:
    class ManagedConnection:
        managed_runtime = True

    connection = ManagedConnection()
    clause = Store(connection)._managed_operation_filter("turns.turn_id")
    assert "turns.turn_id IN" in clause
    assert "operation.instance_id=current_setting('podium.instance_id')::uuid" in clause
    assert "operation.boot_id=current_setting('podium.boot_id')::uuid" in clause
