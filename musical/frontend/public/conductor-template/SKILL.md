---
name: conductor-template
description: Use Conductor's local HTTP API to find, create, and update orchestration templates.
---

# Conductor HTTP API for orchestration templates

This guide explains how to manage Conductor orchestration templates over the local HTTP API: list the templates that already exist, read one in detail, validate a template body, create a new template, and update an existing one. A template is a declarative multi-step workflow (steps + routing rules + artifact declarations) stored in Conductor; a session created with a template name runs those steps in order instead of one single subtask.

Read this guide only when your task really needs a multi-step orchestration template — first look for a suitable existing template, then create a new one only if none fits. For ordinary single-step subtasks, follow the session guide (`/web/conductor-api/SKILL.md`) without this file. That guide also owns session creation, polling, human answers, and final reports; this guide does not repeat them.

Scope boundaries:

- Delete a template only when the user or current task explicitly requires it. Never infer a delete request from the create or update examples below. The REST deletion contract remains in `podium/docs/api.md` section 11.3; the MCP revision workflow is documented below.
- The full template protocol (all step types, routing conditions, output formats) is specified in `podium/docs/templates.md`; the HTTP details are in `podium/docs/api.md` section 11. This guide gives one minimal runnable shape and the common fields. For anything beyond it, rely on those documents, not on guesses from these examples.

Ground rules:

- Being able to read this file does not mean the write API is authorized for you. Handle every call by its actual HTTP response.
- Updating an existing template is allowed only when the user explicitly asked to modify that template, or the current task authorized the change and the template was created by this same task. Reading a template never grants the right to overwrite it. If an existing template already fits, use its name directly.
- Never save credentials, tokens, or internal addresses into a template body.

## Base URL

Take the base URL from the `Server URL` line of the `Extra Execution Environment Info` block injected into your prompt. Do not copy a port from an example into real calls; the printed value is the actual address of this deployment. In the examples below, `$BASE` stands for that value.

Every 4xx/5xx response has the shape `{"error": {"code": "...", "message": "..."}}`. `401` with code `unauthorized` means this deployment requires API credentials that you were not given: stop retrying and tell the user. Do not ask for, guess, or construct tokens.

## MCP template tools

When your agent is connected to `$BASE/mcp`, prefer these tools over constructing template REST URLs:

| Tool | Purpose |
| --- | --- |
| `list_templates` | List template names and timestamps. |
| `get_template` | Read a complete template body and its current revision. |
| `save_template` | Create a template, or edit the revision returned by `get_template`. |
| `delete_template` | Permanently delete the revision returned by `get_template`; deletion fails while another template refers to it. |

The examples below show `tools/call.params`; an MCP client supplies the JSON-RPC wrapper. Start by listing and reading rather than assuming a template's current content:

```jsonl
{"name":"list_templates","arguments":{"limit":50,"offset":0}}
{"name":"get_template","arguments":{"name":"example-plan"}}
```

`get_template` returns `name`, complete `body`, `created_at`, `updated_at`, and `revision`. The revision is a 64-character lowercase hexadecimal fingerprint of the stored body and canvas. Keep it with the body you read.

Create a template by passing a complete body without `original_name` or `revision`:

```json
{"name":"save_template","arguments":{"body":{"name":"example-plan","entry":"prepare","steps":{"prepare":{"provider":"<provider>","config":"Prepare the requested result.","routing":[{"when":true,"to":"end"}]}}},"request_id":"create-example-plan-1"}}
```

To edit, first call `get_template`, modify its complete `body`, then pass the name and revision from that same read. The example revision is a placeholder; always use the returned value:

```json
{"name":"save_template","arguments":{"body":{"name":"example-plan","entry":"prepare","steps":{"prepare":{"provider":"<provider>","config":"Prepare and verify the requested result.","routing":[{"when":true,"to":"end"}]}}},"original_name":"example-plan","revision":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef","request_id":"edit-example-plan-1"}}
```

To rename, put the new name in `body.name` while `original_name` remains the name returned by the read. MCP preserves the current canvas during an edit. A `409 template_changed` error means the body or canvas changed after your read; read again, compare the complete content, and prepare a new edit. Do not reuse the old revision.

To delete a template when deletion is explicitly authorized, call `get_template` immediately before deletion and pass its current revision:

```json
{"name":"delete_template","arguments":{"name":"example-plan","revision":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef","request_id":"delete-example-plan-1"}}
```

`409 template_in_use` means another template refers to it; do not remove or rewrite the referring template unless the task separately authorizes that change. An optional `request_id` permits a safe retry of the same save or delete call. Reusing a request ID with different arguments returns `409 request_id_conflict`.

## Find existing templates

List the templates first:

```
GET $BASE/api/templates?limit=50&offset=0
```

The response is `{"items": [...], "total": N}`, sorted by name. `limit` defaults to 50; `offset` starts at 0. Keep paging with `offset` until you have covered `total`.

Each list item has:

| Field | Meaning |
| --- | --- |
| `name` | The template name; use this string as the `conductor_template` session field. |
| `body` | The full template body (the JSON object described below). |
| `created_at` / `updated_at` | Timestamps. |
| `warnings` | Non-blocking hints from the last save (for example incomplete routing coverage). |
| `canvas` | Always `null` in list items. Read the canvas from the detail endpoint only. |

