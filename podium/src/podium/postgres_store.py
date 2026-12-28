"""PostgreSQL storage adapter for managed Podium runtimes.

The ordinary Store keeps one SQL implementation.  This module gives it the
small aiosqlite-compatible surface it needs while translating SQLite
parameters and the few SQLite expressions used by the repository.  Tenant
isolation is enforced again in PostgreSQL with forced row-level security.

Session-owned writes carry the managed Site session and owner epoch through
context variables.  PostgreSQL validates those values against the Site owner
row before accepting a write, so a task that retained an old epoch cannot
modify runtime state after ownership changes.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import aiosqlite
import asyncpg


class StaleRuntimeOwnerError(RuntimeError):
    """A runtime write used an owner identity that is no longer current."""


@dataclass(frozen=True, slots=True)
class RuntimeOwner:
    """Owner values attached to one managed execution task."""

    site_session_id: UUID
    owner_epoch: int


_runtime_owner: contextvars.ContextVar[RuntimeOwner | None] = contextvars.ContextVar(
    "podium_runtime_owner", default=None
)


@contextlib.contextmanager
def runtime_owner_scope(site_session_id: str | UUID, owner_epoch: int) -> Iterator[None]:
    """Attach one Site session owner to Store work in this async context."""

    token = _runtime_owner.set(RuntimeOwner(UUID(str(site_session_id)), owner_epoch))
    try:
        yield
    finally:
        _runtime_owner.reset(token)


_ENTERPRISE_COLUMN = (
    "enterprise_id UUID NOT NULL DEFAULT current_setting('podium.enterprise_id')::uuid"
)


def _tenant_table(columns: str) -> str:
    return f"{_ENTERPRISE_COLUMN},\n{columns}"


_POSTGRES_SCHEMA_SQL = f"""
CREATE SCHEMA IF NOT EXISTS podium_runtime;
SET search_path TO podium_runtime, public;

CREATE TABLE IF NOT EXISTS meta ({
    _tenant_table('''
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, key)
''')
});
CREATE TABLE IF NOT EXISTS sessions ({
    _tenant_table('''
    _row_id BIGINT GENERATED ALWAYS AS IDENTITY,
    session_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    default_provider TEXT,
    default_workdir TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    default_model TEXT,
    title_source TEXT NOT NULL DEFAULT 'derived',
    PRIMARY KEY (enterprise_id, session_id)
''')
});
CREATE TABLE IF NOT EXISTS bindings ({
    _tenant_table('''
    session_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    agent_session_id TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    conversation TEXT NOT NULL DEFAULT 'main',
    PRIMARY KEY (enterprise_id, session_id, provider, conversation),
    FOREIGN KEY (enterprise_id, session_id)
        REFERENCES sessions (enterprise_id, session_id)
''')
});
CREATE TABLE IF NOT EXISTS turns ({
    _tenant_table('''
    _row_id BIGINT GENERATED ALWAYS AS IDENTITY,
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
        REFERENCES sessions (enterprise_id, session_id)
''')
});
CREATE INDEX IF NOT EXISTS turns_enterprise_session_created
    ON turns (enterprise_id, session_id, created_at);

CREATE TABLE IF NOT EXISTS templates ({
    _tenant_table('''
    name TEXT NOT NULL,
    body_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, name)
''')
});
CREATE TABLE IF NOT EXISTS template_canvas ({
    _tenant_table('''
    name TEXT NOT NULL,
    canvas_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, name)
''')
});
CREATE TABLE IF NOT EXISTS template_write_operations ({
    _tenant_table('''
    request_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    request_fingerprint TEXT NOT NULL,
    result_name TEXT,
    result_json TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, request_id)
''')
});
CREATE TABLE IF NOT EXISTS custom_skins ({
    _tenant_table('''
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    base_skin TEXT,
    colors TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, id),
    UNIQUE (enterprise_id, name)
''')
});

CREATE TABLE IF NOT EXISTS jobs ({
    _tenant_table('''
    _row_id BIGINT GENERATED ALWAYS AS IDENTITY,
    job_id TEXT NOT NULL,
    turn_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'step',
    step_id TEXT NOT NULL,
    iteration BIGINT NOT NULL DEFAULT 1,
    seq BIGINT NOT NULL,
    provider TEXT NOT NULL,
    agent TEXT,
    workdir TEXT NOT NULL,
    conversation TEXT,
    thought_level TEXT,
    prompt_json TEXT NOT NULL,
    prompt_history_json TEXT,
    format_retry_count BIGINT NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    stop_reason TEXT,
    exit_code BIGINT,
    error_code TEXT,
    error_message TEXT,
    baton_instance TEXT,
    baton_version TEXT,
    agent_session_id TEXT,
    usage_json TEXT,
    duration_ms BIGINT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    wait_kind TEXT,
    waiting_request_json TEXT,
    model TEXT,
    inputs_json TEXT,
    attempt_no BIGINT,
    previous_job_id TEXT,
    step_type TEXT,
    output_failed BIGINT NOT NULL DEFAULT 0,
    waiting_revision TEXT,
    PRIMARY KEY (enterprise_id, job_id),
    FOREIGN KEY (enterprise_id, turn_id)
        REFERENCES turns (enterprise_id, turn_id),
    FOREIGN KEY (enterprise_id, session_id)
        REFERENCES sessions (enterprise_id, session_id)
''')
});
CREATE INDEX IF NOT EXISTS jobs_enterprise_turn_seq
    ON jobs (enterprise_id, turn_id, seq);

