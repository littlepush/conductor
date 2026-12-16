---
name: conductor-api
description: Use Conductor's local HTTP API to create a session for a subtask and read its result.
---

# Conductor HTTP API for headless subtask sessions

This guide explains how to talk to Conductor over its local HTTP API without the Web UI: create a session for a subtask, poll the turn until it finishes, read its result, page through messages, and answer human questions the child session may raise while running. It covers only the session API needed for this flow. Template management, cancellation, and other features are out of scope here: template management has its own on-demand guide served at `/web/conductor-template/SKILL.md` on this same server (see the `conductor_template` field below), and the full API reference stays in `podium/docs/api.md` of the Conductor repository.

Read this guide only when you actually need to create a session for a subtask or read its result. Do not fetch it speculatively.

Two ground rules:

- Only create sessions for your own subtask. Do not send writes to sessions you did not create.
- A `202` response only means the request was accepted. Always wait for the child turn to reach a final status, then read the result and report it back inside your own turn.

## Base URL

Take the base URL from the `Server URL` line of the `Extra Execution Environment Info` block injected into your prompt. Do not copy a port from an example into real calls; the printed value is the actual address of this deployment. In the examples below, `$BASE` stands for that value.

## MCP session tools

When your agent is connected to `$BASE/mcp`, prefer these session tools over constructing REST URLs. The MCP server lists exactly these eight session tools:

| Tool | Purpose |
| --- | --- |
| `list_sessions` | Find sessions, optionally by title or session ID substring. |
| `get_session` | Read one session, its active turn, and its queued task count. |
| `create_session` | Create a session and immediately publish its first task. |
| `publish_turn` | Add a task to a session; a busy session queues it. |
| `list_turns` | List one session's turns, newest first, with optional provider and mode filters. |
| `get_turn` | Read a turn's status, result, errors, and current human question; with `monitor: true`, follow the turn over an SSE stream instead of polling. |
| `list_messages` | Read all session messages or the messages for one owned turn. |
| `submit_human_input` | Submit the user's actual answer to the current human question. |

The examples below show `tools/call.params`; an MCP client supplies the JSON-RPC wrapper. Use the IDs returned by Podium rather than the placeholders.

Query sessions, turns, and messages:

```jsonl
{"name":"list_sessions","arguments":{"q":"review","limit":20,"offset":0}}
{"name":"get_session","arguments":{"session_id":"cs_example"}}
{"name":"list_turns","arguments":{"session_id":"cs_example","limit":20,"offset":0}}
{"name":"get_turn","arguments":{"session_id":"cs_example","turn_id":"tn_example"}}
{"name":"list_messages","arguments":{"session_id":"cs_example","turn_id":"tn_example","limit":50,"offset":0}}
```

Create a session or publish another task:

```jsonl
{"name":"create_session","arguments":{"provider":"<your provider>","workdir":"<existing project directory>","text":"<subtask instruction>"}}
{"name":"publish_turn","arguments":{"session_id":"cs_example","text":"<additional input>"}}
```

`create_session` returns `session_id`, `turn_id`, and `status: "pending"`. `publish_turn` returns a pending `turn_id` when the session is idle, or `status: "queued"` with `queue_id` and no `turn_id` when it is busy.

Before answering a human request, call `get_turn` again and show the current `waiting_request` to the user. Submit only the user's real answer. Examples for the supported answer forms are:

```jsonl
{"name":"submit_human_input","arguments":{"session_id":"cs_example","turn_id":"tn_example","verdict":"<exact declared option>"}}
{"name":"submit_human_input","arguments":{"session_id":"cs_example","turn_id":"tn_example","text":"<user text>"}}
{"name":"submit_human_input","arguments":{"session_id":"cs_example","turn_id":"tn_example","choice":"<exact agent-question option>"}}
{"name":"submit_human_input","arguments":{"session_id":"cs_example","turn_id":"tn_example","answers":[{"choice":"<first answer>"},{"text":"<second answer>"}]}}
```

Use `verdict` only for a declared template choice. Use `choice`, optional `text`, or ordered `answers` for agent questions. When a declared response returns `waiting_input`, call `get_turn` again, present the second question, and submit its text. A `409 not_waiting` error means the wait ended; do not repeat the old answer.