After picking candidates, read one in detail:

```
GET $BASE/api/templates/{name}
```

URL-encode the name in the path. `200` returns the same shape as a list item plus the real `canvas`; `404 not_found` means the template does not exist. Judge a template by its `body` — the `entry`, the `steps`, and their `routing` — not by its name alone. The `canvas` only stores editor display positions; you never need to generate layout for it.

## Minimal template body

A template body is a JSON object. The minimal required shape:

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `name` | string | Yes | The template name. Must not start with `__` (reserved prefix). |
| `entry` | string | Yes | The id of the first step to run; must be a key of `steps`. |
| `steps` | object | Yes | The step definitions, at least one. |
| `final_response` | object | No | `{"artifact": "<key>"}` to pick the final reply from an artifact. Omitted: the reply is the last executed step's output. |
| `timeout_seconds` | number / null | No | Upper bound for the whole run. |

An agent step (the default step type — `type` may be omitted) needs:

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `provider` | string | Required unless `providers` is used | One agent backend for the step. |
| `providers` | object array | Alternative to `provider` | An ordered candidate list, each item `{"provider": "...", "agent"/"model"/"thought_level": ...optional...}`. The next candidate runs when one fails. Mutually exclusive with `provider`, `agent`, `model`, and `thought_level`. |
| `config` | string | Yes | The step instruction. Required and non-empty. |
| `extra_inputs` | string array | No | Artifact keys to inject as additional input; array order is the prompt order. |
| `routing` | rule array | No | The outgoing rules. A step without routing is a final step: completing it ends the run successfully. |

Minimal one-step body:

```json
{
  "name": "<template-name>",
  "entry": "prepare",
  "steps": {
    "prepare": {
      "provider": "<provider>",
      "config": "<instruction for this step>",
      "routing": [{"when": true, "to": "end"}]
    }
  }
}
```

`{"when": true, "to": "end"}` is the usual way to end a flow: after the step completes, the run finishes successfully and the reply is that step's output. `"end"` is a reserved target, not a step id; step names must start with a lowercase letter and contain only lowercase letters, digits, or underscores.

Two-step example showing how a step reads the previous step's reply:

```json
{
  "name": "example-plan",
  "entry": "plan",
  "steps": {
    "plan": {
      "provider": "codex",
      "config": "Write a plan for the requested task.",
      "routing": [{"when": true, "to": "execute"}]
    },
    "execute": {
      "provider": "codex",
      "config": "Complete the requested task using the plan and report the result.",
      "extra_inputs": ["plan.step_response"],
      "routing": [{"when": true, "to": "end"}]
    }
  }
}
```

`extra_inputs` is a list of artifact keys, and `<step>.step_response` is the built-in artifact that holds a step's full reply — every step writes it automatically, without a declaration. The example only shows the structure; fill in real provider names available in this deployment and write step instructions that stay within the current task's authorization.

Human confirmation steps, loops, fan-out, sub-template calls, and typed output extraction exist but are beyond this guide. Read `podium/docs/templates.md` before using them, and do not invent fields.

## Validate before saving

`POST $BASE/api/templates/validate` with `Content-Type: application/json`. The request body is the template body object itself — no wrapper fields.

The response is HTTP `200` with:

| Field | Meaning |
| --- | --- |
| `errors` | String list. Non-empty means a save of this content would be rejected with `400 template_invalid`; fix the body and validate again. |
| `warnings` | String list. Hints that do not block saving (for example uncovered routing values). |
| `issues` | Structured list, covering both errors and warnings. Each item has `severity`, `code`, `message`, and a JSON `path`; when the position is known it also has `step_id`, `field`, and for a routing rule a 0-based `rule_index`. |

`400 bad_request` means the request body was not a JSON object. Validation does not check whether the name is already taken — the save operation does that.

## Create a template

`POST $BASE/api/templates/save` with `Content-Type: application/json`:

| Field | Type | Meaning |
| --- | --- | --- |
| `request_id` | string | A unique, non-empty id for this save operation. Generate a fresh one for every new attempt with new content. |
| `original_name` | null | `null` when creating. |
| `original` | null | `null` when creating. |
| `body` | object | The complete template body to save. |
| `canvas` | object / null | Editor canvas layout. Send `null` when you have no canvas. |

`201` means the template was created.

## Update an existing template

Read the template first (`GET $BASE/api/templates/{name}`) and keep the complete `body` and `canvas` exactly as read. Then `POST $BASE/api/templates/save`:

| Field | Type | Meaning |
| --- | --- | --- |
| `request_id` | string | A unique, non-empty id for this save operation. |
| `original_name` | string | The template name as it was when you read it. |
| `original` | object | `{"body": <body as read>, "canvas": <canvas as read or null>}` — the verbatim complete snapshot from your read. |
| `body` | object | The complete new body to save, not a diff. |
| `canvas` | object / null | The complete canvas to save. When you did not change the layout, pass back the canvas you read verbatim. |