CREATE TABLE IF NOT EXISTS artifacts ({
    _tenant_table('''
    id BIGINT GENERATED ALWAYS AS IDENTITY,
    turn_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    name TEXT NOT NULL,
    job_id TEXT,
    formatted BIGINT NOT NULL DEFAULT 0,
    format_json TEXT,
    update_mode TEXT NOT NULL DEFAULT 'overwrite',
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '',
    consume TEXT NOT NULL DEFAULT 'always',
    consumed_cohort TEXT,
    consumed_at TEXT,
    source_turn_id TEXT,
    PRIMARY KEY (enterprise_id, id),
    UNIQUE (enterprise_id, turn_id, name),
    FOREIGN KEY (enterprise_id, turn_id)
        REFERENCES turns (enterprise_id, turn_id),
    FOREIGN KEY (enterprise_id, session_id)
        REFERENCES sessions (enterprise_id, session_id)
''')
});
CREATE TABLE IF NOT EXISTS job_transitions ({
    _tenant_table('''
    id BIGINT GENERATED ALWAYS AS IDENTITY,
    turn_id TEXT NOT NULL,
    from_job_id TEXT NOT NULL,
    step_id TEXT NOT NULL,
    matched BIGINT,
    detail_json TEXT NOT NULL,
    next_step_id TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, id),
    FOREIGN KEY (enterprise_id, turn_id)
        REFERENCES turns (enterprise_id, turn_id)
''')
});
CREATE INDEX IF NOT EXISTS job_transitions_enterprise_turn_job
    ON job_transitions (enterprise_id, turn_id, from_job_id);
CREATE TABLE IF NOT EXISTS job_activations ({
    _tenant_table('''
    id BIGINT GENERATED ALWAYS AS IDENTITY,
    turn_id TEXT NOT NULL,
    seq BIGINT NOT NULL,
    wave_seq BIGINT NOT NULL,
    source_job_id TEXT NOT NULL,
    target_step_id TEXT NOT NULL,
    conversation TEXT,
    state TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, id),
    FOREIGN KEY (enterprise_id, turn_id)
        REFERENCES turns (enterprise_id, turn_id)
''')
});
CREATE INDEX IF NOT EXISTS job_activations_enterprise_turn_seq
    ON job_activations (enterprise_id, turn_id, seq);
CREATE INDEX IF NOT EXISTS job_activations_enterprise_turn_target
    ON job_activations (enterprise_id, turn_id, target_step_id);
CREATE TABLE IF NOT EXISTS turn_startup_paths ({
    _tenant_table('''
    id BIGINT GENERATED ALWAYS AS IDENTITY,
    turn_id TEXT NOT NULL,
    path_index BIGINT NOT NULL,
    path_json TEXT NOT NULL,
    input_activation_id BIGINT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, id),
    UNIQUE (enterprise_id, turn_id, path_index),
    FOREIGN KEY (enterprise_id, turn_id)
        REFERENCES turns (enterprise_id, turn_id)
''')
});
CREATE INDEX IF NOT EXISTS turn_startup_paths_enterprise_turn_path
    ON turn_startup_paths (enterprise_id, turn_id, path_index);
