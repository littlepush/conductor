# podium API Manual (S6 Final Version)
| Item | Content |
| --- | --- |
| Document Status | Final. This file is the authoritative Podium API reference. |
| Base Address | `http://<host>:<port>`, default `0.0.0.0:4099` |
| Time | All ISO 8601 UTC milliseconds (`2026-10-16T08:30:12.345Z`) |
## 1. General Conventions
### 1.1 Authentication (D5)
| Path | Policy |
| --- | --- |
| `GET /api/health` | **Never authenticated, unrestricted origin** |
| `/ws/baton`, binding (`/sessions/{sid}/providers/{provider}/binding`) | Internal endpoints: do not require user credentials, dual-layer protection (see §2) |
| All other `/api/*`, `/ws/client`, `/ws/terminal` | Require **Basic** or **API Token** if credentials are configured; passing either allows access; if none configured → allow access (startup logs contain a warning; terminal endpoints have additional specific risk warnings when no credentials are set, see §16) |
- Basic: `Authorization: Basic base64(user:password)` (`--auth-user` / `--auth-password` or `PODIUM_AUTH_USER` / `PODIUM_AUTH_PASSWORD`);
- API Token: `Authorization: Bearer <token>` (`--api-token` / `PODIUM_API_TOKEN`); **When WebSocket browsers cannot carry custom headers, the `?token=<api_token>` query parameter is supported** (this parameter will not appear in access logs — access logs only record method, path, status code, and duration, without query strings);
- Authentication failure: `401 {"error":{"code":"unauthorized","message":...}}`; when Basic is configured, it includes `WWW-Authenticate: Basic realm="podium"`.
### 1.2 Error Forms
```json
{"error": {"code": "...", "message": "..."}}
```

| HTTP | code | Scene |
| --- | --- | --- |
| 400 | `bad_request` | The request is missing a required parameter, provides both `text` and `prompt`, uses a missing or temporary `workdir`, or contains a prompt block that is not allowed. |
| 400 | `path_outside_workdir` | After file interface request path resolution, it falls outside the session working directory (only allowing relative paths within the working directory, see §13).
| 401 | `unauthorized` | Authentication failed |
| 404 | `not_found` | Session / turn does not exist, turn_id affiliation does not match, metadata has no entry |
| 409 | `session_busy` | **Return only when deleting sessions** (sessions have in-transit turns, cancel first, then delete); Do not return this error when publishing/appending busy—now queue (§4.2h) |
| 409 | `resume_unavailable` | The continuation chain exceeds its limit or the original execution snapshot is missing; no new turn is created, and only a new session starts the latest template |
| 409 | `turn_not_cancellable` | Cancel the final state turn |
| 502 | `metadata_failed` / `metadata_timeout` / `metadata_unavailable` | metadata collection failed (**single provider interface only**; Full interface changed to cache assembly constant 200, boundary see §6, Issue #184) |
| 503 | `server_shutting_down` | Publish / Immediate Execution / Manual Follow-up Submission within Service Shutdown Window (§4.2 / §4.2h / §5) |
| 403 | `forbidden` | Internal endpoint non-loopback source / WS handshake token missing or invalid |
| 400 | `template_invalid` | Static validation of the layout template failed (§11, violation explanation returned with message) |
| 409 | `template_exists` | Duplicate name when creating templates (§11) |
| 400 | `skin_invalid` | Custom skin validation failed: name / base_skin / colors violation (§4.8, issue returned with message) |
| 409 | `skin_exists` | Duplicate name when creating / renaming a custom skin (§4.8) |
### 1.3 Pagination
List interfaces use a unified `?limit=` (default 50, no fixed maximum per page) and `?offset=`, with a response of `{"items": [...], "total": N}`.
### 1.4 WS Frame Limit
The single-frame default limit for the three WebSocket endpoints (`/ws/baton`, `/ws/client`, `/ws/terminal`) is **16 MiB**, adjustable via `PODIUM_WEBSOCKET_MAX_MESSAGE_BYTES`. Setting it to `0` can disable the internal limit in Podium. External proxies may still impose frame size limits.
## 2. Internal Endpoints and Security Model (D15 D16)
Internal endpoints (`/ws/baton` and binding) do not require **user** credentials, but are protected by dual layers of security:
1. **D15 Loopback Source Verification**: Only allow `127.0.0.1` / `::1`. The determination **only takes the transport layer peer address (`request.remote`)**, **do not read any request headers such as `X-Forwarded-For`** (external headers can be easily forged, trusting them would make this layer ineffective — there's a red-line regression test for this); IPv4-mapped IPv6 form (`::ffff:127.0.0.1`, a valid form under dual-stack `--host` configuration) is normalized and allowed. Non-loopback → 403.
2. **D16 Turn-Level Token**: Podium generates a one-time random token (256-bit entropy, not saved to database or logs) each time it spawns a baton per turn, injected via the environment variable `BATON_AUTH_TOKEN`. The baton's WS handshake and binding request present it as `Authorization: Bearer <token>`; the server performs a constant-time comparison (`hmac.compare_digest`) against the full set of active turn tokens — a match establishes a "connection → turn" pre-association (session/provider consistency is verified again during attach check). Failure: WS handshake **403** (baton is considered terminal, exit code 3) / binding **401**. The token’s lifecycle is bound to the turn: reconnecting within the same process preserves the token, and it is invalidated once the turn ends.
Authentication for external APIs (Basic / Token) and internal endpoint tokens **are not interchangeable**: access to internal endpoints with user credentials will also be denied.
## 3. Health Check
```bash
curl http://127.0.0.1:4099/api/health
```

```json
{"status": "ok", "version": "0.1.0", "protocol": 1, "baton_version": "1.0.0"}
```

## 4. Conversations and Tasks (Fully Nested Paradigm, Review Decisions 7-10)
The session is the aggregate root; all reads and writes of a turn are navigated via the `/api/sessions/{sid}/turns...` level, **the `/api/turns` path does not exist** (any `/api/turns*` → 404).
### 4.1 Creating a Session (Must Include the First Turn)
```bash
curl -X POST http://127.0.0.1:4099/api/sessions \
  -H 'Content-Type: application/json' \
  -d '{"provider": "opencode", "workdir": "/path/to/project", "text": "Organize the installation steps into a table"}'
```
- body: `{provider, workdir, text? | prompt?, agent?, thought_level?, model?}`
- `provider` / `workdir` are required (`workdir` must be an existing directory and cannot be a temporary directory—/tmp, $TMPDIR, /var/tmp, $HOME/.agents/tmp/ and .opencode/tmp/ under legacy projects all return 400 to avoid default values breaking after writing to a session), and become **session default values**;
- `text` (convenient string) and `prompt[]` (structured blocks, only allowing `text` / `resource_link`; `resource_link` may include an optional `name` = original file name of the attachment, which is written from the upload response on the web client (§15)—the server does not validate this field, old clients without `name` are accepted as usual, baton will fetch the file name from the URI before sending to ACP agent) are **mutually exclusive**, both provided returns 400;
- Text may start with `/skill_name` (result of skill selection in the musical input box, user’s original input): the server **stores, forwards, and queues as is, without any parsing**; during baton execution, the first token at the start of the first text block is checked against members and translated according to provider (zcode rewritten as `$skill_name`), see baton documentation report-protocol-v1.md §3 and providers.md for details;
- `agent` is optional = the **id of the mode-type (primary) entry** in metadata (including `default` marker, i.e., provider default; passing the id of subagent entries in supplementary channels will be rejected by baton exit 2); if omitted = provider default, podium passes through without validation;
- `thought_level` optional string = provider’s reasoning strength level (valid values see metadata)
`thought_levels` ); Omitted = No adjustment; podium only validates non-null strings, not value content
    (Transmission), if it fails to take effect, baton reports a 'thought_level_apply_failed' error event and degrades,
    **turn without interrupting**;
  - 'model' optional string (Issue #21) = metadata 'models' entry ID (
    'provider_id/model_id' form); Listed alongside provider/workdir **Session default**(
    `default_model` ); Effective only for **single turn** — this turn carries 'conductor_template'
    (Orchestrating publishing) is ignored (the model selection for orchestrating turn is managed by step configuration, publishing parameters are not consumed),
    The value format only checks non-null strings; the value content is not validated (transparent). If it cannot take effect, baton reports
    'model_apply_failed' error event degraded, **turn does not block**; omitted, and the session is not defaulted
    Value = No passing; baton determines the model based on the provider's default behavior
  - 'conductor_template' Optional (C3) = Layout template name (api.md §11 Created). Appearing is the original
    turn is **orchestrated turn**('mode=orchestrated'): 'provider' can be omitted—agent step
    The provider is declared by template steps (required to be validated when saving, Issue #201), and the publishing path is not validated
    Template steps and steps no longer revert session defaults; A complete snapshot of the template is taken when publishing
    Save to turn line ('template_json', not returned to interface). Inside the snapshot
    'sub_template' step (templates.md §4.4.2) carries a copy of the embedded template (read by reference).
    Completed within the same read transaction as snapshot write); Any name reference cannot be resolved (referenced template).
Refuse to accept the task when deleted: `400 template_ref_missing`. The new turn in an exception continuation uses the original snapshot from the previous turn and does not re-read the template table. C6 convergence: the `provider` field of the orchestrated turn uniformly records the **provider parsed from the entry step** (no longer null); for entry steps with multiple provider candidates, take the **first candidate** (2026-11-14, templates.md §2.3—switching during execution does not change this value, stable across orchestration identities); simple turn (without `conductor_template`) is implemented as a sugarcoated implicit single-step template (marked `__single__:<provider>`, outwardly behaving identically to existing single dialogues verbatim). When switching across orchestrations (change of orchestration identifier), the entry prompt obtains the previous round's delivery via the **bridge segment**—trigger rules and format are in templates.md "Orchestration Switch Bridge".
- `auto_choose_enabled` is an optional boolean, default `false`. Only used in orchestration turns: when enabled, if a human step has a `default_value`, it is immediately selected; for agent's ordinary questions, the first option of each question is automatically answered. Human steps without a default value still wait for manual input; authorization requests always wait for manual input. This value is saved along with queued tasks and turns, and does not change the template.
- Response `202`:
```json
{"session_id": "cs_01jbj0...", "turn_id": "tn_01jbj0...", "status": "pending"}
```

- Conversation title = the first 50 characters of the first prompt's opening paragraph; **if the first prompt has no text block (e.g., pure resource_link) → leave the title empty** (`title NOT NULL DEFAULT ''` as a fallback, harmless behavior);
- A successful creation also registers the session in the opened-session list (§4.6). The session and opened-session record are written in one transaction before the first turn is dispatched. After the first turn is accepted, the server sends both `sessions_changed(created)` and `opened_sessions_changed(registered)` server-scope notifications. This updates connected clients without changing their selected session or current draft. A later registration keeps the original `opened_at` value and sends no duplicate registration notification.
- When arranging tasks, upon receiving the first user input, the server records its source turn and writes it into the system artifact `OriginalRequirement`. The text of this artifact is used for the template `extra_inputs`; the original prompt blocks from the source turn are retained as source attachments. Each new turn stores separate startup paths, and the current input is only sent to the first agent of each path. The step of selecting `OriginalRequirement` also obtains its source attachments; if O/N comes from the same source, only one copy of the source attachment is sent.
- **LLM title generation (added on 2026-11-06, available)**: When the `llm_base_url` and `llm_model` fields in `$PODIUM_HOME/stand.json` are present, Podium calls the configured endpoint in the background after creating a session. `llm_api_key` is optional. Existing `llm.json` files remain a fallback until the complete configuration contains any `llm_*` field. The endpoint is OpenAI compatible and may be either a base address or the full `/chat/completions` address. A successful result replaces only a truncated derived title and broadcasts the `session_title` frame from §7 with `source='llm'`. Failure or a 30-second timeout leaves the derived title unchanged. Requests first include `chat_template_kwargs: {"enable_thinking": false}` and retry once without it if the server rejects the field. Responses use a 512-token limit, remove a complete inline `<think>` block, and keep only the first usable line. The configuration is reread for each new session, so a saved change applies without restarting Podium. Resume and append operations do not request another generated title. See the `title_source` priority in §4.3.
- The user prompt synchronously drops 'messages'('origin=podium') within the publishing request, and after 202 returns, the history is immediately visible.
### 4.2 Supplementary turn
```bash
curl -X POST http://127.0.0.1:4099/api/sessions/$SID/turns \
  -H 'Content-Type: application/json' \
  -d '{"text": "Add another chapter"}'
```
- body:`{provider?, workdir?, text? | prompt?, agent?, thought_level?, model?, conductor_template?} '——Default reverts session default values; Explicit incoming only overrides the current turn, **default value fixed and not refreshed** (D6); 'thought_level' semantic same as §4.1 (non-null string validation, value content transparently not validated); 'model' semantic same as §4.1 (session default revert, only single turn takes effect; Orchestrating turn ignores — model selection is carried by step 'model' configuration, Issue #21, channel delivered on 2026-11-09); 'conductor_template' semantic is the same as §4.1 (arrangement turn: 'provider' can be omitted—step provider is declared by the template and must be validated when saved; Publish does not validate template steps; template found not found → 404);
- No sessions found → 404; **Session has an in-transit turn (or queue is not empty)→ no longer 409, but instead enters a queue **(202 '{"status": "queued", "queue_id": ...} ', see §4.2h); Session idle and queue empty → executes directly, response '202 {"turn_id": "...", "status": "pending"}' (dual-form response, §4.2h);
- **Service Shutdown**: Receive a posting request → 503 'server_shutting_down' (§1.2) in the shutdown window, but do not write to the queue line.

An idle session returns:

```json
{"turn_id": "tn_01j...", "status": "pending"}
```

A busy session returns:

```json
{"status": "queued", "queue_id": "qu_01j..."}
```
### 4.2a turn list filtering (C3)
```
GET /api/sessions/{sid}/turns?provider=fake     # Match all turns by provider (C6 convergence: orchestrating turns to uniformly record entry provider)
GET /api/sessions/{sid}/turns?mode=orchestrated # Filter by mode: single | orchestrated (other values 400; mode field deprecated, retained during migration)
```
`?provider=` and `?mode=` can be used in combination, with the meaning of AND (for example, `?provider=fake&mode=single` = a single turn of that provider). The list items and details follow the same standard, also containing `steps_total` (standard as described in §4.2b).
### 4.2b turn details extension (C3)
`GET /api/sessions/{sid}/turns/{tid}` adds the following to the existing fields:
| Field | Description |
| --- | --- |
| `mode` | `single` / `orchestrated` (**Deprecated label**: retained during migration, ultimately removed — mode distinction is carried by orchestration identifier) |
| `template_name` | Template snapshot identifier for the orchestration turn (simple turn implemented as a sugar-coated implicit template `__single__:<provider>`, used only for internal identification, not exposed to the interface; `template_version` removed along with version updates, column retained as a placeholder) |
| `provider` | C6 convergence: all turns uniformly record the provider parsed from the entry step (orchestration turns will no longer be null) |
| `response` | Terminal response (C3): for successful terminal states, calculated according to the template `final_response` rule (default = output of the last executed step; `{"artifact": key}` = the content of the artifact); for failed/canceled/interrupted terminal states, `null` |
| `stop_reason` | Reason for turn termination; `human_request` is Podium's own judgment (after agent inquiry, terminated according to procedure, see templates.md §8.2), stop_reason reported by the agent is from another source; empty during waiting period |
| `error_message` | Reason text for failure/error final state: baton exit 2 (boot POST failed) prioritizes stdout tail (baton typing "Boot POST failed:<Reason>" in stdout, Issue #90—previously stderr only read, all startup failure reasons were missed), stdout is empty, then stderr tail is taken, both paths leave a fixed explanation "baton exit code 2, no error output collected (stdout / stderr both empty)"; exit 4 (turn error) prioritizes stdout tail exit 4 (turn error error) prioritizes stdout tail (baton typed "agent session creation failed:" <Reason>in stdout, Issue #57—podium no longer sets stdout as discarded), stdout is empty and stderr tail (≤4KB; if strip is empty, a fixed catch note is added: "baton exit code 4, no error output collected (stdout / stderr both empty)", no longer 'null'; Issue #49 — exit 4 was completely empty before, interface only shows unknown); Other final states are 'null' |
| `resumed_from` | The turn identifier of the previous link pointed to on the continuation chain; The turn that is not continuation is 'null' (continuation determination rules see §4.2g) |
| `wait_kind` | Wait type: 'declared' (manual step waiting for template declarations) / 'agent_question' (waiting triggered by agent query); Not in wait is 'null' (see §4.2f) |
| `waiting_request` | Manual request text in waiting (original question text and options); Not in waiting is 'null' (see §4.2f) |
| `steps_total` | Total number of steps m (denominator of STEP n/m): For orchestration turns = **total number of steps in the template snapshot** (including unexecuted steps, human steps counted; evaluated from `template_json` snapshot during serialization, no database column, template revisions do not affect historical turns); for simple turns it is always `1`. The numerator n (number of unique executed steps) is calculated by the frontend from jobs: only top-level jobs with `kind='step'` are counted uniquely by `step_id`; steps inside sub-templates with `#` namespaces are not included in the numerator (formatter jobs are formatted executions of steps and do not count as independent steps; multiple iterations/reworks of the same step count as 1) |
| `usage` | Turn usage summary (W7): Orchestration turn = **sum of usage keys of each job** (including formatter jobs; reruns for format fixes are merged into the same job line before summarizing); simple turn = value reported by `turn_finished`. Key set depends on the provider: `input_tokens` / `output_tokens` / `cache_read_tokens` / `cache_write_tokens` / `reasoning_output_tokens` (token counts, five categories mutually exclusive; `cache_read_tokens` added on 2026-11-06, `cache_write_tokens` / `reasoning_output_tokens` added on the same day), `used` / `size` / `cost` (context usage), overall `null` if agent not provided. Tokens in/out on the TURN panel directly read this field (frontend hides these two rows if data is missing; aggregation criteria see §14) |
| `jobs` | All job rows (same source as `GET .../jobs`; includes both step and formatter types) |
### 4.2c jobs / artifacts query (C3)
```
GET /api/sessions/{sid}/turns/{tid}/jobs           # {"items": [...], "total": N}, seq in ascending order
GET /api/sessions/{sid}/turns/{tid}/jobs/{job_id}  # Single job (including kind=step|formatter, format_retry_count, output, usage; ?include=prompt_history to include correction prompt history, W10)
GET /api/sessions/{sid}/turns/{tid}/jobs/{job_id}/execution-records   # Paginated execution records of the job, legacy (template execution visibility, see "execution records" below)
GET /api/sessions/{sid}/turns/{tid}/artifacts      # List of artifacts (sorted by name)
GET /api/sessions/{sid}/turns/{tid}/artifacts/{name}
GET /api/sessions/{sid}/turns/{tid}/transitions    # Transition evaluation records (paginated, id in ascending order = evaluation order, W8)
```
- Job entry: `{job_id, turn_id, session_id, kind, step_id, iteration, seq, provider, agent, conversation, status, exit_code, error_code, error_message, output, usage, format_retry_count, duration_ms, started_at, finished_at, created_at, inputs, attempt_no, previous_job_id, output_failed}` (`inputs` is the list of keys read/missing during this assembly `[{name, present, prompt_title?}]`; when additional input titles are configured, the original `prompt_title` is saved—older records and entries without configured titles do not have this field; jobs without assembly are null) (`prompt_json` / `prompt_history_json` are not returned, troubleshooting uses the database). `attempt_no` / `previous_job_id` (2026-11-14, multiple provider candidates): each attempt when the agent step switches provider is an independent job row — `attempt_no` is the attempt sequence number within this step (starting from 1, restarting from 1 when the step is re-entered), `previous_job_id` points to the failed attempt being replaced by this attempt (null for the first attempt); for non-agent steps, the job and these two columns in prior rows are null, clients interpret "null = non-candidate attempt." `output_failed` (2026-11-21, schema v29, Issue #282): set to 1 when the output processing (structured extraction / structured output writing / the built-in step response write) after the agent step completion is not done, or when the agent left no assistant message to write into the declared outputs — the engine writes it at the point of failure, the agent's own successful exit (status / exit_code) remains unchanged; 0 = not failed, prior rows before schema v29 read as 0.This tag is the basis for continuation judgment (§4.2g / templates.md §8.5.2), not a job execution failure. **Execution visibility field (2026-11-15)**: 'step_type'('agent' / 'human' / 'for_each' / 'loop_count_detector' / 'auto_reply'; Job creation writes from the turn template snapshot, existing behavior is null—read from the saved turn snapshot, still no evidence is null, client displays 'Step' and cannot guess the type by provider; formatter jobs are identified by 'kind' and take precedence over this field), 'execution_revision' (the job's maximum persistent record_index, with zero records for none), 'input_availability' ('recorded' / 'legacy' / 'unavailable'), 'execution_summary' (a read-only factual summary by 'summary.type' fractal, see §4.2c-1), and 'execution_data_ready' (boolean; True if the job already has a transfer record of 'job_status="completed"', this record is saved after the product is written to that step). Lists and details share the same origin as WS job frames; the frontend must not overwrite jobs with higher 'execution_revision' with old REST responses. Each attempt on the timeline is an independent segment, with the 'provider' in the segment header being the actual executor of that attempt; **job Details Exception (W10)**: 'GET .../jobs/{job_id}?include=prompt_history' (not included by default) Append 'prompt_history'—'prompt_history_json' parsed as a string array (correction prompt for a single format repair and rerun = one, sorted in append order), if never corrected (NULL in the database), '[]'; jobs list interface and WS job frame do not include this field;
- Jobs that are waiting have two additional fields: `wait_kind` (type of waiting) and `waiting_request` (original text of the manual request being waited on, see §4.2f);
- Artifact entry: `{name, job_id, formatted, format, update_mode, consume, version, consumed_at, content, created_at}` (`consume` indicates the reading behavior declared by the writer: always/once; `version` is updated with each write; `consumed_at` is only present when a once value has been consumed);
- Transfer evaluation entry: `{id, from_job_id, step_id, matched, detail, next_step_id, created_at}` — `matched` is the global flat index of the first branch that was hit (null if none were hit); `detail` is the evaluation detail object (v3 onward: `{job_status, tables: [{result, branches: [{index, when, to, matched}]}]}`, recorded by table and branch, can answer “why a join did not equal a certain path”; old records with `rules` format are kept as-is when read);
- Ownership verification same as §5: tid does not belong to this session/job or artifact does not exist → 404.
### 4.2c-1 Executive Summary and Execution Record (Template Execution Visibility, 2026-11-15, schema v23)
Each step of the template job's "What exactly happened" is recorded as an execution record ('job_execution_records'
table), and provide summary and availability tags on the job entry for frontend timeline rendering. Read paths only consume writes
No verification is performed; Shape and reference validation exist only at the write entry—the independent entry
'insert_execution_record', as well as several transactional write methods (the first line of the job line for 'insert_job').
Record the same transaction, assembly of 'append_prompt_dispatch_records', send record pair,
Completion of 'complete_human_job' response record, two-segment expression of 'switch_waiting_human_request'
Switching record pairs), after validation, the original insertion line is shared. All entries jointly guarantee: 'record_index'
Strictly continuous from 1 (no voids), sending actions must reference an earlier assembly record of the same job, and manual responses are required
References to requests earlier than the job and the phase is consistent. Records are finalized at write time, with endpoints to the old library (schema v22).
Prev) Stock jobs are automatically downgraded to legacy inputs.
```
GET /api/sessions/{sid}/turns/{tid}/jobs/{job_id}/execution-records?after=0&limit=50
→ 200 {"items": [...], "next_after": <starting record_index of the next page>,
        "has_more": <whether there are more records in the same snapshot>, "revision": <maximum record_index of the snapshot>,
        "legacy": <legacy input object or null>}
```
**Pagination and Snapshots**: `after` takes the `record_index` of the last item on the previous page (0 = from the beginning). The default `limit` is 50, and values over 100 are capped at 100. `items` are sorted in ascending order by `record_index`. `revision` and `has_more` are determined within the same read (same transaction)—`revision` is the maximum persistent `record_index` of the job at that time (originating from the same source as the job entry's `execution_revision`). Records newly written during pagination fall after the snapshot and will not be mixed into the current page. `next_after` echoes the requested `after` in the case of an empty page. `job.execution_revision` is the basis for incremental subscription: when a WS job frame brings a larger revision number, the client can pull incremental pages using `after = maximum record_index already read`.
**`input_availability` Three States**: `recorded` = the job has execution records, input details are taken from the records; `legacy` = no records but can be recovered from the job row (see below); `unavailable` = neither are available (e.g., the agent step has not yet assembled the prompt; when the original prompt of the formatter is stored in the database with submission credentials embedded and cannot be recovered later, legacy only provides the reason for unavailable, not the original text).
**`execution_summary`** (read-only factual summary, `summary.type` fractal). This field is always an object and never returns null — it always carries at least the common fields `type` and `availability`; for steps whose `type` cannot be determined (such as stock jobs missing snapshots), it is `unknown` and contains only the common fields. For factual fields within each type that lack evidence (the value itself missing), always use null, not 0/false as a substitute; the only exceptions are the two `*_truncated` fields — they are always boolean truncation flags, and if there is no content, they are `false` (no truncation occurred). Whether there is 'no answer' depends on whether the corresponding preview value is null. By type:
- agent / formatter:`latest_prompt_record_index`, `prompt_state`(`prepared` =
  Assembly pending sending; 'dispatch_attempted' = Send action has occurred (≠ provider received);
  'legacy' = Only old library prompts are stored (historical prompts can be displayed); 'unavailable' = Assembly evidence
  Not present), 'repair_count' (number of format repairs), 'input_count' (total input required during assembly);
- human:`request_record_index` / `phase` / `request_preview`( `request_preview_truncated`),
  'answer_source' / 'answer_preview' ('answer_preview_truncated', only counts the current one.)
  Answering questions—the choice of the old paragraph after switching between two stages does not count), 'outcome' ('waiting_choice' /
  'waiting_input' / 'answered' / 'selected_automatically' (automatic for source=default
  Select)/ 'cancelled' / 'unavailable');
- loop_count_detector: 'watch' (step_id of the observed step), 'limit', 'count', 'reached';
- for_each: 'source_name' / 'source_version' (list product name and snapshot version), 'index' /
  'total' / 'has_item' (current index starts from 0, frontend displays 1);
- auto_reply:`max_reply_count`, `replied_count_before` / `replied_count_after`
  (non-negative integer or null), 'auto_reply' (the boolean value or null determined by this route),
