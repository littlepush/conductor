"""The SQLite storage foundation (design doc D4 / §7.1).

A single aiosqlite connection + WAL; the schema_version is recorded in the
meta table. A new database gets the complete v4 shape created in one go (all
IF NOT EXISTS, harmless on repeated startups); a v1 legacy database gets one
v1→v2 migration at startup: 4 new orchestration tables (templates / jobs /
artifacts / job_transitions), and turns / bindings go through "create a new
table and copy" due to constraint changes (provider drops NOT NULL, the
bindings primary key extends with the conversation slot; existing data is
fully preserved), while messages / events get new columns directly. The
migration runs inside one transaction: a mid-way failure rolls back the whole
and does not corrupt the database; the version guard guarantees it runs only
once and startups are repeatable.

A v2 legacy database gets the messages dedup unique index added at startup
(v2→v3); a v3 legacy database gets three nullable columns added at startup
(v3→v4): jobs.wait_kind, jobs.waiting_request_json, and turns.resumed_from.
All three columns are nullable; NULL on old rows is the default value, a
non-destructive migration. A v4 legacy database gets the job_activations table
added at startup (v4→v5, the activation registration of the orchestration
join): a pure new table that does not touch existing data; the CREATE TABLE
statement is in the complete schema above (IF NOT EXISTS, harmless when run
repeatedly). A v5 legacy database gets the queued_tasks table added at
startup (v5→v6, the in-session task queue): likewise a pure new table that
does not touch existing data; the CREATE TABLE statement is in the complete
schema above (IF NOT EXISTS, harmless when run repeatedly). A v6 legacy
database gets four nullable model columns added at startup (v6→v7, Issue #21).
A v7 legacy database gets the tool_calls.subagent column added at startup
(v7→v8, Issue #51: the owning subagent of a tool call snapshot): nullable,
NULL on old rows (a tool call without a subagent attribution), a
non-destructive migration.
Schema v27 adds messages.request_id so a human answer can refer to the exact
agent request it resolves. Existing messages keep NULL.
Schema v28 stores turn input sources and startup paths, and permits the
system-managed original requirement artifact to have no producing job.
Schema v29 adds jobs.output_failed so a step whose output processing failed
after the agent finished is recorded at failure time; the resume judgment
reads this flag instead of mistaking the agent's completed job for a reached
goal.
Schema v30 stores the in-progress and final timing documents on turns, and
preserves the final timing and provider usage documents when a turn is
archived. Archived turn identifiers are unique when present, while existing
archive rows may keep a NULL identifier.

This module handles only the SQLite connection, tables, and migrations. The
business table reads and writes belong to the store repository layer; managed
PostgreSQL connection and schema handling live in postgres_store.py.

Usage examples:
    db = Database(config.db_path)
    await db.connect()
    await db.init_schema()
    ...
    await db.close()
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import aiosqlite

SCHEMA_VERSION = 31

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id       TEXT PRIMARY KEY,
    title            TEXT NOT NULL DEFAULT '',
    default_provider TEXT,
    default_workdir  TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    -- schema v7: the session-level default model (Issue #21; single-mode turns fall back to it)
    default_model    TEXT,
    -- schema v12: where the current title came from ('derived' at creation, 'user' after a
    -- manual rename, 'provider' after an agent-side title update); guards provider titles
    -- from clobbering a user rename
    title_source     TEXT NOT NULL DEFAULT 'derived'
);

CREATE TABLE IF NOT EXISTS bindings (
    session_id       TEXT NOT NULL,
    provider         TEXT NOT NULL,
    agent_session_id TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    conversation     TEXT NOT NULL DEFAULT 'main',
    PRIMARY KEY (session_id, provider, conversation)
);

CREATE TABLE IF NOT EXISTS turns (
    turn_id           TEXT PRIMARY KEY,
    session_id        TEXT NOT NULL,
    provider          TEXT,
    agent             TEXT,
    thought_level     TEXT,
    workdir           TEXT NOT NULL,
    prompt_json       TEXT NOT NULL,
    status            TEXT NOT NULL,
    stop_reason       TEXT,
    exit_code         INTEGER,
    baton_instance    TEXT,
    baton_version     TEXT,
    agent_session_id  TEXT,
    error_code        TEXT,
    error_message     TEXT,
    created_at        TEXT NOT NULL,
    started_at        TEXT,
    finished_at       TEXT,
    duration_ms       INTEGER,
    usage_json        TEXT,
    prompt_summary    TEXT,
    open_tool_calls_json TEXT,
    mode              TEXT NOT NULL DEFAULT 'single',
    template_name     TEXT,
    -- schema v17: template_version is deprecated (Issue #82); the column stays as a placeholder, never read or written
    template_version  INTEGER,
    template_json     TEXT,
    response_text     TEXT,
    -- schema v4: the previous link turn identifier on the continuation chain (NULL = not a continuation turn)
    resumed_from      TEXT,
    -- schema v7: the resolved model of a single turn (NULL = unspecified; orchestration turns always NULL, Issue #21)
    model             TEXT,
    auto_choose_enabled INTEGER NOT NULL DEFAULT 0,
    -- schema v28: the exact source of this turn's startup input. NULL means
    -- the row predates the source protocol.
    input_source      TEXT,
    -- schema v28: the turn whose startup blocks are the task's unchanged
    -- original requirement. NULL on old and non-orchestration rows.
    original_requirement_turn_id TEXT,
    -- schema v30: the live timing state and the completed timing summary.
    timing_state_json  TEXT,
    timing_json        TEXT
);
CREATE INDEX IF NOT EXISTS idx_turns_session ON turns(session_id, created_at);

CREATE TABLE IF NOT EXISTS templates (
    name        TEXT PRIMARY KEY,
    body_json   TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- Canvas-form resources of the template editor (node positions / viewport / line
-- endpoints and direction offsets), stored apart from the template rule body
-- (templates.body_json): the canvas is purely visual, the rule body stays untouched.
CREATE TABLE IF NOT EXISTS template_canvas (
    name        TEXT PRIMARY KEY,
    canvas_json TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS template_write_operations (
    request_id         TEXT PRIMARY KEY,
    operation          TEXT NOT NULL,
    request_fingerprint TEXT NOT NULL,
    result_name        TEXT,
    result_json        TEXT,
    created_at         TEXT NOT NULL
);

-- Custom skins (api.md §4.8, 2026-11-11: the appearance page's custom skins follow
-- the server, so any browser connecting to this podium sees the same skin library).
-- colors stores the JSON text of 16 color variables; the key names match musical's
-- design-tokens.md variable names (kebab-case).
CREATE TABLE IF NOT EXISTS custom_skins (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE,
    base_skin  TEXT,
    colors     TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id              TEXT PRIMARY KEY,
    turn_id             TEXT NOT NULL,
    session_id          TEXT NOT NULL,
    kind                TEXT NOT NULL DEFAULT 'step',
    step_id             TEXT NOT NULL,
    iteration           INTEGER NOT NULL DEFAULT 1,
    seq                 INTEGER NOT NULL,
    provider            TEXT NOT NULL,
    agent               TEXT,
    workdir             TEXT NOT NULL,
    conversation        TEXT,
    thought_level       TEXT,
    -- the prompt_json format differs by kind (since W3; must read before T11 consumes prompt_history):
    -- kind='step' (including the implicit _main of a simple turn) = the JSON text of the delivered block list
    -- (the processed initial block list: the four-part text block + the optional attachment section; the job row = the full delivered text);
    -- kind='formatter' and a human confirmation node (waiting_human) = the plain prompt text
    prompt_json         TEXT NOT NULL,
    prompt_history_json TEXT,
    format_retry_count  INTEGER NOT NULL DEFAULT 0,
    status              TEXT NOT NULL,
    stop_reason         TEXT,
    exit_code           INTEGER,
    error_code          TEXT,
    error_message       TEXT,
    baton_instance      TEXT,
    baton_version       TEXT,
    agent_session_id    TEXT,
    usage_json          TEXT,
    duration_ms         INTEGER,
    created_at          TEXT NOT NULL,
    started_at          TEXT,
    finished_at         TEXT,
    -- schema v4: the wait kind (declared = the wait of a template-declared human step;
    -- agent_question = the wait triggered by an agent question; NULL = not waiting)
    wait_kind           TEXT,
    -- schema v4: the original text of the waiting human request (the JSON text of
    -- kind / title / description / options; written while waiting, cleared when resolved)
    waiting_request_json TEXT,
    -- schema v7: the model the job spawns with (single turns; NULL for orchestration steps until the step-level model lands, Issue #21)
    model               TEXT,
    -- schema v17: the input snapshot of this job's prompt assembly (which keys were
    -- read / missing; JSON list) — the observability record of "what did this step see"
    inputs_json        TEXT,
    -- schema v22: the multi-candidate attempt records of an agent step job.
    -- attempt_no is the 1-based position within one step entry (a re-entry of the
    -- step starts from 1 again); previous_job_id points at the failed attempt this
    -- one replaced (NULL on the first attempt). Both stay NULL on non-agent-step
    -- jobs (human / detector / for_each / formatter / the simple turn's _main) and
    -- on rows written before this schema.
    attempt_no         INTEGER,
    previous_job_id    TEXT,
    -- schema v23: the kind of template step this job executes (agent / human /
    -- for_each / loop_count_detector), taken from the turn's template snapshot
    -- at job creation. NULL on jobs that are not a template step (the simple
    -- turn's implicit _main job) and on formatter jobs (kind='formatter'
    -- already identifies them; the serializer prefers kind over step_type),
    -- and on rows written before this schema.
    step_type          TEXT,
    -- schema v29: the step's output processing (structured extraction and the
    -- structured artifact writes) did not complete after the agent finished.
    -- 1 = failed, 0 / unset = not failed. Written once at the failure location
    -- in the engine; the agent's own successful exit (status / stop_reason /
    -- exit_code) stays unchanged. The resume judgment reads this flag: such a
    -- job does not count as the step's goal being reached.
    output_failed      INTEGER NOT NULL DEFAULT 0,
    -- schema v31: changes for every new wait, so a delayed answer cannot
    -- answer a later request made by the same job.
    waiting_revision   TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_turn ON jobs(turn_id, seq);

CREATE TABLE IF NOT EXISTS artifacts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id     TEXT NOT NULL,
    session_id  TEXT NOT NULL,
    name        TEXT NOT NULL,
    -- A built-in turn artifact has no producing job.
    job_id      TEXT,
    formatted   INTEGER NOT NULL DEFAULT 0,
    format_json TEXT,
    update_mode TEXT NOT NULL DEFAULT 'overwrite',
    content     TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    version     TEXT NOT NULL DEFAULT '',
    consume          TEXT NOT NULL DEFAULT 'always',
    consumed_cohort  TEXT,
    consumed_at      TEXT,
    -- schema v28: the turn that owns the source blocks of a built-in artifact.
    source_turn_id    TEXT,
    UNIQUE (turn_id, name)
);

CREATE TABLE IF NOT EXISTS job_transitions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id      TEXT NOT NULL,
    from_job_id  TEXT NOT NULL,
    step_id      TEXT NOT NULL,
    matched      INTEGER,
    detail_json  TEXT NOT NULL,
    next_step_id TEXT,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_job_transitions_turn_job
ON job_transitions(turn_id, from_job_id);

CREATE TABLE IF NOT EXISTS job_activations (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id        TEXT NOT NULL,
    seq            INTEGER NOT NULL,
    wave_seq       INTEGER NOT NULL,
    source_job_id  TEXT NOT NULL,
    target_step_id TEXT NOT NULL,
    conversation   TEXT,
    -- the state enum: pending (registered, not yet entered) -> entered (entered execution);
    -- voided (voided, in use since the T2 split phase, defined with the table)
    state          TEXT NOT NULL,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_job_activations_turn ON job_activations(turn_id, seq);
CREATE INDEX IF NOT EXISTS idx_job_activations_turn_target ON job_activations(turn_id, target_step_id);

-- schema v28: the paths selected when an orchestration turn starts. The
-- receiving activation is written once after the first agent on that path is
-- known; provider retries reuse the same activation.
CREATE TABLE IF NOT EXISTS turn_startup_paths (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id             TEXT NOT NULL,
    path_index          INTEGER NOT NULL,
    path_json           TEXT NOT NULL,
    input_activation_id INTEGER,
    created_at          TEXT NOT NULL,
    UNIQUE (turn_id, path_index)
);
CREATE INDEX IF NOT EXISTS idx_turn_startup_paths_turn
    ON turn_startup_paths(turn_id, path_index);

-- History choices are independent of execution and artifact namespaces.
CREATE TABLE IF NOT EXISTS conversation_heads (
    session_id TEXT NOT NULL,
    history_key TEXT NOT NULL,
    conversation TEXT NOT NULL,
    PRIMARY KEY(session_id, history_key)
);
CREATE TABLE IF NOT EXISTS sub_template_histories (
    session_id TEXT NOT NULL,
    anchor_turn_id TEXT NOT NULL,
    namespace TEXT NOT NULL,
    conversation TEXT NOT NULL,
    PRIMARY KEY(session_id, anchor_turn_id, namespace)
);

-- schema v23: the append-only execution record of one job (the input facts and
-- results captured at execution time). record_index is a strictly increasing
-- positive integer within one job, starting at 1 — the write entry enforces
-- the sequence (each insert must be exactly max(existing) + 1); the unique key
-- makes the (job_id, record_index) addressing exact. record_type selects the
-- payload shape stored in payload_json (prompt_prepared /
-- prompt_dispatch_attempted / human_requested / human_answered /
-- builtin_completed), also validated at the write entry. job_id carries a real
-- foreign key to jobs: every record belongs to an existing job and follows its
-- session's retention. Records are written next to the job row they belong to;
-- this table is not a scheduler state — job status and waits stay owned by the
-- jobs table. No session_id column: cascade deletion follows the owning job
-- rows (same pattern as job_transitions).
CREATE TABLE IF NOT EXISTS job_execution_records (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id       TEXT NOT NULL REFERENCES jobs(job_id),
    record_index INTEGER NOT NULL,
    record_type  TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    UNIQUE (job_id, record_index)
);

CREATE TABLE IF NOT EXISTS queued_tasks (
    queue_id        TEXT PRIMARY KEY,   -- qu_ + lowercase ULID
    session_id      TEXT NOT NULL,
    provider        TEXT,               -- resolved (after the publish argument or the default fallback)
    agent           TEXT,
    thought_level   TEXT,
    workdir         TEXT NOT NULL,      -- resolved and verified to exist
    prompt_json     TEXT NOT NULL,      -- the user's original input prompt blocks (content unprocessed)
    -- the orchestration template snapshot (frozen at enqueue; all columns NULL for simple tasks)
    template_name     TEXT,
    -- schema v17: template_version is deprecated (Issue #82); the column stays as a placeholder, never read or written
    template_version  INTEGER,
    template_json     TEXT,
    created_at      TEXT NOT NULL,      -- the FIFO sort key
    -- schema v7: the resolved model (single tasks; NULL for orchestration tasks, Issue #21)
    model           TEXT,
    auto_choose_enabled INTEGER NOT NULL DEFAULT 0,
    -- schema v28: user / system for new rows; NULL on rows queued before v28.
    input_source    TEXT
);
CREATE INDEX IF NOT EXISTS idx_queued_tasks_session ON queued_tasks(session_id, created_at);

CREATE TABLE IF NOT EXISTS messages (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id              TEXT NOT NULL,
    session_id           TEXT NOT NULL,
    message_id           TEXT NOT NULL,
    role                 TEXT NOT NULL,
    subagent             TEXT,
    origin               TEXT NOT NULL,
    content_json         TEXT NOT NULL,
    content_text         TEXT NOT NULL,
    synthetic_message_id INTEGER NOT NULL DEFAULT 0,
    started_at           TEXT NOT NULL,
    ended_at             TEXT,
    job_id               TEXT,
    request_id           TEXT
);
-- the unique index must include role: the protocol close judgment allows the legal flow of "role changing while message_id stays the same",
-- strictly consistent with the aggregation key (session_id, message_id, subagent) + role.
-- job_id is included in the unique index (schema v3, found by C4 e2e): within an orchestration turn, different jobs may have
-- the same message_id (each agent session generates independently); they coexist by job attribution without overwriting each other.
CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_dedup
    ON messages(turn_id, message_id, role, ifnull(subagent, ''), ifnull(job_id, ''));
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);


CREATE TABLE IF NOT EXISTS events (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id     TEXT NOT NULL UNIQUE,
    turn_id      TEXT NOT NULL,
    session_id   TEXT NOT NULL,
    event        TEXT NOT NULL,
    ts           TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    job_id       TEXT,
    -- schema v9: the owning step of this event (session -> turn -> step -> event_list
    -- nesting; NULL = turn-level event such as podium-generated user_input /
    -- final_response). Derived from the job's step at write time.
    step_id      TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_turn ON events(turn_id, seq);

CREATE TABLE IF NOT EXISTS metadata_snapshots (
    cache_key    TEXT PRIMARY KEY,
    provider     TEXT NOT NULL,
    workdir      TEXT,
    payload_json TEXT NOT NULL,
    collected_at TEXT NOT NULL
);

-- schema v10: the stats column archive of deleted sessions (2026-11-03 user
-- decision: deleting a session must NOT take the already-produced usage
-- statistics with it). delete_session_cascade copies the few columns GET
-- /api/stats aggregates into these tables before hard-deleting turns / jobs;
-- the stats queries read live tables UNION ALL archives. No ids, no primary
-- keys. schema v30 adds turn_id as the one identity exception so repeated
-- archival of the same turn does not create duplicate statistics rows.
CREATE TABLE IF NOT EXISTS stats_turns_archive (
    created_at          TEXT NOT NULL,
    status              TEXT,
    provider            TEXT,
    usage_json           TEXT,
    turn_id              TEXT,
    timing_json          TEXT,
    provider_usage_json  TEXT
);
CREATE TABLE IF NOT EXISTS stats_jobs_archive (
    kind       TEXT,
    created_at TEXT NOT NULL
);

-- schema v11: the opened-session list of the Web UI (2026-11-04 user decision:
-- the list follows the server, so any browser / computer connecting to this
-- podium sees the same sidebar). One row per opened session; opened_at is the
-- first-open time (re-registering keeps the original time and position) and
-- is the descending sort key of GET /api/opened-sessions.
CREATE TABLE IF NOT EXISTS opened_sessions (
    session_id TEXT PRIMARY KEY,
    opened_at  TEXT NOT NULL
);

-- schema v13: six new tables for unified extension config (MCP servers /
-- AGENTS.md sections / skills / custom agents) plus the sync bookkeeping
-- (provision_ledger / sync_runs). Pure additions, no existing data touched.
-- The override mechanism (design D13): every managed item = name + base (the
-- shared value, may be absent) + overrides (per-provider replacement values,
-- replaced as a whole); the distribution scope follows from "base present?"
-- plus the override key set.

CREATE TABLE IF NOT EXISTS mcp_servers (
    id             TEXT PRIMARY KEY,      -- mc_ + lowercase ULID
    name           TEXT UNIQUE NOT NULL,  -- the entry name distributed to providers
    base_json      TEXT,                  -- the shared value (a complete MCP entry definition; NULL = absent)
    overrides_json TEXT NOT NULL DEFAULT '{}', -- {"<provider>": {complete entry definition}}
    enabled        INTEGER NOT NULL DEFAULT 1,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    -- structurally non-empty (design §4.2): base and overrides cannot both be
    -- empty ("exiting every scope" is not a valid saved state; pausing uses
    -- enabled=0, removal uses DELETE)
    CHECK (base_json IS NOT NULL OR overrides_json != '{}')
);

CREATE TABLE IF NOT EXISTS agents_md_sections (
    provider   TEXT PRIMARY KEY,  -- 'global' is the shared section; anything else is a provider name
    content    TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS skills (
    id          TEXT PRIMARY KEY,  -- sk_ + lowercase ULID (also the storage directory name)
    name        TEXT UNIQUE NOT NULL, -- the distributed directory name; must equal the SKILL.md frontmatter name
    description TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- the record of what has been distributed (the basis of removal cleanup; baton
-- keeps zero state, so this is the only place that remembers what was written
-- where). kind ∈ agents_md / mcp / skills; for agents_md each provider
-- has exactly one row with name = 'file' — the row's existence itself means
-- "this provider's instructions file is under podium management".
CREATE TABLE IF NOT EXISTS provision_ledger (
    provider       TEXT NOT NULL,
    kind           TEXT NOT NULL,
    name           TEXT NOT NULL,
    last_synced_at TEXT NOT NULL,
    PRIMARY KEY (provider, kind, name)
);

CREATE TABLE IF NOT EXISTS sync_runs (
    id          TEXT PRIMARY KEY,  -- sy_ + lowercase ULID
    trigger     TEXT NOT NULL,     -- 'auto' | 'manual' | 'startup'
    status      TEXT NOT NULL,     -- 'running' | 'success' | 'partial' | 'failed'
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    result_json TEXT              -- the outer structure of `baton sync --json`
);

-- schema v15: the "last selected" memory of new-session creation (2026-11-07 user
-- decision: the five composer selects (template / provider / agent / thought_level /
-- model) come back pre-filled on the next new session). Exactly one row (id is
-- always 1); payload_json holds the five nullable fields, updated_at is the record
-- time of the most recent successful session creation. Recorded automatically by
-- POST /api/sessions; read by GET /api/last-selected.
CREATE TABLE IF NOT EXISTS last_selected (
    id           INTEGER PRIMARY KEY CHECK (id = 1),
    payload_json TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
"""