CREATE TABLE IF NOT EXISTS conversation_heads ({
    _tenant_table('''
    session_id TEXT NOT NULL,
    history_key TEXT NOT NULL,
    conversation TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, session_id, history_key),
    FOREIGN KEY (enterprise_id, session_id)
        REFERENCES sessions (enterprise_id, session_id)
''')
});
CREATE TABLE IF NOT EXISTS sub_template_histories ({
    _tenant_table('''
    session_id TEXT NOT NULL,
    anchor_turn_id TEXT NOT NULL,
    namespace TEXT NOT NULL,
    conversation TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, session_id, anchor_turn_id, namespace),
    FOREIGN KEY (enterprise_id, session_id)
        REFERENCES sessions (enterprise_id, session_id)
''')
});
CREATE TABLE IF NOT EXISTS job_execution_records ({
    _tenant_table('''
    id BIGINT GENERATED ALWAYS AS IDENTITY,
    job_id TEXT NOT NULL,
    record_index BIGINT NOT NULL,
    record_type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, id),
    UNIQUE (enterprise_id, job_id, record_index),
    FOREIGN KEY (enterprise_id, job_id)
        REFERENCES jobs (enterprise_id, job_id)
''')
});
CREATE TABLE IF NOT EXISTS queued_tasks ({
    _tenant_table('''
    _row_id BIGINT GENERATED ALWAYS AS IDENTITY,
    queue_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    provider TEXT,
    agent TEXT,
    thought_level TEXT,
    workdir TEXT NOT NULL,
    prompt_json TEXT NOT NULL,
    template_name TEXT,
    template_version BIGINT,
    template_json TEXT,
    created_at TEXT NOT NULL,
    model TEXT,
    auto_choose_enabled BIGINT NOT NULL DEFAULT 0,
    input_source TEXT,
    PRIMARY KEY (enterprise_id, queue_id),
    FOREIGN KEY (enterprise_id, session_id)
        REFERENCES sessions (enterprise_id, session_id)
''')
});
CREATE INDEX IF NOT EXISTS queued_tasks_enterprise_session_created
    ON queued_tasks (enterprise_id, session_id, created_at);

CREATE TABLE IF NOT EXISTS messages ({
    _tenant_table('''
    id BIGINT GENERATED ALWAYS AS IDENTITY,
    turn_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    message_id TEXT NOT NULL,
    role TEXT NOT NULL,
    subagent TEXT,
    origin TEXT NOT NULL,
    content_json TEXT NOT NULL,
    content_text TEXT NOT NULL,
    synthetic_message_id BIGINT NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    job_id TEXT,
    request_id TEXT,
    PRIMARY KEY (enterprise_id, id),
    FOREIGN KEY (enterprise_id, turn_id)
        REFERENCES turns (enterprise_id, turn_id),
    FOREIGN KEY (enterprise_id, session_id)
        REFERENCES sessions (enterprise_id, session_id)
''')
});
CREATE INDEX IF NOT EXISTS messages_enterprise_session_id
    ON messages (enterprise_id, session_id, id);
CREATE UNIQUE INDEX IF NOT EXISTS messages_enterprise_identity
    ON messages (enterprise_id, turn_id, message_id, role,
                 COALESCE(subagent, ''), COALESCE(job_id, ''));
CREATE TABLE IF NOT EXISTS events ({
    _tenant_table('''
    seq BIGINT GENERATED ALWAYS AS IDENTITY,
    event_id TEXT NOT NULL,
    turn_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    event TEXT NOT NULL,
    ts TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    job_id TEXT,
    step_id TEXT,
    PRIMARY KEY (enterprise_id, seq),
    UNIQUE (enterprise_id, event_id),
    FOREIGN KEY (enterprise_id, turn_id)
        REFERENCES turns (enterprise_id, turn_id),
    FOREIGN KEY (enterprise_id, session_id)
        REFERENCES sessions (enterprise_id, session_id)
''')
});
CREATE INDEX IF NOT EXISTS events_enterprise_turn_seq
    ON events (enterprise_id, turn_id, seq);
CREATE TABLE IF NOT EXISTS metadata_snapshots ({
    _tenant_table('''
    cache_key TEXT NOT NULL,
    provider TEXT NOT NULL,
    workdir TEXT,
    payload_json TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, cache_key)
''')
});
CREATE TABLE IF NOT EXISTS stats_turns_archive ({
    _tenant_table('''
    _row_id BIGINT GENERATED ALWAYS AS IDENTITY,
    created_at TEXT NOT NULL,
    status TEXT,
    provider TEXT,
    usage_json TEXT,
    turn_id TEXT,
    timing_json TEXT,
    provider_usage_json TEXT,
    PRIMARY KEY (enterprise_id, _row_id)
''')
});
CREATE UNIQUE INDEX IF NOT EXISTS stats_turns_archive_enterprise_turn
    ON stats_turns_archive (enterprise_id, turn_id) WHERE turn_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS stats_jobs_archive ({
    _tenant_table('''
    _row_id BIGINT GENERATED ALWAYS AS IDENTITY,
    kind TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, _row_id)
''')
});
CREATE TABLE IF NOT EXISTS opened_sessions ({
    _tenant_table('''
    session_id TEXT NOT NULL,
    opened_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, session_id),
    FOREIGN KEY (enterprise_id, session_id)
        REFERENCES sessions (enterprise_id, session_id)
''')
});
CREATE TABLE IF NOT EXISTS mcp_servers ({
    _tenant_table('''
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    base_json TEXT,
    overrides_json TEXT NOT NULL DEFAULT '{{}}',
    enabled BIGINT NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, id),
    UNIQUE (enterprise_id, name),
    CHECK (base_json IS NOT NULL OR overrides_json != '{{}}')
''')
});
CREATE TABLE IF NOT EXISTS agents_md_sections ({
    _tenant_table('''
    provider TEXT NOT NULL,
    content TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, provider)
''')
});
CREATE TABLE IF NOT EXISTS skills ({
    _tenant_table('''
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, id),
    UNIQUE (enterprise_id, name)
''')
});
CREATE TABLE IF NOT EXISTS provision_ledger ({
    _tenant_table('''
    provider TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    last_synced_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, provider, kind, name)
''')
});
CREATE TABLE IF NOT EXISTS sync_runs ({
    _tenant_table('''
    id TEXT NOT NULL,
    trigger TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    result_json TEXT,
    PRIMARY KEY (enterprise_id, id)
''')
});
CREATE TABLE IF NOT EXISTS last_selected ({
    _tenant_table('''
    id BIGINT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (enterprise_id, id),
    CHECK (id = 1)
''')
});