'step_response' (output text or null) — fact fields only come from the saved text
  'builtin_completed' records the value; If a record is missing, it is null; an empty string remains recorded
  Result (when the limit is reached, 'step_response' becomes '""", which is different from null). See DSL
  [templates.md §4.4.4] (templates.md#444-auto_reply-step built-in auto-reply engine synchronized evaluation).
**Record Entry**: `{id, job_id, record_index, record_type, created_at, payload}`,
`record_index` increases monotonically from 1 within the job. The payload for each `record_type` (entry format defined for writing):
- `prompt_prepared`: `{purpose: "initial"|"format_retry", blocks: [{type, ...}], redactions: [objects...]}` — The **display copy** of the assembled prompt sent: block text is retained as-is (including line breaks), and `redactions` is a list of redaction annotation objects (indicating which injected values were replaced with `[redacted]`);
- `prompt_dispatch_attempted`: `{prepared_record_index}` — points to an earlier `prompt_prepared` record in the same job; “assembled ≠ provider received,” this record only indicates that the sending action took place;
- `human_requested`: `{phase: "choice"|"input", title, options: [strings...], inputs: [{name, content}...]}` — snapshot of a human request when entering a wait state (same structure as §4.2f `waiting_request`);
- `human_answered`: `{request_record_index, phase, source: "user"|"default", value|text}` — `request_record_index` points to the `human_requested` record being answered (phase must match the request), enumerated segments use `value`, text segments use `text`; `source = default` indicates a default value automatically chosen by the engine;
- `builtin_completed`: `{step_type: "for_each"|"loop_count_detector"|"auto_reply", inputs: [...], output}` — snapshot of input parameters and output result for built-in steps (only these three built-in types have engine-side computation that can be recorded). The `inputs` for `auto_reply` are fixed as a single object.
`[{"max_reply_count": <integer>, "auto_reply_content": <original text string>}]`;
`output` is fixed as an object containing four keys: `step_response` (the text output this time, empty string `""` if the limit is reached), `auto_reply` (the boolean value of this route decision this time), `replied_count_before` / `replied_count_after` (non-negative integers).
**Display Copy and Redaction**: The prompt text in the record is a 'display copy' — when assembling, the injected values (submitted tokens, server addresses, etc.) are replaced with `[redacted]` before being stored, and it is not the same string as the original sent to the provider; therefore, the recorded text can be safely displayed, but cannot be used to reproduce the original text sent.
**legacy input ('legacy' is not null, only carried on the homepage where 'after = 0') **: unrecorded stock job
Recovered from the job's own history column, the shape is always '{"source": "job_columns",
"initial_prompt": {blocks, redactions} | null, "corrections": [{ordinal, text,
completeness: "hint_only", redactions}...]} ', correcting incomplete prompts ('completeness =
"hint_only"': Only corrective text is stored, not full input); Formatter's original prompt does not serve
('initial_prompt' means null, with 'initial_prompt_unavailable_reason' explaining the reason.)
Page turnings ('after > 0') are never accompanied by legacy.
### 4.2d Human Confirmation Node (human step, C5)

When the engine reaches a template step with `type: human`, the job enters
`waiting_human`. Submit the response through the §5 `human-input` endpoint.
A declared enum step accepts a verdict object, while a declared free-text step
accepts a text object:

```json
{"verdict": "approve"}
```

```json
{"text": "Please revise the deployment section."}
```

If the selected enum value has a supplementary prompt, the same job moves to
the second input phase and returns:

```json
{"job_id": "job_01j...", "status": "waiting_input"}
```

The waiting request also carries the `inputs` snapshot assembled when the job
entered the first phase.

The second phase accepts only `{"text": "..."}`. A single-phase request has no
`phase` field. While waiting, the turn remains running, the session remains
occupied, and the step has no timeout. Submitted input is stored as a
`role=user`, `origin=human` message and becomes the step's built-in
`<step_id>.step_response` value. A declared wait survives a server restart and
resumes from the same job after submission.
### 4.2e Agent Manual Request Termination
When the agent initiates a human request (authorization or question) while running, baton is suspended and reported, and podium issues a decision under the step property `on_human_request` (DSL and finalization rules are in templates.md §8). The decision is issued through the internal channel `/ws/baton` and is not exposed to the client.
The handling method is routed by turn: the default for template steps and non-template turns (simple direct dialogue) is `pause` (if not declared within the template step, it waits according to `pause`, aligning with simple turns starting from Issue #91; if the step explicitly declares `terminate`, it still ends with termination).
The form after finishing the turn:
| Field | Value |
| --- | --- |
| `status` | `completed` |
| `stop_reason` | `human_request` (podium's own determined value; the stop_reason reported by the agent enumeration remains unchanged, it comes from another source) |
| `error_code` | `null` (the question has been delivered, not an error) |
| `response` | Original question text (synthesis rules are in templates.md §8.2) |
- The `stop_reason` of this job is also recorded as `human_request` (visible via `GET .../jobs`);
- This termination is counted as an abnormal termination (see the rules in templates.md §8.4);
- The `human_request` event itself is forwarded to the client according to existing rules (`event` frame contains the original baton event, including `request_id` / `kind` / `title` / `description` / `options`).
### 4.2f Agent Question Waiting (Pause)
When the step declares `on_human_request: "pause"`, after the agent initiates a human request, the job is suspended awaiting human response (see templates.md §8.3 for DSL and waiting semantics). The visible states during the waiting period are:
| Interface | Field | Value |
| --- | --- | --- |
| `GET .../turns/{tid}` | `status` | `running` (waiting does not count as exited) |
| `GET .../turns/{tid}` | `stop_reason` | `null` |
| `GET .../turns/{tid}` | `wait_kind` | `agent_question` |
| `GET .../turns/{tid}` | `waiting_request` | Original question and options (format shown below) |
| `GET .../turns/{tid}/jobs` | job `status` | `waiting_human` |
| `GET .../turns/{tid}/jobs` | job `wait_kind` | `agent_question` |
| `GET .../turns/{tid}/jobs` | job `waiting_request` | Same as above |
The format of `waiting_request` (original question and options, based on which the client renders the question interface):
```json
{
  "request_id": "hr_1",
  "kind": "question",
  "title": "Please confirm the database type",
  "description": "PostgreSQL or MySQL",
  "options": ["PostgreSQL", "MySQL"]
}
```
`request_id` (Supplemented on 2026-11-15, Issue #226): The agent's question waits for the baton side. The request number is used by the client to bind the waiting record with its human_request record (only if the numbers match will the record be rendered as 'waiting'); declared waiting has no baton-side request and is always an empty string — since the empty string does not match any record number, declared waiting will never mark an agent_question record as waiting.
Multiple Question Request (one agent query contains multiple questions, supplemented on 2026-11-05) also includes `questions`
(each question is listed individually, options for each question are not mixed together; title/description/options are still returned as usual
——when there are multiple questions, they are concatenated/flattened as a degraded form, old clients still work normally when displaying as single questions):
```json
{
  "kind": "question",
  "title": "Question 1 Subtitle",
  "description": "Text of Question 1\n\nText of Question 2",
  "options": ["Question 1 Option A", "Question 1 Option B", "Question 2 Option A", "Question 2 Option B"],
  "questions": [
    {
      "header": "Question 1 Subtitle",
      "question": "Text of Question 1",
      "options": ["Question 1 Option A", "Question 1 Option B"],
      "option_details": [{"label": "Question 1 Option A", "description": "Option Description (Issue #102, only options with description include this)"}]
    },
    {"header": "Question 2 Subtitle", "question": "Text of Question 2", "options": ["Question 2 Option A", "Question 2 Option B"], "multiSelect": true}
  ]
}
```
Optional keys for each question item (supplemented on 2026-11-10, Issue #102): `multiSelect` (if true, the question allows multiple selections, and the response `choice` should be an array), `option_details` (`{label, description}` option descriptions, only containing descriptions for options). The protocol prompt of zcode will no longer go into `title` (on the baton side, the first question header is used instead, Issue #102).
Note that a non-empty `questions` does not equal multiple questions: zcode single-question requests and ACP single-question forms also carry exactly 1 `questions` (for example, when ExitPlanMode only sends one Approve option), in which case it is still responded to as a single question using choice (added on 2026-11-06). The threshold for judging 'multiple questions' is `questions` count ≥ 2.
Submit responses through the same `POST .../human-input` endpoint, routed according to the wait type:
| Wait Type | Request Body | Validation | Successful Response |
| --- | --- | --- | --- |
| `declared` (manual step declared in the template) | Submit either of the two bodies (Issue #204, 2026-11-14): For declared steps, the enum output entry `{"verdict"}`; for undeclared steps, `{"text"}`. Both cannot coexist | When declaring a contract, `verdict` is required and must be in the enum, non-empty `text` is rejected; when not declaring a contract, `text` is required and non-empty, `verdict` is not allowed | 202 `{"job_id", "status": "completed"}` |
| `agent_question` (agent question) | `{"choice", "text"?}`; for multiple questions, `{"answers": [...]}` or `{"decline": true}` | Answer format: For a single question, use choice (required, non-empty, must belong to the request's `options`); text is optional. For multiple questions (`questions` count ≥ 2; a single question with 1 `questions` item still follows the single-question choice response), use answers (**array of objects per question** `{choice, text}`, revised 2026-11-10, Issue #102 — each question's choice must belong to that question's options (for multiSelect, a string array); text is free input or supplement; each question must provide at least one item; previous plain string format treated as choosing only one item per question; number matches `questions`; single-choice choice form is rejected — zcode does not accept bare answers for multi-question requests, sending choice to the end of turn will directly fail; mutually exclusive with overall text); Decline format: decline must be a boolean true, mutually exclusive with choice / text / answers (decline means "user refuses to make a choice, please continue with the recommended answer" — baton generates fixed text response, Issue #102), allowed only for question-type requests (`kind=question`; authorization requests should reject via deny option), and only `agent_question` can wait | 202 `{"job_id", "status": "running"}` |
- Validation failed → 400; this turn has no pending human confirmation (or this pending request has already been processed) → 409 `not_waiting`;
- Waiting ended by the agent itself (added on 2026-11-07, Issue #66): some agents have a built-in timer for question-type reverse requests (in the old version of zcode, AskUserQuestion is 300 seconds, automatically answering and continuing execution when the time is up). After baton detects this, it reports a `human_request_closed` event, Podium removes the waiting state (job returns `running`, clears `waiting_request` and broadcasts the job frame). The interface shows this request as "agent continued on their own"; subsequent submissions return 409 `not_waiting`;
- Responses to `agent_question` are "answers to the agent's questions" (passed through as-is): option responses go into `choice` (must be an option), free text responses go into `text` (`choice` empty, added on 2026-11-08, Issue #69; only kind=question is allowed, multi-question requests still require `answers` to respond individually). Delivery method (direct response or continuation after decline) is routed by baton according to the request type, the server is unaware; in continuation scenarios, the event stream will include a user message marked with `human_input` (stored with origin=human, see §4.2 message entries). No contract validation is done, and it does not participate in transition determination (`verdict` does not apply in this path); the job returns to `running` and waits for the agent to finish (with `turn_finished`) to be considered complete;
- Declining an `agent_question` (`{"decline": true}`, added on 2026-11-05; semantic revision on 2026-11-10, Issue #102): this is sent as `action=decline` to baton, which converts it into a fixed text response "The user refused to make a choice, please use the recommended answer" and then delivers it via the answer channel.
Path (Direct / Handover) — The semantics of decline is 'the user refuses to make a choice, please continue with the recommended answer,' rather than canceling the question (carried by the DECLINE button on the question panel; if the question goes off track, the entire round should be terminated using the cancel interface, see below). After declining, the agent continues along its own path, and the job returns `running` in the same way; repeated / late submissions return 409;
- During waiting: The conversation is occupied; timeouts of agent steps and total template duration continue counting; the cancel interface works as usual;
- There is no limit on the number of questions (`max_human_requests` has been deprecated): Each agent question waits for human response; the same request resent after a disconnection does not enter the wait queue again;
- Restart recovery: The wait with `wait_kind=agent_question` is set to `incomplete` (with active processes, restart inevitably kills them); `declared` waits remain unchanged (§4.2d).
### 4.2g Continuation (resume) after abnormal termination
When the template declares `on_abnormal_exit: "resume"` (parallel templates from Task #235 can also declare this), after the previous turn in the session ends abnormally, if the user inputs again, it will **resume** (continue from the interrupted step; the interrupted parallel branching round will continue from all branches of the disconnected step group) rather than starting from the entry step. The DSL and full semantics are described in templates.md §8.5.
When the continuation is successful, the `resumed_from` in the turn details — the resumed turn points to the identifier of the previous turn (`null` = not a resumed turn). Therefore, the continuation chain can be traced: following `resumed_from` all the way back is this chain.
| Situation | Result |
| --- | --- |
| Conditions met (template declares `resume`, previous turn ended abnormally, has disconnect steps, same template chosen) | The new turn's `resumed_from` points to the previous turn; the process starts from the disconnect step (group) |
| Template does not declare `on_abnormal_exit` (or declares as `restart`) | The new turn runs from the entry step from the beginning, `resumed_from` is `null` |
| Previous turn did not end abnormally (including explicit failure termination with `to:"failed"`) | Same as above |
| Template has been revised | Original execution snapshot is used; configuration changes only affect new processes |
| Original snapshot is missing | 409 `resume_unavailable`, no new turn or entry job is created |
The client distinguishes between successfully published resumptions and new processes through `resumed_from`; when a 409 occurs, it shows the returned error reason. When a queued request is dequeued but cannot resume, record the `resume_unavailable` failed turn (no job), retaining the original snapshot and resumption relationship for later queries.
For example: when continuing a failed process in the same session, even if the template has been changed to another provider, the original provider is used; the latest configuration is only used when a new session publishes a template with the same name.
### 4.2h Queued Tasks
When a conversation has an ongoing turn, POST .../turns no longer returns 409. Instead, the publish request is written into the conversation's queue (a separate table, not turns): `202 {"status":"queued","queue_id":"qu_..."}`.  Queue entries are dequeued in FIFO order: after the current turn reaches any terminal state, the entry at the front of the queue is automatically taken, the queue entry is deleted, and the stored publish parameters are used in the normal publishing process (creating a new turn, with bridging / continuation checks consistent with direct publishing).
Queue items do not become a turn or generate messages before being dequeued: the turn list and conversation history do not contain queued content, and undoing does not leave any record. There is no interface for modifying queued tasks—the front-end mode is agreed to be 'undo → refill input box → edit → repost' (GET .../queue items include the complete prompt block, which is the user's original input—exactly the same as the published request, with text simplified into equivalent blocks; bridging/concatenation or other processing only occurs during the execution stage after dequeuing).
Endpoint:
| Method Path | Description |
| --- | --- |
| `GET /api/sessions/{sid}/queue` | Queue query: `{"items": [...], "total": N}`, FIFO order (front of the queue first). **Returns all, no pagination** (limit/offset parameters not provided). Session not found → 404 |
| `POST /api/sessions/{sid}/queue/{queue_id}/run` | Execute immediately (§4.5 preemption semantics, see below) |
| `DELETE /api/sessions/{sid}/queue/{queue_id}` | Revoke → 204; already dequeued / not found / does not belong to this session → 404 `not_found` |
item structure (element of `GET .../queue`):
```json
{
  "queue_id": "qu_01j...",
  "session_id": "cs_01j...",
  "created_at": "2026-10-26T08:30:12.345Z",
  "provider": "opencode",
  "agent": null,
  "thought_level": null,
  "model": null,
  "workdir": "/path/to/project",
  "prompt": [{"type": "text", "text": "Add another frequently asked questions section"}],
  "conductor_template": {"name": "demo"},
  "preferred": false
}
```
- `prompt`: Complete block array (the user's original input, the data source for refilling the input box);
- `model`: Parsed model (for a single task; orchestration tasks are null — frozen when queued, not re-parsed when dequeued, Issue #21);
- `conductor_template`: For orchestration tasks, it is a snapshot identifier `{name}` (the template itself is not exposed; frozen when queued, not reread from the templates table when dequeued — template deletion/revision does not affect tasks already in the queue; templates containing `sub_template` steps expand name references into embedded copies when queued, templates.md §4.4.2); for simple tasks, it is null;
- `preferred`: Whether "execute immediately" is selected (preemption mark when busy, only for query and frame display).
The three types of 202 responses for `POST .../queue/{queue_id}/run`:
| Scenario | Response |
| --- | --- |
| Session idle → Delete row, immediately publish | `202 {"queue_id","turn_id","status":"pending"}` |
| Session busy → Preempt (mark as priority, cancel current turn, this item will be prioritized in the queue after the current turn ends) | `202 {"queue_id","status":"preempting","preempting_turn_id"}` |
| Idle publish failed (turn has ended with `dequeue_failed`) | `202 {"queue_id","turn_id","status":"failed"}` (return failure truthfully, display reason according to turn details, do not treat as pending) |
Code of Conduct:
- Joining the queue and direct publishing are consistent: neither validates template steps (the only validation point is during writing, Issue #201); a single task without a provider and no default in the session → 400 (fail fast, no queue entry is created);
- Preemption: the queue entry is retained until it is actually dequeued, during which it can still be canceled (cancellation does not clear already triggered cancellations);
  Consecutive runs of different items → later items have lower priority; repeated runs of the same item → idempotent. The priority mark is cleared when the selected item is dequeued
  (including scenarios where dequeue fails and turns into a failed turn, deleting the entry clears it) or when canceled; if the line pointed to by the mark no longer exists, it is automatically cleared and falls back to the queue head. Preemption marks are in-memory: if the service restarts between cancellation and dequeue, it degrades to FIFO (selected items remain in the queue, not lost);
- Handling dequeue failure (e.g., if the workdir was deleted while queued): bypass the publishing process, directly construct a failed turn (`error_code=dequeue_failed`, with the prompt materialized as a user message) and continue to attempt the next item;
- **Service shutdown**: During the shutdown window, the run endpoint returns 503 `server_shutting_down` (including idle direct publishing branches — deleting the entry causes publishing to be abandoned, queue entries are retained); cancellation (DELETE) is still allowed (only the entry is deleted, no execution is triggered); final state hooks are not triggered for emptying the queue during shutdown, queue entries are retained as-is, and after service restart, queue emptying continues from startup;
- Queue has no capacity limit; queue entries are retained after service restart, and at startup, sessions with queued items but no in-progress items automatically dequeue the head of the queue;
- Deleting a session: cascade delete queue entries (priority marks are cleared together); 409 is still only triggered by in-progress turns.
### 4.3 Session List / Details / Rename
```bash
curl "http://127.0.0.1:4099/api/sessions?limit=20&offset=0" # {items, total}, insert in reverse order; Each item contains active_turn (snapshot in transit or null), last_turn_status (latest turn status or null), last_turn_created_at (latest turn release time or null), and first_template_name (template name or null of first turn)
curl "http://127.0.0.1:4099/api/sessions?limit=5&q=GIF" # ?q= Server-side global search: title / session_id Substring matching (ASCII case-insensitive), filtering for full tables (total same caliber), can be combined with limit/offset
curl http://127.0.0.1:4099/api/sessions/$SID # details, including active_turn (in-transit snapshot or null), last_turn_status (latest turn status or null), last_turn_created_at (latest turn release time or null), first_template_name (template name of the first turn or null), and queued_count (number of queued tasks; list interface does not carry this field)
curl -X PATCH http://127.0.0.1:4099/api/sessions/$SID \
  -H 'Content-Type: application/json' -d '{"title": "New Title"}' # Rename → 200, return a session object identical to the details
```
- 'active_turn' (list and details with the same caliber): complete serialized snapshot of the session turn (status is pending / running, up to one per session, guaranteed by mutex D13); No in-transit is **null** (final turn is not considered in-transit). Snapshots have the same form as turn details—'prompt_json' / 'template_json' do not return, single entries are controllable in size; List items and details have the same caliber as 'steps_total' (see §4.2b for caliber);
- '?q=' search (added on 2026-11-03): Perform substring matching for the 'title' / 'session_id' of **full table** (SQLite LIKE, ASCII case-insensitive; '%' / '_' / '\' in user input are treated as literal values, not wildcards), hit sets then inserted into the reverse limit/offset page, 'total' = total number of hits (same caliber); Default / pure blank = unfiltered. **Search is performed fully on the server**, regardless of entries already listed on the frontend—if only the last 5 entries are listed in the frontend history panel, the search can still hit any distant session;
- 'last_turn_status' (list and details same caliber, pure incremental field, backward compatible): the status of the **latest turn** in the session—when in transit, the status of the turn in transit (same caliber as 'active_turn', no second reading); when not in transit, the status of the last final turn (completed / failed / cancelled, etc.); **null** when the session has no turns. The frontend sidebar status dot uses this as the server's authoritative reading (final failed is no longer deduced back to green by 'no in-transit', Issue #12);
- 'waiting_human' (list and details have the same caliber, pure incremental field, backward compatible) :*** If there is a step job in waiting_human state, it is 'true'; otherwise, ** will not appear. Waiting labor is a job-level state—the turn line remains 'running' throughout the entire waiting session (waiting without exit, §4.2 / baton_ws), and 'last_turn_status' cannot read the wait; The frontend sidebar renders the waiting session dots as waiting (hollow ring breathing animation), distinguishing between 'waiting for interaction' and 'execution'. The caliber matches 'get_waiting_human_job' (kind='step', implicit '_main' job with regular turn — agent_question waiting falls on it); List scenarios can be batch IN queries on the same page as in-transit snapshots, without adding round trips;
- 'last_turn_created_at' (Added on 2026-11-06, same caliber for list and details, pure incremental field, backward compatible): **Latest turn release time** for this session (ISO 8601 UTC ms) — turn line created at publication (user inputs turn created, orchestration job starts creating turn), no further changes are made; **turn does not refresh this field upon reaching endpoint**, nor does it refresh metadata such as renaming; **null** when the session does not have a turn. The frontend sidebar sorts by "last input time" (only new inputs place the session at the top, turn ends itself without changing position), and 'updated_at' (most recent task activity time, final state also refreshes) are two fields with two readings, not replacing each other;
- `first_template_name` (added on 2026-11-11, same criteria for list and details, purely incremental field, backward compatible, Issue #115): The **template name of the first turn of the session** (written to `template_name` when orchestrating the turn in CCB; take the earliest turn, ordered by `created_at` ascending). If the session has no turn with a template, it is **null**. Purpose: For template-mode sessions, `default_provider` is null (template mode locks provider selection, create requests do not include a provider, and this column is only written at creation and not backfilled). In the front-end sidebar, the first segment of meta information uses `default_provider` as a fallback for display (if still missing, display “—” as a placeholder). In list scenarios, it is read using the same SQL as the latest-turn subquery, without adding extra round trips;
- `sessions.updated_at` unified definition: **latest task activity time**—only refreshed when a turn is published (pending created) or reaches a terminal state; metadata modifications such as renaming **do not refresh** this. The sidebar “time” shows the activity time;
- The session object carries `default_provider` / `default_workdir` / **`default_model`** (Issue #21, fixed at creation based on the publish parameters of the first turn, D6 fixed and does not refresh); `default_model` null = unspecified—when a turn omits `model`, fallback to this; if still missing = not set, baton uses the provider’s own default behavior to determine the model;
- Renaming (`PATCH /api/sessions/{sid}`):
  - Request body `{"title": "new title"}`; after trimming leading/trailing spaces, title must be non-empty and ≤ 100 characters (violation → 400 `bad_request`; non-string / missing title also 400); if session not found → 404;
  - Only the title is changed, storing the trimmed value; the title derivation rules at creation remain unchanged (first 50 characters of the first prompt paragraph, §4.1);
- Successfully responded to 200, with patterns matching the details (including 'active_turn' / 'last_turn_status' / 'last_turn_created_at' / 'queued_count');
  - After successful rename write, broadcast the 'session_title' frame of §7 (source='user', **Server scope**, 2026-11-08) — other browsers refresh the title in real time; The title value remains unchanged (after removing the initial and tail spaces, it remains the same as the original), no frame is sent (consistent with the idempotent caliber of the provider/LLM source);
  - Manually rename 'title_source' to 'user' (schema v12) — thereafter, agent-side header updates (baton 'session_title' event) no longer override this header; When agent-side header updates successfully, a separate 'session_title' frame (session scope) from §7 is sent for frontend real-time refresh.
- 'title_source' priority and arrival order (added 'llm' value on 2026-11-06): 'user' (manually renamed, highest value, no source overridden) > 'provider' (agent-side title, baton 'session_title' event; 'first_input' / 'default' source and server-side truncated derivation duplicate, ignored) > 'llm' (custom LLM endpoint generated in the background when the session is created, §4.1) > 'derived' (first prompt truncated by 50 characters, initial value). Arrival order equals result: if the provider header arrives first (already 'provider'), the LLM result is discarded directly; If the LLM result arrives first (set to 'llm'), the provider arrives later but still overwrites; 'llm' can be overridden by the provider just like 'derived'. If the LLM title is successfully applied, it also sends the 'session_title' frame (source='llm') of §7.
### 4.4 Delete Conversation
```bash
curl -X DELETE http://127.0.0.1:4099/api/sessions/$SID    # 204
```

- Not found → **404** (semantic consistency with published 'no finded'); In transit turn → 409 'session_busy' (cancel first, then delete);
- Success → **Cascaded hard delete** (turn / messages / events / binding / queued tasks / open list registrations and clear), delete and then publish to the session_id → 404;
- **Statistics not collected** (2026-11-03 User caliber, schema v10): Before deletion, archive the 'turns' statistics columns (created_at / status / provider / usage_json) and 'jobs' statistics columns (kind / created_at) into the 'stats_turns_archive' / 'stats_jobs_archive' pure archive tables (no primary keys, no foreign keys, only for aggregate reading in §14); The historical readings of 'GET /api/stats' (turns / jobs / tokens / provider_share / outcomes / daily_turns) are at least one before and after deletion, except for 'sessions' snapshots (current time caliber, deletion will no longer count);
- "Check No In-Progress → Cascaded Delete" shares the same per-session lock as the publish (D13): concurrent deletion and append are strictly serial, no orphan data appears;
- After successful deletion (cascading effect), broadcast the 'sessions_changed' (action=deleted) frame of §7 (server scope, 2026-11-08); Broadcast the 'opened_sessions_changed' (action=removed) frame simultaneously while the session is in the open list—the sidebar of other browsers removes the entry in real time;
- WS connections subscribed to the session **not specifically notified** of the disappearance of turn data — subscribers are aware of the 404 by refreshing the session list or subsequent requests ('session_deleted' push frame is optional for future extensions).
## 4.6 Opened Sessions List (opened sessions, schema v11)
The "Opened" list in the web interface sidebar (Review Batch G3 guideline: the sidebar only lists opened sessions).
As of 2026-11-04, user guideline: the list **follows the server** (`opened_sessions` table), no longer stored in the browser localStorage—multiple computers/multiple browsers connected to the same podium see the same list, switching computers does not require finding the sessions again. Authentication is the same as for the external API (§1.1).
| Method Path | Description |
| --- | --- |
| `GET /api/opened-sessions` | Full list (no pagination): `{"items": [{"session_id", "opened_at"}], "total": N}`, ordered by `opened_at` descending (most recently opened first, i.e., sidebar order) |
| `GET /api/opened-sessions?include=session` | The same list with a `session` object on each item. Its fields match a `GET /api/sessions` list item, so native clients can show every opened session with one HTTP request. |
| `POST /api/opened-sessions` | Register as opened, body `{"session_id": "..."}` → 200 `{"session_id", "opened_at"}`; **duplicate registration does not change** (INSERT OR IGNORE: first opened time and position remain); missing / non-string session_id → 400; session does not exist → 404 |
| `DELETE /api/opened-sessions/{sid}` | Remove from the list (sidebar × semantics: session itself is retained) → 204; not registered / not found → 404 |
- `opened_at` is in ISO 8601 UTC milliseconds and records the **first time** it was opened; the list order is determined only by the first open (in reverse order) and removal, repeated openings do not refresh the time or move the position (consistent with the old localStorage behavior);
- When a session is deleted (§4.4), it is logged and cleared along with cascading deletions, and the list will not retain entries pointing to deleted sessions;
- List changes broadcast the `opened_sessions_changed` frame in §7 (server scope, 2026-11-08): log actual effective registrations as `registered` (with `opened_at`) and removals as `removed`; repeated registration (INSERT OR IGNORE not effective) and unregistered removals (404) do not trigger frames. Session appearance/disappearance is notified separately by the `sessions_changed` frame (§7). The default response only carries registration data; `include=session` adds current session metadata for clients that need to display the full opened list.
## 4.7 Last selection of new session (last selected, schema v15)
2026-11-07 User perspective: The five selection boxes in the input area when creating a new session (template / provider / agent / thought / model) automatically revert to the values used in the last session created, no longer requiring re-selection each time.
- `GET /api/last-selected` → 200:

```json
{
  "provider": "opencode",
  "agent": "build",
  "thought_level": null,
  "model": "kimi/k2",
  "template": null,
  "updated_at": "2026-11-07T08:30:12.345Z"
}
```

- Never recorded: All five fields and `updated_at` are null (200, not 404); the frontend treats this as 'no memory';
- **Recording timing**: When `POST /api/sessions` succeeds (202), podium automatically writes the provider / agent / thought_level / model / conductor_template from the current creation request into the `last_selected` table (single-row upsert, the most recent creation overwrites the previous one); creation validation failures (400 / 404) are not recorded, additional turns (§4.2) are not recorded—memory only corresponds to the 'new session' action; session creation in orchestration mode (provider can be omitted) is also recorded, null provider is recorded as null. Recording failures are logged only and do not affect the creation request itself;
- **No write interface** (v1): Recording is entirely triggered by the session creation action; the frontend is read-only without writing back;
- Memory validity is checked by the reading side (Web interface) against the current provider/template list: if a template is deleted or the provider list changes, invalid fields are treated as null and will not prefill unavailable values; prefill only occurs automatically once during the same blank draft mounting period (musical Issue #114): subsequent clearing or re-selection by the user is not overwritten by memory—otherwise memory only remains when the template is non-empty (provider may be optional depending on the template), if the user re-selects 'none' for the template, it meets the 'all five fields empty' threshold again and memory is immediately written back, but 'none' can never be automatically selected; after a session is successfully created, the next entry to a blank page will prefill the latest memory;
- Authentication: same as §1.1, external API policy (credentials required when Basic / API Token is configured);
- No WS push frames: read when entering blank draft pages, each window reads separately, memory is consistent across the same podium (same service boundary as §4.6 opened-sessions).
## 4.8 Custom Skins (custom skins, schema v19)
2026-11-11 Added (musical Issue #123): Custom skins for the Web interface appearance page follow the server——
The skin library is stored in the `custom_skins` table of each podium (schema v19, a completely new table). Any browser connected to this podium will see the same skin library. A custom skin = a complete snapshot of 16 color variable values (key names match the variable names in musical's design-tokens.md, kebab-case; each value is a 6 or 8 digit hexadecimal starting with `#`, with 8 digits used for transparent `err-soft`). Display metadata (name is unique, base_skin records which skin it was copied from, for display only and not used in rendering, with no value validation).
Object Form:
```json
{
  "id": "skin_01jbj0q4wfhp4s8f6pz87jmvy3",
  "name": "My Paper",
  "base_skin": "paper",
  "colors": { "bg-base": "#f2f0e9", "bg-panel": "#faf8f2", "...": "(Full 16 keys)" },
  "created_at": "2026-11-11T08:30:12.345Z",
  "updated_at": "2026-11-11T08:30:12.345Z"
}
```
| Method Path | Description |
| --- | --- |
| `GET /api/custom-skins` | Full inventory `{"items": [...], "total": N}`, in ascending order of `created_at` (earlier created first, same millisecond ordered by id — card order on the appearance page is stable). **No pagination**: items are small, rendered fully on the frontend, same handling as §4.6 opened-sessions |
| `POST /api/custom-skins` | Create → 201 full object. Body: `{"name": "...", "base_skin": "...optional", "colors": {16 keys complete}}`; id / created_at / updated_at generated by server; colors normalized to lowercase hex for storage |
| `PUT /api/custom-skins/{skin_id}` | Update → 200 full object. All three keys in body optional (change whichever is provided; provide none → 400 `bad_request`); `updated_at` refreshed by server, id and created_at unchanged |
| `DELETE /api/custom-skins/{skin_id}` | Delete → 204; not found → 404 `not_found`. **No cascade**: skin selection state is local in browser, no references on server |
Validation and Errors:
- 'name': required, 1–32 characters after removing leading and trailing spaces; 'base_skin': optional, null or removing leading and trailing spaces
  ≤ 32-character string; 'colors': must contain exactly 16 keys (missing and excess rejected), each value
  Matches 6 or 8 hexadecimal (case unlimited, storage is lowercase). Violation → 400 'skin_invalid'
  (message specifies rules and issues; colors only accepts hexadecimal color literals, which is also CSS injection
  Defense — this value is written into CSS custom properties on the web side);
- Duplicate names (exact match, case not ignored) → 409 'skin_exists' (search first, insert later; Concurrent between checks and insertions
  Inserted requests with the same name are rejected by UNIQUE constraints and also reverted to 409);
- The request body is not a JSON object / PUT does not give → 400 'bad_request';
- Authentication: Same as §1.1 external API policy (credentials required when configuring Basic/API Token);
- v1 No limit on quantity (local single machine library, very small entries; If it becomes a problem in the future, restrictions will be added);
- Broadcast the 'custom_skins_changed' of §7 for each actual effective change (create/update/delete)
  Frame (server scope); Notification frame without entry snapshot, client re-pulls 'GET /api/custom-skins'
  (same rules as 'sessions_changed' / 'opened_sessions_changed').
## 5. turn operation (nested ownership verification)
Perform **turn_id ownership verification** for all nested paths: if tid does not belong to the session → 404 (path is the ownership assertion).

A multi-question agent request accepts one object per question:

```json
{
  "answers": [
    {"choice": "Approve", "text": "Proceed with the selected option."},
    {"text": "Use the documented default for the remaining fields."}
  ]
}
```

| Method Path | Description |
| --- | --- |
| `GET /api/sessions/{sid}/turns` | List of turns in a session (paginated, ordered by creation time descending) |
| `GET /api/sessions/{sid}/turns/{tid}` | Turn details: status / stop_reason / exit_code / **agent** / **thought_level** (the specified reasoning strength level when published, NULL = not specified) / **model** (parsed model, single turn; orchestration turns are always NULL — model selection is carried by the `model` configuration of each step; see step-level value in jobs’ `model`, Issue #21 / #79) / created_at / started_at / finished_at / duration_ms (value always present in terminal state: normally reported by baton; if the process is killed and cannot report, the server calculates from started_at→finished_at, Issue #136) / usage / error_code / error_message / baton_instance / baton_version / agent_session_id / prompt_summary / open_tool_calls / wait_kind / waiting_request (value present only when waiting, see §4.2f) |
| `POST /api/sessions/{sid}/turns/{tid}/cancel` | Cancel in transit turn → 202 '{"turn_id","cancel_via":"command"\|" sigterm"}`; Final state → 409 'turn_not_cancellable'. T3 Multicast: Process all in-transit contexts of the turn one by one—if there is an active baton connection, it uses the 'cancel_turn' command; if not, send a SIGTERM to the process (protocol declaration is equivalent); Multiple in-transit branches of the parallel wheel are terminated together. Cancel and upgrade ladder: As long as there are still active baton processes in the turn, first give a 1-second window to wait for the final state; if not yet arrived, send a replacement SIGTERM and wait another 1 second. If the process is not finished, SIGKILL (after the process is forcibly killed, exit the account and enter the incomplete final state)—both cancel commands and SIGTERM may be silently ignored by the agent (e.g., zcode long turns do not apply to session/stop), ensuring the turn is always finished; 'cancel_via' still reports as originally done, and the upgrade is recorded in the server log |
| `POST /api/sessions/{sid}/turns/{tid}/human-input` | Manual response submission (C5 §4.2d / pause §4.2f) → Split by wait type: 'declared' returns 202 '{"job_id","status":"completed"}', submit body **choose one** (Revised 2026-11-14, Issue #204, align underlying protocol—the double required for the original "text is always required, contract step verdict required" is implementation deviation): For steps declaring enum output entries, only '{"verdict": "<Option>}'; for undeclared steps, only '{"text": "<Full text of the opinion>"}', the two do not coexist; Two-paragraph human step (Issue #219, 'waiting_request.phase' distinguished, DSL see templates.md §7.5): Select the segment to accept '{verdict}' according to the enum rule; if the selected value ∈ 'input_values', it does not complete but switches and waits (202 '{"job_id","status":"waiting_input"}', job keeps 'waiting_human'), supplementary text segment only accepts '{text}' (pass verdict → 400); 'agent_question' returns 202 '{"job_id","status":"running"}',body '{"choice": "<Option>", "text": "<Optional supplement>"}', multi-question form body '{"answers": [{"choice"<This question option>: "", "text": "<This question allows free input or supplementation>"}, ...]} '(Added on 2026-11-05; Revised to question-by-question object on 2026-11-10, Issue #102: When the number of 'waiting_request.questions' is ≥ 2, answer each question by question, in the same order as questions. For each question, 'choice' is the option of the question itself (multiSelect questions are given to arrays) and at least one is given to 'text'. The old pure string form is unified as selecting only one item;Single question also contains 1 'questions', still answered as a single question choice — Revised on 2026-11-06; Multiple question requests reject single choice 'choice' form — 400, zcode refuses to accept bare answers for multi-question requests, choice fails immediately after turning to the end; answers are mutually exclusive with overall 'text' — 400) or rejection form '{"decline": true}' (added on 2026-11-05, only allowing question-type requests; Semantic is "User refuses to make choices, please continue with recommended answers" — revised on 2026-11-10, Issue #102: Decided to pass via action=decline, baton to form fixed text responses (Protocol §7.1.3), choice / text / answers is always empty and mutually exclusive. Verification: None of the four fields (choice / text / answers / decline) → 400; 'declared' path choice (Issue #204): Step to declare marker contract: 'verdict' required and ∈ enumerated (400), non-null 'text' rejected (400, both do not coexist); if not declared, 'text' is required non-null (400), verdict (400) is not allowed; 'agent_question' path option responds to 'choice' is a non-null option belonging to the request (400); Free text response ('choice' empty, 'text' not empty) only kind=question release, baton triage delivered as-is (added on 2026-11-08, Issue #69; multi-question request and authorization class still 400); No waiting manual confirmation (duplicate/late submission) → 409 'not_waiting'; turn attribution mismatched→ 404. 'declared' path submission successful: submission content objectified to message attributed to human job (role=user / origin=human;enum value of the step materialization verdict. If no enum step materialization text is provided, the full text is —— step_response uses built-in entries and timeline echo to uniformly fetch materialized messages. The contract value is taken directly from the verdict, and the engine continues processing from this job (including the resume path after a process restart); `agent_question` path submitted successfully: the answer is passed through to the waiting agent, and the job returns to running; the full answer is also materialized as a message attributed to this job (role=user / origin=human, revised on 2026-11-11, Issue #120 — previously not materialized, so the message area could not see what the user submitted; according to baton §7.1.7, the continued original chunk under this marker is no longer duplicated in the database) |
| `GET /api/sessions/{sid}/turns/{tid}/messages` | turn history (normalized messages, paginated; each message contains `job_id`, turn-level and old data are null; human response messages indicate the agent request they handle using `request_id`, other messages and old data are null) |
| `GET /api/sessions/{sid}/turns/{tid}/chunks?limit=` | recent `message_chunk` history, with a maximum `limit` of 512; the database retrieves the tail in reverse chronological order and then returns in chronological order, allowing Visual to restore the latest real chunks while the turn runs (chunk rows are deleted when the turn reaches a terminal state, 2026-12-28, so `items` comes back empty for a terminal turn). The `items` entry fields are consistent with the events interface; `identities` returns the complete message identities `{message_id, role, subagent, job_id}` of the messages that have stored chunk rows — from the chunk rows while the turn runs, derived from the aggregated messages rows once the turn is terminal (so the per-message marks survive the deletion, 2026-12-28); unaffected by the 512-item display limit. |
| `GET /api/sessions/{sid}/turns/{tid}/jobs/{job_id}[?include=prompt_history]` | job details (entry format see §4.2c); **`?include=prompt_history` includes prompt_history** (corrected prompt history, W10), not included by default |
| `GET /api/sessions/{sid}/turns/{tid}/events?after_seq=&limit=` | Raw event sequence pagination (for troubleshooting / client patching, and reconnection replay for ongoing turns). Entry = `{seq, event_id, turn_id, session_id, event, ts, job_id, step_id, payload}`; **`step_id` is the step to which the event belongs (derived based on job ownership, NULL = turn-level event)**. `message_chunk` events are retained while their turn runs, for reconnection recovery and visual output block reconstruction, and are deleted when the turn reaches a terminal state (the aggregated message keeps the content, 2026-12-28). Event types: baton-reported `session_started` / `message_chunk` / `message` / `message_end` / `tool_call` / `plan` / `usage` / `notice` / `human_request` / `session_title` (provider-side session title, `{title, source, previous_title}`; the server only applies a dedicated frame per §7 when the title actually changes) / `turn_finished` / `error`, plus podium-native **`user_input`** (written when released, the first event of the turn, payload.data = `{text, blocks}`) and **`final_response`** (appended upon terminal state, only present when completed and the response is not empty, payload.data = `{text, status, stop_reason}`). **Tool calls have no separate endpoint** (event model finalized 2026-11-03): events are atomic records; the client can replay a `tool_call` event (payload.data includes full snapshot and raw) to reconstruct it; the superseded `tool_call` patches (all but the last patch per tool_call_id) are deleted at the turn's terminal-state write, together with the chunk rows — the kept last patch carries the backfilled `started_at`, so replay and snapshot output stay unchanged (2026-12-28, Issue #331); **record loading for terminal turns does not use this endpoint** — see the snapshot endpoint below (2026-11-04) |
| `GET /api/sessions/{sid}/turns/{tid}/snapshot` | **Snapshot of a terminal turn** (structured final state, returned all at once; user feedback on 2026-11-04: the terminal state does not need to replay patch by patch, nor should filtering parameters be stacked when paging through events). Returns `{tool_calls, usage, human_requests}`: `tool_calls` = one final snapshot per tool call (snapshot is a full-replace semantic, taking the complete data from the last patch, including raw / content; timestamps of the first and last patches are combined into `started_at` / `ended_at`, real reporting may lack these; includes `job_id` / `step_id` / `subagent` attribution); `usage` = context token sampling `{ts, used, size, cost}` (consecutive duplicate 'used' entries are merged, keeping the last entry of each segment); `human_requests` = records of human requests `{ts` / `subagent` / `job_id`}`, where `job_id` of old records can be null. The main content is at the messages endpoint (aggregated storage), STEP headers are at the jobs endpoint—both are aggregate interfaces, snapshots do not duplicate them; `message_chunk` does not participate in snapshots. Terminal turns can also be retrieved (returns current cumulative state), but S2 clients only use it for terminal turns; real-time streaming and reconnection fill-ins go through events / WS frames. |
| `GET /api/sessions/{sid}/turns/{tid}/transitions` | Transition evaluation records (W8 / G8, read-only query of the `job_transitions` audit table, paginated, id ascending = evaluation order); entry format and details reference §4.2c; in routing/parallel scenarios, the frontend displays each rule’s hit and destination based on this. |
| `GET /api/sessions/{sid}/messages` | Complete session history (across turns, sorted by message id, paginated) |
Message entry format (consistent with the historical interface and message push frame, §7.2):
The current time is 2026-10-16
- `role` has three values: user / assistant / reasoning; `subagent` retains sub-agent attribution;
- `origin=podium`: the user prompt recorded at publication; `origin=human`: manually written text—artificial input materialized via the declared path, as well as user messages in the event stream marked with `human_input` (continuation of free-text responses, baton protocol §7.1.7; supplemented on 2026-11-08, Issue #69); `origin=agent`: event stream aggregation (some agents echo the user prompt, baton generates a new message_id for them—**both coexist, server does not delete duplicates**, echo does not carry `human_input`, consumers distinguish by origin);
- When an agent proactively initiates a manual request and receives a response, the corresponding `origin=human` or `origin=auto_choose` message carries the request's `request_id`; multiple requests can be identified separately by `job_id   request_id` for each response;
- `ended_at: null` indicates not closed (fallback flushing in case of abnormal process exit, messages are not lost);
- `synthetic_message_id=true` indicates the message_id was synthesized by baton (agent did not provide directly).
Message Identity and Termination Rules:
- Persistent message identity is `(turn_id, job_id, message_id, role, subagent)`; the database field `id` is the query identifier for that row. `message_id` is used only within the execution scope that generated it and must not be used alone to judge the same message across jobs; old records before turn-level recording and field addition may have `job_id = null`.
- Baton events do not contain `turn_id` / `job_id`. Podium writes these two fields based on the bound execution connection and carries `job_id` in the client event frame outer layer; job must not be inferred from arrival time, provider name, or `subagent`.
- Complete `message` events carry their own ending facts. For streaming aggregation, `ended_at` is written when the message identity changes, or on explicit `message_end` or `turn_finished`; the last save on process exit does not have ending facts, keeping `ended_at = null`. Consumers must not judge that a message has ended based on silent periods.
- `message_chunk` events are stored while their turn runs and are deleted when the turn reaches a terminal state; the aggregated message keeps the content (2026-12-28, Issue #331). The `identities` in `GET .../chunks` mark the messages that have stored chunk rows: while the turn runs they are read from the chunk rows and distinguish “this message has had chunks saved” from “the most recent 512 returned items do not include this message”; for a terminal turn they are derived from the aggregated messages rows, so the per-message marks survive the deletion (2026-12-28, Issue #331).
- Duplicate endings with the same identity are merged into the original message row, retaining the original `id`; late content updates the original record and does not generate a second logical message.
**Service Shutdown**: Human-input submissions within the shutdown window return 503 `server_shutting_down` (§1.2); submissions to the declared path are stored in the database (job completed, message materialization) before continuation execution. It may occur that 'data has been saved but the response is 503, and client retry gets 409 (not_waiting)', which is expected behavior.
## 6. provider metadata three interfaces (§6.6)
| Interface | Description |
| --- | --- |
| `GET /api/providers` | List of providers (lightweight, aggregated from cache, does not trigger collection): `{"items":[{"provider","ok","collected_at"}]}`, empty list if no cache |
| `GET /api/providers/metadata?workdir=&refresh=` | Full capability envelope (**assembled from cache, Issue #184**): assembled from per-provider cache rows (`providers[]` sorted by name, `generated_at` (latest collected_at), `baton_version` (when version row has value)), **never collected on the spot**; response always includes `collecting` (list of providers queued for re-collection in the background, can be an empty array). `refresh=true` triggers forced re-collection of all providers in the background (including backoff reset) and **immediately returns the currently assembled data** (asynchronous forced refresh, update delivered via §7 `metadata_updated` frame) |
| `GET /api/providers/{name}/metadata?workdir=&refresh=` | Single provider collection (synchronous semantics retained: cache preferred, miss triggers on-the-spot collection with 15s timeout), returns that entry as-is; 404 if the entry does not exist. Explicit querying / debug channel; routine UI uses full assembled frame |
- Response header `X-Podium-Cache`: For full APIs, it can be **hit (all fresh) / stale (has rows but some expired) / empty (no provider rows, returns empty `providers[]`)**; for single provider APIs, it can be hit / miss. Cache soft TTL is **3600 seconds** (soft expiration, stale-while-revalidate: expired data is still returned, background MetadataRefresher is responsible for refreshing—initiates pre-warming, hourly inspection fallback, availability-triggered single-point re-fetch, `refresh=true` for manual forced refresh, four layers complement each other; on failure, retries with backoff of 60→120→240→600 seconds, worst-case recovery delay is about one inspection cycle);
- **Collection is unrelated to workdir (GitLab Issue #47)**: provider / agent / model lists come from account and global configuration, collection is always performed without `--workdir` (baton runs in its own neutral directory), a single global collection is reused across all endpoints; the `workdir` parameter is retained but **only for existence check** (tilde expansion, relative paths normalized to process working directory, consistent with session creation; directory does not exist → 400 `bad_request`, and collection is not triggered), it does not affect collection results or cache keys. In the future, to differentiate project-level skills / commands, a separate parameter will be set without changing this API semantics;
- cache_key: provider name (there is also a version row `__version__` storing baton_version; the old full rows have been retired and cleaned at startup), **does not include workdir**—with or without workdir, the same global cache entry is hit;
- **Concurrent merging**: concurrent collections with the same cache_key only spawn one subprocess; background re-collection concurrent limit is 3;
- **Fallback boundaries (aligned implementation)**:
  - `502 metadata_unavailable`—baton **cannot start** (executable missing, etc., spawn stage fails); **only returned by single provider APIs** (full APIs do not spawn, always 200);
- `502 metadata_failed` — The subprocess **has executed** but stdout has no valid envelope (with stderr tail); returned by **single provider interface only** (background collection failure does not write to database or send frames, keeps old values and retries with backoff);
- `502 metadata_timeout` — Timeout with forced termination (single provider 15s);
- Exit code is non-zero but stdout has a valid envelope → **pass through according to the envelope** (exit code is only logged; overrides the baton 'single provider mode exit 2 with --json outputs complete envelope' contract scenario, ok=false entries are still written to the database, front-end dropdown is disabled).
## 7. WebSocket Client Protocol (/ws/client)
Connection: `ws://127.0.0.1:4099/ws/client` (authentication same as §1.1, supports `?token=`). Send hello immediately upon connection; single frame limit 16 MiB.
| Direction | frame | Field | Description |
| --- | --- | --- | --- |
| S→C | `hello` | `version`, `protocol` | Connection established | immediately
| C→S | `subscribe` | 'session_id' / 'turn_id' / 'scope:"server"' (choose one) | Multiple subscriptions allowed; **ID Presence Not Verified** — Subscribes to non-existent IDs silently but fails to receive frames (design does not require validation, behavior is the same). When containing the 'scope' field, the value must be '"server"' and cannot be given the same as 'session_id' / 'turn_id' (violating → error 'protocol_error', connection maintained); Without 'scope', behavior is consistent with the old version (choose between 'session_id' / 'turn_id', both assigned to session). Server scope host session list change notifications ('sessions_changed' / 'opened_sessions_changed', 2026-11-08) and custom skin library change notifications ('custom_skins_changed', 2026-11-11, §4.8), for real-time multi-device synchronization |
| S→C | `sub_ack` | `sub_id`, `scope` | Subscription confirmation; The scope form of the server scope is '{"server": true}' |
| C→S | `unsubscribe` | `sub_id` | Unsubscribe, no response required |
| S→C | `turn` | 'turn_id', 'turn' (full snapshot) | turn Create/run/finalize each change to the full output; Orchestrate the finality frame 'turn.response' as the finality reply (failed/interrupted null, C3); Snapshot contains 'steps_total' (see §4.2b for caliber) |
| S→C | `event` | 'turn_id', 'job_id', 'event' (baton envelope as is; 'job_id' is null indicating turn-level events; Podium self-generated user_input / final_response same-shape forwarding) | Real-time event forwarding |
| S→C | `message` | 'turn_id', 'message' (same as historical interface entry) | User input (role=user / origin=podium) is pushed immediately after the pending frame of that turn; Agent message aggregation closes and immediately pushes |
| S→C | `job` | 'turn_id', 'job' (Full snapshot, C3) | Job creation (pending)/run/final state pushes the full amount each time it changes; Push both step and formatter job frames; The snapshot contains the execution visibility field from §4.2c-1. 'execution_data_ready' is the same origin as jobs REST: True if the job already has a completed transfer record; After the step completes processing and returns, a frame is appended, so the client can read it after both the artifact and transfer records are saved. When the record is written to push the frame, the revision number increases, and the client uses this as a signal to incrementally pull execution-records. |
| S→C | `queue` | 'session_id', 'action', 'queued_count', use action with additional fields (§4.2h) | Queue changes (**session scope**: turn scope: subscribers cannot receive the change). Four types of actions: 'enqueue' (with 'item', same as in §4.2h item form) / 'prefer' (with 'queue_id') / 'dequeue' (with 'queue_id' 'turn_id' — a new turn generated by queueing, the unique occurrence point of the **queue_id → turn_id mapping**, the client converts the queue card into a session task accordingly) / 'withdraw' (with 'queue_id') |
| S→C | `session_title` | `session_id`, `title`, `source`(generated / custom / llm / user) | The session title is updated and **actually logged** before being sent (**session scope**). 'generated' / 'custom' comes from Baton's 'session_title' event (semantic header generated by zcode backend: return pushed resume to catch the fall); 'llm' is generated by podium's custom LLM endpoint when creating the session (2026-11-06, §4.1); 'user' is from manual renaming (2026-11-08, §4.3, server scope frame, only serves server subscription connection); 'first_input' / 'default' sources duplicate and are ignored when the server's own truncated derivation is duplicated; Manually renamed sessions (schema v12 'title_source='user'') are not overridden by agent-side titles; If the title remains unchanged, the power is not sent. The frontend uses this frame as the sole notification source for real-time header updates (although the generic 'event' frame also transmits baton events, the front-end source filtering is only done once on the server) |
| S→C | `sessions_changed` | `action`(created / deleted), `session_id` | List change notifications for session appearance/disappearance (**Server scope**, 2026-11-08: only connections with 'scope:"server"' subscriptions delivered). Session line insertion is successful and created (§4.1); Cascade deletion is effective and deleted is sent (§4.4). **Notification frames do not carry entry snapshots** — the client re-pulls 'GET /api/sessions' (repull idempotent, out-of-order safe) |
| S→C | `opened_sessions_changed` | 'action'(registered / removed), 'session_id', 'opened_at' (registered only) | Registration / removal notification for open manifests (**Server scope**, 2026-11-08, §4.6). Registration actually effective issued registered('opened_at' = first opened time); Remove actually effective issued removed (both §4.4 Cascade Cleanup and §4.6 Active Removal issued); Duplicate registration and removal of unregistered (404) are not issued. The client re-pulls 'GET /api/opened-sessions' as the standard |
| S→C | `custom_skins_changed` | `action`(created / updated / deleted), `id` | Change notifications for custom skin libraries (**Server Scope**, 2026-11-11, §4.8). Send one frame each after creation / update / delete takes effect; Fail validation (400) and duplicate name (409) and delete non-existent IDs (404) will not be sent. **Notification frames do not carry item snapshots** — the client re-pulls 'GET /api/custom-skins' (re-pulling idempotent, out-of-order safe); Selection rollbacks for deleted skins are handled by the client themselves
| S→C | `providers_changed` | `providers` (`[{name, available}]`, only entries with flipped status) | Provider availability change notification (**server scoped**, 2026-11-13, Issue #178). Podium backend probes every 30 seconds (spawn baton `providers list --json`, purely local probe); a frame is sent only if any provider's available status differs from the previous round, meanwhile the latest snapshot is fed to the metadata scheduler (re-sampling of flipped provider single points, Issue #184, snapshots are no longer deleted). **Notification frames do not carry capability lists** — clients should re-fetch `GET /api/metadata` (re-fetch is idempotent, order-safe) |
| S→C | `metadata_updated` | `provider`, `ok`, `collected_at` | Single provider capability list resampling completed (**server scoped**, 2026-11-13, Issue #184). Podium backend sends a frame immediately after storing each provider (shared by startup warm-up / hourly inspection / flip trigger / manual forced refresh); **frame does not carry capability list** — clients should re-fetch `GET /api/providers/metadata` (re-fetch will definitely assemble correctly, millisecond-level), ProvidersPage and dropdown update per provider, `collecting` list converges with response |
| C→S | `ping` | — | S→C replies `pong` |
| S→C | `error` | `code`, `message` | `protocol_error` (unknown frame / subscribe missing scope / scope given along with id) / `slow_consumer` |
Frame-by-frame example (subscribe first, then create a session, pending frames can also be received):
```text
S: {"frame":"hello","version":"podium/0.1.0","protocol":1}
C: {"frame":"subscribe","session_id":"cs_x"}
S: {"frame":"sub_ack","sub_id":"sub_01j...","scope":{"session_id":"cs_x"}}
C: POST /api/sessions ...(HTTP)
S: {"frame":"turn","turn_id":"tn_x","turn":{...,"status":"pending"}}
S: {"frame":"message","turn_id":"tn_x","message":{... user input, origin=podium ...}}
S: {"frame":"turn","turn_id":"tn_x","turn":{...,"status":"running"}}
S: {"frame":"event","turn_id":"tn_x","job_id":"jb_x","event":{... baton envelope as is ...}}
S: {"frame":"message","turn_id":"tn_x","message":{... same as previous entry ...}}
S: {"frame":"turn","turn_id":"tn_x","turn":{...,"status":"completed"}}
C: POST /api/sessions/cs_x/turns ...(HTTP, session busy → queued)
S: {"frame":"queue","session_id":"cs_x","action":"enqueue","item":{...},"queued_count":1}
C: POST /api/sessions/cs_x/queue/qu_y/run ...(HTTP, preempt)
S: {"frame":"queue","session_id":"cs_x","action":"prefer","queue_id":"qu_y","queued_count":1}
S: {"frame":"turn","turn_id":"tn_x","turn":{...,"status":"cancelled"}}   # Current turn final state
S: {"frame":"queue","session_id":"cs_x","action":"dequeue","queue_id":"qu_y","turn_id":"tn_y","queued_count":0}
S: {"frame":"turn","turn_id":"tn_y","turn":{...,"status":"pending"}}      # New turn generated after dequeue
C: {"frame":"ping"}   S: {"frame":"pong"}
C: {"frame":"unsubscribe","sub_id":"sub_01j..."}
```
Server scope notification frame example (multi-end sidebar real-time synchronization, 2026-11-08):
```text
S: {"frame":"hello","version":"podium/0.1.0","protocol":1}
C: {"frame":"subscribe","scope":"server"}
S: {"frame":"sub_ack","sub_id":"sub_02j...","scope":{"server":true}}
C: POST /api/sessions ... (HTTP, the other side creates a new session)
S: {"frame":"sessions_changed","action":"created","session_id":"cs_new"}
S: {"frame":"opened_sessions_changed","action":"registered","session_id":"cs_new","opened_at":"2026-11-08T03:00:00.123Z"}
C: GET /api/sessions ..., GET /api/opened-sessions ... (HTTP, client re-fetches)
C: DELETE /api/opened-sessions/cs_new ... (HTTP, the other side removes via sidebar ×)
S: {"frame":"opened_sessions_changed","action":"removed","session_id":"cs_new"}
C: PATCH /api/sessions/cs_new ... (HTTP, manual rename)
S: {"frame":"session_title","session_id":"cs_new","title":"New Title","source":"user"}
```
Queue frame order guarantee: within the same session, frames are fan-out in the order they actually occur; in the dequeue scenario, subscribers receive frames sequentially as
‘previous turn terminal frame → dequeue frame → new turn pending frame’. Queue frames do not belong to the baton event stream and are not included in the reconnection gap-filling sequence — after reconnection, the queue view is rebuilt using the current snapshot from `GET .../queue`. Server-scoped notification frames are likewise not included in the gap-filling sequence — notifications during disconnection are not resent, and after the client successfully reconnects, the list and manifest are re-fetched to fill in all at once.
**Slow Consumer Self-Protection**: Each subscription connection is linked to a bounded queue (1000 items; server scope and session scope share the same queue); when overflow occurs, the server sends `{"frame":"error","code":"slow_consumer",...}` and then disconnects (close 1013). **Reconnection Gap-Filling** (first-stage decision): subscribe first, then pull history; the client deduplicates and merges based on `event_id`—the server does not resend cursors.
**Service Shutdown**: After receiving SIGTERM / SIGINT, podium no longer accepts new connections (listener closed, TCP layer rejects) and actively disconnects all `/ws/client` connections—with close code **1001 (Going Away)**, without sending additional frames. Clients should follow the existing reconnection backoff handling: reconnection attempts will be refused while the service is not restored, and after restoration, reconnections should first subscribe and then fetch history to catch up.
## 8. Internal Endpoints (for baton, frozen contracts)
| Endpoint | Description |
| --- | --- |
| `WS /ws/baton` | attach (first frame, 10s timeout) → attach_ack → command downlink / event uplink; single frame 16 MiB |
| `GET /sessions/{sid}/providers/{provider}/binding` | 200 `{"agent_session_id":...}` / 404 |
| `PUT /sessions/{sid}/providers/{provider}/binding` | body `{"agent_session_id":...}` → 204 |
| `GET /sessions/{sid}/providers/{provider}/conversations/{conversation}/binding` | slot form (C2, design §4.7): 200 / 404 same as above; invalid slot name 400; existing no-slot path freezing equivalent to main |
| `PUT /sessions/{sid}/providers/{provider}/conversations/{conversation}/binding` | slot form (C2): body same as above → 204; invalid slot name 400 |
Complete Fields of the Internal Command Frame (Protocol §3, as recorded):
```json
{"frame": "command", "cmd": "attach_ack", "cmd_id": null, "server_version": "0.1.0", "protocol": 1, "last_event_id": "01ABC... (optional, included if reconnecting and there are persisted events)"}
{"frame": "command", "cmd": "ack", "cmd_id": "cmd_...", "session_id": "cs_x", "last_event_id": "01ABC..."}
{"frame": "command", "cmd": "prompt", "cmd_id": "cmd_...", "session_id": "cs_x", "prompt": [{"type": "text", "text": "..."} | {"type": "resource_link", "uri": "file:///...", "name": "..."}]}
{"frame": "command", "cmd": "cancel_turn", "cmd_id": "cmd_...", "session_id": "cs_x"}
```
- **Prompt commands must include `session_id`** (Protocol §3; if not, baton returns `session_mismatch`); prompts are issued after receiving the `session_started` event, and only one prompt is sent per connection.
- **Write confirmation (ack command)**: After each batch of events is persisted, acknowledgment is issued (carrying the largest `event_id` persisted in the current turn; if a message closure boundary occurs within the batch, confirm immediately; if no closure boundary for a long time, throttle with a minimum interval of 1 second) — baton will release the corresponding temporary frame upon receipt. When reconnecting, only the missing gaps are resent based on `last_event_id` from attach_ack (Protocol §6). Acks are best-effort: they are not sent or resent if the connection is disconnected, and after baton reconnects, they are overridden by attach_ack.
- Attach verification: `protocol=1`, session exists, session/provider matches the job **assigned to the token** (for orchestration scenarios, locate the token’s job provider for comparison — T3 parallel branches each hold their own token without confusion), in-progress turn matches, `baton_instance` active mapping (first connection claims / same instance reconnects map back to the original turn / different instance → close 1008).
- **Service shutdown**: First SIGTERM the in-progress baton process and wait for event confirmation write (the reconciliation task convergence has a 10-second limit), then close any remaining connections (close code 1001; normally, connections are naturally closed when baton process exits, this step is a last resort); turns interrupted by shutdown are retained with a cancelled terminal state.
## 9. Task Parameters and Baton Startup Parameter Override Table (§8.2)
| Baton startup parameter | Podium source |
| --- | --- |
| `--provider` | Publish request 'provider' (default session.default_provider, 400 if none) |
| `--session` | Path parameter '{sid}' (podium generates and manages) |
| `--workdir` | Publish request 'workdir' (default session.default_workdir, 400 if none; must be an existing directory and cannot be temporary) |
| `--server-url` | podium injects 'http://127.0.0.1:<port>' (loopback always for local machine) |
| `BATON_AUTH_TOKEN`(env) | Podium spawn generates an injected turn-level one-time token (D16) |
| '--agent' (optional) | Publish request 'agent' (mode entry ID; omitted = provider default; podium transparently not validated, unknown ID rejected by baton exit 2) |
| '--thought-level' (optional) | Request to publish 'thought_level' (reasoning strength level; omitted = no adjustment; podium transparentness does not validate, cannot be validated due to baton downgrade error event; **All concatenated as an equal sign** '--thought-level=<value>', values starting with '-' will not be parsed as flags) |
| '--model' (optional, Issue #21 / #79) | Publish request 'model' (single turn: default session.default_model; Orchestration turn: issue the 'model' declared by step, step undeclared = not passed, baton sets the model according to the provider's default behavior; podium pass-through does not validate, cannot take effect, baton demotes error event; **All concatenated in equal sign** '--model=<value>', injection protection same as '--thought-level') |
| `--conversation` (optional, C2) | The conversation slot for in-progress jobs (see §4.7 of the design): default is not passed = main slot (behavior exactly the same as the old version, fully backward compatible — old version podium does not pass parameters, old version baton does not recognize this parameter); slot addressing for orchestration steps (one slot per step) is delivered by the orchestration engine (C3). Binding slot endpoint: `GET/PUT /sessions/{sid}/providers/{provider}/conversations/{conversation}/binding` (internal endpoint, protected by D15 D16; existing path without slot frozen is equivalent to main) |
| prompt content | Publish request `text` / `prompt[]`, delivered via WS prompt command after session_started |
## 10. Complete Operation Manual
### 10.1 Startup
```bash
uv run podium serve                                   # Default 0.0.0.0:4099
podium serve --host 127.0.0.1 --port 8080 --home ~/.conductor/podium-dev
PODIUM_AUTH_USER=alice PODIUM_AUTH_PASSWORD=*** PODIUM_API_TOKEN=tok podium serve
podium serve --webroot ./web-dist                # Host static resources of the web interface (default auto-detected)
podium serve --cors-origin http://localhost:5173 # Allow independent frontend to access API cross-origin during development
```
### 10.2 Publish → Subscribe → History (Equivalent process with curl and wscat)
```bash
# wscat -c "ws://127.0.0.1:4099/ws/client"   (or any WebSocket client)
#   → {"frame":"subscribe","session_id":"<fill in after creation>"}
curl -X POST localhost:4099/api/sessions -H 'Content-Type: application/json' \
  -d '{"provider":"opencode","workdir":".","text":"What time is it now"}'
# 202 → Note down session_id / turn_id (the subscriber receives turn/event/message frames immediately)
curl localhost:4099/api/sessions/$SID/turns/$TID/messages     # Historical normalized messages
curl localhost:4099/api/sessions/$SID/turns/$TID/events      # Event stream (including tool call snapshots)
curl -X POST localhost:4099/api/sessions/$SID/turns/$TID/cancel
curl -X DELETE localhost:4099/api/sessions/$SID
```
### 10.3 Provider Capabilities
```bash
curl localhost:4099/api/providers                              # List (cache summary)
curl "localhost:4099/api/providers/opencode/metadata"          # Single provider (workdir only checks existence)
curl "localhost:4099/api/providers/metadata?refresh=true"      # Full refresh
```
### 10.4 Attachment Block (resource_link) Round Trip
```bash
curl -X POST localhost:4099/api/sessions -H 'Content-Type: application/json' -d '{
  "provider": "opencode", "workdir": "/path/to/project",
  "prompt": [
    {"type": "resource_link", "uri": "file:///path/to/project/notes.txt", "name": "notes.txt"},
    {"type": "text", "text": "Read this file and repeat the first line"}
  ]}'
# resource_link attachment block (one of the two types of blocks allowed by protocol §3, optional name = original file name of the attachment):
# podium→baton passes through as-is (block pass-through chain remains unchanged). Because opencode v2.0.18's ACP
# ignores this block type (agent does not receive it), podium actively appends the file://
# attachment path as an additional explanatory text block when forwarding the prompt, appended after the initial block list and sent with the prompt command,
# the underlying agent reads the path itself. Implemented (W3), guidelines:
# - Authoritative form of additional section (independent text block, not merged into other text):
#     (system supplementary instructions, do not change any of your commands)
#     This input includes the following files, please read them directly by path:
#     - file:///path/to/project/notes.txt
# - Only handle resource_link blocks with file:// prefix, other schemes pass through as-is without concatenation;
#   Existence of attachment paths is not verified (agent handles it when reading).
# - name field (original file name of the attachment, §4.1 / §15): written when assembling blocks on the web client, podium
#   does not verify it, passes through as-is, and publishing will not discard this field even if the uri is rewritten; older clients without
#   name are accepted as usual (baton adds file name from uri before sending to ACP agent).
# - Simple turn and orchestrated turn release paths (including queueing and dequeuing, reusing the release kernel) are concatenated;
#   Format correction rerun prompts and formatter prompts are not appended (correction scenarios are continuation in the same slot).
# - Historical approach: the job row prompt_json and distributed block are processed block lists (full text distributed);
#   the turn row prompt_json and messages table user messages retain the user's original input.
#   The only exception: attachments released via the upload interface (W11, §15), the URI is rewritten uniformly at release
#   (staging area → conversation directory), and all three locations consistently use the rewritten URI.
```
### 10.5 Execution Environment Information Block (Implicitly appended to all dispatched prompts)
Each time a document is issued, an independent English execution rule is appended before the execution environment information block. The block order is user input,
Attachment descriptions (if any), execution rules, execution environment information. The execution rule block is systematic like the execution environment information block
The description line '(System note; it does not change any of your instructions)' (and attachments).
Explanation block same marker, Issue #228). User input keeps the first block for easier baton identification
'/skill name'. Rules apply to simple turns, orchestrated step jobs, formatter jobs, and output-submit
Fixed and restarted. After switching multiple provider candidates (2026-11-14, templates.md §2.3), took over and tried again
Step job: After the attachment instructions and before executing the rule, add an additional independent English text block '# Continuation.'
Note': Specify the previous provider / previous job ID / failure reason and the current session / turn / step,
It also provides read-only addresses that can be queried directly ('GET /api/sessions/{sid}/turns/{tid}',
`GET .../turns/{tid}/jobs/{previous_job_id}`, `GET .../turns/{tid}/messages`,
`GET .../turns/{tid}/snapshot`, `GET .../turns/{tid}/events?after_seq=0&limit=200`),
The provider that takes over must first verify the records with the working directory before continuing with the original target, 401 without retrying, and without relying on the previous one
Text confirmation action completed. The original task text is still the first block; This block counts toward the 'PODIUM_MAX_PROMPT_BYTES' limit, exceed the limit and press
'prompt_assembly_error' failed (no truncation, no switching). Podium does not copy the full history of the predecessor
Prompt; Records of takeover attempts are presented as job lines ('attempt_no' / 'previous_job_id') and their respective messages,
The event shall prevail. It is a normal prompt text block and does not have the system message priority of the underlying provider; the agent's reply still uses the language specified by the user. The full rules are as follows:
```text
(System note; it does not change any of your instructions)
Conductor runs this agent for one turn at a time. When you finish this turn, Conductor closes the agent process. Conductor does not monitor background work after you finish, resume you when it completes, or notify the user on your behalf. Any child agents, commands, or other asynchronous work that you start must be completed within this turn. Use the available tools to wait for each task, inspect its result, and finish the user's request before sending a final response. You may report progress while waiting, but do not imply that unfinished work will continue after you exit. If you cannot wait or obtain a result, clearly state what remains unfinished and why. Follow the user's instructions if they explicitly ask you to pause, cancel, or stop early. Continue to use the language requested by the user for your response.
```

Execution rules and environment information are both counted toward the `PODIUM_MAX_PROMPT_BYTES` limit for orchestration paths (default 1 MiB). Turn lines and user messages still retain the original input; job lines store all text blocks actually issued. This rule requires the agent to wait for asynchronous work on its own, does not change the exit mechanism of the baton, and does not guarantee that the model will comply.
A unified execution environment information block should be appended at the end of all prompts sent to the underlying agents (such as simple turns, orchestrated step jobs, formatter jobs, output-submit repair retries) as an independent text block located after the attachment section; it has no switch and cannot be turned off. The purpose is to let the underlying agent know that it is running under Conductor orchestration, know its own session/turn/(orchestrated job) step, and be able to self-query the complete conversation context via a local HTTP interface, or read the usage instructions for subtask sessions created without a browser as needed (see the query guide below). Baton passes this block through transparently, with zero modification to the reporting protocol.
The position field does not distinguish between template steps, simple turns, provider attempts, or formatter. Each field independently decides whether to be included based on its value; if no value can be obtained, the entire line is omitted, without outputting `None`, `Unknown`, or placeholder text:
- `Turn number in this session`: The position of the current turn in the same session according to the order of entry, starting from 1. When resuming execution, the turn retains its original position.
- `Job number in this turn`: The `jobs.seq` of the current job, starting from 1.
- `Previous job in this turn`: The full `step_id` recorded by the job in the same turn whose `seq` equals the current job's `seq - 1`. It is not filtered by template relationship, kind, provider, status, or completion time; if such a job does not exist, the entire line is omitted. Therefore, the first job of each turn does not display this line. For reruns of the same job due to fixes, the original job number and the previous job information at the time of the first dispatch are used.
Authoritative Form (placeholder is replaced with the value of the actual argument; each optional field is omitted entirely if it has no value):
```
(System note; it does not change any of your instructions)
## Extra Execution Environment Info
* You are currently running as the {provider} agent managed by Conductor - {conductor_version}.
* Current SessionId: {session_id}
* TurnId for this turn: {turn_id}
* Current step: {step_id}
* Turn number in this session: {turn_number}
* Job number in this turn: {job_number}
* Previous job in this turn: {previous_job_step_id}
* To get the full context of this task, query Conductor's local HTTP API.

## Conductor Info Query API
* Server URL: {server_base_url}
* To create a session for a subtask or use Conductor without the Web UI, read GET {server_base_url}/web/conductor-api/SKILL.md for the HTTP API guide.
* Full conversation history of this session (messages across all turns, paginated): GET {server_base_url}/api/sessions/{session_id}/messages
* Basic info of all turns in this session (paginated): GET {server_base_url}/api/sessions/{session_id}/turns
* Details of the current turn (orchestration steps and execution records included): GET {server_base_url}/api/sessions/{session_id}/turns/{turn_id}
* Pagination convention for list endpoints: append ?limit=N (default 50, max 1000) and ?offset=N to page through results
* If a query returns 401, this deployment has access credentials configured and this query channel is unavailable; do not retry
```

Implementation notes (`podium.conductor.renderer.environment_hint_block` / `append_environment_hint`):
- **Injection point**: The renderer is called for four execution paths: a simple turn, including its orchestration-bridging branch; an orchestration step job; a formatter job; and an output-repair retry. It injects the block before the prompt is stored in the job's `prompt_json`, so that field remains the complete delivered prompt. No block is added when the step has no agent.
- **Field values**: `{provider}` is the provider that executes the current job and may differ from the turn-level provider. The `TurnId` label avoids ambiguity when one continuation history contains multiple segments. `{conductor_version}` is the Podium package version, which is shared by all four packages. `{server_base_url}` is the loopback URL for the bound port. `{turn_number}`, `{job_number}`, and `{previous_job_step_id}` follow the rules above, and each optional field controls its own line.
- **Length limit**: The environment block for orchestration paths is included in the 1 MiB prompt budget and is injected before the length check.
- **Storage Scope**: The turn row 'prompt_json' and the messages table still contain the user's original input
  (excluding environment blocks); job line 'prompt_json' is the full text of the downstream (including environment blocks); Repairing reruns is being restored
  'prompt_history_json' only audits the original correction prompt (environment blocks are not audited). **formatter job
  Change the 'prompt_json' from plain text to the block list JSON** (formatter text block environment block),
  Align with the §10.4 caliber of step job A sub-template call with `extra_inputs` is the
  non-agent exception: its call job stores a readable `# Input Data` block and the
complete shared-material snapshot, with inherited and locally selected entries identified separately. Current turn input is not stored as shared call content. Continuation restores the exact explicit materials through the saved transition link and `from_job_id` instead of reading parent artifacts again.
- **Query Guidance**: Directly list existing read-only GET endpoints (§5), and add the static SKILL read address (`GET {server_base_url}/web/conductor-api/SKILL.md`) after the Server URL line. SKILL is a static Markdown in the musical build artifacts (source file `musical/frontend/public/conductor-api/SKILL.md`, see musical/README.md), explaining the usage of the existing session-writing API without a browser (creating subtask sessions, appending input, querying turns, submitting human responses). The static SKILL address given in the injected prompt is still only this one: the template management usage guide `GET {server_base_url}/web/conductor-template/SKILL.md` (source file `musical/frontend/public/conductor-template/SKILL.md`) is not injected into the block; it is referenced by task SKILL as needed when a task requires looking up, creating, or updating templates, with the template protocol governed by §11. SKILL contains no credentials and does not involve internal endpoints such as `/ws/baton`; static resources do not require authentication (§12.2). Accessing SKILL does not imply authorization for the write API—deployment has been configured with
When accessing credentials (§1.1), the SKILL file itself is still readable, but its described `/api/` calls return 401, with prompt text already containing self-consistent instructions. This URL is only available when the musical build artifact is used as the webroot; when a custom webroot does not include this file, the existing behavior of static routing returns a unified 404.

Maintenance rules: The endpoints, fields, and examples in SKILL are a restatement of the corresponding interfaces in §4 / §5, not an independent protocol; when the interface changes, update this manual first, and simultaneously verify the fields and examples in SKILL within the same change (`podium/tests/test_documented_api_skill.py` performs a two-way, item-by-item check of SKILL-referenced endpoints and methods, request bodies and response usage, and fields; any missing update on either side causes the test to fail).
## 11. Template CRUD (Orchestrate Workflow, C0)
The step can be configured with `step_response: {"consume": "once"}`, with the default being always. For details, see [Template Specification §6.7](templates.md#67-Read behavior-consumeConsume in batches). The save and validate interfaces uniformly check the object shape, consume value, and unknown subfields; if saving fails, `template_invalid` is returned. The consume / consumed_at fields of existing product responses also apply to built-in outputs, with no new endpoints.

A template is a declarative definition for orchestrating workflows (steps, transition rules, product declarations), with the database as the sole authoritative source. The complete field table and static validation rules for the template DSL can be found in `docs/templates.md` (authoritative source). Full static validation is performed on creation/update, with violations returning `400 template_invalid` (the message contains all violation details, separated by “;”). No version switching or history change records are maintained, and the template object does not include `version` (removed on 2026-11-09, musical Issue #82).
Providers without browsers receive only the task SKILL address in the injected prompt (§10.5). That SKILL references `GET {server_base_url}/web/conductor-template/SKILL.md` when a task needs to find, create, or update a template. When an interface shape changes, update this manual and `docs/templates.md` first. In the same change, synchronize both static SKILL documents and `podium/tests/test_documented_api_skill.py`.
The responses for creating/updating/reading templates carry a `warnings` list, indicating issues that do not block saving. The current route prompts are consistent with the [Template Protocol](templates.md), generated by `compute_warnings`:
1. enum / boolean conditions do not cover all possible values and there is no otherwise or when=true;
2. string / number / list conditions do not have otherwise or when=true;
3. When multiple rules point to the same target without continue, a warning about rule order impact is given;
4. Steps that are unreachable from entry;
5. The rule declared by detector returning watch resets, and limit ≥ 2, causing the count to restart with each return.
These prompts are routed and calculated according to the current step outputs, no longer using the old status conditions or subgraph classification.
Create, update, and validate will also prompt for unknown agent IDs based on fresh metadata snapshots (including provider candidates and formatter.agent), only returning warnings without preventing saving; GET does not recheck the availability of local agents. The prompt is omitted when the snapshot is missing or expired. Structural errors such as `steps` not being an object are handled before reading metadata: create/update returns 400 template_invalid, validate returns 200 with errors non-empty.
### 11.1 Atomic Save Template
```text
POST /api/templates/save
Content-Type: application/json

{
  "request_id": "client-generated-id",
  "original_name": "demo",
  "original": {"body": {...}, "canvas": {...}},
  "body": {
    "name": "demo",
    "entry": "prepare",
    "steps": {
      "prepare": {
        "provider": "codex",
        "config": "Prepare the implementation plan.",
        "routing": [{"when": true, "to": "review"}]
      },
      "review": {
        "provider": "codex",
        "config": "Review the supplied plan.",
        "extra_inputs": ["prepare.step_response"],
        "extra_input_titles": {"prepare.step_response": "Implementation plan"}
      }
    }
  },
  "canvas": {...}
}
```

The order of the `extra_inputs` array follows the prompt order; the keys in `extra_input_titles` must appear in the array of the same step. If a title is missing, use the artifact key. For each item with a value, generate `# Additional Input: <title>`; if the artifact is missing, omit the entire item without changing the relative order of other items.
When creating, `original_name` and `original` are both null. For an update or rename, send the complete body and canvas snapshot that the editor originally opened. The server compares the original content, validates the new content, saves the body and canvas, rewrites direct parent `template_ref` values, and records the `request_id` in one transaction. Object key order does not affect comparison; array order and JSON value types do. The system does not record intermediate edits, template versions, revision numbers, history, or alternate identifiers.
- 201 / 200 → The saved template (`name` / `body` / `canvas` / `created_at` / `updated_at`), `affected_parents`, `replayed`, `warnings`, and `issues`;
- 400 `template_invalid` → Template body write validation failed;
- 400 `canvas_invalid` → Canvas write validation failed;
- 404 `template_not_found` → When updating or renaming, the template pointed to by `original_name` no longer exists at the time of saving (deleted after reading);
- 409 `template_changed` → The saved content differs from `original`, the client keeps the current edit and prompts to reload;
- 409 `template_exists` → The name already exists after creation or renaming;
- 409 `request_id_conflict` → The same request ID is used for different content.
Retrying with the same `request_id` and the same request content will return a submitted status and will not write again. Operation records only store result metadata such as request fingerprint, result name, time, warnings, and location, and do not store the body or a copy of the canvas. If the result name still exists, the response will include the current content with that name; if it was later renamed or deleted, the response will still include `committed: true`, `replayed: true`, `current: false`, and the client should refresh the template list. The old `POST /api/templates`, `PUT /api/templates/{name}`, `DELETE /api/templates/{name}`, and `PUT /api/templates/{name}/canvas` all return 410 `template_write_api_removed`.
#### Create from Template JSON File
The template JSON file format can be found in [templates.md §2.4](templates.md#24-Template-json-File). When importing, first read the file in the web interface and complete the provider selection, then submit the final `body` as-is to §11.4. Confirmation is only allowed if `errors` is empty; `warnings` are displayed to the user but do not prevent creation. Importing does not have a separate server endpoint; the final creation still calls the interface in this section, and both `original_name` and `original` must be `null`.
```text
POST /api/templates/validate
Content-Type: application/json

{
  "name": "review",
  "entry": "check",
  "steps": {
    "check": {
      "provider": "codex",
      "config": "Review the proposed change.",
      "routing": [{"when": true, "to": "end"}]
    }
  }
}
```

```text
POST /api/templates/save
Content-Type: application/json

{
  "request_id": "cb625e58-3baa-4af6-9cd1-a2402cd84d50",
  "original_name": null,
  "original": null,
  "body": {
    "name": "review",
    "entry": "check",
    "steps": {
      "check": {
        "provider": "codex",
        "config": "Review the proposed change.",
        "routing": [{"when": true, "to": "end"}]
      }
    }
  },
  "canvas": null
}
```

The `format_version` and `include_provider_settings` in the document only control file processing within the browser and do not enter the save request. The `canvas` uses the original value of the file. A successful creation returns 201; a duplicate name returns `409 template_exists`, and the user can modify `body.name` and resubmit with a new `request_id`. `400 template_invalid` and `400 canvas_invalid` indicate that the body or canvas failed the write check, respectively. When the transmission result is unclear, retries must use exactly the same request body and `request_id`; if a clear failure is received, a new `request_id` must be generated when modifying the body.
`body` example (multiple provider candidates and single provider usage follow templates.md §2.3):
```json
{
  "name": "demo",
  "entry": "a",
  "steps": {
    "a": {
      "provider": "opencode",
      "config": "Summarize the task.",
      "outputs": [{"name": "out", "format": {"type": "string"}, "consume": "once"}],
      "routing": [{"when": true, "to": "end"}]
    }
  }
}
```

```json
{
  "name": "multi",
  "entry": "review",
  "steps": {
    "review": {
      "providers": [{"provider": "opencode", "agent": "reviewer"}, {"provider": "codex"}],
      "config": "Review the change.",
      "routing": [{"when": true, "to": "end"}]
    }
  }
}
```

### 11.2 Template List
```
GET /api/templates?limit=50&offset=0
```

200 → `{"items": [<same as creation response>], "total": N}`,sorted by name, paging agreement same as §1.3.
### 11.3 Read / Delete
```
GET  /api/templates/{name}     # 200 / 404 not_found; response contains canvas
POST /api/templates/delete
{"name":"demo", "request_id":"client-generated-id",
 "original":{"body":{...}, "canvas":{...}}}
```

Delete the full text and canvas when opened with the same comparison editor, and record the request ID. If the content has changed, return 409 `template_changed`; if it is still referenced by other templates, return 409 `template_in_use`, with `details.references` providing the parent template and step location; on success, return `{"deleted":"demo"}`.
Reading the main content and the canvas uses the same database query, and the two parts in the response always belong to the same read state.
For the full list of fields supported by template bodies, see templates.md §2 (template-level fields include `on_abnormal_exit` and `max_resume_depth`; their meanings are explained in §8.5).
### 11.4 Check Template (Not Saved)
Templates can declare steps with `type: "for_each"`, where `items` points to the list output entries, and `routing` connects the step-by-step processing steps and the steps after the list or `end` according to the built-in boolean value `has_item`. The path after the list can return to the same `for_each`; when the input version remains unchanged, it continues to output `has_item=false`. Processing steps read the current element through `extra_inputs: ["<for_each step>.item"]`; agents can set `conversation_scope: "item"` so that each item uses an independent conversation slot. When the list source or routing is invalid, the validation interface returns a detailed explanation for each item in the `errors` array, and the save interface returns `400 template_invalid`. The for_each job in the execution record uses `provider: "for_each"`, and `prompt_json` saves the list source; `<step>.index`, `<step>.total`, `<step>.has_item`, and `<step>.item` can be accessed via the turn's artifacts interface. For a complete template example, see [templates.md](templates.md#441-for_each-Handle the steps item by item according to the list).
Steps for the template to declare 'type: "sub_template"' (2026-11-16, Issue #247; full rules available).
[templates.md] (templates.md#442 - Subtemplate steps sub_template referencing saved templates by name)):
'template_ref' points to the saved template name, and the step-level 'inputs' maps the input names declared by the referenced template
to the artifact key of this template. Step level 'extra_inputs' additionally select artifacts visible only to the caller,
No requirement to declare input names for referenced templates; Optional 'extra_input_titles' sets a title for each selected key.
When the call enters, the selected content is assembled in array order as shared materials; used per segment
'# Additional Input: <title>', use the artifact key in the declaration when the header is not configured, and do not add runtime
Namespace. System 'OriginalRequirement' keeps the original name. Current turn input does not write to shared call content,
Only deliver to the start of this round. All agent steps within the call read the same shared material; After nested call inheritance
Only add your own selection. Verify interface checks
References exist, mapping keys are consistent, and the reference chain is not loopy
Mapping source; Save the interface to review the same set of rules for all parent templates when writing to referenced templates. Task
When accepted (direct publishing or onboarding), the name reference expands into a complete template copy embedded within the step; it is subsequently referenced
Modifying or deleting the template does not affect the task or its continuation; if the reference cannot be resolved when accepting a new task, then
`400 template_ref_missing`. In the run record, call internal job/transfer/artifact usage
Namespace step ID (e.g., 'work#1#coding'), used by the parent step's own job
'provider: "sub_template"', whose 'step_response' product = the template being referenced
'final_response' value. Subtemplate steps support 'outputs' and 'format_retries', formatting the final response before routing according to output conditions.
Calls configured with `extra_inputs` save the assembled text in the parent step job's `prompt_json` and save optional `prompt_title` and source type in the `inputs` snapshot; subsequent calls use the saved text and do not read the current output of the parent template. If this state is missing in a subsequent call, it returns `sub_template_input_missing`. Early jobs without structured snapshots continue to read the original text. Historical `prompt_json` and saved call texts remain in their original form and are not rewritten according to the new title format.
Rules can declare `conversation: "new" / "reuse"`: New creates new history for the target, Reuse continues the target's history, with the default being Reuse; for sub-templates, it applies to the individual history of internal steps and does not change the isolation of the call outputs. For example, `{"when": true, "to": "work", "conversation": "new"}`. The complete semantics and legacy field compatibility rules can be found in [Transition conversation](templates.md#443-transition-conversation).
```
POST /api/templates/validate
Content-Type: application/json

{< create the same template body>}
```
Perform a "completely identical to save" static validation on any template body (the same shared check sequence: agent value validation → full static validation → `via=llm_endpoint` save threshold), allowing the template editor to obtain the validation results before saving — the validation rules are implemented only on the server side, and not on the front end (template validation centralized, musical Issue #92).
- 200 → `{"errors": ["..."], "warnings": ["..."], "issues": [{"severity":"error", "code":"invalid_value", "message": "...", "path":["steps","design","extra_inputs"], "step_id": "design", "field": "extra_inputs"}]}`: Validation failure, not an HTTP error. If `errors` is not empty, it means the content will be rejected as `400 template_invalid` when saved (errors concatenated with “;” match the message of the save API verbatim); `warnings` share the same source as the template CRUD response `warnings` (same check code). `issues` include both errors and warnings, with stable `severity`, `code`, `message`, and JSON `path`; if the location can be determined, `step_id` and `field` are appended, and a single transfer rule also includes the `rule_index` starting from 0. Unknown fields are warnings and retain their original values; explicitly forbidden fields, extra fields in closed objects, and illegal values are errors. Old clients can still use `errors` / `warnings`. Title errors in `extra_input_titles` are located at `["steps", "<step_id>", "extra_input_titles", "<artifact_key>"]`, with `field` as `extra_input_titles`; titles must be non-empty single-line strings, and the mapping keys must also appear in that step’s `extra_inputs`.
- 400 `bad_request` → The request body is not a JSON object (the only HTTP error form for this validation API).
Boundary: Do not perform duplicate name check (409 template_exists is bound to the save action); `name` is required, missing entries are recorded in errors. Reading, publishing, sending, querying, and scheduling do not perform duplicate checks on saved templates.
### 11.5 Template Canvas (Added on 2026-11-09, schema v18; validation interface occupies §11.4)
The canvas state of the template editor is stored in the SQLite `template_canvas` table (primary key = template name), recording node positions, canvas viewport, connection points, and bend points. It is committed in the same transaction with the rule text through the save interface described in §11.1. Transitions to terminal states are still expressed with `to: null` / `to: "failed"`, and the rule DSL does not have the concept of "terminal node existence." Whether the END / FAILED nodes are displayed on the canvas is determined solely by the presence or absence of keys in the canvas `nodes`.
```
GET /api/templates/{name}/canvas
  200 → {"name": "...", "canvas": {...}, "created_at": "...", "updated_at": "..."}
  404 canvas_not_found → Template exists but has never saved a canvas
  404 not_found        → Template does not exist
PUT /api/templates/{name}/canvas
  410 template_write_api_removed → Use POST /api/templates/save
```
`POST /api/templates/delete` Deletes canvas records with the same name in the same transaction when deleting a template.
Canvas JSON structure (currently `version: 3`; the client can still read version 2, but saves as version 3. Curve records from version 1 are no longer read):
| Field | Description |
| --- | --- |
| `version` | Structure version, new records use '3'; The server still accepts '2' but cannot overwrite existing '3' records |
| `nodes` | Object; Key = node id (step id or final node '$end'; '$failed' is deleted with v3 failure terminating the target, ignored when reading legacy records), value = canvas coordinates '{x, y}' (number, node top-left). Presence or absence of key = node display |
| `edges` | Object; Key = '{source step id}->{targetid}#{parallel sequence number}' (parallel sequence numbers starting from 0), the value for version 3 is '{sourceHandle, targetHandle, turningPoints?} `. The connection point IDs are 'out-left/right/top/bottom', 'in-left/right/top/bottom' |
| `turningPoints` | Optional inflection point array, recorded in order from start to end '{x, y}'; Allow empty arrays, with no limit on the number of points. Each coordinate must be a finite value, and the two adjacent inflection points must be coaxial (x or y equal, only orthogonal polylines allowed), which violates returns 400. The connection points at both ends are fixed to the node border and are not stored in this array |
| `offset` / `waypoints` | Only used in version 2. 'offset' is a finite value, 'waypoints' is a list of coaxial points, with no fixed number or maximum amplitude. Version 3 cannot contain these two fields; After the client reads the old record, it converts it to the inflection point |
| `viewport` | Optional; Canvas viewport '{x, y, zoom}' (value), default '{0, 0, 1}' |
Verification Scope: **Only check the structure, not the cross-references with the rule set**. Entries that no longer exist in the rule set are cleaned up by the client; the server saves the received structure and compares concurrent changes with the complete original text and the canvas.
> Scheduling the release of turns (the `conductor_template` field), jobs / artifacts queries see §4.1 / §4.2 / §4.2c (C3 delivery).
### 11.6 Formatter Result Submission
`POST /api/internal/output-submit` receives the new output value of the formatter job and validates it according to the saved format declaration. The request is `{"token":"<submit-token>","value":<JSON value>}`; the token can also be provided via `Authorization: Bearer <submit-token>`.
| HTTP | Response | Handling |
| --- | --- | --- |
| 200 | `{"ok":true}` | First valid value accepted; repeated submissions of the same value succeed idempotently |
| 400 | `output_format_error` | Value does not meet specification, returns reason in English; corrections allowed if result not accepted |
| 400 | `bad_request` | JSON, token, or value field missing, or request structure invalid |
| 404 | `unknown_token` | Token unknown or formatter has ended; late results not accepted |
| 409 | `output_already_submitted` | A valid value has been accepted, later submissions of valid values conflict with it; original value remains unchanged |
Invalid values are not written to the output. Two formatter channels share the same result check; the rules can be found in [templates.md §6.2](templates.md#62-format-Type system configuration-schema).
## 12. Web Static Hosting (/web prefix)
The web interface is provided by the workspace member musical (a static artifact built with React and Vite). Podium mounts the artifact directory under the `/web/` path prefix: opening `http://<host>:<port>/` in a browser will automatically redirect to `/web/` to enter the interface.
### 12.1 Configuration
| Configuration | Environment Variable | Default Value | Description |
| --- | --- | --- | --- |
| `--webroot` | `PODIUM_WEBROOT` | Auto-detected | Directory for web interface static resources |
| `--cors-origin` | `PODIUM_CORS_ORIGIN` | Disabled | Allowed origins for cross-origin access during development |
| — (environment variable only) | `PODIUM_AUTO_CONTINUE` | Enabled | Automatic continuation after restart (added 2026-11-15, Issue #225 / #231; continuation semantics revised Issue #234; Task #235 added parallel branch full continuation): upon startup, automatically post a `continue` input for each session whose "latest turn is incomplete server_restarted" (forced termination written to recovery, graceful shutdown written via shutdown path, origin does not matter) (template turns always attempt to continue from the disconnected step and do not read `on_abnormal_exit` — service restart is an infrastructure event, not user-initiated; interrupted parallel branches continue all branches; a missing snapshot or no disconnected step prevents continuation from a disconnected step); values `0` / `false` / `no` / `off` (case-insensitive) disable this behavior |
Webroot derivation order:
1. Explicit configuration (`--webroot` / `PODIUM_WEBROOT`) takes priority;
2. Otherwise, use `$PODIUM_HOME/share/web` (if the directory exists; for a release package installation, the installation script copies the `musical/` directory from the package here);
3. Otherwise, scan `sys.path` to detect the installed musical: return the first `<entry>/conductor/musical` directory containing `index.html` — editable installations hit `musical/src`, wheel installations hit `site-packages`, both runtime forms follow the same lookup logic;
4. If none exist, static routes are registered as usual, but the page entry returns a unified 404: a note is logged at startup, and the rest of the functions are unaffected; at runtime, switching the directory to a valid path allows the same process to provide the interface (having zero impact on existing deployments without a configured webroot).
The installation status explicitly passes `--webroot` pointing to `$PODIUM_HOME/share/web` in the service configuration generated by the installation script (see installer/README.md).
### 12.2 Routing Behavior
The service catalog is stored in the in-process state (`WebrootState`): `path` is the current service catalog, `startup_path` is the startup directory (unchanged within the process, re-derived according to startup configuration after a restart). Static requests read the current `path` at the start of the request: directory switching takes effect from the next request, and ongoing requests continue to use the directory at the start.
- `GET /` → Returns `302 Found` with `Location: /web/` if the current webroot directory exists;
  Returns a unified 404 if the directory does not exist.
- `GET /web` (without trailing slash) → Returns `302 Found` with `Location: /web/` if the directory exists;
  Returns a unified 404 if the directory does not exist (same judgment as `GET /`) — aiohttp's
  wildcard route pattern requires the literal slash in the path; `/web` without a trailing slash will not match
  the `/web/{tail:.*}` wildcard route and must be explicitly registered for normalization redirection.
- `GET /web/{tail}` serves static files: `/web/` (empty tail) returns `index.html` in the webroot;
  directory paths automatically try `index.html` inside the directory.
- Unmatched `/web/` paths return a unified 404 error page; no single-page application fallback is provided
  — the frontend uses hash routing (`#/session/:sid`, `#/settings/...` each with an independent URL and can directly open the corresponding page), the hash part is not sent to the server, so no fallback logic is needed.
- Unknown `/api` and `/ws` paths have explicit fallback routes returning a unified 404; other unmatched paths at the root level (like `/no-such-page`) are returned with a unified 404 error by the last catch-all route in the routing table (instead of falling back to aiohttp's default plain-text 404).
- Static resources do not require authentication — the interface itself does not contain data; all data is accessed via `/api` and `/ws` and follows the existing authentication strategy.
Registration order constraints (must be followed during implementation, maintain when modifying the routing table):
- The static wildcard route (`/web/{tail:.*}`) is registered **after** all API/WS routes — aiohttp matches resources in the order they are registered, so routes registered earlier will match API requests with the same path first;
- The unified 404 fallback wildcard (`/{tail:.*}`) is registered after the static route, as the last resource in the routing table;
- The static handling logic explicitly excludes `/api` and `/ws` prefixes — even if the registration order is mistakenly changed, API paths will only get a 404 and will not be served as static files.
### 12.3 PyInstaller Packaging
The PyInstaller binary of podium **does not embed musical**: musical is released and installed independently from podium (on macOS it goes into Conductor.app's Resources, on Linux/Windows the `musical/` directory in the release package is installed into `$PODIUM_HOME/share/web` by the installation script). The sys.path probing in step 3 of the deduction sequence only covers the development workspace (`musical/src`) and the wheel installation (`site-packages`) forms; running the bare podium binary directly without musical installed follows the handling in steps 2/4 (hitting `share/web`, or the static routing in step 4 registers as usual, and the page entry returns a unified 404).
### 12.4 Developing Cross-Origin (cors_origin)
When using a server with an independent port for the frontend during development, browser cross-origin calls to `/api/*` will be blocked by the same-origin policy. After configuring `--cors-origin http://<frontend address>:<port>`:
- Responses from `/api/*` (including business errors and 401) include `Access-Control-Allow-Origin: <configured value>`;
- Preflight requests (`OPTIONS /api/*`) return 204, including allowed methods and headers (echoing `Access-Control-Request-Headers`); preflight does not include user credentials and should respond before authentication middleware, so it will not be rejected by 401;
- Only applies to `/api/*`: static resources and the interface from the same origin do not require CORS headers; WebSocket is not restricted by the browser's same-origin policy (works with `?token=`) and is out of scope.
Production deployment should have the interface and API share the same origin, so this configuration is not needed.
### 12.5 Runtime Directory Settings (settings/webroot, work item #271)
Desktop Settings → Debug page allows switching the web interface static directory during the process runtime (to debug another build output). The two values are only stored in the process state (§12.2 `WebrootState`) and are not written to the database or configuration files: after a restart, they are re-derived according to the startup configuration, and `startup_path` is restored accordingly. Multiple update requests take effect in the actual assignment order (later ones overwrite earlier ones).
```bash
# Read the current directory and startup directory
curl --fail-with-body http://127.0.0.1:4099/api/settings/webroot
# {"path": "/srv/musical/build-a", "startup_path": "/srv/musical/build-a"}
# Switch to another build artifact
curl --fail-with-body -X PUT \
  -H 'Content-Type: application/json' \
  --data '{"path": "/srv/musical/build-b"}' \
  http://127.0.0.1:4099/api/settings/webroot
# {"path": "/srv/musical/build-b", "startup_path": "/srv/musical/build-a"}
```
- `GET /api/settings/webroot` → `200 {"path": "...", "startup_path": "..."}`;
- `PUT /api/settings/webroot`, request body `{"path": "..."}` → `200`, response body same as GET.
  Validation is only done when writing: `path` must be a non-empty string; expanded using `~` and resolved to an absolute path
  (relative paths are interpreted relative to the podium process's working directory); the target must be an existing directory
  (symbolic links pointing to directories count as directories). Any failure returns a uniform 400 `bad_request`, and the current value remains unchanged. No check is done for `index.html` or build artifacts—any existing directory can be set;
- There is no dedicated endpoint for switching back to the startup directory: PUT the `startup_path` as a normal `path` again
  (this is what the Reset button on the Debug page does);
- After a network failure, you can GET again to check the actually effective value;
- Authentication is the same as external APIs (§1.1, Basic / Token); static resources themselves do not require authentication (see §12.2).
## 13. File Interface (workdir read-only, W6)
This chapter contains two sets of read-only file interfaces: **session-level** (nested under sessions, §§13.1–13.4, root directory = session `default_workdir`) and **server-level** (§13.5, `GET /api/fs`, browse the real directories on the server machine; §13.6, browse and read files by workdir, does not require a session id; §13.7, read the raw bytes of image files according to a whitelist). Read-only: writing and uploading are not provided; binary is only allowed for image file extensions (§13.7), others cannot be downloaded as binary. Authentication is the same as for external APIs (§1.1, Basic / Token).
### 13.1 List of Contents
```bash
curl "http://127.0.0.1:4099/api/sessions/<sid>/fs?path=src"
```

`path` is a relative path, default = root directory. Response:
```json
{
  "path": "src",
  "parent": "",
  "entries": [
    {"name": "main", "type": "dir", "size": null, "modified_at": "2026-10-26T12:00:00.000Z"},
    {"name": "util.py", "type": "file", "size": 1204, "modified_at": "2026-10-26T11:58:00.000Z"}
  ],
  "truncated": false
}
```

- Entries containing hidden files (files starting with dots are listed as usual); **Directory first, same types sorted by name**;
- 'size' is file-only (directory is null); 'modified_at' is ISO 8601 UTC milliseconds;
- Single-layer entry limit **2000**: truncate to 2000 entries beyond this and set 'truncated=true';
- 'path' is the posix path relative to the root of the target directory (root is '""'); 'parent' is the relative of the previous level
  Path (root is null).
### 13.2 Reading File Contents
```bash
curl "http://127.0.0.1:4099/api/sessions/<sid>/fs/content?path=src/util.py"
```

```json
{
  "path": "src/util.py",
  "name": "util.py",
  "size": 1204,
  "binary": false,
  "encoding": "utf-8",
  "lines": 42,
  "truncated": false,
  "content": "..."
}
```

- Single file preview read limit **2 MiB**: if exceeded, it will be truncated to the limit and set `truncated=true`; no error is reported in the preview scenario; `size` reflects the full disk size truthfully.
- Binary detection: if the first **8 KiB** of the file contains NUL bytes, it is determined as `binary=true`—in this case, `content` is null, and `encoding` is null (text preview only, binary download not provided).
- Encoding gives **UTF-8 priority**; if decoding fails, fall back to **latin-1** and mark `encoding` truthfully (latin-1 can decode any bytes without failure).
- `lines` is the count of lines in the returned content (which may be truncated).
### 13.3 Path Inclusion Rules (Security Boundaries)
- Both the root directory and the request path are first processed with 'Path.resolve()' (**follow symbolic links**), and the result is parsed
  Must be in the root directory (including the root itself); otherwise, 400 'path_outside_workdir' (message specified).
  Only allow relative paths within the session working directory);
- Determination is based on the parsed landing point: '.. ' Write the parsed and return to the root as usual; Root symbol
  Links pointing to targets inside the root are allowed as usual; **Absolute paths and symbolic links jumping outside the root are all rejected**
  (Absolute paths located in the root directory are also released according to the inclusion rules);
- Session does not exist → 404; target does not exist / type does not match (column directory collision with file, read content collision with directory or).
  Unconventional file) → 404 'not_found'; Operating system permission error (PermissionError) →
  403 `forbidden`;
- The session working directory itself no longer exists as → 404 (treated as path nonexistent).
### 13.4 Viewing Criteria for Root External Target Paths (Finalized on 2026-11-15, Issue #232)
The tool_call targets of the agent and the file paths in the output text can be any absolute path on the server (outside the workdir, typically temporary artifacts like screenshots under `$HOME/.agents/tmp/`). The session-level file interface (§13.1 / §13.2 / §13.7) will still return 400 `path_outside_workdir` for relative paths that go beyond the browsing root, and the server behavior remains unchanged; viewing files outside the root uses the workdir-level interface in §13.6:
- **Browse root = directory where the file is located**. The frontend uniformly splits paths (`makePathTarget`): If the path is within the turn workdir → session-relative paths use session-level interfaces (behavior same as the old version); if outside the workdir → `sessionId=null`, the directory of the file and filename use workdir-level interfaces, and the drawer browses with this directory as root (cannot go up one level), with the header chip displaying this directory;
- **`~` / `~user` syntax is passed as-is**, expanded by the server using expanduser (§13.5 same normalization) — the browser may be on another machine, so the home directory cannot be expanded locally in the browser;
- Three clickable entry points: file links in the timeline tool row, FILES row in the right sidebar, and markdown file links in agent messages (think / message / final reply) (`/` absolute, `~` home, `file://` local syntax); user message text and file previews in the drawer are not linked.
The security rationale is the same as §13.5: the workdir-level interface, under the coverage of global authentication middleware, does not expand the exposure scope compared to `WS /ws/terminal` (which provides a full shell under the same authentication); read-only, 2 MiB truncation, image extension whitelist, and CSP response headers are all retained. The frontend only initiates requests to paths that appear in the agent output and pass path credibility filtering (`isPlausibleFilePath`, with URL/glob/shell metacharacters never clicked), and does not provide an entry point for opening arbitrary input paths.
### 13.5 Server-Level Directory Listing
`GET /api/fs?path=<path>` —— Lists the **single-level subdirectories** of the specified directory on the server machine, listing only directories and not files. Purpose: To open the session popup (S1) for auto-completing the server directory input in workdir (the completion candidates come from the real file system, not the browser's local history).
```bash
curl "http://127.0.0.1:4099/api/fs?path=~%2Fprojects"
```

`path` default or empty string is equivalent to `~` (the home directory of the podium running user). Response:
```json
{
  "path": "/workspace/projects",
  "parent": "/workspace",
  "entries": [
    {"name": "conductor", "type": "dir", "size": null, "modified_at": "2026-10-26T12:00:00.000Z"}
  ],
  "truncated": false
}
```

- **Path normalization**: 'os.path.abspath(os.path.expanduser(path))' — Created with session
  The processing of workdir is exactly the same: '~' / '~user' expands to run the user's home directory, relative to
  The path is interpreted according to the current working directory of the podium process, and the '.' / '.. ' / trailing slash is unified during normalization
  Handle. Completion The provided path is always consistent with the directory that the session actually writes to the database;
- 'path' = Normalized absolute path (reflects the server's actual interpretation); 'parent' = Previous level
  directory, file system root is null;
- Entry **contains only table of contents**: Actual table of contents A symbolic link pointing to the table of contents (determined by following the link), dot
  Hidden directories at the beginning are listed as usual; Ascending by name; No files are returned;
- The entry 'type' is always '"dir", and 'size' is always null; 'modified_at' is ISO 8601 UTC
  milliseconds;
- Single layer limit **2000** lines: If exceeded, truncate to 2000 lines and set 'truncated=true' (same caliber).
  §13.1 );
- Error: Target does not exist / is not a directory → 404 'not_found'; Operating system permission error → 403
  `forbidden`; Error form is the same as uniform JSON shape (§1.2); authentication is the same as §1.1 (no exemption,
  Global middleware automatically overwrites).
**Safety Caliber**:
1. Read-only, listing directory names only: does not provide file content (content reading is still limited to session-level interfaces §13.2), and no write operations are provided;
2. No path containment restrictions (§13.3 not applicable): the interface is intended to browse the entire machine directory (workdir completion requires real directories on the machine); `WS /ws/terminal` (§16) already provides a full shell under the same authentication, so this interface does not expand exposure;
3. Authentication is mandatory and uses the same authentication as all external APIs.
### 13.6 Browse and Read Files by workdir (No Session ID Required)
A blank draft page does not yet have a session id, but the workdir has been selected; file view drawer. In such scenarios, the two interfaces operating at the server-level `workdir` root are used, and the response format is completely consistent with the session-level interfaces (§13.1 / §13.2), reusing the same set of rules for path inclusion, truncation, and binary detection.
The `workdir` parameter is the 'browsing root directory': aside from blank draft pages, it is also used for directories outside the root where files are located (§13.4, Issue #232)—any existing directory can be used as a parameter, and the server does not enforce directory type restrictions. This does not conflict with §8.2 'Temporary directories cannot be used as session/rotation workdirs': §8.2 concerns the choice of session working directories (temporary directories will be cleaned up, and writing them into default_workdir will cause the entire file panel to fail), whereas this section only concerns the read-only scope of the browsing root (if the directory disappears, it is treated as a 404).
`GET /api/fs/browse?workdir=<absolute path or ~ path>&path=<relative path>` —— List a directory within workdir (`path` default = root directory):
```bash
curl "http://127.0.0.1:4099/api/fs/browse?workdir=~%2Fprojects%2Fconductor&path=src"
```

`GET /api/fs/content?workdir=<absolute path or ~ path>&path=<relative path>` — Read the content of a file within workdir:
```bash
curl "http://127.0.0.1:4099/api/fs/content?workdir=~%2Fprojects%2Fconductor&path=README.md"
```

- `workdir` is normalized according to §13.5 (`os.path.abspath(os.path.expanduser(...))`), the same handling as when the session is created; missing `workdir` parameter → 400 `bad_request`;
- `path` is a relative path from the root of `workdir`; in the response, `path` / `parent` are relative to the root of `workdir` (§13.1 standard); content response follows §13.2 (2 MiB truncation, binary sniffing, UTF-8 / latin-1 encoding annotation);
- Rules for path containment follow §13.3 (replace root with normalized `workdir`): if after resolving it falls outside `workdir` → 400 `path_outside_workdir`;
- `workdir` does not exist / is not a directory → 404 `not_found`; permission error → 403 `forbidden`;
- Security standard follows §13.5: read-only, no write operations provided; authentication is required.
### 13.7 Original Image Bytes (Session-level workdir level, 2026-11-06)
`GET /api/sessions/<sid>/fs/raw?path=<relative path>` and `GET /api/fs/raw?workdir=<absolute path or ~ path>&path=<relative path>` — read the raw bytes of **image files** within the workdir. Purpose: image preview in the file drawer (Section 13.2 sets `content=null` for all binary files, so images in the drawer could originally only show “binary file — preview unavailable”; the frontend fetches bytes from this endpoint to render `<img>` via objectURL, while blank draft state uses the workdir-level raw endpoint).
```bash
curl "http://127.0.0.1:4099/api/sessions/<sid>/fs/raw?path=shot.png"
curl "http://127.0.0.1:4099/api/fs/raw?workdir=~%2Fprojects%2Fconductor&path=shot.png"
```

- **Extension whitelist** (case-insensitive) → Content-Type: `.png→image/png`, `.jpg/.jpeg→image/jpeg`, `.gif→image/gif`, `.webp→image/webp`, `.bmp→image/bmp`, `.ico→image/x-icon`, `.avif→image/avif`, `.svg→image/svg xml`; anything outside the whitelist results in 400 `bad_request` (raw only serves images, text still follows §13.2, arbitrary byte downloads are not exposed in this interface);
- Bytes are **returned as-is, without truncation** (2 MiB limit does not apply: image preview has no text truncation semantics; the whole response is read into memory, implemented the same way as the session attachment endpoint §15);
- Response headers always include `Content-Security-Policy: default-src 'none'` and `X-Content-Type-Options: nosniff`: in normal frontend paths, bytes are used as `<img>` data (CSP does not apply), directly opening the response as a document (e.g., SVG) disables script execution;
- Path inclusion rules, existence/type/permission error mappings follow §13.3 (existence check occurs before extension name check: non-existent non-image paths return 404 instead of 400); workdir normalization and missing parameters returning 400 follows §13.6;
- Session does not exist → 404; target is not a regular file (directory, etc.) → 404; permission error → 403 `forbidden`; authentication follows §1.1.
### 13.8 Download original files

`GET /api/sessions/{sid}/fs/download?path=<relative path>` and
`GET /api/fs/download?workdir=<root>&path=<relative path>` download readable
regular files with the existing authentication headers. Example:

```bash
curl --get "$PODIUM_URL/api/fs/download" --data-urlencode 'workdir=~' \
  --data-urlencode 'path=archive.zip' --output archive.zip
```

For native browser downloads, POST to either of those URLs using the configured
Basic or Bearer credentials. This opens the file to check availability without
reading its contents and returns `{ "ticket": "<opaque credential>" }` with
`Cache-Control: no-store`. Navigate to
`GET /api/fs/download-file?ticket=<credential>` to download without custom headers.
The ticket authorizes only the resolved file, expires after 60 seconds, and is
consumed by the first GET. It cannot authorize other APIs. Expired, missing or
reused tickets return 401; retry by requesting a new ticket. Restart discards
outstanding tickets. The server retains at most 1024 ticket records, discarding
expired records and then the oldest record when necessary. This bounds credential
storage, not file size. No long-lived password or API token is included in the URL.

The native response has `Content-Disposition: attachment`, an encoded filename,
`Content-Type: application/octet-stream`, `Content-Length` from the opened file,
and `Cache-Control: no-store`. There is no application download size limit.
Bytes stream in chunks of at most 256 KiB without text decoding or preview
truncation; the browser download manager writes the response instead of the page
collecting a complete Blob. The size is fixed when the file opens: appended data
is excluded and shortening the file interrupts the transfer. Cancelling a native
download closes the request. Tickets are for starting a download, not resuming it.

Path resolution and containment follow §13.3 and §13.6; missing files and
non-regular files return 404, permission errors return 403. Image preview remains
on §13.7. Credential request errors appear in the existing toast; errors after
native transfer starts are handled by the browser download manager.

## 14. Dosage and Task Time Statistics
`GET /api/stats?daily_days=7|30` returns the token, number of tasks, task duration, and current session count. The authentication rules are the same as other external APIs (§1.1). `daily_days` defaults to 7, and only accepts 7 or 30; other values return 400 `bad_request`.
The request has no request body. Examples of the default 7 days and an explicit request for 30 days are as follows:
```http
GET /api/stats HTTP/1.1
Authorization: Bearer <credential>
```

```http
GET /api/stats?daily_days=30 HTTP/1.1
Authorization: Bearer <credential>
```

Example of illegal parameters:
```http
GET /api/stats?daily_days=14 HTTP/1.1
Authorization: Bearer <credential>

HTTP/1.1 400 Bad Request
Content-Type: application/json

{"error":{"code":"bad_request","message":"daily_days only accepts 7 or 30"}}
```

### 14.1 Time Range and Data Attribution
- The time range is calculated based on UTC calendar days. 7 days include today and the previous 6 days, 30 days include today and the previous 29 days; the query range starts at 00:00 on the first day and ends at 00:00 on the next day, excluding the end moment. Today includes the data saved from 00:00 to the time of the request.
- `turns`, tokens, task results, and duration are attributed to the date of the task's `created_at`. Although provider tokens come from job reports, they are also attributed to the date of the respective task's `created_at`. `jobs` and `formatter_count` are counted according to the job's own `created_at`.
- All tokens and duration of tasks spanning multiple days are attributed to the start day of the task. Tasks created before the range begins but finished within the range are not counted; tasks created within the range but still running after the range ends are counted, and in the duration coverage data are categorized under `in_progress_turns`.
- `turns`, `jobs`, tokens, duration, results, `daily_turns`, `daily_tokens`, and `timing.daily` use the range specified by `daily_days`. `trend_history` is an exception, always returning the 6 consecutive UTC calendar days prior to that range. `sessions` reflect the current state at the time of the request and do not use a date range.
- Statistics for active tasks are read together with those of deleted sessions. Deleting a session does not reduce historical statistics, except for `sessions`.
- `generated_at` is the UTC timestamp in milliseconds when the response is generated.
### 14.2 Complete Response Example
The following 7-day example includes two providers, dates without tasks, tasks with zero tokens, incomplete usage, and ongoing tasks. The daily arrays are fully listed with all four types of time distributions.
```json
{
  "generated_at": "2026-11-24T16:00:00.000Z",
  "turns": {"count": 4, "prev_count": 2, "delta_pct": 100.0},
  "jobs": {"count": 5, "formatter_count": 1},
  "tokens": {
    "input": 100,
    "output": 150,
    "cache_read": 800,
    "cache_write": 100,
    "reasoning_output": 50,
    "total": 1200,
    "available": true
  },
  "sessions": {"total": 3, "active": 1, "waiting": 0},
  "range": {"start": "2026-11-18", "end": "2026-11-24"},
  "coverage": {
    "turns": 4,
    "reported_turns": 2,
    "partial_turns": 1,
    "unavailable_turns": 1,
    "unverified_turns": 0
  },
  "provider_tokens": [
    {"provider": "codex", "input": 100, "output": 150, "cache_read": 800, "cache_write": 100, "reasoning_output": 50, "total": 1200, "reported_turns": 1},
    {"provider": "zcode", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 1}
  ],
  "daily_tokens": [
    {"date": "2026-11-18", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0, "providers": []},
    {"date": "2026-11-19", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0, "providers": []},
    {"date": "2026-11-20", "input": 100, "output": 150, "cache_read": 800, "cache_write": 100, "reasoning_output": 50, "total": 1200, "reported_turns": 1, "providers": [{"provider": "codex", "input": 100, "output": 150, "cache_read": 800, "cache_write": 100, "reasoning_output": 50, "total": 1200, "reported_turns": 1}]},
    {"date": "2026-11-21", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0, "providers": []},
    {"date": "2026-11-22", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 1, "providers": [{"provider": "zcode", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 1}]},
    {"date": "2026-11-23", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0, "providers": []},
    {"date": "2026-11-24", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0, "providers": []}
  ],
  "trend_history": [
    {"date": "2026-11-12", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0},
    {"date": "2026-11-13", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0},
    {"date": "2026-11-14", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0},
    {"date": "2026-11-15", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0},
    {"date": "2026-11-16", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0},
    {"date": "2026-11-17", "input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning_output": 0, "total": 0, "reported_turns": 0}
  ],
  "daily_turns": [
    {"date": "2026-11-18", "count": 0},
    {"date": "2026-11-19", "count": 0},
    {"date": "2026-11-20", "count": 1},
    {"date": "2026-11-21", "count": 0},
    {"date": "2026-11-22", "count": 1},
    {"date": "2026-11-23", "count": 1},
    {"date": "2026-11-24", "count": 1}
  ],
  "provider_share": [
    {"provider": "codex", "tokens": 1200, "pct": 100}
  ],
  "outcomes": [
    {"status": "completed", "count": 2, "pct": 50},
    {"status": "incomplete", "count": 1, "pct": 25},
    {"status": "running", "count": 1, "pct": 25}
  ],
  "timing": {
    "version": 1,
    "available": true,
    "coverage": {
      "ended_turns": 3,
      "samples": 2,
      "incomplete_turns": 1,
      "interrupted_turns": 0,
      "unreported_turns": 0,
      "in_progress_turns": 1
    },
    "summary": {
      "count": 2,
      "wall_ms": 71000,
      "tool_ms": 20000,
      "human_ms": 31000,
      "agent_ms": 20000,
      "mean_wall_ms": 35500,
      "p50_wall_ms": 1000,
      "p95_wall_ms": 70000
    },
    "daily": [
      {"date": "2026-11-18", "ended_turns": 0, "unreported_turns": 0, "incomplete_turns": 0, "interrupted_turns": 0, "summary": {"count": 0, "wall_ms": 0, "tool_ms": 0, "human_ms": 0, "agent_ms": 0, "mean_wall_ms": null, "p50_wall_ms": null, "p95_wall_ms": null}},
      {"date": "2026-11-19", "ended_turns": 0, "unreported_turns": 0, "incomplete_turns": 0, "interrupted_turns": 0, "summary": {"count": 0, "wall_ms": 0, "tool_ms": 0, "human_ms": 0, "agent_ms": 0, "mean_wall_ms": null, "p50_wall_ms": null, "p95_wall_ms": null}},
      {"date": "2026-11-20", "ended_turns": 1, "unreported_turns": 0, "incomplete_turns": 0, "interrupted_turns": 0, "summary": {"count": 1, "wall_ms": 70000, "tool_ms": 20000, "human_ms": 30000, "agent_ms": 20000, "mean_wall_ms": 70000, "p50_wall_ms": 70000, "p95_wall_ms": 70000}},
      {"date": "2026-11-21", "ended_turns": 0, "unreported_turns": 0, "incomplete_turns": 0, "interrupted_turns": 0, "summary": {"count": 0, "wall_ms": 0, "tool_ms": 0, "human_ms": 0, "agent_ms": 0, "mean_wall_ms": null, "p50_wall_ms": null, "p95_wall_ms": null}},
      {"date": "2026-11-22", "ended_turns": 1, "unreported_turns": 0, "incomplete_turns": 0, "interrupted_turns": 0, "summary": {"count": 1, "wall_ms": 1000, "tool_ms": 0, "human_ms": 1000, "agent_ms": 0, "mean_wall_ms": 1000, "p50_wall_ms": 1000, "p95_wall_ms": 1000}},
      {"date": "2026-11-23", "ended_turns": 1, "unreported_turns": 0, "incomplete_turns": 1, "interrupted_turns": 0, "summary": {"count": 0, "wall_ms": 0, "tool_ms": 0, "human_ms": 0, "agent_ms": 0, "mean_wall_ms": null, "p50_wall_ms": null, "p95_wall_ms": null}},
      {"date": "2026-11-24", "ended_turns": 0, "unreported_turns": 0, "incomplete_turns": 0, "interrupted_turns": 0, "summary": {"count": 0, "wall_ms": 0, "tool_ms": 0, "human_ms": 0, "agent_ms": 0, "mean_wall_ms": null, "p50_wall_ms": null, "p95_wall_ms": null}}
    ],
    "histograms": [
      {"metric": "wall", "count": 2, "zero_count": 0, "p50_ms": 1000, "p95_ms": 70000, "bins": [{"lower_ms": 1, "upper_ms": 1000, "count": 0}, {"lower_ms": 1000, "upper_ms": 10000, "count": 1}, {"lower_ms": 10000, "upper_ms": 60000, "count": 0}, {"lower_ms": 60000, "upper_ms": 300000, "count": 1}, {"lower_ms": 300000, "upper_ms": 900000, "count": 0}, {"lower_ms": 900000, "upper_ms": 3600000, "count": 0}, {"lower_ms": 3600000, "upper_ms": null, "count": 0}]},
      {"metric": "tool", "count": 2, "zero_count": 1, "p50_ms": 0, "p95_ms": 20000, "bins": [{"lower_ms": 1, "upper_ms": 1000, "count": 0}, {"lower_ms": 1000, "upper_ms": 10000, "count": 0}, {"lower_ms": 10000, "upper_ms": 60000, "count": 1}, {"lower_ms": 60000, "upper_ms": 300000, "count": 0}, {"lower_ms": 300000, "upper_ms": 900000, "count": 0}, {"lower_ms": 900000, "upper_ms": 3600000, "count": 0}, {"lower_ms": 3600000, "upper_ms": null, "count": 0}]},
      {"metric": "human", "count": 2, "zero_count": 0, "p50_ms": 1000, "p95_ms": 30000, "bins": [{"lower_ms": 1, "upper_ms": 1000, "count": 0}, {"lower_ms": 1000, "upper_ms": 10000, "count": 1}, {"lower_ms": 10000, "upper_ms": 60000, "count": 1}, {"lower_ms": 60000, "upper_ms": 300000, "count": 0}, {"lower_ms": 300000, "upper_ms": 900000, "count": 0}, {"lower_ms": 900000, "upper_ms": 3600000, "count": 0}, {"lower_ms": 3600000, "upper_ms": null, "count": 0}]},
      {"metric": "agent", "count": 2, "zero_count": 1, "p50_ms": 0, "p95_ms": 20000, "bins": [{"lower_ms": 1, "upper_ms": 1000, "count": 0}, {"lower_ms": 1000, "upper_ms": 10000, "count": 0}, {"lower_ms": 10000, "upper_ms": 60000, "count": 1}, {"lower_ms": 60000, "upper_ms": 300000, "count": 0}, {"lower_ms": 300000, "upper_ms": 900000, "count": 0}, {"lower_ms": 900000, "upper_ms": 3600000, "count": 0}, {"lower_ms": 3600000, "upper_ms": null, "count": 0}]}
    ]
  }
}
```

### 14.3 Complete Field Set
A successful response always returns all of the fields listed below. The array can be empty, but the fields themselves will not be omitted.
Top-level fields and basic statistical fields:
| Path | Type | Description |
| --- | --- | --- |
| `generated_at` | string | Response generation time, UTC ISO 8601 millisecond format |
| `turns.count` | integer | Number of tasks created within the current range |
| `turns.prev_count` | integer | Number of tasks created within the previous same length range |
| `turns.delta_pct` | number \| null | The percentage change relative to the previous range, rounded to one decimal place; If not calculated, it is 'null' |
| `jobs.count` | integer | Number of job rows created within the current range |
| `jobs.formatter_count` | integer | Number of job rows in the current range for 'kind=formatter' |
| `tokens.input` | integer | Non-cached input tokens in complete v2 usage records |
| `tokens.output` | integer | Non-reasoning output tokens in complete v2 usage records |
| `tokens.cache_read` | integer | Cache-read tokens in complete v2 usage records |
| `tokens.cache_write` | integer | Cache-write tokens in complete v2 usage records |
| `tokens.reasoning_output` | integer | Reasoning-output tokens in complete v2 usage records |
| `tokens.total` | integer | Sum of the five token fields above |
| `tokens.available` | boolean | Whether the current range contains at least one complete v2 usage record |
| `sessions.total` | integer | Total number of sessions at request time |
| `sessions.active` | integer | Number of sessions with pending or running tasks at request time |
| `sessions.waiting` | integer | Number of active sessions waiting for manual input jobs |
| `range.start` | string | Start date of the current range, UTC `YYYY-MM-DD` |
| `range.end` | string | End date of the current range, UTC `YYYY-MM-DD` |
| `coverage.turns` | integer | Total number of tasks within the current range |
| `coverage.reported_turns` | integer | Number of v2 tasks with usage status complete |
| `coverage.partial_turns` | integer | Number of v2 tasks with usage status partial |
| `coverage.unavailable_turns` | integer | Number of v2 tasks with no usage, usage status unavailable, or inconsistent usage |
| `coverage.unverified_turns` | integer | Number of old usage tasks without `usage_schema_version=2` |
| `provider_tokens` | `ProviderTokenBreakdown[]` | Complete v2 tokens aggregated by actual job provider |
| `daily_tokens` | `DailyTokenBreakdown[]` | Daily tokens within the current range; sorted by date ascending and filling in dates without data |
| `trend_history` | `DatedTokenBreakdown[]` | Tokens for the six consecutive calendar days prior to the current range |
| `daily_turns` | `{date:string,count:integer}[]` | Daily task counts within the current range; sorted by date ascending and filling in dates without data |
| `provider_share` | `{provider:string,tokens:integer,pct:integer}[]` | Proportion of providers with tokens greater than 0, sorted by number of tokens in descending order |
| `outcomes` | `{status:string,count:integer,pct:integer}[]` | Count and integer percentage statistics by task status |
| `timing` | `TimingStatistics` | Task duration statistics within the current range |
`TokenBreakdown` and the objects that use it:
| Path | Type | Description |
| --- | --- | --- |
| `TokenBreakdown.input` | integer | Non-cached input tokens |
| `TokenBreakdown.output` | integer | Non-reasoning output tokens |
| `TokenBreakdown.cache_read` | integer | Cache read tokens |
| `TokenBreakdown.cache_write` | integer | Cache write tokens |
| `TokenBreakdown.reasoning_output` | integer | Reasoning output tokens |
| `TokenBreakdown.total` | integer | Sum of the five types of tokens |
| `TokenBreakdown.reported_turns` | integer | Number of complete v2 usage records in this grouping |
| `ProviderTokenBreakdown.provider` | string | Provider of the job; historical records without a name use `unknown` |
| `ProviderTokenBreakdown.*` | `TokenBreakdown` | Tokens and complete record count for that provider |
| `DailyTokenBreakdown.date` | string | UTC `YYYY-MM-DD` |
| `DailyTokenBreakdown.*` | `TokenBreakdown` | Tokens and complete record count for that day |
| `DailyTokenBreakdown.providers` | `ProviderTokenBreakdown[]` | Tokens grouped by provider for that day |
| `DatedTokenBreakdown.date` | string | UTC `YYYY-MM-DD` |
| `DatedTokenBreakdown.*` | `TokenBreakdown` | The tokens and total record count for that day |
`TimingStatistics` and its objects:
| Path | Type | Description |
| --- | --- | --- |
| `timing.version` | integer | Fixed as `1` |
| `timing.available` | boolean | Whether there is at least one complete duration sample |
| `timing.coverage.ended_turns` | integer | Number of tasks that have ended within the current scope |
| `timing.coverage.samples` | integer | Number of ended tasks with duration status as complete |
| `timing.coverage.incomplete_turns` | integer | Number of ended tasks with duration status as incomplete |
| `timing.coverage.interrupted_turns` | integer | Number of ended tasks with duration status as interrupted |
| `timing.coverage.unreported_turns` | integer | Number of ended tasks without duration records |
| `timing.coverage.in_progress_turns` | integer | Number of tasks not yet ended within the current scope |
| `timing.summary` | `DurationSummary` | Statistics of all complete duration samples within the current scope |
| `timing.daily` | `DailyDuration[]` | Daily durations within the current scope; sorted by date in ascending order and filling in dates without data |
| `timing.histograms` | `DurationHistogram[]` | Duration distributions for wall, tool, human, and agent, in fixed order |
| `DurationSummary.count` | integer | Number of complete duration samples |
| `DurationSummary.wall_ms` | integer | Total elapsed time of task samples |
| `DurationSummary.tool_ms` | integer | The total tool call time of the sample |
| `DurationSummary.human_ms` | integer | The total time waiting for human input of the sample |
| `DurationSummary.agent_ms` | integer | The total agent execution time of the sample |
| `DurationSummary.mean_wall_ms` | number \| null | Average task elapsed time; `null` if there are no samples |
| `DurationSummary.p50_wall_ms` | integer \| null | Task elapsed-time P50; `null` if there are no samples |
| `DurationSummary.p95_wall_ms` | integer \| null | Task elapsed-time P95; `null` if there are no samples |
| `DailyDuration.date` | string | Task start date, UTC `YYYY-MM-DD` |
| `DailyDuration.ended_turns` | integer | Number of tasks that started and ended on that day |
| `DailyDuration.unreported_turns` | integer | Number of ended tasks on that day without duration records |
| `DailyDuration.incomplete_turns` | integer | Number of ended tasks on that day with incomplete duration status |
| `DailyDuration.interrupted_turns` | integer | Number of ended tasks on that day with interrupted duration status |
| `DailyDuration.summary` | `DurationSummary` | Statistics of all complete duration samples on that day |
| `DurationHistogram.metric` | `wall` \| `tool` \| `human` \| `agent` | Type of duration measured by the distribution |
| `DurationHistogram.count` | integer | Number of complete duration samples, equal to `timing.coverage.samples` |
| `DurationHistogram.zero_count` | integer | Number of samples with duration equal to 0 |
| `DurationHistogram.p50_ms` | integer \| null | P50 of the corresponding durations; `null` if there are no samples |
| `DurationHistogram.p95_ms` | integer \| null | P95 of the corresponding durations; `null` if there are no samples |
| `DurationHistogram.bins` | `DurationBin[]` | Seven fixed non-zero duration ranges |
| `DurationBin.lower_ms` | integer | Lower bound of the range, inclusive |
| `DurationBin.upper_ms` | integer \| null | Upper bound of the range, exclusive; `null` means no upper limit |
| `DurationBin.count` | integer | Number of tasks within this range |
### 14.4 Token Field
- Token only accumulates tasks with 'usage_schema_version=2' and 'usage_status=complete'.
  'input' does not include cached reads and cached writes, 'output' does not include inference output; 'total' equals five
  Sum of non-overlapping fields.
- 'tokens.available' indicates whether there is at least one full v2 task within the scope. Complete zero-value task
  Make it 'true' and count it as 'reported_turns'.
- 'coverage.turns' equals 'reported_turns partial_turns
  unavailable_turns   unverified_turns`. 'unverified_turns' means there is no v2
  Old records of versions; Records with no usage and inconsistent records belong to 'unavailable_turns'.
- 'provider_tokens' Statistics based on the actual provider recorded by the job. For each provider
  'reported_turns' is the number of different tasks for which the provider has complete data; Multiple providers
  When participating in the same task, the number of providers can be added together to exceed the global task count.
- 'daily_tokens' fills in ascending order by date for 7 or 30 days. 'providers' is the provider for that day
  Details. The sum of 'total' for all dates and all providers equals `tokens.total`.
- 'provider_share' only returns providers whose token totals are greater than 0, in descending order by token count.
  'pct' is an integer percentage.
- 'trend_history' fixes returns the 6 calendar days before the current range for page continuity
  7-day trend, not included in the current range total.
### 14.5 Task Duration Field
- `timing.version` is fixed at 1. `timing.available` indicates that there is at least one finished task with `timing.status=complete`.
- `timing.coverage.ended_turns = samples   incomplete_turns   interrupted_turns   unreported_turns`; `ended_turns   in_progress_turns = turns.count`.
- `summary` only uses full samples. `wall_ms` is the elapsed task time; `tool_ms`, `human_ms`, `agent_ms` are cumulative times for each stage. `mean_wall_ms` retains the result of the division. P50 and P95 use nearest-rank: sort `n` samples in ascending order, then take the value at position `ceil(p*n)` starting from 1. For two samples, P50 takes the first, P95 takes the second. `summary` only calculates quantiles for wall; each `histogram` calculates independently for its own metric and includes zero values. When there are no samples, mean, P50, P95 are `null`, cumulative milliseconds are 0.
- `daily` is filled in ascending order by task start date. Daily also reports the number of finished, unreported, incomplete, interrupted tasks, and full sample summaries separately.
- `histograms` order is fixed as wall, tool, human, agent. Zero values are counted separately in `zero_count`; other values are grouped into `[1,1000)`, `[1000,10000)`, `[10000,60000)`, `[60000,300000)`, `[300000,900000)`, `[900000,3600000)`, `[3600000, ∞)` seven intervals. Each interval is returned, including those with 0 count. `zero_count   sum(bins.count) = count = samples`.
The lower bound of a fixed interval is inclusive, and the upper bound is exclusive. The last interval in the response is represented as `{"lower_ms":3600000,"upper_ms":null}`:
| `lower_ms` | `upper_ms` | Mathematical Interval |
| ---: | ---: | --- |
| 1 | 1000 | `[1, 1000)` |
| 1000 | 10000 | `[1000, 10000)` |
| 10000 | 60000 | `[10000, 60000)` |
| 60000 | 300000 | `[60000, 300000)` |
| 300000 | 900000 | `[300000, 900000)` |
| 900000 | 3600000 | `[900000, 3600000)` |
| 3600000 | `null` | `[3600000, ∞)` |
### 14.6 Other Fields
- `turns` gives the number of tasks in the current range and the previous range of the same length. When `prev_count=0`, `delta_pct` is `null`; otherwise, it is rounded to one decimal place.
- `jobs.formatter_count` counts the number of job lines with `kind=formatter`, without accumulating `format_retry_count`.
- `daily_turns` are filled in ascending date order. `outcomes` are grouped by task status. Integer percentages use the largest remainder method so that the sum of percentages for non-empty results equals 100.
- `sessions.total` is the number of sessions; `active` is the number of sessions with pending or running tasks; `waiting` is the number of active sessions with `waiting_human` jobs and non-empty `wait_kind`.
## 15. Attachment Upload (W11)
`POST /api/uploads` — multipart/form-data, multiple files can be uploaded at once (field names are not limited, only the parts with filenames are considered), authentication is the same as for the external API (§1.1). Response 201:
```json
{
  "items": [
    {"name": "notes.txt", "size": 1234, "uri": "file:///.../uploads/staging/up_01jb.../notes.txt"},
    {"name": "spec.pdf", "size": 5678, "uri": "file:///.../uploads/staging/up_01jb.../spec.pdf"}
  ]
}
```

- Single file limit **50 MiB** (exceeding this returns 400 `bad_request`, the message specifies the file; the entire request is rejected, and any written temporary files are cleaned up); only the last segment of the file name is retained (removing `/` and `\` path separators), and a short random suffix is added for duplicate names (`main-<6 hex digits>.extension`); the returned `uri` is the data source for constructing the `resource_link` block on the frontend, and `name` (original attachment file name) is the data source for the `name` field inside the block (§4.1; the server does not validate this field, and old clients without `name` are accepted as usual; baton sends ACP to fill the file name from `uri`).
- Storage layout (`$PODIUM_HOME/uploads/`, pure file system, database untouched):
  - `staging/<upload_id>/`: upload staging (affiliation undecided before publication). The session does not exist before the first send (design convention: "POST /api/sessions only on first send"); the staging area allows draft attachments to follow the same path as existing session attachments.
  - `sessions/<session_id>/`: session affiliation, sharing the same lifecycle as the session record.
- **Affiliation rewrite on publication**: Turn publishing (simple and orchestrated share the same core, including queueing — on enqueue, record the original block; on dequeue for publishing, rewrite) parses the block list, and for any `resource_link` whose `uri` points to the staging area → move the file to `uploads/sessions/<sid>/` and rewrite the `uri` inside the block to the final path. Turn uses the rewritten `uri` consistently in `prompt_json`, `messages`, and block delivery (the only exception is "messages retain the user's original input", §10.4); rewriting occurs before attachment concatenation (§10.4 W3), with appended segments referencing the final path; original file names are preserved at the path tail, readable historically.
- Referenced staging files no longer exist (timed out or taken by other sessions) → 400 `bad_request` (message specifies the file, no line is logged); if this occurs along the queueing-dequeueing path, it converts to `dequeue_failed` failed turn (queue semantics: the request was already 202 enqueued).
- **Residual caliber of transfer failures**: Attributed to rewriting and transferring block by block—if the second temporary file is missing, a 400 error is thrown; the first file has been moved into the session directory, but none of the lines for this turn are written; orchestration and release follow the same principle (after rewriting, entry provider parsing or continuation determination may still fail). Residuals are bounded (at most the number of attachments referenced this time) and are ultimately cleared when the session is deleted; during troubleshooting, if there are no referenced attachments in the session directory, this is considered normal and not a data inconsistency;
- **Session directory duplicate names**: When sending multiple attachments with the same name, the transfer target appends a short random suffix (`main-<6-digit-hex>.extension`). If the candidate collides with an existing file, it will retry (up to 8 times); if it still collides, the release returns 500—existing attachments are never silently overwritten;
- **Cascading deletion**: `DELETE /api/sessions/{sid}` also removes the `uploads/sessions/<sid>/` directory;
- **Staging area cleanup**: Upon startup and daily scheduled cleanup, temporary entries last written over 24 hours ago are deleted (determined by the modification time of the upload_id directory, no database record);
- Uploaded files are on the podium machine, with baton/agent running on the same machine; `file://` paths can be read directly—issues with delivering attachments in remote server scenarios are handled along with the upload interface;
- The default request body transfer limit is 51 MiB, adjustable via `PODIUM_HTTP_MAX_BODY_BYTES`. Setting it to `0` disables the internal limit in podium. This setting affects all endpoints, not just the upload path; request bodies outside of multipart → 400 `bad_request`.
### 15.1 Session Attachment Reading (2026-11-04)
`GET /api/sessions/{sid}/attachments/{name}` —— Reads the raw bytes of an attachment published under a certain session. Usage: The message area renders historical image attachments (after the resource_link block has been rewritten upon publishing, §10.4) as clickable thumbnails, and clicking them retrieves the bytes from this endpoint for preview; native clients also use it to load attachments. It has been implemented along with the upload interface and the route registered; this section adds supplementary protocol documentation.
```bash
curl "http://127.0.0.1:4099/api/sessions/<sid>/attachments/shot.png" --output shot.png
```

- **Path field**: 'sid' is the session number; 'name' is the attachment file name, rewritten after the release
  resource_link The last paragraph of 'uri' (§15 Attribution rewrite on publish moves staging files in).
  `uploads/sessions/<sid>/`; If the session directory already has attachments with the same name, follow §15 'Session Directory Duplicate Name'
  Append a short random suffix; the client always uses the end of the URI as the prevailing). 'name' must be
  Single path segment: empty, containing '/' or '\', or '.' or '.. ', always 404 without directory parsing;
- **Read boundary**: After parsing the file by symbolic link, it must still be in the attachment directory of the session, crossing boundaries,
  Non-ordinary documents or documents do not have → 404 'not_found' (all three cases are unified as 404, no distinction).
  Specific reasons); When a session is deleted, the attachment directory is also removed (§15 Cascade Deletion), and subsequent reads are the same
  404;
- **Authentication**: Same as external APIs (§1.1, validation when Basic/Token is configured), controlled by access
  Unified middleware processing;
- **Successful response 200**: Bytes are returned as-is, 'Content-Type' is inferred by extension (mimetypes).
  Common tables, such as '.png→image/png'), unknown extensions → 'application/octet-stream'.
  Unlike the raw endpoint in §13.7: this endpoint service has any published attachments without a whitelist with an extension,
  There is also no text truncation semantics.
## 16. Server Terminal Channel (W9)
`WS /ws/terminal` —— server-level pseudo-terminal (PTY) channel, corresponding to the design draft S2.7 bottom terminal panel (shared across sessions, not changing with workdir). Connection creates a PTY subprocess: `$SHELL` (default `/bin/sh`), working directory `$HOME`, **not bound to a session**.
**Login shell semantics (final version, 2026-10-27)**: The PTY subprocess starts as a **login shell**—the argv[0] of exec carries a leading dash (e.g., `-zsh`, `-bash`), which is a login shell convention followed by all shells (dash(1) explicitly states that if the shell checks argument 0 and it starts with `-`, it is considered a login shell; bash(1) INVOCATION and zsh(1) say the same). The login startup files that are executed include: `/etc/profile` / `~/.profile` (for sh / bash chains), `/etc/zprofile` / `~/.zprofile` (for zsh), etc.—on macOS, path_helper (/etc/paths) is also executed, so `$PATH` matches that of the system terminal; on Linux, `/etc/profile`, `/etc/profile.d/*.sh`, and `~/.profile` behave similarly. After connecting to a terminal, `echo $0` shows argv[0] (starting with `-`). This semantics is a **semantic decision** to fill in points not covered by design, not a fallback implementation detail.
**Enabled by default, with no terminal-specific security restrictions**: No feature switches are set, and credentials are not forced; authentication fully follows the global external policy (§1.1: if Basic/Token is configured, it will be verified; if not configured, access is allowed—completely consistent with other `/api` and `/ws` endpoints, no more, no less). Access control in the deployment environment is ensured by the external access layer (ingress) set up during the final deployment and is the responsibility of the deployment documentation.
**Risk Notice**: The terminal has the ability to execute arbitrary commands. Podium listens on 0.0.0.0 by default——
**If started without configured credentials, `/ws/terminal` is equivalent to opening an unprotected shell to the listening address.**
Podium assumes the duty to inform: when started without configured credentials, the startup log adds a dedicated terminal risk notice in addition to the existing "authentication disabled" warning; the README authentication section has a similar prominent warning.
For production deployment, credentials must be configured, or access to this endpoint must be restricted through an external access layer.
### 16.1 Frame Protocol
Connection: `ws://<host>:<port>/ws/terminal` (authentication same as §1.1, supports `?token=`). The single frame limit is 16 MiB (applies as in §1.4, no separate terminal-specific value set). Hello is sent immediately upon connection establishment.
| Direction | frame | Field | Description |
| --- | --- | --- | --- |
| S→C | `hello` | `version`, `protocol`, `pid` | Send immediately upon connection establishment; 'pid' is the PTY subprocess number (for display and troubleshooting) |
| C→S | `input` | 'data' (string) | Write to child process (key); Empty strings ignored by no-op; Non-strings → 'protocol_error' |
| C→S | `resize` | `cols`, `rows` | Adjust the PTY window size (ioctl TIOCSWINSZ); Must be an integer from 1–999, otherwise 'protocol_error' |
| C→S | `ping` | — | S→C return to 'pong' |
| S→C | `output` | `data` | PTY output, read by chunk and forwarded (UTF-8 incremental decoding, multibyte characters are not fragmented) |
| S→C | `exit` | `code` | The child process exits (according to shell convention: normal exit is the exit code, terminated by signal is signal number 128); Then the server closes the connection to |
| S→C | `error` | `code`, `message` | 'protocol_error' (unknown frame / frame form is invalid; connection maintained, same form as /ws/client) |
Frame-by-frame example:
```text
S: {"frame":"hello","version":"0.1.0","protocol":1,"pid":12345}
C: {"frame":"resize","cols":120,"rows":40}
C: {"frame":"input","data":"ls -la\n"}
S: {"frame":"output","data":"total 8\r\n..."}
C: {"frame":"input","data":"exit\n"}
S: {"frame":"exit","code":0}
```

### 16.2 Resource Management (Resource Limits, Not Safety Restrictions)
- **Concurrent limit**: Default is 4 terminal connections; the 5th connection is rejected during the WS handshake (503, error code `terminal_limit`). Closing one connection frees up a slot.
- **Output ring buffer**: If pending output exceeds **1 MiB**, the earliest output frames are discarded, and a line is added at the discard point as a notice (`[podium] Terminal output buffer exceeded 1 MiB, discarded the earliest N bytes of output`).
- **Subprocess cleanup**: Subprocesses are reclaimed upon connection termination or subprocess exit — the master fd is sent SIGHUP / SIGTERM, and if it does not exit within 3 seconds, SIGKILL is issued. `waitpid` is called to avoid orphan processes (client disconnection equals hanging up the terminal, so the shell and its foreground processes terminate together).
- **Service shutdown**: When the service shuts down, all terminal connections are disconnected with 1001 (Going Away), and PTY subprocesses are terminated according to the existing cleanup rules (master fd sent SIGHUP / SIGTERM → grace period → SIGKILL, waitpid cleanup).
- **Client reconnection creates a new terminal**: Each connection launches a brand new PTY subprocess; there is no session restoration semantics.
### 16.3 Decisions on Frame Limits and Slow Consumer Protection
- **Single-frame limit**: Applies the 16 MiB from §1.4, no separate terminal-specific value set—output is forwarded in slices per PTY read block (64 KiB), input is submitted in single attempts, actual frames are much smaller than the limit; frames exceeding the limit are disconnected by aiohttp at the transport layer (a form of protocol error);
- **Slow consumer protection**: **No reuse** of the 1000 subscription queue mechanism of /ws/client—
  The terminal is a bidirectional real-time stream, using independent backpressure handling: output ring buffer 1 MiB overwrites old data (see §16.2), outbound sending side fails to write for **30 consecutive seconds** then disconnects and reclaims the subprocess (triggered when the peer doesn’t read causing TCP backpressure; after disconnection, client reconnection creates a new terminal).
### 16.4 Platform
POSIX (macOS / Linux) standard library `pty` module implementation. **Windows is not covered this time** — on non-POSIX platforms, this endpoint returns 501 `not_implemented`.
## 17. MCP Server (Unified Management of Extended Configuration, E2)
The podium unifies the storage of the MCP server list, and after changes, it is written to the native configuration files of each provider through synchronized orchestration (§21) using `baton sync` (`mcp` key in `opencode.jsonc` / `mcpServers` key in `mcp.json` / `mcp.servers` key in zcode `cli/config.json`; writing semantics see baton/docs/provisioning.md). Authentication goes through the existing external middleware.
### Provider Override Mechanism (Differentiation Model Shared with §18)
Any managed configuration item = **name   base (common value, can be absent)  overrides (overridden values by provider)**; overrides are **replaced as a whole by value** (the value-pair mechanism is opaque, the mechanism does not look at internal fields of the value). The distribution scope is expressed by "whether base exists   set of override keys":
- `base` exists → distribute to **all providers that support this configuration type** (support scope comes from the static declaration of `config_layout` in baton metadata, automatically included via `GET /api/providers/metadata`, no new endpoint added), home bases not covered;
- `base` absent → only distribute to providers listed in `overrides`; unknown names in the list are ignored during manifest calculation, warning issued (writing is not rejected, following the same precedent as thought_level passthrough);
- **At least one of base or overrides must be non-empty** (validated on save, 400 if both are empty) — "full scope exit" is not a valid save form: for pausing distribution, use entry-level `enabled=false` (the entry exits the manifest and **is exempt from diff deletion**, target file retains the last write unchanged), for full removal use DELETE;
- If the effective scope calculated for an entry is empty (e.g., base is absent and all override names are unknown) → saving is allowed, synchronization round warning is explicitly exposed, zero targets.
### Application Layer Check of MCP Entry Values
`base` and each override value are **the same set** of valid MCP entry definitions:
| type | Required | Optional | Prohibited |
| --- | --- | --- | --- |
| `http` | `url` (non-empty string) | `headers` (string→string mapping) | `command` / `env` |
| `stdio` | `command` (non-empty string array) | `env` (string→string mapping) | `url` / `headers` |
All values with the same name (base and overrides) **must have the same type** (there is only one protocol form for the same service endpoint). The opencode native entry-level `enabled` key does not enter the unified form (design D14): pause/enable is only expressed by the podium entry-level `enabled`, and the translator always writes `enabled: true` for the entries sent.
### Endpoint
| Endpoint | Description |
| --- | --- |
| `GET /api/mcp-servers` | Full list (small scale, no pagination), `{"items": [...], "total": n}` |
| `POST /api/mcp-servers` | Create → 201 (name conflict 409 `mcp_name_taken`) |
| `PATCH /api/mcp-servers/{id}` | Partial update (**PATCH**, consistent with existing `PATCH /api/sessions/{sid}` precedent) |
| `DELETE /api/mcp-servers/{id}` | Delete → 204 (next sync will remove from each provider's target file based on ledger differences; 404 = not found) |
Request / Response Example:
```json
POST /api/mcp-servers
{
  "name": "penpot",
  "overrides": {
    "opencode": {"type": "http", "url": "https://penpot.example/mcp?userToken=<opencode token>"},
    "kimi":     {"type": "http", "url": "https://penpot.example/mcp?userToken=<kimi token>"},
    "zcode":    {"type": "http", "url": "https://penpot.example/mcp?userToken=<zcode token>"}
  }
}
201 {"id": "mc_...", "name": "penpot", "base": null, "overrides": {...}, "enabled": true,
     "created_at": "...", "updated_at": "..."}
```
PATCH semantics: only update fields that appear; `base` can be updated separately, `overrides` **replaced as a whole**, `base: null` indicates explicitly clearing the shared value (overrides must still be non-empty); name changes are allowed (synchronized according to the new name, the old name is automatically included in remove calculation via ledger diff); the updated combination must still satisfy non-empty constraints and type consistency. Error codes: 400 `bad_request` (validation failed, message specified), 404 `not_found`, 409 `mcp_name_taken`.
Sensitivity values: Each value may contain tokens, stored and read by the API **as is** (single-user local system, podium.db is at the same level as the data directory for security); podium logs do not contain request bodies, and baton results only contain names and paths.
## 18. AGENTS.md Paragraph
The contents of the global section (`global`) and each provider are saved as Markdown text separately, and they remain as independent targets when generating the manifest:
- The global section goes into `shared.agents_md`, while Baton always writes to `$HOME/.agents/AGENTS.md`;
- Provider content only goes into `providers.<name>.agents_md`, with Baton writing to the AGENTS.md declared by that provider layout; public content will not be copied or merged into these files;
- If there is no provider content configured, no write or delete targets are generated for that provider, and existing files remain unchanged; `provision_ledger` records generated by version 1 will also not trigger deletions;
- Public files successfully managed by version 2 will generate `{"remove": true}` after the global content is set to an empty string via `PUT`; provider files successfully managed will generate the same instruction once the corresponding content is cleared or deleted. Successfully deleted files will have their records removed.
| Endpoint | Description |
| --- | --- |
| `GET /api/agents-md` | `{"global": {content, updated_at}, "providers": {opencode: {...}}}` (only lists configured diff sections) |
| `PUT /api/agents-md/global` | body `{content}`, replace the entire section → 200; an empty string means clearing the global content, the next sync will handle shared files according to version 2 registration |
| `PUT /api/agents-md/{provider}` | body `{content}`, diff section (provider name format `[a-z][a-z0-9_-]{0,31}`) |
| `DELETE /api/agents-md/{provider}` | only deletes provider content → 204; `global` is not accepted. If the provider file has been successfully managed according to version 2, the next sync will generate a delete command (backup as `.conductor-bak` before deleting), otherwise the original file is retained |
Error: 400 `bad_request` (provider name format / content not a string / attempt to DELETE `global`), 404 (deleting an unconfigured diff segment). Synchronization is automatically triggered after a successful write (§21).
## 19. Skills (Skill Pack)
One skill = one directory (`SKILL.md` is required, any additional files optional), metadata stored in SQLite, file contents stored in `$PODIUM_HOME/extensions/skills/<skill_id>/`. The distribution target is shared among three parties in `~/.agents/skills/` (skills are not differentiated by provider, only one list; a single physical write takes effect for all three). **Name cannot be changed after creation** (frontmatter name must match the registered name; renaming = delete and create new). Description is always extracted from the SKILL.md frontmatter and stored, manual modification is not allowed.
zip upload verification matrix (POST and PUT use the same set; failure 400 `skill_invalid`):
- The zip root must contain `SKILL.md`;
- The frontmatter `name` must match the name in the request (POST) / registration (PUT);
- Path security: absolute paths / `..` / drive letters / symlink entries are forbidden;
- Single file ≤ 5 MiB, entries per package ≤ 200, total unpacked size ≤ 20 MiB;
- Unified unpacking permissions: files 0644 / directories 0755 (ignore permission bits recorded in the zip).
| Endpoint | Description |
| --- | --- |
| `GET /api/skills` | List `{"items": [{id, name, description, file_count, created_at, updated_at}], "total"}` |
| `POST /api/skills` | Two creation modes (distinguished by Content-Type): `application/json` body `{name, content}` **Online creation** (content is the full SKILL.md text, single-file skill; frontmatter name must equal the request name, ≤ 5 MiB); `multipart/form-data` upload zip (`file` field, `?name=<distributed_name>` or `X-Skill-Name` header to specify name) → 201; name conflict 409 `skill_name_taken` |
| `GET /api/skills/{id}` | Metadata `files` (relative path and size) |
| `GET /api/skills/{id}/content?path=SKILL.md` | Read a text file inside the package; path validation follows the precedent of the workdir file interface (out-of-bounds / binary / non-existent → 400) |
| `PUT /api/skills/{id}/skill-md` | body `{content}`: only modifies SKILL.md (re-validate name consistency, re-extract description) |
| `PUT /api/skills/{id}` | multipart upload zip **full replacement** (same validation as POST, frontmatter name = registered name) |
| `DELETE /api/skills/{id}` | Delete (directory and lines) → 204; distribution cleanup in the next synchronization cycle (only names in the ledger will be deleted, user-created content with the same name remains) |
## 20. (Removed) Custom Agent
The custom agent feature has been completely removed (2026-11-07, GitLab Issue #65: Among the three providers, only opencode supports this dimension, and the product standard will not make individual customizations). The `/api/custom-agents` series of endpoints and the `custom_agents` table have been taken offline together (in schema v14, the table is deleted and the ledger entries with `kind='agents'` are cleared); files that have been distributed to `~/.config/opencode/agents/` will no longer be managed synchronously (they remain in place and can be manually deleted as needed).
## 21. Synchronization (Triggers and States)
After successfully writing an endpoint (POST / PATCH / PUT / DELETE in §17–§19), **automatic triggering** of synchronization occurs—an asynchronous task, the API does not wait for completion; podium will run a round after startup (with an empty manifest resulting in zero targets and zero writes); there is also a manual trigger entry. At most one round of `baton sync` runs at the same time (mutually exclusive. Pending re-runs: new triggers during the ongoing process only set a flag, and a supplementary run is automatically executed after the current round ends).
| Endpoint | Description |
| --- | --- |
| `POST /api/sync` | Manual trigger; body can optionally include `{providers: [name]}` to limit the scope of this run (names are not validated for actual existence, following the same precedent as thought_level; actual validity is checked against the metadata list during manifest computation) → **202** `{"run_id": "sy_...", "status": "running"}`; if already in progress, 202 `"status": "queued"` |
| `GET /api/sync` | Recent status `{"running", "current_run_id", "last_run": {id, trigger, status, started_at, finished_at, result}, "history": [...]}`; `?limit=N` to attach history (default 10, maximum 100) |
`status` values: `running` (in progress) / `success` (all providers OK) / `partial` (partial failure) / `failed` (complete failure or cannot execute: metadata collection failed → distribution layout cannot be determined; baton sync timeout / output has no valid result). `result` = the outer structure of `baton sync --json` (by provider and by target action: written / unchanged / removed / skipped / failed, detail is readable; **contains only names and paths, without any configuration values**).
Ledgers and delete semantics (complete action table matching §§17–19):
| Scene | Behavior |
| --- | --- |
| Fresh installation (list empty) triggers synchronization | manifest has no target, baton writes no files (first installation zero side effects) |
| Delete an MCP server | In the next synchronization, remove it from the target file of the corresponding provider (name from ledger) |
| Remove a server's distribution scope from one provider | On the next synchronization, remove that provider's override when the entry has no base value and remains enabled |
| `enabled=false` | Omit the entry from the manifest and exempt it from difference deletion, leaving the last written target file unchanged |
| After the scope shrinks, it pauses again (stacking) | The old entries of this company will not be cleaned up temporarily (pause exemption is prioritized); After reactivation, the next round of supplementary cleanup will be done |
| Delete skill | Next round synchronously delete the corresponding target directory (only names within ledger; user-created content with the same name is not in ledger and will never be deleted) |
| Delete a certain AGENTS.md Difference segment (global segment also empty) | ledger with lines → cleanup command deletes the command file (removed, backup before deletion) and deletes lines; No line → No keys or files are touched |
| User manually modifies provider configuration file | Next synchronization overrides based on podium (recoverable with '.conductor-bak')—the established cost of 'podium one-way authority' |
| User-created non-managed entries | key-merge / dir-overlay must be kept untouched |
| Partial failure in a certain round (partial) | Failed (provider, kind) Ledger not moving this round; Next full entries difference set remove recalculation automatically restores consistency |
| A round of pause for all entries | manifest without this kind Target → ledger remains unchanged (not aligned to empty list), then DELETE pauses entries can still be cleaned up by difference |
skills Name conflict hint: Each proprietary skills directory (kimi `~/.kimi-code/skills/`, zcode `~/.zcode/skills/`) takes priority over the shared directory `~/.agents/skills/` — if a user manually creates a skill with the same name in the proprietary directory, it will override the version distributed in the shared directory; directories outside the listed ones are not synchronized, and this shadowing is caused by the user side.
## 22. Conductor account local interface (remote access, work item 288)
Podium can optionally connect to Site for remote Web and native-client access. This section is the **Podium local** management interface: the Stand menu and `podium account` / `podium remote` CLI commands use it to manage Site login, registration, and connection state. The "Remote Access Connector" section of `architecture.md` defines Podium's outbound tunnel and forwarding behavior. The separate `conductor-site` repository owns the public service protocol at `docs/api.md`; this section remains authoritative for Podium's loopback-only local management API.

**Security Model**: These four endpoints accept only loopback connections. The loopback check runs before the general `/api/*` credential check, so an external request receives 403 even if it carries the correct local Basic or API-token credential. Configured local credentials still apply to loopback requests. The Site proxy and the Podium connector both reject `/api/conductor/*`, so these endpoints cannot be called through the remote service proxy. Error responses use `{"error": {"code", "message"}}`.

Site account login and remote configuration are separate operations. Login obtains a personal access token (PAT) without changing the saved remote-access preference. When that preference is on, Podium uses the PAT and a durable registration key to obtain a reverse token for `/connect/v1` and starts the connector. When the preference is off, login does not register or connect.
**Local paths accessible via the proxy** (Conductor only allows the targets listed in the table under the `/p/{service_id}` prefix; connectors perform a second check on local paths using the same rules; paths containing backslashes, empty segments `//`, or `.` / `..` segments are all rejected):
| Local Path | Allowed Methods | Description |
|---|---|---|
| `/web`, `/web/{tail}` | GET / HEAD | Musical static resources |
| `/api/{tail}` | GET / HEAD / POST / PUT / PATCH / DELETE | Public API; `/api/internal/*` (internal execution interface) and the native management `/api/conductor/*` in this section **are never forwarded** |
| `/ws/client`, `/ws/terminal` | GET (upgrade) | Two client WebSockets; `/ws/baton` and the rest `/ws/*` are rejected |
Any other paths are not within the scope of the proxy; the proxy does not provide forwarding for arbitrary target URLs. Remote request headers are filtered according to a fixed whitelist (`Cookie` / `Authorization` / forwarding headers are not sent to the local machine; the `token` parameter in the query string is removed), and local credentials are only attached by the connector.
### 22.1 Status Query
`GET /api/conductor/account` → **200**:

```json
{
  "remote_enabled": false,
  "conductor_url": null,
  "account_email": null,
  "service_id": null,
  "account_status": "signed_out",
  "connection_status": "disabled"
}
```

`account_status` has four values:

| Value | Meaning |
|---|---|
| `signed_out` | No stored Site account. |
| `signing_in` | One device-code login is waiting for browser approval. |
| `signed_in` | The stored PAT has not expired. |
| `expired` | Account metadata remains, but the PAT is missing, expired, or rejected. The user may sign in again to the same Site and account, or sign out to remove the record. |

`connection_status` has four independent values:

| Value | Meaning |
|---|---|
| `disabled` | Remote access is off. Account and registration credentials are retained. |
| `login_required` | Remote access is on, but there is no usable reverse-token registration. Sign in or explicitly enable remote access again as indicated by `account_status`. |
| `connected` | The outbound tunnel completed its handshake and can accept proxy requests. |
| `disconnected` | A registration exists, but the tunnel is not ready. Normal network failures retry with random jitter after 1, 2, 4, 8, 16, and then 30 seconds. |

`account_email` and `service_id` are nullable. A PAT can expire while an existing reverse tunnel remains connected, so callers must display the account and connection states separately.
### 22.2 Remote Configuration
`PUT /api/conductor/remote`, body
`{"remote_enabled": bool, "conductor_url": string|null, "device_name": string|null, "configuration": object|null}`
→ **200** with the same object as §22.1. `device_name` is optional; when present, its trimmed length must be 1–80 characters.

When Stand supplies `configuration`, Podium validates the host, port,
authentication pair, boolean settings, LLM settings, and remote values. It
also validates the Site against any pending login or stored account before
atomically replacing the complete configuration. Validation failure leaves
the previous file unchanged. Other clients may omit `configuration`; Podium
then updates the two remote fields while preserving all other fields in the
existing file.

`conductor_url` must be an HTTPS origin without user information, a path, a query, or a fragment; a single trailing slash is removed. It may be null only when disabling an unconfigured instance. Changing Site while a login is pending or an account record exists returns 409 and requires sign-out first.

Setting `remote_enabled=false` saves the preference and stops the tunnel while retaining the Site account and registration. Setting it to `true` saves the preference even when signed out. If a valid account is available and no registration exists, Podium uses the saved or supplied device name to request a reverse token and saves the complete registration. A saved registration connects without using the PAT. Missing credentials, registration failure, or network failure do not undo the saved preference; `account_status` and `connection_status` report why the connector is not ready.

Configuration failures include 400 for invalid fields, 409 when the Site cannot be changed, and 500 when the local file cannot be saved or read. Registration and network failures leave the configuration saved and appear through `account_status` and `connection_status`; they do not turn this configuration response into a failure. Local API authentication can independently return 401.
### 22.3 Initiate Login (Browser Device Authorization)
`POST /api/conductor/account/login`, body
`{"device_name": string, "site_url": string|null}` → **201**:
```json
{
  "verification_url": "https://<site>/activate?code=AB3DEFGH",
  "user_code": "AB3DEFGH",
  "expires_at": "2026-11-23T10:00:00.000Z"
}
```

`device_name` is required and its trimmed length must be 1–80 characters. `site_url` is optional and follows the same HTTPS-origin rules as `conductor_url`; when absent, Podium uses the stored Site address. The response intentionally omits the private device code and the polling interval.

Podium keeps the private device code only in memory and polls Site until the five-minute request expires. The verification page preserves the code while the user signs in with password, Google, GitHub, or configured OIDC, then asks the user to approve this Podium. Approval returns one PAT and account identity. Podium reports `signed_in` only after the complete credential record has been stored. Login does not modify `remote_enabled` or `conductor_url`. If the saved preference is on, Podium then registers the service when needed and starts the connector; otherwise it makes no registration request.

Only one login can be pending for a Podium home. Another request or an already valid account returns 409. A missing or invalid Site address or device name returns 400; Site rate limiting is returned as 429; an unreachable Site returns 503. A failed or expired login releases the pending request so the caller can start another one. Re-login may replace the PAT only for the same Site and account. Approval by a different account is rejected and the newly issued PAT is revoked.
### 22.4 Log Out
`DELETE /api/conductor/account` → **204**. Podium serially stops the tunnel, deletes this installation's device with its reverse token when registered, revokes this installation's PAT when present, disables remote access, and clears the local account record. It does not revoke another installation's PAT or device.

If Site reports that the device or PAT no longer exists, sign-out continues. If Site is unreachable, Podium returns 503 `service_offline` and retains the remaining state for another attempt. If a registration result may have been lost, a valid PAT and the saved registration key are used to recover the same device before deletion. If no usable credential remains, Podium clears local state and the user must remove any remaining registration from the Site service list. A pending login is cancelled first; if no stored account exists, the request returns 409.
### 22.5 CLI

```text
podium account login [--site URL] [--device-name NAME] [--no-browser]
                       [--host HOST] [--port PORT]
podium account status [--host HOST] [--port PORT]
podium account logout [--host HOST] [--port PORT]
podium remote enable [--device-name NAME] [--host HOST] [--port PORT]
podium remote disable [--host HOST] [--port PORT]
```

All commands call a **running** Podium. `--host` and `--port`, or
`PODIUM_HOST` and `PODIUM_PORT`, select the local management listener; they do
not select Site. A wildcard listener is dialed through loopback, and a
non-loopback `--host` is rejected. `account login --site` selects Site.

The login command always prints the verification link, short code, and expiry,
then waits for approval. It tries to open the local browser unless
`--no-browser` is present. Browser opening does not change polling. Successful
login prints the account email; network errors, expiry, timeout, and approval
failure return a nonzero exit status. `remote enable` and `remote disable`
update only the remote switch and print the resulting connection state.

### 22.6 Persistence and credential boundaries

`<home>/stand.json` is the complete Podium configuration edited by Stand. It
includes `remote_enabled` and `conductor_url` with the local listener,
authentication, and optional LLM title fields. When Podium is running, Stand
sends the complete object to the remote management API, which validates it
and atomically replaces the file with mode 0600. Podium also reads it directly
at startup, and remote management clients that send only remote values
preserve unrelated fields.

`<home>/remote.json` contains only non-secret account and registration
metadata: `account_id`, `account_email`, `pat_expires_at`, `device_name`,
`device_id`, `service_id`, and the explicit reauthorization state. Podium
writes it atomically with mode 0600. Older files that contain
`remote_enabled` and `conductor_url` remain readable. Stand preserves the
absence of those fields in `stand.json` until a running Podium supplies the
legacy values or the user explicitly edits them.

The complete credential record also contains the PAT, reverse token, and
registration key. macOS stores the record in a home-specific login Keychain
item. Other platforms store it in `<home>/remote-credentials.json` with mode
0600 and atomic replacement. The local management API never returns these
three values. On startup, the credential record repairs matching non-secret
metadata in `remote.json` before a saved remote connection starts. Login and
registration do not rewrite `stand.json`.

## 23. Inbound Streamable HTTP MCP

Podium exposes a fixed MCP tool catalog for agents that need to work with sessions and orchestration templates. The endpoint is `POST /mcp` on the same listener as the REST API. For example, a local Podium instance listening on port 4099 uses `http://127.0.0.1:4099/mcp`.

The catalog contains exactly the 12 tools documented in sections 23.4 and 23.6. REST endpoints for health checks, configuration, statistics, files, and service administration are not MCP tools. Adding another REST endpoint does not add a tool.

### 23.1 Transport, authentication, and initialization

- The protocol version is `2025-11-25`, using Streamable HTTP with one JSON-RPC message per request. Ordinary requests return one JSON object. The one documented exception is `get_turn` with `monitor: true`, which returns a Server-Sent Events stream (see §23.2a).
- A POST body contains one JSON-RPC request, notification, or response. After the protocol-version check passes, Podium accepts a client notification or response matching these rules with HTTP 202 and an empty body:
  - A notification carries a string `method` and no `id`. This covers `notifications/initialized`, `notifications/cancelled`, `notifications/roots/list_changed`, and any other client notification. The method is not dispatched, so a `tools/call` without an `id` executes no tool.
  - A client response message carries no `method` and exactly one of `result` (an object) or `error` (an object with a numeric `code` and a string `message`). Its `id` may be omitted; when present it must be a string or integer. Podium accepts the message with HTTP 202 and an empty body without reading its content.
- Podium does not inspect notification `params` at this transport layer. An initialized notification whose `params` value is not an object also receives HTTP 202 with an empty body. A notification or response with a missing or unsupported version header keeps returning the existing HTTP 400 version error.
- Every request uses `Content-Type: application/json`. The Accept header must explicitly offer both `application/json` and `text/event-stream` with a nonzero q value. A media range with `q=0` is not acceptable, and wildcard ranges do not replace the two explicit media types. Each comma-separated media range is judged separately: the type name before the first semicolon is trimmed, lowercased, and compared exactly; a missing `q` parameter means `q=1`; a `q` value must follow the HTTP qvalue grammar: `0` or `1`, each optionally followed by a decimal point and up to three digits, and after a `1` only zeros may follow; `;q`, `;q=`, an empty value, a malformed value, an out-of-range value, or a repeated `q` makes that range unacceptable; other parameters are ignored. When a media type appears more than once, one acceptable range with a nonzero q value is enough. A request whose Accept header fails this judgment returns the existing HTTP 406 `not_acceptable` error.
- Requests after initialization include `MCP-Protocol-Version: 2025-11-25`. A missing version header falls back to `2025-03-26`, which this server rejects with HTTP 400 and a list of supported versions.
- `GET`, `HEAD`, and `DELETE` return HTTP 405 with `Allow: POST`. Query parameters are not accepted on `/mcp`.
- The endpoint uses the same Basic or Bearer credentials as the public Podium API. When no credentials are configured, only a loopback peer may connect.
- An absent `Origin` header is accepted. When present, the origin must exactly match the configured concrete CORS origin or a local origin derived from the listener address and port. Wildcard, `null`, untrusted, and `Host`-derived origins are rejected.

Initialization request:

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"example-agent","version":"1.0"}}}
```

The result contains the selected `protocolVersion`, `serverInfo` with `name: "podium"` and the package version, and `capabilities: {"tools": {}}`. After successful initialization, the client must send `notifications/initialized` (without an `id`) even though Podium does not create MCP session state; Podium acknowledges it with HTTP 202 and an empty body. `ping` returns an empty result object.

### 23.2 Tool discovery, calls, and results

`tools/list` returns all 12 tools in name order without a `nextCursor`. Each item has an English `description`, a JSON Schema 2020-12 `inputSchema`, and annotations. The seven read tools set `readOnlyHint: true`; the five write tools set it to `false`; only `delete_template` sets `destructiveHint: true`.

A tool call has this form:

```json
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"list_sessions","arguments":{"limit":5}}}
```

`arguments` defaults to `{}`. A successful tool result has `isError: false` and places its documented object in `structuredContent`. `content` contains one text item with the same object encoded as compact JSON for clients that read only text content. A business or argument error still returns a successful JSON-RPC response, but the tool result has this form:

```json
{
  "isError": true,
  "structuredContent": {
    "status": 400,
    "error": {"code": "invalid_arguments", "message": "limit must be an integer"}
  }
}
```

Unknown methods use JSON-RPC error `-32601`. Methods for capabilities that Podium does not declare, including `resources/list` and `prompts/list`, also return `-32601`. Unknown tool names and invalid `tools/call` parameters use `-32602`. Malformed JSON uses `-32700`, and an invalid JSON-RPC request uses `-32600`.

### 23.2a Turn monitoring over SSE

`create_session` returns immediately. Pass its returned `session_id` and `turn_id` to `get_turn` with `monitor: true` to monitor that turn over a Server-Sent Events response instead of polling. The optional `after_seq` argument, an integer of at least 0 that defaults to 0, resumes the event cursor after a disconnect and is accepted only together with `monitor: true`. The default `get_turn` response remains a single JSON object. Argument, ownership, and existence errors return the ordinary JSON tool errors before any SSE byte is written.

After the checks pass, the monitoring response uses HTTP 200, `Content-Type: text/event-stream; charset=utf-8`, and `Cache-Control: no-cache, no-transform`. Every MCP JSON-RPC object in the stream uses `event: message` with one compact JSON `data` line. The stream carries no SSE `id:` or `retry:` field. Podium writes one `: keep-alive` comment immediately when the stream opens, so direct clients and proxies start receiving, and writes another whenever no other output arrives for 15 seconds; comments are not MCP messages. The response ends normally right after the final tool result.

Use the JSON-RPC fields, not the SSE event name, to distinguish the three frame kinds:

| Kind | Recognition | Meaning |
| --- | --- | --- |
| Turn status | `method` is `notifications/podium/turn_status`, no `id` | Full snapshot of the turn under `params.turn`, with the same fields as an ordinary `get_turn` result. `params.after_seq` is the highest event sequence scanned when the snapshot was taken. |
| Message content | `method` is `notifications/podium/message`, no `id` | One stored Baton content event, described below. |
| Final tool result | no `method`; `id` equals the original request ID | The ordinary `get_turn` tool result. The stream closes after it; nothing is sent afterwards. |

The turn status notification has this form:

```json
{"jsonrpc":"2.0","method":"notifications/podium/turn_status","params":{"session_id":"cs_example","turn_id":"tn_example","after_seq":42,"turn":{}}}
```

Podium sends an initial status right after the stream opens, a new status whenever the complete turn detail changes, and one final status after the terminal event even when it equals the last snapshot. Status notifications are snapshots of the turn at read time, not a replay of every historical state. A waiting turn usually remains `running` and is recognized through `wait_kind` and `waiting_request`; a failed turn stays recognizable through its `status`, `error_code`, and `error_message`.

The message notification preserves both complete `message` events and incremental `message_chunk` events. They are business content, not MCP logging notifications. Content blocks retain their original stored shape and are not converted to MCP ContentBlock types:

```json
{"jsonrpc":"2.0","method":"notifications/podium/message","params":{"session_id":"cs_example","turn_id":"tn_example","seq":43,"event_id":"01JDY8Z9W3AX5RF2VK6ZC8QTNB","ts":"2026-12-15T08:30:12.345Z","job_id":"jb_example","step_id":"step_example","subagent":null,"event":"message_chunk","data":{"message_id":"msg_example","role":"assistant","block_index":0,"content":{"type":"text","text":"Worked output"},"synthetic_message_id":false}}}
```

`params.seq` is the stored event sequence and doubles as the cursor value a later monitoring call passes as `after_seq`. Message frames are sent strictly in ascending event-sequence order; the initial status precedes the history, and the final status precedes the final tool result. Only Baton-produced `message` and `message_chunk` events produce this notification. Podium's own task inputs, continuation inputs, human answers, and the final-response event only advance the cursor without producing a notification. The monitoring stream is not a complete conversation history. Podium-generated user inputs and human answers are read through the existing list_messages tool with its paging fields. The final response remains available in the terminal TurnDetail's `response` field.

The final `structuredContent` is the same TurnDetail returned by an ordinary get_turn call. A failed, cancelled, or incomplete turn does not make the monitoring tool call fail; the tool call succeeds and the turn's own failure is expressed through the turn detail.

The stream stays open during a human wait. Submit the answer with a separate `submit_human_input` call; the following status snapshots show the answer's effect, and the turn keeps running the whole time.

To resume after disconnecting, call get_turn again with `monitor:true` and the last processed `after_seq`. Disconnecting monitoring does not cancel the turn; it only stops the stream. A monitoring call whose turn is deleted mid-stream ends with the ordinary `404 not_found` tool result. An unexpected storage or serialization failure ends the stream with a JSON-RPC `-32603` error carrying the original request ID and the fixed message `Turn monitoring failed`, without a stack trace.

Monitoring is a long-lived request. Disable the client's total request timeout for an unbounded human wait, or set it longer than the longest expected turn. Keep-alive comments only prevent inactivity timeouts; they do not disable or reset a total request timeout. Keep any read-inactivity timeout above the 15-second keep-alive interval, and configure the total and inactivity limits separately. Use ordinary get_turn polling when the client cannot provide suitable timeout settings. For the official MCP Python SDK 2.3.0, leave `ClientSession.read_timeout_seconds=None` to avoid a total request timeout. Its default 300-second SSE read timeout is an inactivity limit and is longer than the 15-second keep-alive interval.

### 23.3 Shared arguments and result fields

All tool arguments are top-level fields in `arguments`; unknown fields are rejected. IDs and names are non-empty strings. List tools accept `limit`, an integer from 1 through 100 with default 20, and `offset`, a non-negative integer with default 0. A list result is `{"items": [...], "total": N}`, where `total` is the complete count after filtering.

The session publish fields are:

| Field | Type | Meaning |
| --- | --- | --- |
| `text` | non-empty string | Plain-text task input. Exactly one of `text` or `prompt` is required. |
| `prompt` | non-empty array | Ordered content blocks. A text block is `{"type":"text","text":"..."}`. A resource link is `{"type":"resource_link","uri":"...","name":"..."}` with optional `name`. |
| `workdir` | non-empty string | Existing working directory. Required by `create_session`; optional for `publish_turn`. |
| `provider` | non-empty string | Provider for a normal session or turn. |
| `conductor_template` | non-empty string | Orchestration template name. `create_session` requires this field or `provider`. |
| `agent`, `model`, `thought_level` | non-empty string | Optional provider settings. |
| `auto_choose_enabled` | boolean | Whether supported automatic choice behavior is enabled. Defaults to `false`. |

Session and turn reads use these result objects:

| Object | Fields |
| --- | --- |
| Session summary | String fields `session_id`, `title`, `created_at`, and `updated_at`; nullable strings `last_turn_status`, `last_turn_created_at`, and `active_turn_id`; boolean `waiting_human`. |
| Session detail | All summary fields plus nullable strings `default_provider`, `default_model`, `default_workdir`, and `first_template_name`, and non-negative integer `queued_count`. |
| Turn summary | String fields `session_id`, `turn_id`, `status`, `created_at`, and `mode`; nullable strings `provider`, `template_name`, `prompt_summary`, `started_at`, and `finished_at`. Lists are newest first. |
| Turn detail | All summary fields plus `workdir`, `steps_total`, `auto_choose_enabled`, nullable execution settings, final response, error fields, stop information, duration, `wait_kind`, and `waiting_request`. |
| Message | Integer `id`; string identity, origin, role, text, and start fields; nullable attribution and end fields; boolean `synthetic_message_id`; and the original ordered `content` block array. |

Turn status values are `pending`, `running`, `completed`, `failed`, `cancelled`, and `incomplete`. A waiting turn can remain `running`. `wait_kind` is `declared`, `agent_question`, or `null`.

### 23.4 Session tools

| Tool | Description | Arguments | Successful result |
| --- | --- | --- | --- |
| `list_sessions` | Lists sessions in the existing session order and optionally filters by a title or session ID substring. | Optional `q`, `limit`, `offset`. Blank `q` means no filter. | Paged session summaries. |
| `get_session` | Reads one session, including its active turn and queued task count. | Required `session_id`. | Session detail. |
| `create_session` | Creates a session and immediately publishes its first task. This changes state. | Publish fields; `workdir` and either `provider` or `conductor_template` are required. | `session_id`, `turn_id`, and `status: "pending"`. |
| `publish_turn` | Publishes another task to an existing session. When the session is busy, it queues one request instead of creating a turn immediately. | Required `session_id` and publish content; other publish fields are optional. | Either `turn_id` with `status: "pending"`, or `queue_id` with `status: "queued"`. A queued result has no `turn_id`. |
| `list_turns` | Lists one session's turns newest first with optional filters. | Required `session_id`; optional `provider`, `mode` (`single` or `orchestrated`), `limit`, `offset`. | Paged turn summaries. |
| `get_turn` | Reads a turn's result, errors, and current user question. Present the question and options before submitting the user's actual answer. With `monitor: true` the reply is an SSE stream (§23.2a) that stays open until the turn reaches a terminal status; `after_seq` resumes the event cursor after a disconnect. | Required `session_id` and `turn_id`; optional `monitor` (boolean, default `false`) and `after_seq` (integer of at least 0, default 0; accepted only with `monitor: true`). | Ordinary call: turn detail. Monitor call: an SSE stream ending with the same turn detail as the final tool result. A turn that does not belong to the session returns 404. |
| `list_messages` | Lists messages for a session or, when `turn_id` is present, one owned turn. | Required `session_id`; optional `turn_id`, `limit`, `offset`. | Paged messages in the stored message order. |
| `submit_human_input` | Submits the user's actual answer to the current question and may resume work. Read the current question with `get_turn` immediately before calling it. | Required `session_id`, `turn_id`, and exactly one answer form described below. | `job_id` and job `status`, which is `running`, `completed`, or `waiting_input`. |

`waiting_request` contains `request_id`, `kind`, `title`, `description`, and `options`. It can also contain `phase`, `inputs`, or `questions`. Preserve question order and option strings when presenting them to the user.

Use the matching answer form:

| Current request | Tool arguments in addition to the two IDs |
| --- | --- |
| Declared `verdict` wait | `verdict` with the exact option selected by the user. |
| Declared `input` wait | `text` with the user's non-empty answer. |
| One agent question | `choice` with an exact option, optionally with `text`; an ordinary question also accepts `text` alone. |
| Two or more agent questions | `answers`, with one object per question in the same order. Each object has `choice`, `text`, or both. A multi-select choice is a string array. |
| User explicitly declines an ordinary agent question | `decline: true` by itself. Permission requests must use one of their actual option strings instead. |

When a declared two-stage request returns `waiting_input`, call `get_turn` again, show the second question, and submit its text answer. A wait that already ended returns `409 not_waiting`; do not resubmit the old answer.

### 23.5 Session tool invocation examples

Each line below is one complete JSON-RPC request. IDs and paths are illustrative.

```jsonl
{"jsonrpc":"2.0","id":10,"method":"tools/call","params":{"name":"list_sessions","arguments":{"q":"review","limit":5,"offset":0}}}
{"jsonrpc":"2.0","id":11,"method":"tools/call","params":{"name":"get_session","arguments":{"session_id":"cs_example"}}}
{"jsonrpc":"2.0","id":12,"method":"tools/call","params":{"name":"create_session","arguments":{"provider":"codex","workdir":"/project","text":"Review this change."}}}
{"jsonrpc":"2.0","id":13,"method":"tools/call","params":{"name":"publish_turn","arguments":{"session_id":"cs_example","text":"Check the updated tests."}}}
{"jsonrpc":"2.0","id":14,"method":"tools/call","params":{"name":"list_turns","arguments":{"session_id":"cs_example","mode":"single","limit":20}}}
{"jsonrpc":"2.0","id":15,"method":"tools/call","params":{"name":"get_turn","arguments":{"session_id":"cs_example","turn_id":"tn_example"}}}
{"jsonrpc":"2.0","id":16,"method":"tools/call","params":{"name":"list_messages","arguments":{"session_id":"cs_example","turn_id":"tn_example","limit":20}}}
{"jsonrpc":"2.0","id":17,"method":"tools/call","params":{"name":"submit_human_input","arguments":{"session_id":"cs_example","turn_id":"tn_example","choice":"Approve"}}}
```

### 23.6 Template tools

| Tool | Description | Arguments | Successful result |
| --- | --- | --- | --- |
| `list_templates` | Lists template names and timestamps for selection. | Optional `limit`, `offset`. | Items with `name`, `created_at`, and `updated_at`, plus `total`. |
| `get_template` | Reads a complete template and its revision. Use that revision when saving or deleting the template. | Required `name`. | `name`, complete `body`, 64-character lowercase hexadecimal `revision`, `created_at`, and `updated_at`. |
| `save_template` | Creates or edits a complete template. This changes state. | Required `body`; an edit also requires `original_name` and `revision` together; optional `request_id`. | Save result described below. |
| `delete_template` | Permanently deletes the specified template revision. Deletion fails when another template refers to it. | Required `name` and `revision`; optional `request_id`. | `deleted`, `replayed`, and `committed: true`. |

A template `body` requires non-empty `name` and `entry` strings and a non-empty `steps` object keyed by step ID. Optional top-level fields are `final_response`, `timeout_seconds`, `max_parallel`, `on_abnormal_exit`, `max_resume_depth`, `formatter`, and `inputs`. Step fields and routing rules follow [the template specification](templates.md). Podium applies the complete template validator when saving.

Create by passing `body` without `original_name` or `revision`. Edit by reading the current template with `get_template`, modifying the returned complete `body`, and passing both the returned `name` as `original_name` and the returned `revision`. A rename puts the new name in `body.name` while `original_name` remains the old name.

The revision is the SHA-256 fingerprint of the stored body and canvas snapshot. Podium compares it inside the same write transaction. A changed body or canvas produces `409 template_changed`; re-read before preparing another edit. MCP edits preserve the stored canvas, and new templates use a null canvas.

`request_id` is optional. Supply the same non-empty value when retrying the same write after an uncertain connection result. Reusing it with different arguments returns `409 request_id_conflict`.

A save result contains `name`, `committed: true`, `replayed`, `current`, nullable `revision`, `affected_parents`, `warnings`, and structured validation `issues`. A replay with `current: false` describes an older result that is no longer current. Re-read before using its name or revision.

### 23.7 Template tool invocation examples

The edit example uses the revision returned by request 21. A successful edit changes the revision, so request 23 reads the template again and the delete example uses that new revision. The two revision strings below are distinct placeholders for those two reads.

```jsonl
{"jsonrpc":"2.0","id":20,"method":"tools/call","params":{"name":"list_templates","arguments":{"limit":20,"offset":0}}}
{"jsonrpc":"2.0","id":21,"method":"tools/call","params":{"name":"get_template","arguments":{"name":"review"}}}
{"jsonrpc":"2.0","id":22,"method":"tools/call","params":{"name":"save_template","arguments":{"body":{"name":"review","entry":"check","steps":{"check":{"provider":"codex","config":"Review the proposed changes."}}},"original_name":"review","revision":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef","request_id":"save-review-2"}}}
{"jsonrpc":"2.0","id":23,"method":"tools/call","params":{"name":"get_template","arguments":{"name":"review"}}}
{"jsonrpc":"2.0","id":24,"method":"tools/call","params":{"name":"delete_template","arguments":{"name":"review","revision":"fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210","request_id":"delete-review-1"}}}
```

For creation, omit `original_name` and `revision`:

```json
{"jsonrpc":"2.0","id":25,"method":"tools/call","params":{"name":"save_template","arguments":{"body":{"name":"review","entry":"check","steps":{"check":{"provider":"codex","config":"Review the proposed changes."}}}}}}
```

### 23.8 Business errors

Known tool failures preserve the HTTP-style status, error code, message, and any structured details inside the tool result.

| Status and code | Meaning |
| --- | --- |
| `400 invalid_arguments` | Tool fields have the wrong names, types, combinations, or values. |
| `400 template_invalid` | The template validator rejected the body. Details retain validation errors and issues. |
| `404 not_found` | A requested session, turn, or read-only template resource does not exist or is not owned by the supplied parent. |
| `404 template_not_found` | A template selected for a write no longer exists. |
| `409 not_waiting` | The turn is no longer waiting for an answer. |
| `409 template_exists` | A create or rename would use an existing template name. |
| `409 template_changed` | The supplied revision does not match the current body and canvas. |
| `409 template_in_use` | Another template refers to the template selected for deletion. Details list each reference with `template`, `step_id`, and `path`. |
| `409 request_id_conflict` | The same write request ID was previously used with different arguments. |

Unexpected failures return a general message without a stack trace. HTTP authentication and transport failures occur before JSON-RPC dispatch and use the normal API error object.

## 24. Hosted Podium Mode and Private API

Hosted Podium mode lets Site admit and observe enterprise tasks through a private API while every Podium instance uses the shared PostgreSQL runtime store. This API is for Site-to-Podium traffic inside the enterprise runtime cluster. It is not an enterprise customer API.

### 24.1 Startup configuration and public write restrictions

Hosted mode is enabled only when all five settings below are present. A partial configuration stops startup with a configuration error.

| Environment variable | Meaning |
| --- | --- |
| `PODIUM_MANAGED_DATABASE_URL` | PostgreSQL connection URL used by the Podium runtime store and hosted operation store. |
| `PODIUM_MANAGED_ENTERPRISE_ID` | Enterprise UUID applied to every PostgreSQL connection. |
| `PODIUM_MANAGED_INSTANCE_ID` | Stable runtime instance UUID. |
| `PODIUM_MANAGED_BOOT_ID` | UUID for the current instance boot. A restart must use a new value. |
| `PODIUM_MANAGED_TOKEN` | Bearer token accepted only by the private hosted API. |

`PODIUM_MAX_BATON_PROCESSES` sets both the instance admission limit and the shared Baton process limit. Hosted mode disables automatic continuation after a Podium restart. An accepted operation with `ever_spawned: false` waits for Site to repeat the same `PUT`; Podium then resumes that operation once with the same operation, session, and turn identifiers if its deadline has not passed. An operation with `ever_spawned: true` is never run again after a restart. Recovery records it as `incomplete` with `error.code: "runtime_restarted"`; a later task may use the same session only after its confirmed checkpoint can be restored.

When hosted mode is active, task-changing requests to `/api/sessions...` and `/mcp` return `403 managed_mode_required`. Read requests remain available under their existing authentication rules. Site must use `/api/managed/v1` for hosted task changes.

### 24.2 Authentication, boot identity, and `owner_epoch`

Every private request requires both headers below:

```http
Authorization: Bearer <PODIUM_MANAGED_TOKEN>
X-Podium-Boot-ID: <current boot UUID>
```

Missing or invalid Bearer credentials return `401 unauthorized`. A boot ID that differs from `PODIUM_MANAGED_BOOT_ID` returns `409 instance_restarted`.

Task admission and answer submission also require:

```http
X-Podium-Session-Epoch: <non-negative integer>
```

Site increments `owner_epoch` when it assigns a Site session to another instance or boot. Before a hosted write, Podium locks the matching `enterprise_agent_sessions` row and verifies all three values: `owner_instance_id`, `owner_boot_id`, and `owner_epoch`. A mismatch returns `409 stale_session_owner`.

The epoch is not a task revision or an idempotency key. An operation keeps its UUID when ownership changes. The epoch prevents a previous owner from changing runtime records after a newer owner has been recorded. PostgreSQL write triggers apply the same check to session-owned runtime tables, so an internal Store write cannot bypass the API check.

`GET` and `DELETE` operation requests do not carry an epoch. They still require the current boot header. Reads do not change execution state, and cancellation is serialized against the operation record in PostgreSQL.

### 24.3 Private endpoints

| Method and path | Required extra header | Success | Purpose |
| --- | --- | --- | --- |
| `PUT /api/managed/v1/tasks/{operation_id}` | `X-Podium-Session-Epoch` | `202` for a new operation; `200` for a replay | Admit one task or replay the same admission. |
| `GET /api/managed/v1/tasks/{operation_id}` | None | `200` | Read the persisted operation without synchronizing or changing it. |
| `DELETE /api/managed/v1/tasks/{operation_id}` | Optional `X-Podium-Cancel-Reason` | `200` | Cancel an operation. The reason is `user_cancelled` by default and may be `deadline_exceeded`. |
| `POST /api/managed/v1/tasks/{operation_id}/answers` | `X-Podium-Session-Epoch` | `202` | Submit one answer to the current waiting revision. |
| `GET /api/managed/v1/runtime` | None | `200` | Read admission and Baton process counts for the instance. |
| `PUT /api/managed/v1/admission` | None | `200` | Set the instance admission state during runtime scaling. |

`operation_id` is a UUID supplied by Site. Repeating `PUT` with the same operation UUID and the same JSON content returns the original operation and never starts a second turn. Reusing the UUID with different content returns `409 operation_conflict`. A cancellation received before admission creates a durable cancelled operation; a later `PUT` returns that record and does not start work.

Only one active operation may exist for a Site session. `session_seq` must increase for each newly admitted operation. Podium rejects concurrent work with `409 session_busy` and a repeated or older sequence with `409 sequence_conflict`. Admission also verifies that the instance still accepts work, the instance has capacity, the current owner is valid, and the session directories have not changed.

The admission-state request is:

```json
{"state":"draining","scale_operation_id":"84aa512c-a743-4dc1-ae80-187a79576a77"}
```

`state` is `active` or `draining`, and `scale_operation_id` is the UUID of the Site scaling operation. The response is `{"state":"draining"}`. Podium persists the state in PostgreSQL and rejects a stale notification that would replace a newer scaling operation. `draining` rejects newly reserved work but still allows an operation reserved before draining to be replayed, and it does not interrupt operations in `running`, `waiting_input`, or `checkpointing`. Site marks an instance `stopped` only after it has confirmed that the instance processes have ended; `stopped` is not accepted by this endpoint.

### 24.4 Admission request and operation response

A task admission body has this form:

```json
{
  "site_session_id": "7cf80bc7-f25b-49f5-93fb-bb509986104a",
  "session_seq": 3,
  "podium_session_id": "cs_existing_or_null",
  "text": "Run the enterprise task.",
  "provider": "codex",
  "model": "gpt-example",
  "agent": null,
  "thought_level": null,
  "workdir": "/data/sessions/7cf80bc7-f25b-49f5-93fb-bb509986104a/workspace",
  "provider_home": "/run/conductor/sessions/7cf80bc7-f25b-49f5-93fb-bb509986104a/provider-home",
  "deadline_at": "2030-01-01T00:00:00Z",
  "llm": {
    "endpoint_id": "4bd02ed6-25f5-4f67-98af-6299d1a6ea9c",
    "revision": 2,
    "auth_mode": "token",
    "protocol": "openai_responses",
    "base_url": "https://llm.example.test/v1",
    "api_key": "runtime-secret"
  }
}
```

`site_session_id`, `text`, `provider`, `model`, `workdir`, and `provider_home` are required non-empty strings. `site_session_id` must be a UUID, and `session_seq` must be a positive integer. `podium_session_id` may be null on first admission; Podium then creates the Podium session ID and returns it as `session_id`. `agent` and `thought_level` may be null. `deadline_at` must include a time zone.

`workdir` and `provider_home` must be absolute. The provider directory has one allowed value for each Site session:

```text
/run/conductor/sessions/<site_session_id>/provider-home
```

The LLM object requires a UUID `endpoint_id`, a positive `revision`, non-empty `protocol` and `base_url`, and `auth_mode: "token"`. `api_key` is required and must be a non-empty string from 1 through 8192 UTF-8 bytes; omission, null, and an empty string are invalid. If a previously admitted operation reaches provider authentication without a non-empty Token, it ends as `failed` with `provider_auth_missing`. Hosted mode rejects account, OAuth, and device-code authentication with `400 unsupported_auth_mode`. Podium redacts the API key from the stored request copy and supplies the credential only to the isolated provider process environment.

Operation responses use this complete shape:

```json
{
  "operation_id": "78275aa2-c719-4b3e-9cb9-0f9b4a8131c8",
  "site_session_id": "7cf80bc7-f25b-49f5-93fb-bb509986104a",
  "session_seq": 3,
  "session_id": "cs_example",
  "turn_id": "tn_example",
  "state": "running",
  "boot_id": "954bf7bb-682b-419f-b42d-d410f32b4c7b",
  "owner_epoch": 8,
  "ever_spawned": true,
  "processes_reaped": false,
  "phase": "executing",
  "checkpoint_generation": null,
  "waiting_revision": null,
  "waiting": null,
  "response": null,
  "error": null,
  "updated_at": "2030-01-01T00:00:01+00:00"
}
```

Operation states are `accepted`, `running`, `waiting_input`, `checkpointing`, `completed`, `failed`, `cancelled`, and `incomplete`. Terminal states are the last four values. When an operation is waiting, the top-level `waiting_revision` is the UUID to return as `expected_waiting_revision`; `waiting` contains the provider request and does not replace that revision field. Both fields are null when the operation is not waiting. `phase` is null or `restoring`, `executing`, or `checkpointing`.

An answer body contains UUID fields `answer_id` and `expected_waiting_revision`, plus an `answer` object with exactly one of `text`, `choice`, `answers`, or `decline`. `decline`, when used, must be `true`. Reusing an answer ID with different content returns `409 answer_conflict`; an obsolete waiting revision returns `409 not_waiting`.

The runtime response contains `instance_id`, `boot_id`, `ready`, `max_baton_processes`, `admitted_turns`, `live_baton_processes`, `spawn_reservations`, `waiting_jobs`, `failure_code`, and `updated_at`. `admitted_turns` counts operations in `accepted`, `running`, `waiting_input`, or `checkpointing`. The Baton counts come from the process limiter and are separate from admitted turns.

### 24.5 Cancellation and deadlines

The deadline starts when Site accepts the enterprise task, so time spent in the Site queue and in `waiting_input` counts toward it. Podium persists `deadline_at` and enforces it independently after admission, including while Site is disconnected. Site may also send `DELETE` with `X-Podium-Cancel-Reason: deadline_exceeded`; both paths use the same persisted cancellation result.

If the deadline has already passed when `PUT` is admitted, Podium records `state: "cancelled"` with `error.code: "deadline_exceeded"` and does not start a turn. If the deadline passes after work starts, Podium stops the operation, reaps its processes, and saves the provider checkpoint before it commits the same private result. The private protocol has no `timed_out` state. Site maps the confirmed `cancelled` and `deadline_exceeded` combination to its public `timed_out` task state.

The first cancellation reason that starts termination is retained. A later user cancellation or deadline notification cannot replace it. If `completed`, `failed`, or `incomplete` was committed first, a later `DELETE` or deadline does not change that terminal result. A cancellation received during `checkpointing` also leaves the staged execution result unchanged and waits for checkpoint completion.

Until termination, process reaping, and required checkpoint saving are confirmed, Site keeps the session and admission reservation. A request timeout, lost connection, or missing observation does not authorize Site to release capacity or run the same operation elsewhere.

### 24.6 PostgreSQL runtime backend

Hosted mode replaces the local SQLite runtime database with PostgreSQL. Both the normal Podium Store and hosted operation records use `PODIUM_MANAGED_DATABASE_URL`; Podium creates and selects the `podium_runtime` schema at startup. Standalone mode continues to use `$PODIUM_HOME/podium.db` and does not use this private API.

Every Podium runtime table has `enterprise_id` in its primary key. PostgreSQL row-level security is enabled and forced on all runtime tables, and each connection sets the current enterprise, instance, and boot identifiers. The policy permits only rows whose `enterprise_id` matches the connection setting.

Session-owned tables also have write triggers. A hosted execution attaches its Site session UUID and `owner_epoch` to the transaction before Store writes. The trigger locks the Site session ownership record and rejects missing, stale, or mismatched owner information. Operation admission, process-start marking, answer delivery, result staging, checkpoint commits, and restart recovery use PostgreSQL transactions and row locks rather than instance memory as their authority.

The PostgreSQL backend translates the existing Store query interface so the session, turn, job, message, event, binding, template, and statistics APIs continue to use the same Podium Store. A hosted deployment must not place a SQLite WAL database on the shared volume.

### 24.7 Provider checkpointing

Each hosted Site session runs provider state from its local provider directory under `/run/conductor/sessions/<site_session_id>/provider-home`. Confirmed immutable checkpoints are stored under `/data/provider-checkpoints/<site_session_id>/<generation>/`. Provider databases are never opened for active use from the shared checkpoint directory.

Before the first process starts, Podium reads the checkpoint pointer, manifest digest, bindings, base image identity, and provider versions from PostgreSQL. It verifies the manifest and every file, restores into a temporary local directory, and atomically replaces the provider directory. A session with no previous execution receives an empty provider directory. A session with previous execution but no valid confirmed checkpoint becomes `incomplete` with `session_state_unavailable`.

After execution reaches a result, Podium waits until all session processes have been reaped. It then stages the result in PostgreSQL, keeps the public operation in `state: "checkpointing"` and `phase: "checkpointing"`, and writes a new immutable checkpoint generation. The manifest contains the schema version, Site session UUID, generation UUID, operation UUID, `owner_epoch`, base image UUID, provider versions, native conversation bindings, and file metadata.

Checkpoint content excludes credentials, authentication files, logs, caches, temporary files, sockets, and PID files. Absolute paths, parent-directory traversal, duplicate paths, unsafe symbolic links, changed file digests, image mismatches, and provider-version mismatches are rejected.

After the files and manifest have been written and synchronized, Podium renames the temporary generation directory to its final UUID. One PostgreSQL transaction then verifies the current owner, updates `checkpoint_generation`, `checkpoint_manifest_sha256`, and `checkpoint_bindings`, replaces the active bindings, and commits the staged terminal result. PostgreSQL is the current-generation authority; no shared `latest` file is used.

If saving fails, the operation remains in `checkpointing`, preserves its staged result, and reports `provider_state_checkpoint_failed`. Repeating the same `PUT` schedules checkpoint saving again without rerunning the agent. Cancellation after result staging does not discard the staged result or the only local provider state. A boot that is lost during checkpointing is recovered as `incomplete` with `provider_state_checkpoint_failed`.

### 24.8 Hosted API errors

Hosted API errors use the standard `{"error":{"code":"...","message":"..."}}` object. Important hosted codes are:

| HTTP | Code | Meaning |
| --- | --- | --- |
| 400 | `bad_request` | A UUID, header, JSON body, path, timestamp, or field value is invalid. |
| 400 | `unsupported_auth_mode` | The LLM configuration does not use Token authentication. |
| 401 | `unauthorized` | The private Bearer token is missing or invalid. |
| 404 | `not_found` | The operation does not exist. |
| 409 | `instance_restarted` | The request or database record names another boot. |
| 409 | `stale_session_owner` | The instance, boot, or `owner_epoch` no longer owns the Site session. |
| 409 | `operation_conflict` | The operation UUID was already used with different admission content. |
| 409 | `admission_stopped` | The instance is not accepting new work. |
| 409 | `capacity_full` | The instance has reached its admitted-turn limit. |
| 409 | `session_busy` | The Site session already has an active operation. |
| 409 | `sequence_conflict` | `session_seq` did not increase. |
| 409 | `session_contract_conflict` | The session's Podium ID, work directory, or provider directory changed. |
| 409 | `not_waiting` | The operation is no longer waiting at the supplied revision. |
| 409 | `answer_conflict` | The answer UUID was already used with different content. |