# v1 → v2 migration: 4 new tables + turns / bindings copied via new tables (the
# job_id columns of messages / events are added by the pragma in init_schema).
# The copy statements map columns explicitly by name and keep existing rows
# complete (the provider original values are copied as-is; the new turns columns
# take the default values single / NULL, and the conversation of existing


_JOBS_V16_NEW_SQL = """
CREATE TABLE jobs_v16 (
    job_id              TEXT PRIMARY KEY,
    turn_id             TEXT NOT NULL,
    session_id          TEXT NOT NULL,
    kind                TEXT NOT NULL DEFAULT 'step',
    step_id             TEXT NOT NULL,
    iteration           INTEGER NOT NULL DEFAULT 1,
    seq                 INTEGER NOT NULL,
    provider            TEXT NOT NULL,
    agent               TEXT,
    workdir             TEXT NOT NULL,
    conversation        TEXT,
    thought_level       TEXT,
    prompt_json         TEXT NOT NULL,
    prompt_history_json TEXT,
    format_retry_count  INTEGER NOT NULL DEFAULT 0,
    status              TEXT NOT NULL,
    stop_reason         TEXT,
    exit_code           INTEGER,
    error_code          TEXT,
    error_message       TEXT,
    baton_instance      TEXT,
    baton_version       TEXT,
    agent_session_id    TEXT,
    usage_json          TEXT,
    duration_ms         INTEGER,
    created_at          TEXT NOT NULL,
    started_at          TEXT,
    finished_at         TEXT,
    wait_kind           TEXT,
    waiting_request_json TEXT,
    model               TEXT
)
"""
_JOBS_V16_COPY_SQL = """
INSERT INTO jobs_v16 SELECT
    job_id, turn_id, session_id, kind, step_id, iteration, seq, provider, agent,
    workdir, conversation, thought_level, prompt_json, prompt_history_json,
    format_retry_count, status, stop_reason, exit_code, error_code, error_message,
    baton_instance, baton_version, agent_session_id, usage_json, duration_ms,
    created_at, started_at, finished_at, wait_kind, waiting_request_json, model
FROM jobs
"""