CREATE OR REPLACE FUNCTION podium_runtime.current_enterprise()
RETURNS UUID LANGUAGE SQL STABLE AS $$
    SELECT current_setting('podium.enterprise_id')::uuid
$$;

CREATE OR REPLACE FUNCTION podium_runtime.assert_runtime_owner(runtime_session_id TEXT)
RETURNS VOID LANGUAGE plpgsql AS $$
DECLARE
    owner_row RECORD;
    expected_site_session TEXT;
    expected_epoch TEXT;
BEGIN
    EXECUTE
        'SELECT site.id, site.owner_instance_id, site.owner_boot_id, site.owner_epoch '
        'FROM enterprise_agent_sessions AS site '
        'JOIN podium_runtime.managed_sessions AS managed '
        '  ON managed.enterprise_id=site.enterprise_id '
        ' AND managed.site_session_id=site.id '
        'WHERE site.enterprise_id=$1 AND managed.podium_session_id=$2 '
        'FOR UPDATE OF site'
       INTO owner_row
      USING podium_runtime.current_enterprise(), runtime_session_id;
    IF owner_row IS NULL
       OR owner_row.owner_instance_id::text != current_setting('podium.instance_id')
       OR owner_row.owner_boot_id::text != current_setting('podium.boot_id') THEN
        RAISE EXCEPTION 'stale runtime owner for session %', runtime_session_id
            USING ERRCODE = '55000';
    END IF;
    expected_site_session := current_setting('podium.owner_site_session_id', true);
    IF expected_site_session IS NULL OR expected_site_session = '' THEN
        RAISE EXCEPTION 'runtime owner session is required for session %', runtime_session_id
            USING ERRCODE = '55000';
    END IF;
    IF owner_row.id::text != expected_site_session THEN
        RAISE EXCEPTION 'stale runtime owner for session %', runtime_session_id
            USING ERRCODE = '55000';
    END IF;
    expected_epoch := current_setting('podium.owner_epoch', true);
    IF expected_epoch IS NULL OR expected_epoch = '' THEN
        RAISE EXCEPTION 'runtime owner epoch is required for session %', runtime_session_id
            USING ERRCODE = '55000';
    END IF;
    IF owner_row.owner_epoch != expected_epoch::bigint THEN
        RAISE EXCEPTION 'stale runtime owner epoch for session %', runtime_session_id
            USING ERRCODE = '55000';
    END IF;
END
$$;

CREATE OR REPLACE FUNCTION podium_runtime.check_runtime_owner()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
    runtime_session_id TEXT;
    runtime_turn_id TEXT;
    runtime_job_id TEXT;
BEGIN
    IF TG_TABLE_NAME IN (
        'sessions', 'bindings', 'turns', 'jobs', 'artifacts', 'queued_tasks',
        'messages', 'events', 'conversation_heads', 'sub_template_histories',
        'opened_sessions'
    ) THEN
        runtime_session_id := CASE
            WHEN TG_TABLE_NAME = 'sessions'
                THEN COALESCE(to_jsonb(NEW)->>'session_id', to_jsonb(OLD)->>'session_id')
            ELSE COALESCE(to_jsonb(NEW)->>'session_id', to_jsonb(OLD)->>'session_id')
        END;
    ELSIF TG_TABLE_NAME IN (
        'job_transitions', 'job_activations', 'turn_startup_paths'
    ) THEN
        runtime_turn_id := COALESCE(to_jsonb(NEW)->>'turn_id', to_jsonb(OLD)->>'turn_id');
        SELECT session_id INTO runtime_session_id
          FROM podium_runtime.turns
         WHERE enterprise_id=podium_runtime.current_enterprise()
           AND turn_id=runtime_turn_id;
    ELSIF TG_TABLE_NAME = 'job_execution_records' THEN
        runtime_job_id := COALESCE(to_jsonb(NEW)->>'job_id', to_jsonb(OLD)->>'job_id');
        SELECT session_id INTO runtime_session_id
          FROM podium_runtime.jobs
         WHERE enterprise_id=podium_runtime.current_enterprise()
           AND job_id=runtime_job_id;
    END IF;
    IF runtime_session_id IS NULL THEN
        RAISE EXCEPTION 'runtime session owner could not be resolved for %', TG_TABLE_NAME
            USING ERRCODE = '55000';
    END IF;
    PERFORM podium_runtime.assert_runtime_owner(runtime_session_id);
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END
$$;