`200` means the template was updated. To rename a template, write the new name into the new `body.name` while `original_name` stays the old name — this counts as an update, not a create.

The server compares your `original` snapshot against the stored content in one transaction. Never fabricate a snapshot from list data or memory; only a real detail read yields a valid `original`.

## Read the save response

Both `201` and `200` return the saved template:

| Field | Meaning |
| --- | --- |
| `name` / `body` / `canvas` | The stored content after this save. |
| `created_at` / `updated_at` | Timestamps. |
| `affected_parents` | Names of parent templates that reference this template through `sub_template` steps and were re-checked against the saved content. |
| `warnings` / `issues` | Non-blocking hints, same shape as the validate response. |
| `replayed` | `true` means this exact request (same `request_id` and same content) was already committed earlier and nothing was written again. |
| `committed` | Only `committed: true` counts as saved. |
| `current` | `false` means the response repeats a historical commit whose result name has since been renamed or deleted. Re-read the list and the detail; do not treat this response as the template's current content. |

## Save errors

| Response | Meaning | What to do |
| --- | --- | --- |
| `400 template_invalid` or `400 canvas_invalid` | The new content failed validation. | Fix the body or canvas per the message, validate again, and save the corrected content with a new `request_id`. |
| `409 template_exists` | The name is already taken (create, or rename onto an existing name). | Choose a different name, or use the existing template as-is when it fits. |
| `409 template_changed` | The stored content differs from your `original` snapshot; someone else saved first. | Re-read the template, compare the differences, and prepare a fresh complete snapshot. Never auto-overwrite changes you did not make. |
| `409 request_id_conflict` | The same `request_id` was used with different content. | Generate a new `request_id` for the new attempt. |
| `404 template_not_found` | The template you are updating was deleted after you read it. | Re-read the list and decide again. |
| `401 unauthorized` | This deployment requires API credentials you were not given. | Stop and tell the user. Do not retry. |

The old write endpoints `POST /api/templates`, `PUT /api/templates/{name}`, `DELETE /api/templates/{name}`, and `PUT /api/templates/{name}/canvas` all return `410` and are not part of this workflow.

## Use the saved template in a session

After a save with `committed: true` and `current: true`, take the returned `name` and pass it as the `conductor_template` field when creating the session, then follow the session guide (`/web/conductor-api/SKILL.md`) for polling and reading results. A `committed: true` response with `current: false` describes a past commit whose result name has since been renamed or deleted: re-read the list and the template detail first, and create the session only with a name that a fresh detail read confirms. In a template session each step declares its own provider, so the session-level `provider` field may be omitted.

## End-to-end example

The ids and contents below are placeholders. Replace `$BASE` with the `Server URL` from your injected environment info and fill the placeholders with your real values.

```bash
# 1. Look for a suitable existing template first.
curl -sS "$BASE/api/templates?limit=50&offset=0"
# {"items": [...], "total": N} — read the "body" of candidates, page if needed.
# If one fits, stop here and use its "name" as "conductor_template".

# 2. None fits. Compose the body (the two-step example from above), then
#    validate that exact object.
BODY='{"name": "example-plan", "entry": "plan", "steps": {"plan": {"provider": "<provider>", "config": "Write a plan for the requested task.", "routing": [{"when": true, "to": "execute"}]}, "execute": {"provider": "<provider>", "config": "Complete the requested task using the plan and report the result.", "extra_inputs": ["plan.step_response"], "routing": [{"when": true, "to": "end"}]}}}'
curl -sS -X POST "$BASE/api/templates/validate" \
  -H 'Content-Type: application/json' \
  -d "$BODY"
# 200 {"errors": [...], "warnings": [...], "issues": [...]}
# errors non-empty -> fix and validate again before saving.

# 3. Save the validated body as a new template.
curl -sS -X POST "$BASE/api/templates/save" \
  -H 'Content-Type: application/json' \
  -d "{\"request_id\": \"<unique id for this operation>\", \"original_name\": null, \"original\": null, \"body\": $BODY, \"canvas\": null}"
# 201 {"name": "example-plan", ..., "committed": true, ...}

# 4. Update it later (only when authorized): read first, then save.
curl -sS "$BASE/api/templates/example-plan"
# 200 — this response's "body" and "canvas" are your original snapshot.
# ORIGINAL_BODY is that body verbatim; NEW_BODY is the complete edited body;
# pass the read "canvas" back verbatim (null when the read returned null).
curl -sS -X POST "$BASE/api/templates/save" \
  -H 'Content-Type: application/json' \
  -d '{"request_id": "<a new unique id>", "original_name": "example-plan", "original": {"body": <ORIGINAL_BODY>, "canvas": <ORIGINAL_CANVAS>}, "body": <NEW_BODY>, "canvas": <NEW_CANVAS>}'
# 200 {"name": "example-plan", ..., "committed": true, ...}
# 409 template_changed -> re-read, compare, retry with a fresh snapshot.
```

After a committed save with `current: true`, create the session with `"conductor_template": "<saved name>"` as described in the session guide. On `current: false`, re-read the list and the detail first: the replayed response's name may have been renamed or deleted since the original commit.