_TEMPLATES_V17_NEW_SQL = """
CREATE TABLE templates_v17 (
    name        TEXT PRIMARY KEY,
    body_json   TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
)
"""

_TEMPLATES_V17_COPY_SQL = """
INSERT INTO templates_v17(name, body_json, created_at, updated_at)
SELECT name, body_json, created_at, updated_at FROM templates
"""

# v27 -> v28 rebuilds artifacts because the built-in OriginalRequirement row
# has no producing job. SQLite cannot remove a NOT NULL constraint in place.
_ARTIFACTS_V28_NEW_SQL = """
CREATE TABLE artifacts_v28 (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id          TEXT NOT NULL,
    session_id       TEXT NOT NULL,
    name             TEXT NOT NULL,
    job_id           TEXT,
    formatted        INTEGER NOT NULL DEFAULT 0,
    format_json      TEXT,
    update_mode      TEXT NOT NULL DEFAULT 'overwrite',
    content          TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    version          TEXT NOT NULL DEFAULT '',
    consume          TEXT NOT NULL DEFAULT 'always',
    consumed_cohort  TEXT,
    consumed_at      TEXT,
    source_turn_id   TEXT,
    UNIQUE (turn_id, name)
)
"""

_ARTIFACTS_V28_COPY_SQL = """
INSERT INTO artifacts_v28(
    id, turn_id, session_id, name, job_id, formatted, format_json,
    update_mode, content, created_at, version, consume, consumed_cohort,
    consumed_at, source_turn_id
)
SELECT
    id, turn_id, session_id, name, job_id, formatted, format_json,
    update_mode, content, created_at, version, consume, consumed_cohort,
    consumed_at, NULL
FROM artifacts
"""