CREATE OR REPLACE FUNCTION podium_runtime.finalize_managed_turn()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
    managed_state TEXT;
    pending_jobs JSONB;
BEGIN
    IF NEW.status NOT IN ('completed', 'failed', 'cancelled', 'incomplete', 'error')
       OR OLD.status IN ('completed', 'failed', 'cancelled', 'incomplete', 'error') THEN
        RETURN NEW;
    END IF;
    managed_state := CASE WHEN NEW.status = 'error' THEN 'failed' ELSE NEW.status END;
    SELECT COALESCE(
               jsonb_object_agg(
                   job_id,
                   to_jsonb(job_row) || jsonb_build_object(
                       'status', CASE
                           WHEN managed_state='cancelled' THEN 'cancelled'
                           ELSE 'incomplete'
                       END,
                       'error_code', COALESCE(
                           error_code, NEW.error_code, 'turn_terminated'
                       ),
                       'error_message', COALESCE(error_message, NEW.error_message),
                       'finished_at', COALESCE(finished_at, NEW.finished_at),
                       'wait_kind', NULL,
                       'waiting_request_json', NULL,
                       'waiting_revision', NULL
                   )
               ),
               '{{}}'::jsonb
           )
      INTO pending_jobs
      FROM podium_runtime.jobs AS job_row
     WHERE enterprise_id=NEW.enterprise_id
       AND turn_id=NEW.turn_id
       AND status IN ('pending', 'running', 'waiting_human');
    UPDATE podium_runtime.managed_operations
       SET state='checkpointing',
           phase='checkpointing',
           waiting_revision=NULL,
           waiting_answer_id=NULL,
           waiting=NULL,
           pending_result=COALESCE(pending_result, '{{}}'::jsonb) || jsonb_build_object(
               'state', managed_state,
               'response', NEW.response_text,
               'error', CASE
                   WHEN cancel_reason='deadline_exceeded' THEN jsonb_build_object(
                       'code', 'deadline_exceeded',
                       'message', NEW.error_message
                   )
                   WHEN NEW.error_code IS NULL AND NEW.error_message IS NULL THEN NULL
                   ELSE jsonb_build_object(
                       'code', NEW.error_code,
                       'message', NEW.error_message
                   )
               END,
               'finished_at', COALESCE(NEW.finished_at, now()::text),
               'turn', to_jsonb(NEW),
               'jobs', pending_jobs
           ),
           updated_at=now()
     WHERE enterprise_id=NEW.enterprise_id
       AND turn_id=NEW.turn_id
       AND owner_epoch=current_setting('podium.owner_epoch', true)::bigint
       AND state IN ('accepted', 'running', 'waiting_input', 'checkpointing');
    IF FOUND THEN
        NEW.status := OLD.status;
        NEW.stop_reason := OLD.stop_reason;
        NEW.exit_code := OLD.exit_code;
        NEW.error_code := OLD.error_code;
        NEW.error_message := OLD.error_message;
        NEW.finished_at := OLD.finished_at;
        NEW.duration_ms := OLD.duration_ms;
        NEW.usage_json := OLD.usage_json;
        NEW.response_text := OLD.response_text;
    END IF;
    RETURN NEW;