### Optional: monitor a turn over SSE

Polling `get_turn` stays the default flow. When your client can hold one long-lived HTTP request open, call `get_turn` with `monitor: true` and the two IDs to follow the turn without polling:

```jsonl
{"name":"get_turn","arguments":{"session_id":"cs_example","turn_id":"tn_example","monitor":true}}
```

The reply is a Server-Sent Events response. Every JSON-RPC object in it uses `event: message`; tell the frames apart by their JSON-RPC fields:

| Frame | Recognition | Meaning |
| --- | --- | --- |
| `notifications/podium/turn_status` | `method` is set, no `id` | A full turn snapshot in `params.turn`, with the same fields an ordinary `get_turn` returns. `params.after_seq` is the highest event sequence covered so far. |
| `notifications/podium/message` | `method` is set, no `id` | One stored agent content event: `params.event` is `message` for a complete message or `message_chunk` for an incremental block, and `params.data` holds the original stored content. `params.seq` is the cursor value. |
| Final tool result | no `method`, `id` equal to the original request | Monitoring is done. `result.structuredContent` is the same turn detail an ordinary `get_turn` returns, and the stream closes. |

Monitoring rules:

- `create_session` and `publish_turn` still return immediately. Monitoring is a second, separate call, and you can also monitor a turn you did not just create.
- The stream is not a complete conversation history. Your own task input, later continuation inputs, and human answers are not sent again; read them through `list_messages` when needed. The final answer stays in the terminal snapshot's `response` field.
- A human wait still shows `status: "running"`. Watch `wait_kind` and `waiting_request` in the status snapshots, answer through `submit_human_input` in a separate call, and keep monitoring; the stream stays open during the wait.
- If the connection drops, the child turn keeps running. Call `get_turn` again with `monitor: true` and the last processed `after_seq` value to continue from where you left off; content already processed is not sent again. A call that omits `after_seq` starts the cursor at 0 and replays the stream from the beginning.
- Monitoring is a long-lived request. A keep-alive comment arrives right when the stream opens, and again after each 15 seconds of silence; these comments prevent inactivity timeouts but do not reset a total request timeout. Disable the client's total request timeout, or set it longer than the longest expected wait, and keep any read-inactivity timeout above 15 seconds. If your client cannot do that, use ordinary `get_turn` polling instead.

## Create a session for a subtask

`POST $BASE/api/sessions` with `Content-Type: application/json`.

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `provider` | string | Required for a normal session | Which agent provider runs the subtask. Use your own provider identifier (the one in the injected line `You are currently running as the {provider} agent ...`). The create call does not check in advance whether the provider can run; if it cannot, the turn fails and you will see that in the turn status. |
| `workdir` | string | Required | An existing project directory. Temporary directories are rejected. |
| `text` | string | Exactly one of `text` or `prompt` | The subtask input as a plain string. |
| `prompt` | array | Exactly one of `text` or `prompt` | Structured input blocks. Only `text` and `resource_link` block types are allowed. Sending both `text` and `prompt` is an error. |
| `agent` | string | Optional | A specific agent mode of the provider. Omit to use the provider default. |
| `thought_level` | string | Optional | A reasoning effort value the provider supports. Omit to keep the default. |
| `model` | string | Optional | The model for this first turn. Omit to use the provider default. |
| `conductor_template` | string | Optional | The name of an orchestration template. When set, each template step declares its own provider, so `provider` may be omitted, and each step's model comes from the template. Do not create or modify templates through this guide. |

If the task needs a multi-step orchestration template, first inspect existing templates. Read `$BASE/web/conductor-template/SKILL.md` for the template API workflow when you need to find, create, or update one. Use the template name in `conductor_template` when creating the session. For an ordinary subtask, follow this guide without fetching the template guide.

Minimal example (normal session):

```bash
curl -sS -X POST "$BASE/api/sessions" \
  -H 'Content-Type: application/json' \
  -d '{"provider": "<your provider>", "workdir": "<existing project directory>", "text": "<subtask instruction>"}'
```

Success is `202`:

```json
{"session_id": "cs_...", "turn_id": "tn_...", "status": "pending"}
```

Save both ids. Every later call needs them.

## Poll the child turn

`GET $BASE/api/sessions/{session_id}/turns/{turn_id}`

Read these fields from the response:

| Field | Meaning |
| --- | --- |
| `status` | `pending` (accepted, not started), `running` (executing; this also covers waiting for human input — check `wait_kind`), `completed` (finished successfully), `failed` (ended with an error), `cancelled`, or `incomplete` (ended abnormally, for example after a restart or a killed process). |
| `response` | The final reply. Set when `status` is `completed`; `null` for `failed`, `cancelled`, and `incomplete`. |
| `error_code` / `error_message` | Why the turn failed. Present on failure statuses; use them when you report the failure. |
| `wait_kind` | `null` while not waiting; `declared` when a template human step waits for an answer; `agent_question` when the child agent asked a question. |
| `waiting_request` | The pending human request, present only while `wait_kind` is set. See the two sections below. |

Polling rules:

- While `status` is `pending` or `running` and `wait_kind` is `null`: wait a moment, then poll again.
- While `wait_kind` is `declared` or `agent_question`: stop polling blindly, show the question to the user, and follow the matching section below.
- When `status` is `completed`: read `response` and report the result to your original task. For the full conversation, page through the messages endpoint below.
- When `status` is `failed`, `cancelled`, or `incomplete`: report the status with `error_code` and `error_message` when present.

These fields mean the same thing inside the turn snapshots of an MCP SSE monitor (see the session tools section above). The rest of this section describes the plain REST polling flow.

## Read messages

Two paging endpoints:

- `GET $BASE/api/sessions/{session_id}/messages?limit=N&offset=N` — the whole session history across turns.
- `GET $BASE/api/sessions/{session_id}/turns/{turn_id}/messages?limit=N&offset=N` — the messages of one turn.

The list response is `{"items": [...], "total": N}`. `limit` defaults to 50; `offset` starts at 0. Each item carries `role` (`user`, `assistant`, or `reasoning`), `text`, and attribution fields such as `turn_id`, `job_id`, and `origin`. To read the full history, keep paging with `offset` until you have covered `total`.

## Append input to the child session

`POST $BASE/api/sessions/{session_id}/turns` with `Content-Type: application/json`, minimal body `{"text": "<additional input>"}`.

- Session idle: `202 {"turn_id": "...", "status": "pending"}`.
- Session busy: `202 {"status": "queued", "queue_id": "..."}`. Do not assume a `turn_id` exists in the queued response.

The basic flow of this guide does not need this endpoint. Use it only when you must send more input to a session you created.

## Answer a template human step (wait_kind = "declared")

While a template human step waits, the turn shows `status: "running"`, `wait_kind: "declared"`, and `waiting_request` holds the question to show the user.

`waiting_request` fields:

| Field | Meaning |
| --- | --- |
| `request_id` | Always the empty string for template human steps. |
| `kind` | `verdict` (pick one option) or `input` (free text). |
| `title` | The question title. Show it. |
| `description` | Extra explanation. Show it verbatim when present. |
| `options` | The allowed answer strings. For `verdict`, the answer must be one of these values. Empty for `input`. |
| `phase` | Missing, `choice`, or `input`. Missing means a one-step wait. A two-step wait first shows `phase: "choice"`, then `phase: "input"`. |
| `inputs` | Optional. A list of `{name, content, prompt_title?}` snapshots to show together with the question, including their titles when `prompt_title` is present. |

Never pick an answer for the user and never invent text on their behalf.

Submission: `POST $BASE/api/sessions/{session_id}/turns/{turn_id}/human-input` with `Content-Type: application/json`. Re-read the turn first and confirm it is still `wait_kind: "declared"`, then submit for the current `waiting_request`:

| Current wait | Get from the user | Request body | 202 response |
| --- | --- | --- | --- |
| `kind: "verdict"`, `phase` missing or `"choice"` | One value verbatim from `options` | `{"verdict": "<selected value>"}` — never also `text` | `{"job_id": "...", "status": "completed"}`, or `{"job_id": "...", "status": "waiting_input"}` for a two-step wait |
| `kind: "input"`, `phase` missing | Non-empty text from the user | `{"text": "<user text verbatim>"}` — never also `verdict` | `{"job_id": "...", "status": "completed"}` |
| `kind: "input"`, `phase: "input"` | Non-empty text answering the second-step question | `{"text": "<user text verbatim>"}` — do not send `verdict` again | `{"job_id": "...", "status": "completed"}` |

After submission:

- `waiting_input` means your choice was saved but the human job is not finished. Immediately re-read the turn: `waiting_request` now has `kind: "input"` and `phase: "input"` with a new `title` and updated `inputs`. Show the new question and get the extra text from the user. Then re-read the turn again right before submitting, and submit only `{"text": ...}` if the wait is still this second-step question.
- `completed` means this human job is done. It does not mean the whole turn is done. Keep polling the turn until a final status or a new human wait appears.

## Answer an agent question (wait_kind = "agent_question")

A normal (non-template) child session can also pause when the agent asks a question or requests permission. The turn shows `status: "running"`, `wait_kind: "agent_question"`, and `waiting_request` holds the request.

`waiting_request` fields:

| Field | Meaning |
| --- | --- |
| `request_id` | The request number of this question. |
| `kind` | `question` (an ordinary question) or `permission` (an authorization request). |
| `title`, `description` | Show them verbatim. |
| `options` | The answer strings shown at the top level. |
| `questions` | Optional. Present for multi-question requests: a list of `{header, question, options}` per question, each optionally with `multiSelect: true` and `option_details` (a list of `{label, description}` for options that have an explanation). |

When `questions` is present, present every question with its own header, text, and options, and show each option's `description` from `option_details` next to that option when present. Never assemble answers for a multi-question request from the flattened top-level `options`.

Submission: the same `human-input` endpoint. `verdict` is not allowed here. Re-read the turn first and confirm it is still `wait_kind: "agent_question"`, then submit according to the current request:

| Current request | User's answer | Request body |
| --- | --- | --- |
| `questions` missing or with exactly 1 entry, and the user picked one top-level option | The option verbatim, plus optional extra words | `{"choice": "<selected option>"}` or `{"choice": "<selected option>", "text": "<extra text>"}` |
| `questions` missing or with exactly 1 entry, `kind: "question"`, and the user only gave free text | Non-empty verbatim text | `{"text": "<user text>"}` |
| `questions` has 2 or more entries | One answer per question, same order and count as `questions` | `{"answers": [{"choice": "<first question option>", "text": "<optional extra>"}, {"text": "<second question free text>"}]}`. Each entry must carry a valid `choice` (one of that question's own `options`) or a non-empty `text`. When a question has `multiSelect: true`, its `choice` is an array of selected option strings. Never also send a top-level `text` or `choice`. |
| `kind: "question"`, and the user explicitly declines and tells the agent to continue with its recommended answer | The user's explicit decision | `{"decline": true}` — never together with `choice`, `text`, or `answers` |

Permission requests (`kind: "permission"`):

- The answer must be one of the request's actual `options`, including its decline option when the request offers one. `decline: true` is not allowed for permission requests.
- Never approve an authorization yourself. Only the user decides.

Success is `202 {"job_id": "...", "status": "running"}` — the child agent continues with the answer. This does not mean the turn is done. Keep polling the turn until a final status or a new human wait appears.

## Errors and credentials

- Every 4xx/5xx response has the shape `{"error": {"code": "...", "message": "..."}}`. Report `error.code` and `error.message`.
- `401` with code `unauthorized`: this deployment requires API credentials, and the injected environment info did not give you any. Stop retrying and tell the user. Do not ask for, guess, or construct tokens, and do not try internal endpoints such as `/ws/baton` or provider binding URLs.
- Being able to read this file does not mean the write API is authorized for you. If a write returns `401`, follow the rule above.
- Report `400`, `404`, and `503` responses as they are. Do not retry them in a loop.
- `409` with code `not_waiting` on `human-input` means the answer was already submitted or the wait has ended. Re-read the turn first; do not submit the same answer twice.

## End-to-end example

The ids and contents below are placeholders. Replace `$BASE` with the `Server URL` from your injected environment info and fill the placeholders with your real values.

```bash
# 1. Create the child session for the subtask.
curl -sS -X POST "$BASE/api/sessions" \
  -H 'Content-Type: application/json' \
  -d '{"provider": "<your provider>", "workdir": "<existing project directory>", "text": "<subtask instruction>"}'
# 202 {"session_id": "cs_example", "turn_id": "tn_example", "status": "pending"}
# Save session_id and turn_id.

# 2. Poll the child turn.
curl -sS "$BASE/api/sessions/cs_example/turns/tn_example"
# status pending or running, wait_kind null -> wait a moment, poll again.
```

Terminal and waiting cases:

```bash
# 3a. status "completed": read "response" from the turn detail and report the
#     result to your original task.

# 3b. wait_kind "agent_question" with a single question:
#     waiting_request = {"request_id": "hr_1", "kind": "question",
#                        "title": "<question title>",
#                        "description": "<question text>",
#                        "options": ["<option a>", "<option b>"]}
#     Show title, description and options to the user. The user picks one.
#     Re-read the turn and confirm the request is still waiting:
curl -sS "$BASE/api/sessions/cs_example/turns/tn_example"
curl -sS -X POST "$BASE/api/sessions/cs_example/turns/tn_example/human-input" \
  -H 'Content-Type: application/json' \
  -d '{"choice": "<option a>"}'
# 202 {"job_id": "jb_example", "status": "running"} -> keep polling the turn.

# 3c. wait_kind "declared", one-step option wait (kind "verdict"):
#     Show title, options and any inputs. The user picks one.
#     Re-read the turn and confirm it is still wait_kind "declared":
curl -sS "$BASE/api/sessions/cs_example/turns/tn_example"
curl -sS -X POST "$BASE/api/sessions/cs_example/turns/tn_example/human-input" \
  -H 'Content-Type: application/json' \
  -d '{"verdict": "<selected option>"}'
# 202 {"job_id": "...", "status": "completed"} -> keep polling the turn.

# 3d. wait_kind "declared", one-step text wait (kind "input"):
#     Re-read the turn and confirm it is still wait_kind "declared":
curl -sS "$BASE/api/sessions/cs_example/turns/tn_example"
curl -sS -X POST "$BASE/api/sessions/cs_example/turns/tn_example/human-input" \
  -H 'Content-Type: application/json' \
  -d '{"text": "<user text>"}'
# 202 {"job_id": "...", "status": "completed"} -> keep polling the turn.

# 3e. wait_kind "declared", two-step wait.
#     First submission: waiting_request has kind "verdict", phase "choice".
#     Show title, options and any inputs. The user picks one. Re-read the
#     turn and confirm it is still wait_kind "declared", then submit:
curl -sS "$BASE/api/sessions/cs_example/turns/tn_example"
curl -sS -X POST "$BASE/api/sessions/cs_example/turns/tn_example/human-input" \
  -H 'Content-Type: application/json' \
  -d '{"verdict": "<selected option>"}'
#     Response 202 {"job_id": "...", "status": "waiting_input"}: the choice
#     was saved but the job is not finished. Re-read the turn:
curl -sS "$BASE/api/sessions/cs_example/turns/tn_example"
#     waiting_request now has kind "input", phase "input", a new title and
#     updated inputs. Show them and get the extra text from the user. Then
#     re-read the turn again right before submitting, and submit only if the
#     wait is still this second-step question:
curl -sS "$BASE/api/sessions/cs_example/turns/tn_example"
curl -sS -X POST "$BASE/api/sessions/cs_example/turns/tn_example/human-input" \
  -H 'Content-Type: application/json' \
  -d '{"text": "<extra text from the user>"}'
# 202 {"job_id": "...", "status": "completed"} -> keep polling the turn.
```

If the user cannot answer right now, stop polling and report the child `session_id`, the `turn_id`, and the waiting question. When the user later gives an answer, re-read the turn first — the wait may have changed or ended — and submit against the current `waiting_request`. A `409 not_waiting` means the wait is gone; re-read the turn and do not resubmit.