# bindings rows is uniformly 'main'). Runs only when meta.schema_version == 1.
_MIGRATE_V1_TO_V2_SQL = """
CREATE TABLE IF NOT EXISTS templates (
    name        TEXT PRIMARY KEY,
    body_json   TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id              TEXT PRIMARY KEY,
    turn_id             TEXT NOT NULL,
    session_id          TEXT NOT NULL,
    kind                TEXT NOT NULL DEFAULT 'step',
    step_id             TEXT NOT NULL,
    iteration           INTEGER NOT NULL DEFAULT 1,
    seq                 INTEGER NOT NULL,
    provider            TEXT NOT NULL,
    agent               TEXT,
    workdir             TEXT NOT NULL,
    conversation        TEXT,
    thought_level       TEXT,
    prompt_json         TEXT NOT NULL,
    prompt_history_json TEXT,
    format_retry_count  INTEGER NOT NULL DEFAULT 0,
    status              TEXT NOT NULL,
    stop_reason         TEXT,
    exit_code           INTEGER,
    error_code          TEXT,
    error_message       TEXT,
    baton_instance      TEXT,
    baton_version       TEXT,
    agent_session_id    TEXT,
    usage_json          TEXT,
    duration_ms         INTEGER,
    created_at          TEXT NOT NULL,
    started_at          TEXT,
    finished_at         TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_turn ON jobs(turn_id, seq);

CREATE TABLE IF NOT EXISTS artifacts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id     TEXT NOT NULL,
    session_id  TEXT NOT NULL,
    name        TEXT NOT NULL,
    job_id      TEXT NOT NULL,
    formatted   INTEGER NOT NULL DEFAULT 0,
    format_json TEXT,
    update_mode TEXT NOT NULL DEFAULT 'overwrite',
    content     TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    version     TEXT NOT NULL DEFAULT '',
    consume          TEXT NOT NULL DEFAULT 'always',
    consumed_cohort  TEXT,
    consumed_at      TEXT,
    UNIQUE (turn_id, name)
);

CREATE TABLE IF NOT EXISTS job_transitions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id      TEXT NOT NULL,
    from_job_id  TEXT NOT NULL,
    step_id      TEXT NOT NULL,
    matched      INTEGER,
    detail_json  TEXT NOT NULL,
    next_step_id TEXT,
    created_at   TEXT NOT NULL
);

CREATE TABLE turns_v2 (
    turn_id           TEXT PRIMARY KEY,
    session_id        TEXT NOT NULL,
    provider          TEXT,
    agent             TEXT,
    workdir           TEXT NOT NULL,
    prompt_json       TEXT NOT NULL,
    status            TEXT NOT NULL,
    stop_reason       TEXT,
    exit_code         INTEGER,
    baton_instance    TEXT,
    baton_version     TEXT,
    agent_session_id  TEXT,
    error_code        TEXT,
    error_message     TEXT,
    created_at        TEXT NOT NULL,
    started_at        TEXT,
    finished_at       TEXT,
    duration_ms       INTEGER,
    usage_json        TEXT,
    prompt_summary    TEXT,
    open_tool_calls_json TEXT,
    mode              TEXT NOT NULL DEFAULT 'single',
    template_name     TEXT,
    template_version  INTEGER,
    template_json     TEXT,
    response_text     TEXT
);
INSERT INTO turns_v2(
    turn_id, session_id, provider, agent, workdir, prompt_json, status,
    stop_reason, exit_code, baton_instance, baton_version, agent_session_id,
    error_code, error_message, created_at, started_at, finished_at,
    duration_ms, usage_json, prompt_summary, open_tool_calls_json
)
SELECT
    turn_id, session_id, provider, agent, workdir, prompt_json, status,
    stop_reason, exit_code, baton_instance, baton_version, agent_session_id,
    error_code, error_message, created_at, started_at, finished_at,
    duration_ms, usage_json, prompt_summary, open_tool_calls_json
FROM turns;
DROP TABLE turns;
ALTER TABLE turns_v2 RENAME TO turns;
CREATE INDEX IF NOT EXISTS idx_turns_session ON turns(session_id, created_at);

CREATE TABLE bindings_v2 (
    session_id       TEXT NOT NULL,
    provider         TEXT NOT NULL,
    agent_session_id TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    conversation     TEXT NOT NULL DEFAULT 'main',
    PRIMARY KEY (session_id, provider, conversation)
);
INSERT INTO bindings_v2(session_id, provider, agent_session_id, updated_at, conversation)
SELECT session_id, provider, agent_session_id, updated_at, 'main' FROM bindings;
DROP TABLE bindings;
ALTER TABLE bindings_v2 RENAME TO bindings;
"""