END
$$;
"""


_RUNTIME_TABLES = (
    "agents_md_sections",
    "artifacts",
    "bindings",
    "conversation_heads",
    "custom_skins",
    "events",
    "job_activations",
    "job_execution_records",
    "job_transitions",
    "jobs",
    "last_selected",
    "mcp_servers",
    "messages",
    "meta",
    "metadata_snapshots",
    "opened_sessions",
    "provision_ledger",
    "queued_tasks",
    "sessions",
    "skills",
    "stats_jobs_archive",
    "stats_turns_archive",
    "sub_template_histories",
    "sync_runs",
    "template_canvas",
    "template_write_operations",
    "templates",
    "turn_startup_paths",
    "turns",
)

_SESSION_OWNED_TABLES = (
    "artifacts",
    "bindings",
    "conversation_heads",
    "events",
    "job_activations",
    "job_execution_records",
    "job_transitions",
    "jobs",
    "messages",
    "opened_sessions",
    "queued_tasks",
    "sessions",
    "sub_template_histories",
    "turn_startup_paths",
    "turns",
)


def _rls_sql() -> str:
    statements: list[str] = []
    for table in _RUNTIME_TABLES:
        policy = f"{table}_enterprise"
        statements.extend(
            (
                f"ALTER TABLE podium_runtime.{table} ENABLE ROW LEVEL SECURITY",
                f"ALTER TABLE podium_runtime.{table} FORCE ROW LEVEL SECURITY",
                (
                    "DO $$ BEGIN "
                    f"CREATE POLICY {policy} ON podium_runtime.{table} "
                    "USING (enterprise_id = podium_runtime.current_enterprise()) "
                    "WITH CHECK (enterprise_id = podium_runtime.current_enterprise()); "
                    "EXCEPTION WHEN duplicate_object THEN NULL; END $$"
                ),
            )
        )
    return ";\n".join(statements) + ";"


def _owner_trigger_sql() -> str:
    statements: list[str] = []
    for table in _SESSION_OWNED_TABLES:
        trigger = f"{table}_runtime_owner"
        statements.append(
            "DO $$ BEGIN "
            f"CREATE TRIGGER {trigger} BEFORE INSERT OR UPDATE OR DELETE "
            f"ON podium_runtime.{table} FOR EACH ROW "
            "EXECUTE FUNCTION podium_runtime.check_runtime_owner(); "
            "EXCEPTION WHEN duplicate_object THEN NULL; END $$"
        )
    statements.extend(
        (
            "DROP TRIGGER IF EXISTS turns_managed_terminal ON podium_runtime.turns",
            "CREATE TRIGGER turns_managed_terminal BEFORE UPDATE OF status "
            "ON podium_runtime.turns FOR EACH ROW "
            "EXECUTE FUNCTION podium_runtime.finalize_managed_turn()",
        )
    )
    return ";\n".join(statements) + ";"


_CONFLICT_RE = re.compile(r"ON\s+CONFLICT\s*\(([^)]+)\)", re.IGNORECASE)
_INSERT_RE = re.compile(r"^\s*INSERT\s+INTO\s+([a-z_]+)", re.IGNORECASE)


def _replace_placeholders(sql: str) -> str:
    """Replace SQLite question-mark parameters without touching quoted text."""

    output: list[str] = []
    quoted: str | None = None
    number = 0
    index = 0
    while index < len(sql):
        char = sql[index]
        if quoted is not None:
            output.append(char)
            if char == quoted:
                if index + 1 < len(sql) and sql[index + 1] == quoted:
                    output.append(sql[index + 1])
                    index += 1
                else:
                    quoted = None
        elif char in ("'", '"'):
            quoted = char
            output.append(char)
        elif char == "?":
            number += 1
            output.append(f"${number}")
        else:
            output.append(char)
        index += 1
    return "".join(output)


def _json_extract(sql: str) -> str:
    pattern = re.compile(
        r"json_extract\(\s*([a-zA-Z_][a-zA-Z0-9_.]*)\s*,\s*'\$\.([a-zA-Z0-9_.]+)'\s*\)",
        re.IGNORECASE,
    )

    def replace(match: re.Match[str]) -> str:
        path = ",".join(match.group(2).split("."))
        return f"({match.group(1)}::jsonb #>> '{{{path}}}')"

    return pattern.sub(replace, sql)


def _json_type(sql: str) -> str:
    pattern = re.compile(
        r"json_type\(\s*([a-zA-Z_][a-zA-Z0-9_.]*)\s*,\s*'\$\.([a-zA-Z0-9_.]+)'\s*\)",
        re.IGNORECASE,
    )

    def replace(match: re.Match[str]) -> str:
        path = ",".join(match.group(2).split("."))
        return f"jsonb_typeof({match.group(1)}::jsonb #> '{{{path}}}')"

    return pattern.sub(replace, sql).replace("= 'text'", "= 'string'")


def translate_sql(sql: str) -> str:
    """Translate the SQLite subset used by Store into PostgreSQL SQL."""

    translated = sql.strip()
    if translated.upper() == "BEGIN IMMEDIATE":
        return "BEGIN"
    translated = re.sub(r"\bifnull\s*\(", "COALESCE(", translated, flags=re.IGNORECASE)
    translated = _json_type(_json_extract(translated))
    translated = translated.replace("s.rowid", "s._row_id")
    translated = translated.replace("t.rowid", "t._row_id")
    translated = translated.replace("a.rowid", "a._row_id")
    translated = re.sub(r"\bMAX\(rowid\)", "MAX(_row_id)", translated, flags=re.IGNORECASE)
    translated = re.sub(r"\browid\b", "_row_id", translated, flags=re.IGNORECASE)
    translated = re.sub(r"\bLIKE\b", "ILIKE", translated, flags=re.IGNORECASE)
    translated = translated.replace("INSERT OR IGNORE INTO", "INSERT INTO")
    if re.search(r"INSERT\s+INTO\s+opened_sessions", translated, re.IGNORECASE):
        translated += " ON CONFLICT DO NOTHING"
    if re.search(r"INSERT\s+INTO\s+sub_template_histories", translated, re.IGNORECASE):
        translated += " ON CONFLICT DO NOTHING"
    if re.search(r"INSERT\s+OR\s+REPLACE\s+INTO\s+provision_ledger", sql, re.IGNORECASE):
        translated = re.sub(
            r"INSERT\s+OR\s+REPLACE\s+INTO",
            "INSERT INTO",
            translated,
            flags=re.IGNORECASE,
        )
        translated += (
            " ON CONFLICT (enterprise_id, provider, kind, name)"
            " DO UPDATE SET last_synced_at=excluded.last_synced_at"
        )
    translated = _CONFLICT_RE.sub(
        lambda match: (
            match.group(0)
            if "enterprise_id" in match.group(1)
            else f"ON CONFLICT (enterprise_id, {match.group(1)})"
        ),
        translated,
    )
    translated = translated.replace(
        "(template_canvas.canvas_json::jsonb #>> '{version}') != 3",
        "((template_canvas.canvas_json::jsonb #>> '{version}')::bigint) != 3",
    ).replace(
        "(excluded.canvas_json::jsonb #>> '{version}') = 3",
        "((excluded.canvas_json::jsonb #>> '{version}')::bigint) = 3",
    )
    insert_match = _INSERT_RE.match(translated)
    if insert_match and " RETURNING " not in translated.upper():
        table = insert_match.group(1).lower()
        returning = {"job_activations": "id", "messages": "id"}.get(table)
        if returning is not None:
            translated += f" RETURNING {returning}"
    return _replace_placeholders(translated)


def _row_count(status: str) -> int:
    tail = status.rsplit(" ", 1)[-1]
    return int(tail) if tail.isdigit() else 0


class PostgresCursor:
    """Small cursor result compatible with Store's aiosqlite usage."""

    def __init__(self, rows: Sequence[asyncpg.Record], status: str) -> None:
        self._rows = list(rows)
        self._index = 0
        self.rowcount = len(self._rows) if self._rows else _row_count(status)
        self.lastrowid = self._rows[0][0] if self._rows else None
        self.description = (
            [(name, None, None, None, None, None, None) for name, _value in self._rows[0].items()]
            if self._rows
            else []
        )

    async def fetchone(self) -> asyncpg.Record | None:
        if self._index >= len(self._rows):
            return None
        row = self._rows[self._index]
        self._index += 1
        return row

    async def fetchall(self) -> list[asyncpg.Record]:
        rows = self._rows[self._index :]
        self._index = len(self._rows)
        return rows

    def __aiter__(self) -> PostgresCursor:
        return self

    async def __anext__(self) -> asyncpg.Record:
        row = await self.fetchone()
        if row is None:
            raise StopAsyncIteration
        return row


class _ExecuteResult:
    def __init__(self, connection: PostgresConnection, sql: str, args: Sequence[Any]) -> None:
        self._connection = connection
        self._sql = sql
        self._args = args
        self._cursor: PostgresCursor | None = None

    async def _run(self) -> PostgresCursor:
        if self._cursor is None:
            self._cursor = await self._connection._execute(self._sql, self._args)
        return self._cursor

    def __await__(self):
        return self._run().__await__()

    async def __aenter__(self) -> PostgresCursor:
        return await self._run()

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        return None


class PostgresConnection:
    """One tenant-bound asyncpg connection with the Store connection API."""

    managed_runtime = True

    def __init__(self, connection: asyncpg.Connection, enterprise_id: UUID) -> None:
        self._connection = connection
        self._enterprise_id = enterprise_id
        self._lock = asyncio.Lock()
        self._transaction_open = False

    def execute(self, sql: str, parameters: Sequence[Any] = ()) -> _ExecuteResult:
        return _ExecuteResult(self, sql, parameters)

    async def execute_fetchall(self, sql: str, parameters: Sequence[Any] = ()) -> list:
        """Run one SELECT to completion and return every row (the Store _fetch_one / _fetch_all entry point)."""
        cursor = await self._execute(sql, parameters)
        return list(await cursor.fetchall())

    async def executemany(self, sql: str, parameters: Iterable[Sequence[Any]]) -> None:
        translated = translate_sql(sql)
        async with self._lock:
            await self._begin_implicit()
            await self._set_owner_settings()
            await self._connection.executemany(translated, list(parameters))

    async def executescript(self, sql: str) -> None:
        async with self._lock:
            await self._begin_implicit()
            await self._connection.execute(sql)

    async def commit(self) -> None:
        async with self._lock:
            if self._transaction_open:
                await self._connection.execute("COMMIT")
                self._transaction_open = False

    async def rollback(self) -> None:
        async with self._lock:
            if self._transaction_open or self._connection.is_in_transaction():
                await self._connection.execute("ROLLBACK")
                self._transaction_open = False

    async def _begin_implicit(self) -> None:
        if not self._transaction_open:
            await self._connection.execute("BEGIN")
            self._transaction_open = True

    async def _set_owner_settings(self) -> None:
        owner = _runtime_owner.get()
        await self._connection.execute(
            "SELECT set_config('podium.owner_site_session_id', $1, false),"
            " set_config('podium.owner_epoch', $2, false)",
            str(owner.site_session_id) if owner is not None else "",
            str(owner.owner_epoch) if owner is not None else "",
        )

    async def _execute(self, sql: str, parameters: Sequence[Any]) -> PostgresCursor:
        translated = translate_sql(sql)
        upper = translated.lstrip().upper()
        async with self._lock:
            if upper == "BEGIN":
                await self._begin_implicit()
                return PostgresCursor([], "BEGIN")
            if upper == "COMMIT":
                if self._transaction_open:
                    await self._connection.execute("COMMIT")
                    self._transaction_open = False
                return PostgresCursor([], "COMMIT")
            if upper == "ROLLBACK":
                if self._transaction_open:
                    await self._connection.execute("ROLLBACK")
                    self._transaction_open = False
                return PostgresCursor([], "ROLLBACK")
            returns_rows = upper.startswith(("SELECT", "WITH")) or " RETURNING " in upper
            if not returns_rows:
                await self._begin_implicit()
            await self._set_owner_settings()
            try:
                if returns_rows:
                    rows = await self._connection.fetch(translated, *parameters)
                    return PostgresCursor(rows, f"SELECT {len(rows)}")
                status = await self._connection.execute(translated, *parameters)
                return PostgresCursor([], status)
            except asyncpg.PostgresError as exc:
                if self._transaction_open:
                    await self._connection.execute("ROLLBACK")
                    self._transaction_open = False
                if exc.sqlstate == "55000" and "runtime owner" in str(exc):
                    raise StaleRuntimeOwnerError(str(exc)) from exc
                if isinstance(exc, asyncpg.IntegrityConstraintViolationError):
                    raise aiosqlite.IntegrityError(str(exc)) from exc
                raise