class Database:
    """A thin wrapper over the aiosqlite connections: connect -> init_schema -> use -> close.

    Two connections share the file: `connection` serves every ordinary read
    and write; `txn_connection` serves the store's explicit multi-statement
    transactions. Keeping the two apart is what makes those transactions
    sound under concurrency: an ordinary write can never execute into a
    transaction's open BEGIN..COMMIT window (a statement on the other
    connection joins nothing), so a rollback only ever touches the
    transaction's own statements, and ordinary writes keep committing on
    their own while a transaction runs. WAL balances the two connections;
    BEGIN IMMEDIATE takes the write lock up front, so the brief contention
    window resolves through SQLite's busy wait instead of interleaving.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._conn: aiosqlite.Connection | None = None
        self._txn_conn: aiosqlite.Connection | None = None

    @property
    def connection(self) -> aiosqlite.Connection:
        """The underlying connection (used by the business repository layer; raises RuntimeError when not connected)."""
        if self._conn is None:
            raise RuntimeError("the database is not connected yet (call connect() first)")
        return self._conn

    @property
    def txn_connection(self) -> aiosqlite.Connection:
        """The dedicated transaction connection (the store's atomic write groups; raises RuntimeError when not connected)."""
        if self._txn_conn is None:
            raise RuntimeError("the database is not connected yet (call connect() first)")
        return self._txn_conn

    async def connect(self) -> None:
        """Open both connections (WAL; a single-process local service; WAL balances read/write concurrency).

        isolation_level=None (autocommit mode): every statement lands
        immediately; explicit transactions are controlled via BEGIN
        IMMEDIATE … COMMIT on their own connection. T3 parallel branches
        interleave repository calls — under implicit transactions, a commit()
        elsewhere would commit the in-flight explicit transaction along;
        autocommit mode eliminates this interleaving, and the dedicated
        transaction connection keeps it eliminated for the multi-statement
        groups too.
        """
        # sqlite3.Row as the row factory of both connections: rows keep their
        # index access, and the store's single-call reads (_fetch_one /
        # _fetch_all) can convert a row to a dict by column name without a
        # second cursor round trip (Issue #328). Python 3.14 dropped the
        # connect-time row_factory argument, so the factory is set on the
        # connections directly (it applies to every cursor created afterwards).
        self._conn = await aiosqlite.connect(self._path, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        await self._conn.execute("PRAGMA journal_mode = WAL")

        await self._conn.execute("PRAGMA synchronous = NORMAL")
        # Enforce declared foreign keys (schema v23: job_execution_records.job_id
        # -> jobs.job_id). SQLite keeps them off by default on every connection;
        # podium runs one process, so one pragma per connection covers every
        # write, and a record can never outlive a job row that does not exist.
        # Deletion order already removes a session's records before its jobs
        # (delete_session_cascade).
        await self._conn.execute("PRAGMA foreign_keys = ON")
        # The transaction connection: same pragmas and row factory (journal_mode
        # is a property of the database file and is already WAL from the main
        # connection).
        self._txn_conn = await aiosqlite.connect(self._path, isolation_level=None)
        self._txn_conn.row_factory = sqlite3.Row
        await self._txn_conn.execute("PRAGMA synchronous = NORMAL")
        await self._txn_conn.execute("PRAGMA foreign_keys = ON")

    async def init_schema(self) -> None:
        """Create all tables and indexes; v1 / v2 / v3 legacy databases get the corresponding migrations (the version guard runs them only once)."""
        conn = self.connection
        version = await self._read_version()
        if version == 1:
            # Only a v1 legacy database goes through the migration (the turns / bindings of a new database are created
            # directly in the v2 shape by the complete schema below, and do not need and must not run the copy statements)
            await self._run_migration()
            # The job_id attribution column is added first (the v1 migration path), then the messages dedup unique
            # index is created (the index definition includes job_id, so the column must exist first)
            for table in ("messages", "events"):
                await self._add_column_if_missing(table, "job_id", "TEXT")
        await conn.executescript(_SCHEMA_SQL)
        if version is not None and version < 3:
            # v2 -> v3: the messages dedup unique index includes job_id (found by C4 e2e: within an
            # orchestration turn, different jobs may have the same message_id and coexist by job attribution)
            await conn.execute("DROP INDEX IF EXISTS idx_messages_dedup")
            await conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_dedup"
                " ON messages(turn_id, message_id, role, ifnull(subagent, ''),"
                " ifnull(job_id, ''))"
            )
        if version is not None and version < 4:
            # v3 -> v4: add three nullable columns (shared by agent human requests and abnormal-ending continuations):
            # jobs.wait_kind (the wait kind), jobs.waiting_request_json (the original text of the waiting human request),
            # turns.resumed_from (the previous link turn on the continuation chain).
            # All three columns are nullable; NULL on old rows is the default value, existing data untouched.
            # Columns are added one by one, each checking existence first: a half-done column left by a mid-way
            # failure is skipped on the next startup (idempotent), and the version number not being written back means
            # it runs again without adding the column twice.
            await self._add_column_if_missing("jobs", "wait_kind", "TEXT")
            await self._add_column_if_missing("jobs", "waiting_request_json", "TEXT")
            await self._add_column_if_missing("turns", "resumed_from", "TEXT")
        if version is not None and version < 5:
            # v4 -> v5: the job_activations table is added (activation registration, orchestration join T1).
            # A pure new table that does not touch existing data: the CREATE TABLE statement is in the complete
            # schema above (IF NOT EXISTS, harmless when run repeatedly); no extra migration statements are
            # needed here, and the version number is written back at the end of the function.
            pass
        if version is not None and version < 6:
            # v5 -> v6: the queued_tasks table is added (the in-session task queue, design §4.2).
            # A pure new table that does not touch existing data: the CREATE TABLE statement is in the complete
            # schema above (IF NOT EXISTS, harmless when run repeatedly); no extra migration statements are
            # needed here, and the version number is written back at the end of the function.
            pass
        if version is not None and version < 7:
            # v6 -> v7: the model selection parameter (Issue #21) — four nullable TEXT columns:
            # sessions.default_model (the session-level default), turns.model (the resolved model of a single turn),
            # jobs.model (the model the job spawns with), queued_tasks.model (the resolved model frozen at enqueue).
            # All four columns are nullable; NULL on old rows is the default value, existing data untouched.
            # Columns are added one by one, each checking existence first: a half-done column left by a mid-way
            # failure is skipped on the next startup (idempotent), and the version number not being written back means
            # it runs again without adding the column twice.
            await self._add_column_if_missing("sessions", "default_model", "TEXT")
            await self._add_column_if_missing("turns", "model", "TEXT")
            await self._add_column_if_missing("jobs", "model", "TEXT")
            await self._add_column_if_missing("queued_tasks", "model", "TEXT")
        if version is not None and version < 8:
            # v7 -> v8: tool_calls.subagent (Issue #51) — the subagent that owns a tool call
            # snapshot (NULL = the main agent). Nullable; NULL on old rows is the default
            # value, existing data untouched. Added with an existence check first: a
            # half-done column left by a mid-way failure is skipped on the next startup
            # (idempotent).
            await self._add_column_if_missing("tool_calls", "subagent", "TEXT")
        if version is not None and version < 9:
            await self._add_column_if_missing("events", "step_id", "TEXT")
            await conn.execute(
                "UPDATE events SET step_id ="
                " (SELECT step_id FROM jobs WHERE jobs.job_id = events.job_id)"
                " WHERE step_id IS NULL AND job_id IS NOT NULL"
            )
            await conn.execute("DROP TABLE IF EXISTS tool_calls")
        if version is not None and version < 10:
            pass
        if version is not None and version < 11:
            pass
        if version is not None and version < 12:
            await self._add_column_if_missing(
                "sessions", "title_source", "TEXT NOT NULL DEFAULT 'derived'"
            )
        if version is not None and version < 13:
            # agents_md_sections / skills / custom_agents / provision_ledger /

            pass
        if version is not None and version < 14:
            await conn.execute("DROP TABLE IF EXISTS custom_agents")
            await conn.execute("DELETE FROM provision_ledger WHERE kind = 'agents'")
        if version is not None and version < 15:
            pass
        if version is not None and version < 16:
            async with conn.execute("PRAGMA table_info(jobs)") as cursor:
                job_columns = [row[1] for row in await cursor.fetchall()]
            if "output_json" in job_columns:
                await conn.execute("BEGIN IMMEDIATE")
                try:
                    await conn.execute(_JOBS_V16_NEW_SQL)
                    await conn.execute(_JOBS_V16_COPY_SQL)
                    await conn.execute("DROP TABLE jobs")
                    await conn.execute("ALTER TABLE jobs_v16 RENAME TO jobs")
                    await conn.execute(
                        "CREATE INDEX IF NOT EXISTS idx_jobs_turn ON jobs(turn_id, seq)"
                    )
                    await conn.commit()
                except BaseException:
                    await conn.rollback()
                    raise
        if version is not None and version < 17:
            await self._add_column_if_missing(
                "artifacts", "consume", "TEXT NOT NULL DEFAULT 'always'"
            )
            await self._add_column_if_missing("artifacts", "consumed_cohort", "TEXT")
            await self._add_column_if_missing("artifacts", "consumed_at", "TEXT")
            await self._add_column_if_missing("jobs", "inputs_json", "TEXT")
            async with conn.execute("PRAGMA table_info(templates)") as cursor:
                template_columns = [row[1] for row in await cursor.fetchall()]
            if "version" in template_columns:
                await conn.execute("BEGIN IMMEDIATE")
                try:
                    await conn.execute(_TEMPLATES_V17_NEW_SQL)
                    await conn.execute(_TEMPLATES_V17_COPY_SQL)
                    await conn.execute("DROP TABLE templates")
                    await conn.execute("ALTER TABLE templates_v17 RENAME TO templates")
                    await conn.commit()
                except BaseException:
                    await conn.rollback()
                    raise
        if version is not None and version < 18:
            pass
        if version is not None and version < 19:
            pass
        if version is not None and version < 20:
            # Existing rows get distinct versions before any reader checks them.
            await self._add_column_if_missing("artifacts", "version", "TEXT NOT NULL DEFAULT ''")
            await conn.execute(
                "UPDATE artifacts SET version = lower(hex(randomblob(16))) WHERE version = ''"
            )
        if version is not None and version < 21:
            await self._add_column_if_missing(
                "turns", "auto_choose_enabled", "INTEGER NOT NULL DEFAULT 0"
            )
            await self._add_column_if_missing(
                "queued_tasks", "auto_choose_enabled", "INTEGER NOT NULL DEFAULT 0"
            )
        if version is not None and version < 22:
            await self._add_column_if_missing("jobs", "attempt_no", "INTEGER")
            await self._add_column_if_missing("jobs", "previous_job_id", "TEXT")
        if version is not None and version < 24:
            await self._add_column_if_missing("job_activations", "conversation", "TEXT")
        if version is not None and version < 25:
            # v24 -> v25 adds only the template write idempotency table. The
            # complete schema creates it before this version gate.
            pass
        if version is not None and version < 26:
            await self._add_column_if_missing("template_write_operations", "result_json", "TEXT")
        if version is not None and version < 28:
            await self._add_column_if_missing("turns", "input_source", "TEXT")
            await self._add_column_if_missing("turns", "original_requirement_turn_id", "TEXT")
            await self._add_column_if_missing("queued_tasks", "input_source", "TEXT")
            async with conn.execute("PRAGMA table_info(artifacts)") as cursor:
                artifact_columns = {row[1]: row for row in await cursor.fetchall()}
            job_id_column = artifact_columns.get("job_id")
            needs_artifact_rebuild = "source_turn_id" not in artifact_columns or (
                job_id_column is not None and bool(job_id_column[3])
            )
            if needs_artifact_rebuild:
                await conn.execute("BEGIN IMMEDIATE")
                try:
                    await conn.execute(_ARTIFACTS_V28_NEW_SQL)
                    await conn.execute(_ARTIFACTS_V28_COPY_SQL)
                    await conn.execute("DROP TABLE artifacts")
                    await conn.execute("ALTER TABLE artifacts_v28 RENAME TO artifacts")
                    await conn.execute("COMMIT")
                except BaseException:
                    await conn.execute("ROLLBACK")
                    raise
        if version is not None and version < 23:
            # v22 -> v23: two additions for execution visibility, both non-destructive.
            # 1) jobs.step_type: the template step kind written at job creation
            #    (agent / human / for_each / loop_count_detector); nullable — NULL
            #    on the simple turn's _main job, on formatter jobs, and on rows
            #    written before this schema (the reader falls back to the turn's
            #    saved template snapshot, then to "unknown").
            # 2) job_execution_records: the append-only per-job execution record
            #    table. A pure new table created by the full schema above
            #    (IF NOT EXISTS, harmless when run repeatedly); only the column
            #    needs an explicit idempotent ALTER here, and the version number
            #    is written back at the end of the function.
            await self._add_column_if_missing("jobs", "step_type", "TEXT")
        if version is not None and version < 27:
            # v26 -> v27: identify the agent request resolved by a human
            # response message. Old messages remain NULL and are read with the
            # conservative compatibility rule in the client.
            await self._add_column_if_missing("messages", "request_id", "TEXT")
        if version is not None and version < 29:
            # v28 -> v29: jobs.output_failed — the step's output processing did
            # not complete after the agent finished (Issue #282). A constant
            # default keeps old rows at 0, so readers treat them as "not
            # failed" without a backfill; the ALTER is idempotent through the
            # existence check.
            await self._add_column_if_missing("jobs", "output_failed", "INTEGER NOT NULL DEFAULT 0")
        if version is not None and version < 30:
            # v29 -> v30: timing state and summaries. Existing rows remain
            # NULL; no historical timing is inferred during migration.
            await self._add_column_if_missing("turns", "timing_state_json", "TEXT")
            await self._add_column_if_missing("turns", "timing_json", "TEXT")
            await self._add_column_if_missing("stats_turns_archive", "turn_id", "TEXT")
            await self._add_column_if_missing("stats_turns_archive", "timing_json", "TEXT")
            await self._add_column_if_missing("stats_turns_archive", "provider_usage_json", "TEXT")
        if version is not None and version < 31:
            await self._add_column_if_missing("jobs", "waiting_revision", "TEXT")
        # The index must be created after the v30 column additions. Keeping it
        # outside _SCHEMA_SQL lets an existing v29 archive table reach this
        # statement only after turn_id exists.
        await conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_stats_turns_archive_turn_id"
            " ON stats_turns_archive(turn_id) WHERE turn_id IS NOT NULL"
        )
        await conn.execute(
            "INSERT INTO meta(key, value) VALUES ('schema_version', ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(SCHEMA_VERSION),),
        )
        await conn.commit()

    async def _run_migration(self) -> None:
        """Run the v1→v2 migration: statement by statement inside one transaction (BEGIN IMMEDIATE … COMMIT).

        executescript cannot be used: it implicitly commits before running and
        auto-commits statement by statement — a crash mid-copy (e.g. after DROP
        TABLE but before RENAME) would leave a corrupted database, and the
        version guard would make the next startup unable to rerun it. The whole
        transaction guarantees a mid-way failure rolls back completely, the
        database stays as the v1 original, and the next startup can migrate
        again.
        """
        conn = self.connection
        statements = [
            statement.strip() for statement in _MIGRATE_V1_TO_V2_SQL.split(";") if statement.strip()
        ]
        await conn.execute("BEGIN IMMEDIATE")
        try:
            for statement in statements:
                await conn.execute(statement)
        except BaseException:
            await conn.execute("ROLLBACK")
            raise
        await conn.execute("COMMIT")

    async def _read_version(self) -> int | None:
        """Read the schema_version in the meta table (None when the table does not exist or nothing is recorded)."""
        conn = self.connection
        async with conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'meta'"
        ) as cursor:
            if await cursor.fetchone() is None:
                return None
        async with conn.execute("SELECT value FROM meta WHERE key = 'schema_version'") as cursor:
            row = await cursor.fetchone()
        return int(row[0]) if row is not None else None

    async def _add_column_if_missing(self, table: str, column: str, decl: str) -> None:
        """Add the column with ALTER TABLE when the table lacks it (idempotent; used by the v1 migration path and the v3→v4 column additions).

        A table that does not exist at all is skipped (a legacy database may
        never have had a table that a later migration adds columns to; that
        table is created by the full schema or dropped by a later migration).
        """
        conn = self.connection
        async with conn.execute(f"PRAGMA table_info({table})") as cursor:
            columns = {row[1] for row in await cursor.fetchall()}
        if not columns:
            return
        if column not in columns:
            await conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

    async def close(self) -> None:
        """Close both connections (idempotent; an unclosed aiosqlite worker thread keeps the process alive)."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None
        if self._txn_conn is not None:
            await self._txn_conn.close()
            self._txn_conn = None


async def read_schema_version(path: Path) -> int | None:
    """Read the schema_version in a database file (None when not recorded; for troubleshooting and tests)."""
    async with (
        aiosqlite.connect(path) as conn,
        conn.execute("SELECT value FROM meta WHERE key = 'schema_version'") as cursor,
    ):
        row = await cursor.fetchone()
    if row is None:
        return None
    return int(row[0])