class PostgresDatabase:
    """Open and initialize the managed PostgreSQL runtime Store connections."""

    def __init__(
        self,
        database_url: str,
        enterprise_id: UUID,
        instance_id: UUID,
        boot_id: UUID,
    ) -> None:
        self._database_url = database_url
        self.enterprise_id = enterprise_id
        self.instance_id = instance_id
        self.boot_id = boot_id
        self._main_raw: asyncpg.Connection | None = None
        self._txn_raw: asyncpg.Connection | None = None
        self.connection: PostgresConnection | None = None
        self.txn_connection: PostgresConnection | None = None

    async def connect(self) -> None:
        self._main_raw = await asyncpg.connect(self._database_url)
        self._txn_raw = await asyncpg.connect(self._database_url)
        for raw in (self._main_raw, self._txn_raw):
            await raw.execute("SET search_path TO podium_runtime, public")
            await raw.execute(
                "SELECT set_config('podium.enterprise_id', $1, false),"
                " set_config('podium.instance_id', $2, false),"
                " set_config('podium.boot_id', $3, false)",
                str(self.enterprise_id),
                str(self.instance_id),
                str(self.boot_id),
            )
        self.connection = PostgresConnection(self._main_raw, self.enterprise_id)
        self.txn_connection = PostgresConnection(self._txn_raw, self.enterprise_id)

    async def init_schema(self) -> None:
        if self._main_raw is None:
            raise RuntimeError("PostgreSQL runtime database is not connected")
        await self._main_raw.execute(_POSTGRES_SCHEMA_SQL)
        await self._main_raw.execute(_rls_sql())
        await self._main_raw.execute(_owner_trigger_sql())
        await self._main_raw.execute(
            "INSERT INTO podium_runtime.meta(key,value) VALUES('schema_version','31')"
            " ON CONFLICT(enterprise_id,key) DO UPDATE SET value=excluded.value"
        )

    async def close(self) -> None:
        for raw in (self._txn_raw, self._main_raw):
            if raw is not None:
                await raw.close()
