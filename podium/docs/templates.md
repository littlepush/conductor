# Layout Template Specifications (templates.md)
| Project | Content | | --- | --- |
| Status | Protocol v4 (GitLab #151 finalized: Step two-layer model, routing table, built-in entries origin / deliverables / via deleted); Template DSL, static checksum, orchestration runtime, and authoritative sources for human steps; Orchestration switch bridge is found in §7.4; two-paragraph supplementary input for human steps is found in §7.5; continuation after agent manual request closure and exception closure is seen in §8; aggregation see §2.2 / §3 / §9; Update on 2026-11-20: Agent step added 'first_token_timeout_seconds' (step-level override for first token timeout, Issue #278 double timing without response; By default, the candidate is set to 180 / 600 seconds, with a unified 600-second event interval timeout. Both ends with error and performs the existing switch checkpoint).
| Related | Design finalization GitLab Issue #151; API endpoint see api.md §11 |
| Date | 2026-11-12 Protocol v4 (v2/v3 migration caliber see §4.6); 2026-11-18 Update: Human steps use per-option 'input_prompts', remove fixed value limits, write check returns with positional structured issues, template body and canvas save by atomic comparison with original content; Full rules for subtemplate references, formatting, and manual input are in the corresponding sections; 2026-11-20 Update (GitLab #276): Added built-in auto_reply steps—fields, two required routes, counts isolated by execution instance and continuation chain, execution record fields in §4.4.4, execution summary in api.md §4.2c-1 |
A template is a declarative definition of workflow arrangement: steps, transition rules, and artifact declarations. A single user input (one turn) schedules multiple providers/agents sequentially according to the template, with the context concatenated uniformly by the podium. Templates are stored in the podium database (the sole authoritative source) and managed via `/api/templates` (api.md §11). Each overwrite update increments the version; when publishing a scheduled turn, a complete snapshot of the template is saved to the turn row (reproducible, for troubleshooting, and already delivered).

When this specification or a template HTTP interface changes, update api.md §11 and this specification first. In the same change, synchronize both static SKILL documents and `podium/tests/test_documented_api_skill.py`.
The template description used by a browserless provider is the static Markdown in the musical build artifacts (source file `musical/frontend/public/conductor-template/SKILL.md`, provided as `/web/conductor-template/SKILL.md`; referenced by the SKILL task as needed when locating, creating, or updating the template, see api.md §10.5 / §11 and musical/README.md). This description is a paraphrase of this specification and api.md §11, without copying protocol details. When changes occur in this specification or the template HTTP interface, update api.md §11 and this specification first, then concurrently verify the two static SKILL files and documents within the same change using the check test `podium/tests/test_documented_api_skill.py` (this test performs a bidirectional item-by-item check between the two SKILL files and the two documents, while the example text of the template SKILL is checked for savability using a real write verification function).
---

## 1. A Minimal Template
```json
{
  "name": "demo",
  "entry": "a",
  "steps": {
    "a": {
      "provider": "opencode",
      "config": "Please repeat the user's question and explain what you plan to do.",
      "routing": [{"when": true, "to": "end"}]
    }
  }
}
```
Meaning: turn enters step a; after a is completed, the only unconditional rule in its routing table matches `to: "end"`, turn successfully finishes, replying with the execution output of a (the default behavior when final_response is not configured, see §5). (A step without a routing table is itself a terminal step—here it is explicitly written just for illustration.)
## 2. Full Field Table
### 2.1 Template-Level Fields
| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `name` | String | Yes | Template name. Must not start with `__`; that prefix is reserved for implicit system templates. |
| `entry` | String | Yes | Entry step id; it must be a key of `steps`. |
| `steps` | Object | Yes | Step definition table, at least 1, no fixed upper limit |
| `final_response` | Object | No | Only `{"artifact": "<key>"}` is accepted; it selects the turn's final reply (§5). |
| `timeout_seconds` | Positive number / null | No | Total maximum duration for the entire turn; if timed out, all in-progress processes are terminated and the turn fails (error_code=turn_timeout; already delivered) |
| `max_parallel` | Positive integer | No | Maximum concurrent in-progress jobs per turn (T3 parallel delivery), default 3; formatter jobs count toward the total (§4.3) |
| `on_abnormal_exit` | String | No | How to handle additional user input after abnormal turn termination: `restart` (default, new turn starts from entry step) / `resume` (new turn continues from the interrupted step, artifacts and loop budgets are inherited along the continuation chain, §8.5) |
| `max_resume_depth` | Positive integer | No | Maximum continuation chain length (number of turns in the chain, including the new turn), default 3; exceeding this will reject the continuation and not auto-restart (§8.5) |
| `formatter` | Object | No | Execution body shared when semantic formatting degenerates to agent job (§6.3 routing chain): only allows keys `provider` (non-empty string, required) and `agent` (can be empty); if not set, reuses the current step’s provider and default agent |
| `inputs` | List of strings | No | The names of inputs declared by the template for external use (for mapping when other templates reference this template via the `sub_template` step, §4.4.2): each item must comply with step naming rules, be unique, and must not conflict with any outputs entry name within the template. When executing this template directly, these names have no values, and internal steps are omitted if missing (omission rules in §3). |
### 2.2 Step Field
| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `type` | String | No | `agent` (default, action binds to baton executor) / `human` (human_executor: waits indefinitely for user submission, §7) / `loop_count_detector` (encapsulated instance of an expression executor, §4.4—engine evaluates synchronously, built-in boolean entry `loop` participates in routing) / `for_each` (process each item by list, §4.4.1) / `sub_template` (invoke a saved template as a step, §4.4.2) / `auto_reply` (built-in auto-reply step, §4.4.4—engine evaluates synchronously, built-in boolean entry `auto_reply` participates in routing) |
| `provider` | String | Required for agent steps (choose one between this and `providers`) | Agent backend (cannot be declared for human / loop_count_detector / for_each / auto_reply steps). Strict validation on save: missing or empty string will reject writing (Issue #201, validation only happens on write); default value is not backfilled during publish or runtime. Steps declaring a `providers` list must not declare this field nor `agent` / `thought_level` / `model` (§2.3, mutually exclusive options) |
| `providers` | List of candidate objects | No (choose one between this and `provider`) | Ordered provider candidates for an agent step (§2.3). Each item requires a non-empty `provider` and may override `agent`, `model`, or `thought_level`. A step that declares `providers` must not also declare `provider`, `agent`, `thought_level`, or `model`. Human, loop_count_detector, for_each, and auto_reply steps cannot declare this field. |
| `agent` | string / null | No (cannot be declared in list syntax) | Target main agent id; defaults to the provider's default agent if omitted. Should use the id from the provider metadata agents list (case-sensitive, display name is not equal to id); the save and validate interfaces return a warning for unknown ids when snapshots are available, actual usability is determined by execution results |
| `workdir` | string / null | No | Step working directory; defaults to the turn's workdir if omitted |
| `thought_level` | string / null | No | Semantics are consistent with the release parameters (cannot be declared for human steps) |
| `model` | string / null | No | Step-level model (musical Issue #79, delivered on 2026-11-09): value is passed transparently to baton `--model=`, default (null / missing key) = provider's default model behavior; podium passes value through without validation, ineffectiveness triggers baton downgrade error events (does not block the turn); cannot be declared for human steps |
| `timeout_seconds` | positive number / null | No | Only supported for agent steps; terminates processes when reached. Cannot be set for human steps, waiting time has no upper limit |
| `first_token_timeout_seconds` | Positive / null | No | Only agent step support (Issue #278): Step-level override of first token timeout—after issuing the prompt, no provider activity ends with a 'agent_no_response' error (job status error, switch to next candidate according to existing rules). Default (null / missing key) is set to default based on candidate: this step has subsequent candidates = 180 seconds, this provider is the last candidate = 600 seconds. There is also an event interval timeout (no subsequent activity 600 seconds after the first activity, also ending with error), globally unified value, no step-level override. Both timing runs on baton, paused during manual request pending; Independent from 'timeout_seconds' (maximum total duration for the entire step, canceling timeout without switching).
| `default_value` | String | No | Only human steps are supported, must be a value from the declared enum output; This field does not enable auto-select |
| `input_prompts` | String Mapping | No | Only the human step supports: mapping enum values to supplementary text prompts. When manually selecting a value in a map, the same job switches to the corresponding supplementary text segment (§7.5). Undeclared = Single segment mode |
| `max_reply_count` | Integer | auto_reply Step Required | Maximum auto-reply count: values from 0 to 9007199254740991 (JavaScript safe integer limit); Boolean values do not count as integers. 0 means the first entry is set to 'false' (§4.4.4) |
| `auto_reply_content` | String | auto_reply Step Required | Auto-reply text: at least one non-whitespace character; Save the original text without trimming the leading or trailing spaces (§4.4.4) |
| `config` | String | agent / human step required | Step instructions. Required and non-empty; whitespace-only text is empty. Variable references are not supported (§3). for_each, loop_count_detector, sub_template, and auto_reply steps must not declare this field. |
| `extra_inputs` | List of strings | No | Additional input declaration: which artifact keys are read; The array order is the order in the prompt. Keys without values are omitted entirely; the relative order of other items remains unchanged (see §3 / §9). The 'sub_template' call appends the selected content to the subtemplate user input |according to §4.4.2
| `extra_input_titles` | String Mapping | No | Additional Input Header: The key must appear in both 'extra_inputs' in this step, and the value is a single-line header written to '# Additional Input: <title>'. Unconfigured keys use artifact keys as compatible headers; Only agent, human, and sub_template steps can be declared (§3) |
| `outputs` | Entry List | No | Output Entries (Unified Data Model, §6): '{"name": ..., "format": Structure Declaration, "update_mode": ..., "consume": ...} `; name is unique within the template. Entries do not include routing tables (routes only attach steps, conditional citations are by name, §4.1); Each step has a built-in entry 'step_response' (§3) written by the engine, which cannot be declared |
| `step_response` | Object | No | Built-in original configuration, only allows 'consume: "always" / "once"'; Omitted objects, empty objects, or omitted consume are always. All step types are universal and independent of custom outputs; Name, string format, and overwrite cannot be modified |
| `template_ref` | String | Required for sub_template steps | The name of the referenced saved template (§4.4.2). When saving, verify that the template exists; referenced templates cannot be deleted, and deletion API will return the reference location if attempted. |
| `inputs` (step-level) | Object | No | Only for `sub_template` steps: a mapping from the input names declared in the referenced template (template-level `inputs`) to the artifact keys in this template, e.g., `{"task": "each.item"}`. The set of keys must exactly match the input names declared in the referenced template; mapped values must be keys in this template's artifact pool that have writers (§9). Each call reads according to the consume rules and fixes a snapshot upon entry. |
| `format_retries` | Non-negative integer | No | The number of retry attempts for correcting entries after processing failure, default is 1; reruns of the same job do not add extra rows (already delivered, see §6.5). |
| `on_human_request` | String | No | How to handle an agent step when receiving a human request initiated by the agent during execution: `pause` (default, suspend and wait for human response, resume from waiting in the same turn, §8.3) / `terminate` (deliver the issue directly as a response to the user without waiting for a reply). Default value changed from terminate to pause (Issue #91): A single question should not silently terminate the whole orchestration, and simple turns have been pause by default since Issue #51, so the default behavior of both paths is now consistent. Templates that rely on the old default of terminate should explicitly declare this property. Human steps must not declare it (see §8). There is no total limit for questions (`max_human_requests` has been deprecated: agent-human interaction is normal interaction, not a resource to allocate; legacy templates with this field will ignore it as an unknown key). |
| `join` | String | No | Convergence declaration: `all` (default, waits for all to arrive before proceeding, no need to explicitly write) / `any` (proceeds as soon as any arrives, T3 parallel delivery—enters on the first completed arrival within the round, cancelling other branches in the same round; failed/canceled arrivals do not trigger; if none of the arrivals are completed, pending activation is invalidated and round-end judgment applies). Declaration constraints: `entry` steps are not allowed to declare; for steps with fewer than 2 possible source steps (counting only those reachable from entry), declarations are meaningless and validation rejects them (§9) |
| `mode` | String | No | Execution mode (attribute of the fan-out round, T2 delivery serial, T3 delivery parallel): `serial` (default, branches execute sequentially within the round) / `parallel` (multiple branches generated by route evaluation in this step are in progress simultaneously within the fan-out round, limited by template-level `max_parallel`). Parallel templates can declare `on_abnormal_exit: "resume"` (supported from Task #235: interrupted fan-out rounds resume all branches of the disconnected step group, §8.5.2) |
| `routing` | List of rules | No | The unique ordered outgoing rule table (§4.1). A step without routing is a final step. Each rule is `{"when": true / "otherwise" / [routingCondition, ...], "to": ..., "continue": bool?}`, and routingCondition refers by name to typed entries declared by this step. |
### 2.3 Candidate list of providers for the agent step (multiple provider sequence switching; delivered)
`providers` allows an agent step to declare multiple candidate providers in order, with the goal of preventing the entire template process from being interrupted due to operational issues such as insufficient quota from a single provider.
```json
{
  "type": "agent",
  "providers": [
    {"provider": "opencode", "agent": "reviewer"},
    {"provider": "codex"}
  ],
  "config": "Review the change."
}
```

**Writing Style and Compatibility**:
- The list format and the old single-candidate format (`provider` optionally with `agent` / `thought_level` / `model`) are mutually exclusive; saving validation rejects mixing the two. Default (null) `providers` are treated as undeclared, following the old format.
- Each entry allows only four keys: `provider` / `agent` / `model` / `thought_level`; `provider` is required and must be a non-empty string. Optional overrides must be a string or null; if omitted, the default behavior of that provider applies.
- Candidate providers within the same step must not be duplicated (the declaration order is the execution order). Saved templates do not require migration; template snapshots retain the original format as saved.
- Per-candidate `agent` availability hints follow the step-level rules: when a metadata snapshot is available and the list is non-empty, unknown IDs return a warning; if the snapshot is missing, the hint is omitted. Field type errors still prevent saving.
**Operating Semantics**:
- Entering in one step in order according to the declaration order ** can be attempted at most once per item**; The first company executes by default. After the job ends, click "Check the execution reason first, then the job status" to decide whether to switch:
  - **No switching**: User cancels, turn total timeout, parallel branch canceled (join=any / fail-fast), human-request terminate; Step-level timeout (job marked as cancelled without the above marker) does not switch — 'timeout_seconds' is the entire entry deadline, and the switch does not reset.
  - Do not start the process when there is ≤0 time remaining before startup; When the startup period expires, a stop request is retained, and the process terminates immediately after registration. A running process first receives a termination signal; if it does not exit within 5 seconds, it is forcibly terminated and waits for process reclamation and final state write.
  - **Switch**: job status 'failed' (startup failure, etc.) / 'error' (agent running error, insufficient quota falls under this category; Unresponsive double timing to point also falls under this category—baton ends with a 'agent_no_response' error, exit code 4, Issue #278)/'incomplete' (process unexpectedly exited; Incomplete generated by service restart is uniformly handled during startup reconciliation, followed by turn re-entering from the disconnect step, starting from the first site according to §2.3's reentrant rule, not going through this path).
  - Normal completion (including 'stop_reason=max_tokens' indicating completed caliber) does not switch; If prompt assembly error ('prompt_assembly_error') does not switch, it will be handled as a failure step directly.
- Each attempt writes an independent job row (same 'step_id' / 'iteration' / activation record), and the jobs table adds two columns: 'attempt_no' (counted as '1 entry or start') and 'previous_job_id' (failed job replaced by this attempt); Each attempt on the timeline is split into separate segments, and the provider displays the actual executor of that attempt.
- **Only the body of successful jobs** is written in '<step_id>.step_response', custom artifacts, and routes; The body of failed attempts is not included in the artifacts.
- When the template-level formatter does not declare a provider, use **the one that actually succeeds** (after switching homes, it is no longer the first candidate).
- If the last candidate also fails, turn failure information lists the provider for each attempt and the reason for failure ('step <id> failed (<code>) after N provider attempt(s) (...) `).
- **Step Reentrancy** (routing back to that step) and the continuation turn of 'on_abnormal_exit: resume' (§8.5) both start from **first stop**, not inheriting the last stop; Conversation slots within the same provider continue the native session according to the existing binding rules.
- **Switch Continuation Note**: When switching to the next site, podium lists the previous provider/job ID/failure reason, and current session / turn / step in its independent English text block ('# Continuation Note'), and provides a read-only interface address that can be directly queried (turn details, predecessor job details, current turn message, tool snapshot, event order page-flip). The next server is required to first verify podium records and working directories before continuing to the original target. 401 does not retry. The original task text remains the first text block (baton skill word recognition only looks at the first block); Continuation instructions count toward the 'PODIUM_MAX_PROMPT_BYTES' limit; if exceeded, 'prompt_assembly_error' fails and does not truncate. Podium does not copy the complete history of predecessors into the prompt, nor does it consider receiving only continuation instructions as step success.
- **Entry Identity**: The entry provider of the orchestrated turn and the cross-orchestration identity (§7.4) are taken as the **first candidate** of the entry agent step at publication (the old usage still uses 'provider'); During execution, switch to the later few turn providers without overwriting the already written turn provider. Next time releasing the same template, the same identity is resolved without additional cross-orchestration backgrounds.
### 2.4 Template JSON File
The web interface allows a saved template to be exported as a UTF-8 JSON file, and it can also create a template from the same format. Apart from the format markers, the file only saves the template body and canvas; it does not additionally write server addresses, account credentials, provider installation configurations, or metadata. Except for the provider configuration conversions specified in the table below, other fields in the template body remain unchanged along with the canvas; any sensitive information written by the author into these contents will not be checked or deleted and needs to be manually reviewed before sharing. The media type of the downloaded file is `application/json`, and it is recommended to name the file `<name>.template.json`; importing accepts `.json` files with case-insensitive extensions.
Only the following four mandatory fields are allowed at the top level of the file. The file format version is managed separately from the template DSL and canvas versions.
| Field | Type | Description |
| --- | --- | --- |
| `format_version` | Integer | Currently fixed at `1`; other values cannot be imported |
| `include_provider_settings` | Boolean | `true` indicates the file retains provider configuration; `false` means reselect on import |
| `body` | Object | Template body generated according to the provider configuration conversion rules in this section; `name` is a non-empty string, `entry` is a string, `steps` is a non-empty object, other fields follow this specification |
| `canvas` | Object or null | Original template canvas value; `null` indicates no saved canvas, structure see api.md §11.5 |
`include_provider_settings` determines how the provider configuration is written in the file:
| Template Location | Value `true` | Value `false` | Post-import Usage |
| --- | --- | --- | --- |
| Individual configuration of an agent step | Retain `provider`, `agent`, `model`, `thought_level` | Delete these four fields | You must choose a provider; if you reselect the provider with the same name, keep the original overridden values; if you choose a different one, only write the new `provider` |
| `providers` of an agent step | Retain the order of candidates and each configuration | Replace each item with `{}`, keeping the quantity and order | Keep the original order for choosing the provider from retained candidates; keep overridden values if the name is the same, only write the new `provider` if changed |
| Explicit `formatter` object | Retain `provider` and optional `agent` | Replace with `{}` | Choose a provider, or select `Use template default` and remove the `formatter` declaration |
| Non-agent step without a configured formatter | Keep as is | Keep as is | Provider selection page is not shown |
Do not export provider names from unscanned step instructions, working directories, artifact names, or other plain text. An empty object for `providers` only indicates candidate locations to select from, and does not represent a runnable configuration. The import wizard displays agent steps in the file order of `steps`, placing explicit formatters at the end. Candidate providers for the same step must not be duplicated; redundant candidates can be removed, but at least one must be retained, and the original order of retained items cannot be changed.
File reading first checks the `.json` extension, strict UTF-8 decoding, JSON syntax, four top-level fields, and the provider configuration object. When `include_provider_settings=true`, each agent step must have a non-empty `provider` or a non-empty `providers` array, and an explicitly non-null formatter must have a non-empty `provider`; when the value is `false`, individual fields must be absent, candidates must be empty objects, and explicit formatters must be empty objects. Both writing methods reject mixing individual configuration with `providers`, and also reject non-agent steps carrying provider configurations. Errors include the corresponding JSON field paths. Business rules such as template names, routing, references, artifacts, and canvas continue to be handled by the existing write checks in api.md §§11.4 and 11.1 and are not re-implemented in the file reading module.
The following two complete files use the same source template and are fixed by Web conversion testing. The first file retains single-item configuration, multi-candidate configuration, and formatter configuration:
```json
{
  "format_version": 1,
  "include_provider_settings": true,
  "body": {
    "name": "review",
    "entry": "check",
    "steps": {
      "check": {
        "provider": "alpha",
        "agent": "reviewer",
        "model": null,
        "thought_level": "high",
        "config": "Review the proposed change.",
        "routing": [{"when": true, "to": "compare"}]
      },
      "compare": {
        "providers": [
          {"provider": "beta", "agent": null, "model": "large"},
          {"provider": "gamma", "thought_level": null}
        ],
        "config": "Compare the reviews.",
        "routing": [{"when": true, "to": "end"}]
      }
    },
    "formatter": {"provider": "gamma", "agent": null}
  },
  "canvas": null
}
```

The second file comes from the same source template but does not include the provider configuration. Single fields have been removed, and two empty objects remain. The original template's two candidate positions are retained, and the empty formatter object indicates that the formatter needs to be confirmed during import:
```json
{
  "format_version": 1,
  "include_provider_settings": false,
  "body": {
    "name": "review",
    "entry": "check",
    "steps": {
      "check": {
        "config": "Review the proposed change.",
        "routing": [{"when": true, "to": "compare"}]
      },
      "compare": {
        "providers": [{}, {}],
        "config": "Compare the reviews.",
        "routing": [{"when": true, "to": "end"}]
      }
    },
    "formatter": {}
  },
  "canvas": null
}
```

## 3. Step Prompt Concatenation (Fixed Format, the Author Only Writes Task Instructions and Additional Input Titles)
When each agent step is executed, podium concatenates the full prompt in a fixed format. The template author writes the step instructions `config`, `extra_inputs`, and optional `extra_input_titles`; runtime variables cannot be referenced in `config`.
```
# Current Turn Input
{The current input N received only at the start of this turn}
# Additional Input: Approved implementation plan
{the current value of key1}

# Additional Input: Current task
{the current value of key2}

# What You Are To Do
{the config text}
```

`extra_inputs defines prompt order. extra_input_titles defines the heading for each selected artifact. Missing artifacts are omitted without changing the order of the remaining inputs.`

Each additional input with an existing value independently generates a level-one heading, no longer generating the common `# Input Data`, and no longer using `## <key>`. The fixed prefix of the heading is `# Additional Input: `, with an ASCII space after the colon, and the artifact content is written as-is on the next line. Adjacent sections are separated by a blank line.
When `extra_input_titles` does not contain a certain key, use that key as the title. When generating Markdown, add a backslash before each ASCII punctuation in the title; the original title and artifact content are not rewritten.

For example, when configuring the title `Plan [v2]`, the actual title is `# Additional Input: Plan \[v2\]`. Explicit titles must be non-empty, non-blank single-line strings and cannot contain control characters or Unicode line separators. The mapping cannot contain keys other than `extra_inputs`.

These rules are only checked when creating, updating, importing, or validating a template; they are not re-checked when reading or executing a saved template.
When renaming a step, the editor renames the identified built-in artifact references together with the corresponding title mapping keys, while the title values remain unchanged; the names of explicitly declared outputs do not change due to step renaming. When expanding the namespace of a child template, the input arrays and title mapping keys use the same set of reference rewrites. Child template inputs without configured titles still display the local keys as declared and do not use the runtime namespace. Historical job prompts, input snapshots, and already saved child template call texts remain unchanged and are not regenerated according to the current template.
The current turn input is denoted as N. The startup path saved at release determines which agents execute at the start of this turn; only these agents receive `# Current Turn Input`. Subsequent steps on the same path, rollback steps, and subsequent steps within sub-templates do not receive N again. `OriginalRequirement` is a read-only input provided by the system, with content coming from the user's text when this task was first accepted; template steps can explicitly select it in `extra_inputs` without needing to declare a writer within the template. O retains its original name within sub-templates without adding a call namespace. If the starting step selects O while O and N come from the same turn, only the `# Additional Input:` section corresponding to O is rendered, omitting the duplicate `# Current Turn Input`. When both the parent call and the step itself select `OriginalRequirement`, only one copy is rendered.
Attachments follow the source submission: The attachment received with N's initial execution is received with N, and the attachment received with O's step is received with O; if the same source serves as both O and N, it is attached only once. Steps that do not select the corresponding source do not receive its attachments.
**No implicit 'Previous Step Output' section** (Data flow upgrade, 2026-11-09; v4 rename): All inter-step data go through named artifacts. To get the full response of the previous step, read its **built-in entry** `<step_id>.step_response` (the engine automatically writes the execution output to this reserved artifact when each step is completed; by default it is long-term readable, and can be changed to batch consumption via the step's `step_response.consume`, no need to declare in outputs; displayed in the frontend as StepResponse); to get structured / extracted values, read the names of the outputs declared by the step.
Order and omission rules:
- **Keys whose values cannot be obtained are completely omitted** (missing is allowed): For the first run with no upstream product or when the reflux path has not been refreshed, the key and values with `consume=once` may have already been consumed by an earlier batch of readers— in these scenarios, both the title and body do not appear, and the remaining items are still arranged according to their relative order in `extra_inputs`;
- An empty string is an existing value, keep the title and empty body; if this step has no `extra_inputs`, or all keys cannot obtain values, do not generate any `# Additional Input:` section;
- If the concatenated result exceeds `PODIUM_MAX_PROMPT_BYTES` → the turn ends in failure (`prompt_assembly_error`), and no truncation is performed. The default value is 1 MiB, adjustable during deployment, and setting it to `0` disables this limit. Large content should be written to disk as required in the config, leaving only the path and summary in the response.
**Reserved Names and Built-in Entries**: Entry names must not be `step_response` or end with `.step_response` (reserved for built-in entries written by the engine, declaring them will result in a 400 error); the execution output of each step (for all three types of executors) is automatically written as a built-in entry `<step_id>.step_response` upon completion (string, overwrite, default always readable, displayed on the frontend as StepResponse). The product name is the data flow: reading the full text uses `<step_id>.step_response`, while reading the summary/conclusion uses the entry name declared by the step.
Supplement to continuation scenarios (§8.5): When a new turn starts from a disconnect step, that disconnect step is executed at the beginning of this turn, and thus receives the current N; subsequent steps in this turn do not receive N again.

The inputs of a disconnect step take inherited values from the continuation chain **non-consumptively** according to their own `extra_inputs` declaration—the disconnect step gets back exactly what its previous link saw (including once values it had already consumed at that time).

Calls to sub-templates in the new format only restore explicitly selected shared materials and do not restore the old N. For old tasks that only have early text snapshots, they are still read in a backwards-compatible way according to `# Saved Call Input`.
Rework does not require a special rework prompt: when the review step is judged as 'needs modification' and returned to the upstream, the upstream declares to read the `review-opinion` entry (consume=once), and after the feedback flows back, only the new review opinions will naturally be seen.
## 4. Routing Table and Terminal State (Protocol v4, GitLab #151)
Routing is the **outbound behavior of a step**: `step.routing` is the step's only **ordered rule table**. Conditions reference the typed entries declared in the step by name (self-describing), rather than being divided by results. A rule = a line on the canvas; the union of all targets hit by a step's rules = its outbound behavior. Entries and rules are decoupled: entries may not be referenced by any rule (pure data), and rules may not reference any entries (unconditional).
```json
{
  "review": {
    "config": "Review Plan",
    "outputs": [
      {"name": "review-result", "format": {"type": "enum", "values": ["Pass", "Needs Modification", "Needs Human Confirmation"]}}
    ],
    "routing": [
      {"when": [{"output": "review-result", "op": "match", "value": "Needs Modification"}], "to": "design"},
      {"when": [{"output": "review-result", "op": "match", "value": "Needs Human Confirmation"}], "to": "human_confirm"},
      {"when": [{"output": "review-result", "op": "match", "value": "Pass"}], "to": "end"}
    ]
  },
  "design": {
    "config": "Design",
    "routing": [{"when": true, "to": "review"}]
  }
}
```
### 4.1 Rule Fields
| Field | Description |
| --- | --- |
| `when` | Three forms: 'true' (unconditional hit; **Can only monopolize one table** — pure always step; For mixed tables, use otherwise, and 'conditional parallelism unconditionally parallel' is spelled to list) / '"otherwise"' (default rule: previous rules take effect when no hits were hit, each table can have at least one and must be last)/ **routingCondition list** (merged: '[{"output"<The typed entry name declared in this step>: "", "op": ..., "value"/"values": ...}, ...] ' only hits when all atoms are hit). Atomic operators are arranged by entry type: enum → 'match' / 'in' (values must be ∈ enum field); number / boolean / string → 'match' / 'in' (value type matches the entry); list → `contains` / `contains_any`. object entries and built-in entries 'step_response' have no conditions—mechanically matched routing engines only consume typological judgments declared by the author, and free text is fed only to consumers with understanding (downstream agents, final_response, people); The correct way to branch traffic by reply content is to extract entries using declarations enum / boolean. OR does not enter the internal condition: same target multi-rule (continue union), sorting priority, value levels in / contains_any, otherwise four implementation bits |
| `to` | A declared step id, a non-empty list of declared step ids (§4.3), or `"end"`. `"end"` finishes the run successfully and is a reserved target, not a step id. A target list cannot mix `"end"` with step ids. |
| `continue` | Optional, boolean (default) false. 'true' = Continue evaluating subsequent rules of the table after a hit (continuous evaluation, union of all hit rules, §4.2); false = Stop the table immediately upon hit. Constraint: Rules declaring 'continue' must not have 'to' as 'end'; Default rules cannot declare 'continue'; 'when: true' can only monopolize one table (no other whens in the same table) |
| `conversation` | Optional 'new' / 'reuse' to select the agent history of the target step; Applies to every target in the array, END does not allow declarations. Default Reuse, compatibility rules for the old 'conversation_scope: item' are found in §4.4.3. |
The top-level `transitions` array in v2, `status` conditions, `to: "failed"`, rule-level `max_loops` / `message`, as well as entry-level `routing`, `origin` format, entry-level `via`, response text conditions, mixed `[conditions..., true]`, detector string literals in v3, and deliverables have been removed from the protocol (keeping the 400 guideline rewrite); existing templates are automatically migrated when the service starts (§4.6).
### 4.2 Semantic Evaluation (for each rule: if match: do; if stop: break)
After the job is completed (including formatting execution of all items, §6), evaluate the unique rules of this step according to **declaration order**.
Table: Evaluate item by item — if a rule is hit, its target is activated; if the rule declaration `continue` is hit, continue to the next item, otherwise, evaluation ends; the default rule (otherwise, always last) hits if none of the previous rules hit; `to: "end"` hit = successful termination, and the entire evaluation stops immediately. The targets of all hit rules are unioned (deduplicated within the same round and step) to form the activation set; if no rule hits and there is no default rule → turn fails (`no_transition`). Items that fail formatting have no value, and atoms referencing them do not hit (rules fall on otherwise or the overall evaluation misses — the "submission failure → manual intervention" path is expressed by the author using otherwise).
Steps without any routing table = **terminal steps**: completion immediately results in successful termination (in the diversion template, a single branch reaching a successful terminal does not independently determine the turn terminal — turn successful completion = all branches have been fully advanced, and there has been a successful termination with no failure termination, §4.3).
**Lifecycle**: action (executor performs) → write built-in entry `step_response` → format each entry (formatter, §6.3) → route single-table evaluation → activate target. The three types of executors (baton / human_executor / expression) are isomorphic in data: input = extra_inputs, output = an execution output text, written to `<step_id>.step_response`.
### 4.3 Three-Scenario Abnormal Model (v3 Core Changes) and Shunt Rotation Scheduling
"failed" is no longer a transition target in v3. Job failures are handled in three situations:
1. **Agent crash / baton error code** — does not enter any routing table, turn ends with mechanism failure
   (error code is taken from the job itself, such as `startup_check_failed`; if none, `step_failed` / `step_error` / `step_cancelled`), response is empty, frontend error display follows the current mechanism;
2. **Agent error return** (task cannot continue executing) — same as 1, no difference for the orchestration layer;
3. **Agent completes successfully but business cannot continue** — this is **one of the values for determining an entry** (for example, add a "cannot continue" value in the enum), follows normal routing rules (transfer to human / wrap-up step / end).
The next input after Situation 1/2 is determined by the template-level `on_abnormal_exit` (restart / resume, §8.5). When the agent step-level timeout (`timeout_seconds`) is reached, the job status becomes cancelled, and similarly, it ends in failure according to the mechanism, with no further status routing.
Shunt wheel scheduling (when a single evaluation generates multiple targets) remains unchanged: all activated targets are arranged into the ready queue in the order of activation (branch declaration order in the table, `to` list order within the branch); the execution mode of the wheel is determined by the source step `mode` (serial one at a time / parallel concurrent, constrained by the template-level `max_parallel` limit, formatter jobs are counted in the total, reentries of the same step queue up):
- **Fast Termination on Failure**: If any branch job fails (three scenarios 1/2) or no_transition → immediately cancel other ongoing branches (including their formatted executions), invalidate remaining unexecuted activations → turn fails.
- **Join Forward Waiting Determination**: Step entry condition = no activated but unfinished route evaluations exist,  and no other steps from its branches point to this step. Paths of conditional branches that are not activated do not generate registrations and do not block the join; if all upstream are filtered, this step does not activate, does not enter, and does not constitute a failure.
- **Arrival and Rendering**: Arrival = activation registered by routing hit. When a step enters, all its arrivals are merged into one entry: exactly 1 completed arrival maintains a single-source format; multiple completed arrivals use the "Upstream Step Output" header with subsections per source (sources with the same name carry iteration numbers); arrival rendering and artifact reading rules remain unchanged.
- **Round Completion**: Once all branches have progressed and a successful termination has occurred → turn completes successfully; any failed termination → immediate failure (see above).
- **join=any** (T3): during the round, the first completed arrival allows the join step to enter and cancels other branches in the same round; cancel scope / inter-round pending invalidation / serial any semantics remain unchanged (§4.3 join field table).
- **Non-Deterministic Parallel Rendering Order (Expected Behavior)**: Order of multi-source subsections = sequence of completion evaluation per branch; to ensure a specific order, use serial execution or read-through artifacts.
- **Runtime Deadlock Protection**: If branches mutually wait and form a cycle, turn fails (`join_deadlock`).
- **Rule Output Author Notes**: Each rule path’s output converges into three types—arrival at join step, `to: "end"`, terminal step. Coverage checks (save response `warnings`, do not block):  enum and boolean literal / in union must cover all values (missing values are prompted); open-value entries (string / number / list) must have default rules or `when: true` (exclusive); multiple rules with the same target without continue, only the first is reachable (order = priority, prompt); detector
It always returns false when the rule declaring `watch` returns false, and `reset` is declared with `limit` ≥ 2 (Issue #158); steps that are unreachable from the entry point are also prompted.
#### 4.3.1 Parallel Branches and Manual Wait Statistical Timing
This section only explains how Statistics records the duration of completed turns; it does not change the above branch scheduling, `join`, cancellation, routing, or timeout rules. Only when `timing_json.status=complete` are `agent_ms`, `tool_ms`, and `human_ms` numerical and can be used for full statistics; when `incomplete` or `interrupted`, all three items are `null` and are not included in the full duration distribution.
- 'wall_ms' is the actual elapsed time from turn execution to entering the final state, including agent,
  Tool calls, formatting, retrys, subtemplates, manual waiting, and scheduling time. Parallel jobs
  Durations do not add up; For example, two branches run simultaneously for 10 seconds, contributing only to 'wall_ms'
  10 seconds. The 'duration_ms' in the old execution details retains the original definition, possibly accumulating multiple jobs
  Time-consuming, so unlike the definition of 'wall_ms', Statistics does not use it as the actual elapsed time for tasks.
- Each period during turn execution is recorded only as 'agent_ms', 'tool_ms', or 'human_ms'
  One of them. When multiple branches run in parallel, the determination follows: As long as a branch is running the agent,
  This paragraph is denoted as 'agent_ms'; otherwise, as long as a tool call is in progress, this paragraph is denoted as
  `tool_ms`; Only when no agent or tool continues execution does turn actually wait for manual input
  is recorded as 'human_ms'. The remaining start, schedule, and end processing time is recorded as `agent_ms`. When 'timing_json.status=complete',
  `agent_ms   tool_ms   human_ms = wall_ms`.
- 'human_ms' contains both the 'human' step of the template declaration and wait
  'on_human_request: Blocking waiting generated by "pause"'. When the same agent requests a human response,
  Manual waiting takes precedence over the tool's outer layer for the request, without accumulating 'tool_ms' simultaneously. Non-blocking notifications are not counted
  `human_ms`. Blocked requests that remain unresolved after the agent exit are saved as 'detached_waits';
  Even if no active agent executes the instance at this time, as long as no other branches are executing the agent or tool,
  The request is still recorded as between the agent exit and the successful written response, request closure, or turn end
  `human_ms`.
- Example: Branch A waits for manual input at 0–20 seconds, branch B executes agent at 0–10 seconds,
Executing a tool call for 10–15 seconds, with only A waiting in the last 5 seconds. The statistical result is `wall_ms=20000`, `agent_ms=10000`, `tool_ms=5000`, `human_ms=5000`, rather than adding A's and B's time together.
- Statistical timing and template timeout budgeting are independent of each other. All execution branches stopping at the declared `human` step still have the template's total duration timer paused according to §7.1; however, the actual waiting time for humans is still counted in `wall_ms` and `human_ms` after that turn ends. Human requests initiated by agents are still subject to the timeout rules in §8.3.
Reserved words: `"end"` / `"failed"` are not allowed as step names (failed is reserved for backward compatibility with old data); `main` / `_main` are reserved names for dialog slots; step names ending with `__formatter` are rejected.
### 4.4 loop_count_detector step (an example of encapsulating the expression executor; v4 unified)
The `type: "loop_count_detector"` step is an encapsulated instance of a **expression execution body** (pure in-memory computation within the engine, does not consume agent/human resources, and does not launch processes): expression = 'the number of executions of the `watch` step in this turn ≥ `limit`'. The fields are flat, with only two author declaration faces:
```json
{
  "id": "loop_check",
  "type": "loop_count_detector",
  "watch": "review",
  "limit": 3,
  "routing": [
    {"when": [{"output": "loop", "op": "match", "value": false}], "to": "design"},
    {"when": [{"output": "loop", "op": "match", "value": true}], "to": "human_confirm"}
  ]
}
```

- **Built-in Boolean entry `loop`** (unified in v4): The detector's judgment output = evaluated result string.
  It is written to the built-in entry `<step_id>.step_response` (`"true"`/`"false"`), and then processed through a **hidden formatter** (code-level string→bool conversion, only bound to the expression body, not exposed to the frontend) to produce a second built-in entry `<step_id>.loop` (boolean). Routing conditions reference the bare name `loop`, with the value as a JSON boolean — fully compatible with normal entries' routingCondition. The special rule for string literals in v3 has been removed. **Do not declare outputs** (saving rejected): built-in entries are inherent to the mechanism, not at the author's discretion;
- Evaluation: **current execution count** (cumulative execution count of the `watch` step − detector's baseline this round) ≥ `limit` → `true`, otherwise `false`. Three explicit counting rules (Issue #158):
  (a) Count is attached to the execution count of the `watch` step, regardless of how many times the detector itself is entered;
  (b) Any flow in a turn does not reset the count — if it evaluates false and moves to other steps then returns, or evaluates true but the transfer target includes `watch`, the count continues;
  (c) Execution count is inherited along the continuation chain (upper limit still applies after continuation);
- **Reset (start of a new loop round, Issue #158)**: Reset = set the current cumulative count as the detector's new baseline, then start counting from zero. Two triggering channels:
  1. **Automatic reset when exiting** (implicit zero declaration): detector evaluates `true` and all transfer targets are not `watch` steps (exit the loop; `to: "end"` with no target is considered an exit) — loop ends and count clears. When manually returning to the loop, a new round starts from zero, and reaching the limit again will correctly intercept;
  2. **Rule-level `reset` option**: transfer rules entering a `watch` step can declare it.
`"reset": true` — When traversing this edge, reset the in-cycle count of all detectors whose `watch` matches the target of this rule to zero. This overrides the loop restart path that bypasses the detector (e.g., edges like "invalidate and restart" that go directly back to the loop body). Validation: can only be declared for single-target rules, cannot be combined with continue, cannot point to `"end"`, target must be a `watch` of at least one detector; if a detector itself evaluates false and returns `watch`, the rule declaring `reset` is not rejected, but if `limit` ≥ 2, the in-cycle count resets to zero each cycle and always evaluates false, with warnings for confirmation;
- Each reset event is recorded in the audit log along with the transition (the `resets` field in `detail_json`: detector / watch / base / kind=auto|explicit), the subsequent turn reconstructs the cycle reference from the audit entry, and the reset state is preserved across turns; the job's `iteration` field still represents the monotonically increasing execution fact across the whole turn, maintaining the timeline and audit consistency;
- Typical wiring: review evaluates "needs modification" → loop_check; false → back to loop body, true → manual step; after manual handling → back to loop body (no declaration needed — reset occurs automatically when evaluation is true to exit, new round starts with zero count; if the manual step restarts the loop via a path bypassing the detector, declare `reset: true` on the rules for that path);
- Static validation: detectors read only fixed internal states of the engine (finite set, always have values), all illegal declarations (watch does not exist / points to self, limit out of bounds, declaring outputs / nested condition / config / provider / extra_inputs, etc.) are rejected on save; **no runtime evaluation error paths exist**;
- Evaluation records are stored in the database as completed job forms (provider=loop_count_detector), timeline and audit remain visible as usual;
- **Extension Mode**: Expression Execution Body. The hidden formatter is an extensible mechanism — future new state dimensions (time, quota, etc.) are added via new execution body instances / new hidden transformations (string→number, etc.) without any changes to the protocol or frontend. AND combinations rely on graph topology (sequence detector chains) or lists of conditional conjunctions, while OR relies on multiple rules and fan-out joins.
### 4.4.1 for_each Step (Process Each Item in the List)
`for_each` is a step executed by the engine; it does not start an agent or call a formatter. `items` must point to a unique list output entry, and that entry uses `overwrite`. Each time an artifact is written, a new `version` is generated, even if the content is the same. On the first entry, `for_each` reads the list according to the entry's `consume` rule, saving the list, version, and current position. On subsequent entries, it first calls `check_version(key)` without triggering consumption: if it returns empty or the same as the local version, the saved list and position continue to be used; if it returns a new version, the list is reread according to the `consume` rule, and upon success, processing restarts from item 0. If the new version has already been consumed by another reader, the original state is retained. Built-in outputs are `<step>.item` (current element), `<step>.index` (starting from 0), `<step>.total`, `<step>.has_item` (boolean). Routing conditions use the bare name `has_item` and must separately declare `true` and `false`; `false` can point directly to `end`, or proceed to steps executed after the list ends, allowing a return to the same `for_each`.
```json
{
  "name": "todo-flow",
  "entry": "get_plan_todos",
  "steps": {
    "get_plan_todos": {
      "provider": "opencode",
      "config": "List the planned tasks",
      "outputs": [{"name": "todo_list", "format": {"type": "list", "items": {"type": "string"}}}],
      "routing": [{"when": true, "to": "each"}]
    },
    "each": {
      "type": "for_each",
      "items": "todo_list",
      "routing": [
        {"when": [{"output": "has_item", "op": "match", "value": true}], "to": "coding"},
        {"when": [{"output": "has_item", "op": "match", "value": false}], "to": "merge_request"}
      ]
    },
    "coding": {
      "provider": "opencode",
      "config": "Implement the current task",
      "extra_inputs": ["each.item"],
      "conversation_scope": "item",
      "routing": [{"when": true, "to": "code_review"}]
    },
    "code_review": {"provider": "opencode", "config": "Review the current task", "routing": [{"when": true, "to": "each"}]},
    "merge_request": {
      "provider": "opencode",
      "config": "Merge the changes or request corrections",
      "outputs": [{"name": "mr_done", "format": {"type": "boolean"}}],
      "routing": [
        {"when": [{"output": "mr_done", "op": "match", "value": true}], "to": "end"},
        {"when": [{"output": "mr_done", "op": "match", "value": false}], "to": "coding"}
      ]
    }
  }
}
```

`code_review` returns `each`. After the list processing is complete, `merge_request` can request a redo from `coding`; when the redo goes through `code_review` and enters `each` again, because the input version hasn’t changed, it still outputs `has_item=false`, and then tries to merge again. A list of length N causes the per-item processing to run N times without a redo, and `for_each` is evaluated N+1 times; when returning extra from `for_each`, the position stays at the end of the list. An empty list also enters `merge_request`. No backward edge is produced when a step fails or is canceled, and the index does not advance; `resume` continues by restoring the saved list, version, and position; `restart` re-executes from the template entry point. Whether the path ends is determined by normal routing; template validation does not infer the topology of the processing path or the list end path.
The `conversation_scope` of an agent step can be `step` (default, reuses the original conversation by step) or `item` (new conversation for each item). `item` requires that the agent's `extra_inputs` contains exactly one `for_each.item`; reworking the same item continues using the same conversation, while the next item uses a new conversation. Both settings are executed within the same Conductor session and working directory.
### 4.4.2 Sub-template Step (sub_template, referencing a saved template by name)
`sub_template` step calls the full process of another saved template as a step. The saved parent template only stores the name reference (`template_ref`); when a task is accepted (immediately writes to the turn if published directly, immediately enters the queue if busy, and the reference read and snapshot write are completed within the same read transaction), each name reference is replaced with the complete `template` object embedded within the step, with multi-level references converted layer by layer. Execution and exception continuation only read the embedded copy; subsequent modifications or deletions of the referenced template do not affect accepted tasks and their continuation. After a referenced template is deleted, accepting a new task with the parent template is rejected according to `template_ref_missing` (reference existence is handled without rule validation).
```json
"work": {
  "type": "sub_template",
  "template_ref": "CodeReview",
  "inputs": {"task": "each.item"},
  "extra_inputs": ["find_problem.step_response"],
  "extra_input_titles": {
    "find_problem.step_response": "Problem description"
  },
  "routing": [{"when": true, "to": "each"}]
}
```

The cited `CodeReview` declares inputs at the template level using `inputs: ["task"]`, and the internal steps read them by name in `extra_inputs`; its own `final_response` rule selects a unique reply. The constraints on writing the parent step are: it must not declare config / provider / providers / agent / thought_level / model / workdir / timeout_seconds / on_human_request / conversation_scope / items / watch / limit / default_value / input_values / input_config / input_prompts; it is allowed to declare `extra_inputs`, `step_response` (consume configuration), `outputs`, `format_retries`, `join`, `mode`, and `routing`.
`extra_inputs` independently selects artifacts visible to the calling template. It does not require the called template to declare an input name. At call entry, the engine reads the union of `inputs` mapping sources and `extra_inputs` sources once, following their existing consume rules. Present selected contents become explicit shared materials in array order. Each selected value uses the same `# Additional Input: <title>` format as an ordinary agent step. `extra_input_titles` supplies the title; a missing title uses the declared artifact key without a runtime namespace. `OriginalRequirement` keeps its system name. A source used by both fields is read once and applied to both purposes. Missing values are omitted without changing the relative order of the remaining values.

Every agent step in that call receives the same explicit shared materials as `# Additional Input:` sections. A nested call inherits those materials and appends only its own selections. The current turn input is not part of shared call content; it is delivered separately only to the call's starting execution. The root turn input and sibling calls remain unchanged. The call job saves the complete shared-material snapshot, including the prompt title and whether each entry was inherited or selected by this call, plus a readable text block before the child entry becomes active. Continuation restores that complete snapshot without appending the outer call again. If a configured call has already entered its child flow but the saved snapshot is missing, execution fails with `sub_template_input_missing`; it never reads current parent artifacts again.

When a later turn resumes a saved call, the resumed starting execution receives that turn's N, followed by the restored shared materials. Later agent steps receive only the shared materials. Saved sources are not replaced or reread from current artifacts. Legacy call jobs without the structured snapshot retain the earlier `# Saved Call Input` behavior.

**Invocation and Agent History**: Each entry into this step constitutes an independent invocation, and internal steps, inputs, outputs, transitions, and activation records use separate namespaces (e.g., `work#1#coding`). An independent invocation does not require creating a new agent history. When entering this step, if the transition uses `conversation: "reuse"` (default), the internal agent steps inherit the respective histories used in this invocation location last time; if `conversation: "new"` is used, the entire sub-template invocation uses a new history, and all internal steps begin with the new history. Transitions within the sub-template can also choose New / Reuse for their own targets. Different invocation locations do not share histories; subsequent turns within the same Conductor session can reuse the history of this location. The entire invocation still runs within the same Conductor turn.
**Return, Formatting, and Failure**: After all execution branches of a subtemplate are completed, obtain the response according to its own `final_response` configuration (defaulting to the output of the last executed step) and write it as the built-in entry `work.step_response` of the parent step. When the parent step declares `outputs`, this response is formatted following the same process as a regular step; after successful formatting, it is written into the parent template's artifacts, and the parent step's conditional routing is then evaluated. Formatting retries use the parent step's `format_retries`. If an LLM endpoint is configured, that channel is used; otherwise, the parent template's `formatter` is used, and if not configured, the session provider is used; if no provider is available at runtime, it fails with `output_format_error`. Internal artifacts are still not directly exposed to the parent template.
If a child template fails, is canceled, or times out, no response is generated, and successful routing is not evaluated; formatting failure also stops the execution of subsequent routes. Input mapping is read and fixed according to the consume rule when the call is entered; if the mapping value cannot be obtained, the input is omitted. Reusing history does not reuse the inputs, cursors, or outputs from the previous call.
**Continuation**: When an interruption occurs, the disconnection step is an internal step of the sub-template (or the invoked completion step); `resume` / restart automatically continues from this internal step, with the bindings, cursors, and outputs of the same invocation retained as they are without recreating the invocation; the parent step job of this invocation is marked as completed by the completion event of the continuation.
**Write Verification (save / validate interface)**: The referenced template must exist; the set of mapping keys must exactly match the input names declared by the referenced template; the reference chain must have no cycles (returning to this template or any repeated name is rejected); there is no fixed limit on the number of steps and routing rules. When saving a referenced template, all parent templates that directly or indirectly reference it are re-validated according to the saved state; when deleting a referenced template, the referencing locations are returned and the deletion is rejected.
### 4.4.3 Transition conversation

```json
{"when": true, "to": "work", "conversation": "new"}
```

- 'conversation' only allows 'new' / 'reuse', applicable to each step goal in the rule 'to'; 'to: "end"' does not allow declaring it.
- 'new' creates a new history for the target agent, or a new set of internal step histories for the target sub-template. 'reuse' continues the most recently selected history of the target location; created for the first time if there is no history. human, for_each, loop_count_detector, and auto_reply do not perform history switching without an agent history.
- Default Reuse when not declared. The old agent step's 'conversation_scope: "item"' continues to run according to the original rule without an explicit transition setting; Explicit 'new' / 'reuse' takes precedence over the old field. The new template should use the transition setting.
- In the same rule evaluation, multiple hit rules pointing to the same target still generate only one activation; If any hit rule selects New, that activation selects New. Each agent/sub-template in the array targets independently selects its own history. When multiple sources are merged into one join entry, the last saved history selection in these activation records is used, retaining the New effect.
- Historical selections and activation records of transition are saved in a single transaction. Exception continuation reads the saved selection and does not execute New again. The new template configuration does not change the saved execution snapshot.
- Database v24 adds 'conversation' to activation records, saving the most recent history of the target location and the history of each subtemplate call. Subtemplate calls not completed before the upgrade continue to use the original history tag; New calls after the upgrade select history according to the rules of this section.
### 4.4.4 auto_reply Step (Built-in Auto Reply, Engine Synchronous Evaluation)
The step `type: "auto_reply"` is a built-in step for engine synchronous evaluation: it does not call an agent, human, or formatter, does not dispatch a process, and does not generate an external reply request. The template author declares the maximum number of replies `max_reply_count` and the reply text `auto_reply_content`; the step internally maintains a count `replied_count` — upon entering, if the count is less than the maximum value, it outputs the reply text and increments the count by one; otherwise, it outputs an empty text and resets the count to zero.
```json
"auto_reply_gate": {
  "type": "auto_reply",
  "max_reply_count": 2,
  "auto_reply_content": "Please review your question again. Ask for human input only if the available code and context cannot answer it.",
  "routing": [
    {"when": [{"output": "auto_reply", "op": "match", "value": true}], "to": "code_review"},
    {"when": [{"output": "auto_reply", "op": "match", "value": false}], "to": "human_confirm"}
  ]
}
```

- **Fields**: This step only accepts the five fields `type` / `max_reply_count` / `auto_reply_content` / `step_response` / `routing`. Any other fields will be rejected if written. `replied_count` represents the runtime status and cannot be declared by the template author, nor is it part of the template reading results. `step_response` (consume configuration) follows the existing rules in §6.7, defaulting to always;
- **Two built-in outputs**: Each completion overwrites `<step_id>.step_response` (string) and `<step_id>.auto_reply` (boolean, overwrite, always), which cannot be declared or modified in the template. Even if the output is an empty string, an empty `step_response` must be written; the previous round's reply cannot be left. Routing conditions refer to this boolean via the bare name `auto_reply`;
| `replied_count` before entry | Condition | `step_response` | `<step_id>.auto_reply` | `replied_count` after completion |
| --- | --- | --- | --- | --- |
| Less than `max_reply_count` | Can auto-reply | Original `auto_reply_content` | `true` | Previous value plus 1 |
| Greater than or equal to `max_reply_count` | Reached limit | Empty string `""` | `false` | 0 |
- **Routing**: The routing table has exactly two rules, with the conditions being 'true' of 'auto_reply' and 'false', each pointing to a declared step or 'end' (both targets chosen by the template author, in any order);
  Unconditional rules, 'otherwise', and 'continue' are not accepted;
- **Isolation and Continuation of Counts**: Counts are isolated by the continuation chain of the same turn as the step ID of the execution instance;
  Steps in the subtemplate use the expanded instance ID. A brand new turn starts at 0; The same turn or continuation
  turn continues counting when entering the same instance again; Different instances do not affect each other. First or second 'true'
  Then go to another step and return, still using the previous count; Only zero when 'false' is output. When
  When 'max_reply_count = 2', the result of entering the same step three times in a row is 'true' / text /
  Count 1, 'true' / text / count 2, 'false' / empty text / count 0, then enter again from The first result starts over;
- **Order of completion and transactions**: Multiple entries to the same instance sequentially complete "read count, calculate, save job."
  Execute the record, write two deliveries, evaluate the route"—parallel branches also follow this order and cannot be read simultaneously
  Same old value. Job completion status, execution record, and two artifacts are committed in the same database transaction
  Route evaluation is only after that; If any write fails, the entire write is not committed; resume execution reads only the fully committed results;
- **Execution Log**: Each time it completes, write an existing job, with 'provider' and 'step_type' as the corresponding values
  'auto_reply', 'status' is 'completed'. Counting is based only on records that were successfully completed, failed or
  Canceled entries do not increase the count; The count before the next entry starts from the most recent successful completion of the instance on the continuation chain
  The job of 'builtin_completed.payload.output.replied_count_after' (press The actual completion order of jobs is the latest value), and if there are no records, it is 0. See the record field
[api.md §4.2c-1](api.md#42c-1-executive-summary-and-execution-record-template-execution-visibility-2026-11-15-schema-v23);
- **Human Request Boundary**: This step itself does not generate human requests. If an upstream step issues a human request during execution and pauses, it has not yet completed and therefore will not enter this step; this step does not change the human request handling method described in §8.
## 4.5 Business Failure and Failure Handling Writing (v3)
In business, 'unable to continue' is one of the possible values for a decision item, used to express retention or dismissal through rules:
```json
{"when": [{"output": "verdict", "op": "match", "value": "Cannot continue"}], "to": "human_confirm"}
```
Transfer to human / final steps, turn continues to complete (completion state finalization, business conclusions are carried by entries and final_response). v4 does not have `to: "failed"`: mechanism failures (crash / error / cancellation) do not enter the route and are handled by on_abnormal_exit (§4.3 / §8.5).
### 4.6 Stock Migration (Automatically executed at service startup, logging each entry)
| v3 Pattern | v4 Destination |
| --- | --- |
| Top-level 'transitions' (v2) | First, move to the step table according to v2→v3 caliber, then follow the downlink rule |
| response table 'when: true' | Exclusive true table (lossless) |
| response table text value condition (match / in) | Discard (original text does not specify routing condition; guideline should declare enum / boolean to extract entries) |
| Entry-level routing table | Merge into the step table, when rewritten as routingCondition(output = entry name); response rules come first, entry rules are declared in order |
| The last of the mixed table is not a 'true' | of 'continue' rewritten as 'otherwise' (behavior equivalent) |
| Entry table continue true Branch | Discard (unconditional parallelism overridden with to list) |
| detector's 'true'' / ''false'' literal | `{"output": "loop", "op": "match", "value": true/false}` |
| Origin entry (pure rename: overwrite always) | Delete the entry, rewrite the citation as '<step_id>.step_response' |
| origin entry (agent step append / once) | Convert to the same name string to extract the entry, keeping update_mode / consume (value changed from full text to extract, log prompt manual confirmation) |
| Human step origin entry | All are treated as pure renames (the submitted text is always equal to step_response) |
| Entry-level 'via' field | Discard (channel automatically selected by the engine) |
| 'deliverables' field | Discard (artifacts pool directly consumable) | | '<step_id>.response' quote | rewrite it as '<step_id>.step_response' |
## 5. turn's final_response
- **Default** (not configured): the reply of the turn = the output of the last executed step (formatted execution does not count);
- **`{"artifact": "<key>"}`**: the reply takes the content of that key. Typical scenario: the last step of the process is a verification step (its output is of no value to the user), so store the key outputs from previous critical steps and reference them;
- In all failure/cancellation/interruption terminal states, the reply is always empty — in failure scenarios, the user needs the error code and job history, not a fabricated reply;
- **Key namespace = artifacts pool**: declared entry names and built-in entry keys (such as `<step_id>.step_response`) can both be referenced — built-in entries are also ordinary artifacts;
- **Static guarantee**: the referenced key must exist on the writing side (the writer of a built-in entry = the step that produced that execution output), and after deleting all writing steps of that key, the entry cannot reach any successful terminal state (the source step of `to: "end"` rules or terminal steps without routing table).
## 6. outputs entries (Unified Data Model; v4 Revision)
The output of a step = **the built-in entry `outputs` entry list**. Each declared entry is a named, typed value, used for routing conditions (the `output` field of `routingCondition`), subsequent steps (`extra_inputs`), and `final_response` consumption—the three consumption points uniformly reference the key in the artifacts pool. Removed in v4: `origin` format (originally carried by the built-in entry `<step_id>.step_response`, no need to name it anymore), entry-level `via` (channels are automatically selected by the engine, §6.3), entry-level `routing` (routing only attaches to steps, §4.1).
### 6.1 Entry Format
```json
"outputs": [
  {"name": "verdict",
   "format": {"type": "enum", "values": ["Pass", "Needs modification"]}, "update_mode": "overwrite"},
  {"name": "result", "format": {"type": "object", "fields": ["approved", "issues[]"]}},
  {"name": "notes", "format": {"type": "string"}, "update_mode": "append"},
  {"name": "review-opinion", "format": {"type": "string"}, "consume": "once"}
]
```
| Key | Type | Required | Description |
| --- | --- | --- | --- |
| `name` | String | Yes | Entry name, unique within the template; cannot be `step_response` or end with `.step_response` (reserved for built-in entries) |
| `format` | Object | Yes | Structure declaration (§6.2); entries in human steps only allow enum (submission option validation, §7) |
| `update_mode` | String | No | `overwrite` to replace (default) / `append` to incrementally add (accumulative within this continuation chain, concatenation separator as per authoritative text `\n\n---\n\n`) |
| `consume` | String | No | Read behavior (declared by writer, see §6.7): `always` readable long-term (default) / `once` consumed by a batch of readers and then invisible. Consumption batch identity includes turn dimension (Issue #135): marked as `<turn>#<activation>`, numbering collisions in the continuation chain will not revive already consumed values |
No limit on the number of entries: a single execution output can be processed any number of times (1 enum given to the route, N structured entries given downstream, M strings for accumulated summaries, multiple types of processing can coexist in one response).
### 6.2 The Type System of format (Configuration Schema)
| Type | Declared Field | Optional Constraints |
| --- | --- | --- |
| `enum` | `{"type":"enum","values":[...]}` | Values must be non-empty and unique |
| `object` | `{"type":"object","fields":[...]}` | fields must be non-empty; after removing `[]`, field names must be non-empty and unique; the result must exactly contain the declared fields, `[]` fields are arrays of strings, other fields can be any JSON value. objects do not participate in routing; lists that require routing must be declared separately |
| `number` | `{"type":"number"}` | `min` / `max` must be finite numbers with min ≤ max; both declaration and result exclude bool, NaN, and Infinity |
| `boolean` | `{"type":"boolean"}` | None |
| `string` | `{"type":"string"}` | `max_length` must be a positive integer and exclude bool; limit result length by number of characters |
| `list` | `{"type":"list","items":{...}}` | `items` is required; elements can only be one of number / boolean / enum / string scalar types, recursively reusing its declaration and result constraints (nested lists are not allowed) |
`format.instruction` (optional string): A **description of the extraction intention** written by the template author for the formatter. The schema only specifies 'what the result looks like' (structural constraints), while the instruction supplements 'what to extract'—the formatter only receives the raw text from executing the steps and the formatting requirements, without seeing the config of the output steps. Entries with ambiguous extraction intentions (string / list extraction) should be explained here. Key points for writing:
- **What to write**: The content to be extracted and its granularity, and the content to be ignored. For example, a list item: `"instruction": "Extract each item from the to-do list, keeping only one sentence per item, ignoring the opening summary and concluding outlook"`;
- **What not to write**: Constraints on output format (type, enumeration domain, maximum length are handled by the format declaration, writing them redundantly has no benefit);
- **Injection location**: In both formatter channels (§6.3 1/2), inject a line with “Additional explanation:” at the place of formatting requirements (after structure description / JSON Schema, §6.4); if the declaration is empty or purely blank, omit the entire line.
### 6.3 Semantic Formatting (semantic formatter, automatically selected by the channel engine)
The processing unification of declaration entries is **semantic formatting**: the LLM produces typed values according to the format. The execution path is not a template field; the engine automatically selects according to the configuration (v4 deletes entry-level `via`):
```
1 LLM endpoint is configured (llm.json, read in the same way as LLM title generation)
   → Podium directly connected to OpenAI-compatible endpoint: enforce tool_call (submit_formatted_result),
     parameters generated according to the format's JSON Schema are validated by the server; if forced tool_choice is not supported,
     it downgrades to auto and then takes the fenced block; format.instruction is injected into user messages as a "supplementary note" line
     (after the Schema, in the same form as channel 2)
2 Not configured → fallback to agent job (normal baton job, slot <step_id>__formatter,
   counted in concurrency total): structured prompts (§6.4) require the agent to use its own tool to POST the result to
   the Podium receiving endpoint; Podium validates according to format schema
   Execution selection: if template-level formatter (provider agent, §2.1) is set → use it;
   if not set → reuse the current step's own provider and default agent
```
The two paths are isomorphic: tool invocation → schema validation → separation of submission and body. Baton is unaware of the formatter task (zero changes), and the model no longer bears the burden of "writing in the correct format at a specific position" in the response.
**formatter family** (Unified interface: input step_response, output named typed value; implementation and binding are internal engine concepts, there are no fields at the template layer):
| formatter | Binding | Domain Enforcement Timing |
| --- | --- | --- |
| semantic (semantic formatting) | Default processing of entries declared in agent steps | After extraction (can retry on failure, §6.5) |
| human_enum_choice (submission option validation) | Only enum entries of human_executor | On submission side (option control verdict ∈ enum, §7) |
| hidden (code-level conversion, initial string→bool) | Only expression execution body (detector's loop entries) | Conversion occurs upon evaluation, no failure path |
### 6.4 Formatter Prompt (Authoritative Original Text)
The prompt for the formatter job is assembled according to a fixed structure (response full text   task   HTTP API   format requirements):
```
[The task already has output]
<full response>
[Your Task]
For the text of 'task already output,' extract information according to the 'formatting requirements,' and return the results to the upstream service via HTTP POST. After a successful submission, provide your final reply.
<http api>
POST <server-url>/api/internal/output-submit
Authorization: Bearer <one-time submission token>
Content-Type: application/json
The request body must be a JSON in the following form (the value is the result you extracted, submit only the result itself):
{"value": <result>}
Formatting requirements are:
<format statement of the natural language description of the transcription>
Additional notes: <format.instruction——omit the entire line if the statement is empty>
* Do not output the extraction results in the body of your reply; only submit them via HTTP
```
The submitted token is a job-level one-time random string (embedded when assembling the prompt); the receiving endpoint is an internal endpoint (with dual protection by authentication middleware), which associates with the pending formatter job based on the token and validates according to the format schema. If the validation fails, the specific error is returned to the agent for immediate correction.
User messages in Channel 1 (direct connection to the LLM endpoint) are injected in the same format: `[Existing task output]`  `[Your task]` (task sentence JSON Schema), followed by the same “supplementary instruction” line (the instruction usage points from §6.2 should be consistent for both channels).
### 6.5 Failure Semantics (Unified, Channel-wise Division)
The `format_retries=N` for both channels indicates that after the first execution, up to N repairs can be attempted, where N is a non-negative integer, so a maximum of 1+N executions can occur; each result is checked, including the last one. The formatter rerun retains the same job_id and the original started_at, only incrementing format_retry_count when a rerun is decided.
HTTP submissions reject illegal values under a valid token (400 output_format_error), while allowing on-the-spot corrections; once a valid value is accepted for the first time, it is fixed, repeated submissions of the same value return 200, and conflicting values return 409 output_already_submitted. After the formatter completes, the token is invalidated, and late submissions return 404 unknown_token. Detailed requests and responses can be found in [api.md §11.6](api.md#116-formatter-results-submission).
| Situation | Handling |
| --- | --- |
| Submission missing (agent never POSTed) | After a short grace period, this round fails. Provide a correction prompt to resume and rerun the same session (budget = `format_retries`) |
| Submission content schema validation failed | Return the validation error to the agent for correction (formatter job immediately / llm_endpoint resend), rerun budget is the same as above |
| HTTP / network failure of `llm_endpoint` | Directly `output_format_error`, does not consume retry budget (self-managed gateway, quickly exposes failures) |
| Budget exhausted | Formatter job fails, turn fails with `output_format_error`; currently, transferring to a manual step for this error code is not supported |
`format_failed` failure code has been removed: unqualified results will not be written into the output at all, so there is no issue of "unreliable results continue to propagate"; all processing failures cause the turn to fail with `output_format_error` and no longer enter the step routing.
### 6.6 Entry Values and Disk File Boundaries
The entry value is the circulating data within the orchestration system (injecting subsequent step prompts, final reply values, delivery), not the user file. Content that needs to be written to disk should be requested in the config for the agent to write the file; the entry only stores the path and summary.
### 6.7 Reading Behavior consume (Batch Consumption)
Custom entries are configured in `outputs[].consume`; built-in original text is configured in the writing step's `step_response.consume`. Both reuse the same consumption mechanism and do not inherit from each other. `step_response` must be an object; unknown subfields, null, and invalid consume values are all rejected.
For example, a one-time artificial opinion can be stated as follows (the rest of the steps are omitted):
```json
"human_input": {
  "type": "human",
  "config": "Please enter additional comments",
  "step_response": {"consume": "once"},
  "routing": [{"when": true, "to": "design"}]
}
```
`design.extra_inputs` stops injecting previously consumed values after reading `human_input.step_response`; after humans submit again, the new values can be read. The outputs of two separate human steps are consumed separately. When the old template does not declare configuration, it remains 'always' and does not need migration.
If the review original text is first provided for the human_confirm banner display before being handed over to design for use, it should be kept always; the manual banner will consume once, and you cannot expect downstream processes in series to read it again (#146). Long-term needs should be preserved in design documents or other persistently readable outputs. 'Once' only controls subsequent input assembly and does not clear message history, the agent's existing context, or content that has been transferred to other outputs.
The final response is still non-consumptive, and referencing a StepResponse that has been consumed can still return content; the non-consumptive recovery rule at the continuation starting point remains unchanged. The detector's step_response can be configured, but the loop boolean entry is always true, and routing behavior is not affected. The configuration is fixed in the task release snapshot, and saving the template only affects tasks released afterward; upgrade the server before using this field, as older servers may ignore unknown fields.
- `always` (default): The value is readable for a long time — downstream steps can read the latest value at any time;
- `once`: The value becomes invisible after being consumed by **a batch of readers**. Batch = the **active set alive** when the key is first assembled in the prompt (readers themselves that were pending/running in parallel at that time — multiple steps in a parallel round can read it; retries for format fixes in the same job reuse the same batch). Subsequent newly created activations (next iteration in a serial chain, steps re-entered later) cannot read it — the prompt omits the missing one by default;
- New writes clear the consumption mark: the slot becomes available again (in strictly alternating rework loops, the value written each time can always be read by the next batch);
- `append once` combination: accumulate over multiple rounds, take the full amount once and then clear it (scenario: “summarize all historical feedback for final review”);
- Consumption only happens during **prompt assembly reads** (`extra_inputs`); reads outside of assembly, such as conditional transfers (`_extracted_from_outputs` reading items from this step) or manually waiting for banner snapshots, do not consume (banner snapshots themselves are consumptive — once values viewed by humans are considered delivered);
- Consumption is a mark, not deletion: the output rows and content are retained (for auditing), and the `inputs_json` in job rows records the list of keys read/missing on each assembly (to troubleshoot “why this step cannot see the data”).
Why activate by 'activation set' instead of scheduling round number: All steps in the serial link share wave 0, and the round number cannot distinguish loop iterations; the activation set precisely represents 'the same batch of readers' in both serial and parallel scenarios.
## 7. human step (manual confirmation node, delivered)
`type: human` declares a human confirmation node: do not declare provider / agent / thought_level, do not spawn a process—when the engine reaches this step, the job enters the `waiting_human` waiting state, waiting for manual input to be submitted via API to continue (§4.10). Static verification constraints:
- The outputs entries are only allowed to be enum (the value domain of human_enum_choice formatter: used to render option controls on the submission interface; verdict ∈ enum is strictly validated by the submission side; the original text is carried by built-in entries, v4 no longer supports origin entries);
- The value of routing conditions is taken directly from the manually submitted conclusion options (no text extraction, no format repair rerun);
- Other rules (transfer references, loop budgeting, required key path, final_response graph verification) treat human steps equally.
### 7.1 Runtime Behavior (Delivered)
- **State machine**: If there is no default value or the turn is not enabled, the job enters 'waiting_human';
  turn remains 'running', and the session remains occupied. When setting the default value and enabling auto-selection for this turn,
  The server immediately writes the value and completes the job;
- **Commit protocol**: 'POST /api/sessions/{sid}/turns/{tid}/human-input', commit body
  Choose one of two (Issue #204, 2026-11-14, aligned with the underlying protocol—original "text required contract."
  "Step double required" means implementation deviation): declares that steps for enum entries are only submitted
  '{"verdict": "<Conclusion>"}' (Required and ∈ enumeration, with non-null text → 400); Not declared
  For enum entries, only '{"text": "<Full text of the opinion>}' (required, not empty, verdict allowed);
  No waiting manual confirmation (duplicate/late commit) → 409; the selected value exists in 'input_prompts'
  Two-stage steps each accept one type of waiting stage (§7.5);
- **Contract value taken directly from verdict**: no text extraction, no formatting repair rerun (§4.3 human exception);
  When free-text opinions require semantic routing, combine "judgment steps" to carry (human contract output → judgment
  Enum entry of the step → branch);
- **Human Input Materialization**: When submission is successful, the "submitted content" is written to the message attributed to that human job
  (role=user, origin=human — the enum step is the submitted verdict value; the non-enum step is the text), and when the engine finishes, it is written as a built-in entry
  '<step_id>.step_response' — downstream reads the reserved name, entry value, and final_response uniformly
  Extract values from these records;
- **Waiting for banner input snapshot**: Declares the 'extra_inputs' human step to enter the waiting process
  Snapshots of the current values of each key are written to the banner data; When titles are configured, each item is saved as an optional one
`prompt_title` (the title displayed on the client and source key, humans do not need to translate; the message stream can see the content to be confirmed); this read is consumable (once the value is seen by a human, it is considered delivered), snapshots after re-rendering do not re-read the product;
- **Timeout and Cancellation**: human steps have no timeout limit; when all executing branches are waiting for a human step, the template's overall duration timer pauses. The cancel API can still cancel the waiting;
- **Startup Recovery Exceptions**: jobs in waiting_human remain waiting after a restart (not marked as incomplete), the turn containing this job stays running, and the session does not enter 409; after human submission, the engine resumes from this job (starting from evaluation, already executed steps are not replayed). Graceful shutdown also does not cancel this state (2026-11-15, Issue #225): ongoing jobs that are all declared waiting turns are entirely skipped during shutdown, following the same recovery exception as after a hard kill restart — normal restarts no longer cancel the entire round of pending human confirmation steps. Other states (running / agent_question waiting) are marked incomplete server_restarted during graceful shutdown (Issue #231, see §8.4), no longer cancelled.
### 7.2 Choosing between manual_review (turn boundary mode)
- **human step**: The process pauses within the same turn to wait for human intervention, and continues after submission — suitable for scenarios where confirming the result is a condition for branching in the process; the cost is that the conversation is occupied during the wait (D13).
- **manual_review terminal step**: The process runs normally to completion, and humans add a new turn within the conversation to continue — suitable for scenarios where the confirmation is complex and time-consuming; the conversation is immediately available.
### 7.3 Example of Combined Writing (Free Text → Judgment Steps)
```json
{"name": "free-judge", "entry": "note",
 "steps": {
   "note": {"type": "human", "config": "Please clearly state your request",
            "routing": [{"when": true, "to": "judge"}]},
   "judge": {"provider": "opencode", "config": "Please determine whether the request can be processed automatically",
             "extra_inputs": ["note.step_response"],
             "outputs": [{"name": "verdict", "format": {"type": "enum", "values": ["Approved", "Needs Revision"]}}],
             "routing": [{"when": [{"output": "verdict", "op": "match", "value": "Needs Revision"}], "to": "fix"},
                         {"when": [{"output": "verdict", "op": "match", "value": "Approved"}], "to": "end"} ]},
   "fix": {"provider": "opencode", "config": "Please fix it"}}}
```
Humans only write free-form opinions (no verdict) → The judgment step declares reading `note.step_response` (the built-in entry for the full text submitted by humans), whose enum entries drive branching.

### 7.4 Layout Switch Bridging (C6 Delivered)
**Orchestration identifier**: A template run uses the template name and the resolved entry-step provider. The former version component was removed with template versioning, so overwriting a template without changing its name or entry provider does not trigger bridging. A simple turn without `conductor_template` is represented as an implicit single-step template with the internal identifier `__single__:<provider>`.
**Trigger Rules**: When this turn is issued, if the orchestration identifier is **different** from the previous turn, it bridges to the entry step; if it is the same, it does not bridge (the context is carried over by the dialogue slot). Seven switching scenarios:
single(A) → single(A) does not bridge (verbatim equivalence state); single(A) → single(B) bridges;
single → orchestration, orchestration → single bridges; orchestration T → orchestration U bridges; orchestration T → orchestration T (same entry provider) does not bridge; orchestration T → orchestration T (entry provider changed per-turn) bridges.
**Bridging Format** (entry step prompt, authoritative original text — inserted after user input and before the remaining sections):
```
# Results from the previous round of tasks
{Full text of the previous turn's final response; omit this entire section if the previous round ended in failure/interruption}
# Background Information
The previous rounds of conversation were handled by a different workflow. This round is carried out according to the new arrangement.
If you need to view the complete conversation history before this round, you can call GET {server}/api/sessions/{sid}/messages (paged query for the historical messages of this session).
```
The orchestrated single-step bridging prompt does not have a `What you need to do` section. It contains only the user input, the previous task result, and the background information. The bridging section is constrained by the `PODIUM_MAX_PROMPT_BYTES` limit.
**Historical Message Record Standard**: Bridging the user message records stored by turn **User Original Input**; `prompt_json` and the actual delivered prompt serve as a bridge for the full text — Historical API (GET /messages) Present the user's original words, the agent receives the bridged prompt, the two are decoupled.
**Slots and Equivalence**: When an orchestrated single-step run does not bridge, the prompt is **literally equivalent** to the existing single conversation (the block is delivered unchanged). The slot is always `main` (without `--conversation`), and continuation across turns is consistent with the current behavior.
### 7.5 Supplementary Input by Option (input_prompts)
Human steps can use `input_prompts` to declare additional text prompts for each enum option. After selecting a value in the mapping, the same job enters a second wait; if an unmapped value is selected, it is still completed in a single segment. If this field is not declared, the submission body, banner, products, and routing behavior remain unchanged.
```json
"human_confirm": {
  "type": "human",
  "config": "Please perform manual confirmation regarding the comments raised during this review round",
  "default_value": "Agree, use the recommended plan",
  "input_prompts": {
    "Needs modification": "Please specify the content that needs to be modified",
    "Do not agree": "Please explain the reason for disagreement"
  },
  "extra_inputs": ["review.step_response"],
  "outputs": [{"name": "confirm_result",
               "format": {"type": "enum", "values": ["Agree, use the recommended plan", "Needs modification", "Disagree"]}}],
  "routing": [
    {"when": [{"output": "confirm_result", "op": "in", "value": ["Needs modification", "Disagree"]}], "to": "design", "reset": true},
    {"when": [{"output": "confirm_result", "op": "match", "value": "Agree, use the recommended plan"}], "to": "design"}
  ]
}
```
**Declaration Rules** (Checked at write time, §9):
- A human step can declare at most one enum output entry;
- `input_prompts` must be a non-empty object; each key must belong to the domain of that enum, and each prompt must be a non-empty string;
- `default_value` must not be a key in `input_prompts`, because automatic selection cannot replace human input;
- `input_prompts` is only allowed in steps with `type: human`.
**Run Semantics** (waiting twice within the same job):
- **Choice Segment**: When a job enters `waiting_human`, the banner form = declared·verdict (current state), waiting for the payload to include one more `phase: "choice"` tag (single-step segments do not have this field, the client treats it as a single segment if missing);
- **Submitting verdict ∈ the key set of input_prompts**: According to the current logic, write enum entry products and materialize the selected value message (origin=human, belonging to this job); **job is not completed, engine is not awakened**, the waiting payload switches to a supplemental text segment (`kind="input"`, `options=[]`, `title=input_prompts[verdict]`, `phase="input"`, inputs = first segment snapshot entries (original order) selected entries (name = enum entry name, content = selected value) — do not reread the product, reading the first segment snapshot is consumptive); the interface responds `202 {"status": "waiting_input"}`, job status remains `waiting_human`, turn remains `running`;
- **Submitting verdict not in input_prompts**: follows the current single-segment completion path (complete job and wake engine), behavior unchanged;
- **Supplemental Text Segment**: banner automatically changes to declared·input (main input area takes over, existing form from Issue #204), only accepts `{ "text": "<full text>" }` (required, non-empty, submitting verdict → 400); after submission, materialize text message (hu_ message id), complete job, wake engine (if no waiters after restart, follow existing recovery path);
- **Post-completion products and routing**: `<step_id>.step_response` = this job's last human message (if a text segment was given, use full text; otherwise, use selected value — following the job response text value rules); enum entry product = selected value (written when choice segment was submitted, even if canceled midway)
Retained for investigation); routing evaluation is done once, with conditions referencing enum entries (same as a single-step process, with zero changes to the engine's wait creation and wake-up logic); after the text segment finishes, rules like `reset` still apply as usual;
- **Automatic selection (default_value)**: default is not a mapping key, and the current automatic selection path can be used as is (no waiting, completes immediately);
- **Cancel / Restart / Continue**: can be canceled in both segments (current handling of waiting_human); if restarted during the second segment, the waiting payload is already in text segment form, so it directly continues as text; with `on_abnormal_exit: resume`, the disconnected step is this step, and re-run starts from the selection segment (compared to the old two-step method of "only re-run text steps," the re-run scope is larger, so manual focus only needs to be done once, which is a known difference).
**Equivalence with the old two-step method**: For downstream reads, please read the enum entry name of the selected value; for supplementary text, please read `<step_id>.step_response`; `outputs[].consume` / `step_response.consume`. Set `once` as needed to replicate the consumption behavior of the old method. When free text needs to drive routing, still combine judgment steps according to §7.3 (routing in this section is always evaluated based on the selected value). Valid `input_values` / `input_config` combinations in old records will be converted to per-value mappings during transaction startup; records that cannot be clearly converted will remain as they are and must be saved according to the new fields after editing.
## 8. Human requests initiated by the agent and follow-up after exceptional termination (Delivered)
The agent may initiate requests that require human response (authorization or questions) while running. Once baton receives them, it will always suspend them (not respond to the agent) and report a `human_request` event. Podium will issue decisions under the **step property** `on_human_request`—decision points are centralized in podium, and baton does not perceive template properties.
### 8.1 Step Attributes
| Value | Meaning |
| --- | --- |
| `pause` (default) | The job suspends and waits for manual response; after response, the same turn continues execution from the waiting point (§8.3) |
| `terminate` | The turn enters a terminal state, and the issue is delivered to the user as a reply, without waiting for a response |
- Can only be declared on the agent step; human steps cannot declare it (§7 human confirmation nodes are naturally waiting for humans, so there is no such option);
- The default value has been changed from terminate to pause (Issue #91): when terminate was the implicit default, template authors were unaware that a single question with this property would silently terminate all subsequent steps, while the turn still showed as completed; since Issue #51, simple turns have been pause by default, so now the default behavior is consistent across both paths. Templates relying on the old behavior (questioning immediately terminates) must explicitly declare `on_human_request: "terminate"`;
- Simple turns (without a template) do not have this option, and are fixed to `pause`: a question will be suspended waiting for human response (waiting, canceling, restarting to set incomplete all follow the existing paths in §8.3 and §4.2);
- There is no limit on the number of questions (`max_human_requests` has been deprecated): under `pause`, each question waits for a human response, and resends (after a disconnection, when baton resends the same request) do not re-enter the waiting state.
### 8.2 Termination Rules for terminate
1. **turn terminal state = `completed`, `stop_reason=human_request`, no error code** — process: semantically, it has reached the stage of "handing the question to the user," and is not considered an error;
2. **turn reply always takes the original question**: preferably take the final assistant message of that job (if it contains the question, use it directly); if the agent did not write it or did not include the question in the reply, use the `title` and `description` from the `human_request` event to compose it (the event contains the full original question, independent of agent cooperation);
3. **`final_response` rule does not apply under this stop_reason** — templates with `{"artifact": "<key>"}` still deliver the original question, not the artifact. The question-asking step has not achieved its goal (the output is only the question), so this step does not write artifacts nor perform transfer evaluation, and the process stops at this step.
Finalization determination is placed before job status determination: when the agent crashes after receiving a termination error code (job is marked as failed), the issue is still delivered to the user — the turn still finalizes as `completed` `stop_reason=human_request`, rather than finalizing as failed.
**terminate ineffectual exceptions** (Issue #91): A terminate response only answers the query request with a dedicated error code. The agent ends the current turn on its own, and podium does not enforce it. If the agent initiates a new tool call after the terminate has been sent (practical tests show that Kimi treats the terminate response as 'user gave up answering' and continues working), podium will clear the residual terminate markers—the turn is wrapped up according to the agent-reported `stop_reason`, regular transfer evaluation and output writing are performed, and this termination will no longer be misjudged as query termination closure. A compliant agent will write only one final message after receiving the terminate response and then close, with the terminate wrap-up behavior unchanged.
> Actual test basis (2026-10-21 real device, opencode v2.0.18 / kimi 2.1.1 / zcode 3.15.x,
> For details see the section "Actual Test Records: User Requests Initiated by Agent" in `baton/docs/providers.md`):
> After receiving the termination error code from baton, all three agents do not hang, but the level of cooperation differs — zcode writes the original problem into the final reply, kimi only writes "Permission denied," and opencode outputs nothing.
> Therefore, "using the event original text to synthesize responses" is a guarantee that "the problem will reach the user," not just a backup method.
### 8.3 The Waiting Semantics of pause
When `pause`, the job is suspended waiting for manual response, **the process does not exit**: both the baton process and the agent subprocess remain alive, the response channels between baton and agent stay open, and answers can be sent directly to the agent that is waiting.
**How waiting ends** (there are only three ways):
| Method | Result |
| --- | --- |
| Manual Response | The answer is passed through to the agent, the agent continues execution, the job is ultimately `completed`, and the process proceeds as usual |
| Termination | Step-level / turn-level timeout, user cancellation, or exceeding the number of questions — the process is terminated, the job ends, and the turn ends with the corresponding status |
| Agent Self-Finish | Some agents have built-in timeouts for their reverse requests; if they can't wait, they give up and end the current round — `turn_finished` occurs first, waiting is lifted, and late answer requests are idempotently rejected (harmless) |
**Visible state during waiting** (interface form see api.md §4.2f):
| Object | Status |
| --- | --- |
| turn | `status=running` (waiting does not count as finished), `stop_reason` is empty; session is occupied (starting a new turn returns 409) |
| job | `status=waiting_human`, `wait_kind=agent_question`, `waiting_request` is the original question and options |
`wait_kind` is the basis for distinguishing between two types of waits: `declared` = manual step wait declared in the template (§7), `agent_question` = agent-requested pause (in this document). The client determines 'human intervention needed' by looking at the job's waiting status, **not the turn status**—the turn table does not have any wait-related fields, and during the wait, the turn status always remains `running`.
**Response Payload**: `{"choice": "<option>", "text": "<optional supplement>"}`. The `choice` must be one of the `options` in the request (otherwise 400, validation style same as verdict enum). The response semantics are to 'answer the agent's question' (pass-through): **do not** generate origin=human messages, **do not** perform contract validation, **do not** participate in transfer determination—the answer is only for this agent.
**Submit endpoint splits into two paths based on wait type** (the same `POST .../human-input` endpoint):
| Waiting Type | Processing |
| --- | --- |
| `declared` | Current path: contract verification text materialized as origin=human message job write completed wake up waiter |
| `agent_question` | Pass-through path: choice ∈ options verification job write back running issue `human_request_resolve` (action=answer) |
**No limit on the number of questions** (`max_human_requests` has been deprecated): `pause` at the podium is correct.
Each `human_request` event is queued, not counted, and not subject to quota. Request identifiers registered within the same turn (the same request resent by baton after a disconnection and reconnection) do not enter the queue again; if there are undelivered responses when resending, they will be resent (responses are not lost due to WS disconnection).
**Disconnection and Reconnection**: The disconnection of WS between baton and podium does not affect the agent-side hang (different channels).
Unconfirmed `human_request` events within the disconnection window remain in the baton cache and are resent upon reconnection according to their confirmation position. Podium deduplicates based on `event_id`—the waiting state is not lost due to WS fluctuations; responses submitted during the disconnection are resent after baton reconnects.
**Asymmetry of restart recovery** (this is where the difference between the two types of waiting lies):
| Waiting Type | Is there a process | After Restart |
| --- | --- | --- |
| `declared` | No process | Remains waiting, turn continues `running`, manual submission is still possible |
| `agent_question` | Has process | Set to `incomplete` (the process must have died), subsequent continuation method belongs to dimension two |
`pause` waiting is not considered an abnormal termination—the turn is still ongoing during the waiting period, and `on_abnormal_exit` does not apply (this attribute belongs to dimension two).
### 8.4 Abnormal Termination Mark
Manual request termination is counted as **exception termination** (the process is not fully completed but can be continued). The mark falls on the existing columns in the turn row (`status` / `stop_reason` / `error_code`) without adding new data layer fields:
| turn final state | type of abnormal termination | description |
| --- | --- | --- |
| `cancelled` | Cancelled | User cancellation |
| `failed` | Mechanism failure (step job failure / timeout cancellation, etc., §4.3 situations 1/2) | Process cannot continue |
| `incomplete` | Incomplete | Caused by process restart (written back after force kill recovery; during graceful shutdown, the shutdown path writes the same state itself, Issue #231—service restart is not user-initiated, does not fall under cancelled) |
| `completed`   `stop_reason=human_request` | Termination by human request | §8.2 |
v3 no longer produces `error_code=terminated` (explicit failure termination target has been removed); this classification rule for historical rows is retained for reading old data.
### 8.5 Continuation (resume) After Exceptional Termination
After a turn ends abnormally (§8.4), if the user inputs again in the same session, the template uses `on_abnormal_exit` to declare how this input should be handled:
| Value | Meaning |
| --- | --- |
| `restart` (default) | The new turn starts from the entry step from the beginning (current behavior; templates that do not declare this property remain unchanged) |
| `resume` | The new turn continues from the disconnected step, with outputs and loop budgets inherited along the continuation chain |
This property only concerns **user re-entry**. Auto-resume on service layer restart does not read this property: a restart is an infrastructure event, not a user decision. Recovery always attempts to resume from the disconnected step (Issue #234); resumption uses the original execution snapshot; if there is a disconnected step, it continues from that step. When the resumption chain exceeds the limit, recovery stops and does not restart from the beginning. For details, see the "Auto-Resume on Startup" section in the podium architecture documentation.
#### 8.5.1 Trigger Conditions
Abnormal execution of the same template uses the `template_json` saved in the previous round, and afterward, the same snapshot will be saved to the new turn. Template editing only affects new processes and does not compare the current template with the old snapshot. Specific rules:
1. The original execution snapshot declares `on_abnormal_exit: "resume"`;
2. The most recent turn in the session ended abnormally (one of the four in §8.4);
3. There exists a **disconnection step**;
4. The request selects the same template name, and the steps, provider, prompts, routing, and constraints all use the original execution snapshot;
5. The continuation chain length does not exceed the upper limit of the original snapshot (`max_resume_depth`, default 3).
When the limit is exceeded or the original snapshot is missing, directly return 409 `resume_unavailable` without creating a turn or job; start recovery, record the error, and skip. Queued requests that have been accepted will record a failed turn with no job upon dequeue, with the error code `resume_unavailable`, retaining the original snapshot and continuation relationship, and subsequent queued requests also cannot bypass the limit.
When the previous round ends normally, is explicitly terminated, has no disconnect steps, selects another template, or when the original snapshot declares a restart, the new process will use the template from this request. To explicitly restart with the latest template, you can start a new session. For example: if process A is running and the template is modified, after A fails, continuing it will still use the old configuration; starting process B in a new session will use the new configuration.
(Historically, there was also a sixth rule: 'The product key of a disconnected step declaration has values on the chain'; this guard has been removed along with the omit-if-missing rule — keys without values are valid prompt tokens, not bad continuations.)
#### 8.5.2 Disconnection Steps
Aborted step = a step during exceptional termination where **the goal has not been achieved** and there are still subsequent paths (at least one branch in the routing table leading to an entry step). There are five situations where the goal is not achieved: job failure / job cancellation / job not completed / job completed but terminated due to manual request (the output is only the original problem text, and the business objective of the step has not been achieved) / job completed but the processing of the output for that step has not been completed (Issue #282: the agent has exited successfully, but structured extraction or writing of structured products failed — the engine records `output_failed=1` in the job row where the failure occurred, and the recovery judgment reads this saved flag, so completed is not considered as the goal being achieved).
**Whether the job is completed is not the criterion; whether the goal is achieved is the criterion**. Therefore:
- Turns that stop at the terminal step (without a routing table) cannot continue; - Turns where the job completes normally but fails because no routing table matches (`no_transition`), with the target already reached, also cannot continue.
**When output processing fails but the next step cannot be determined, explicitly refuse to resume instead of silently retrying**: If the previous turn's failure code is `output_format_error` but no disconnect step can be inferred (the old line is not marked, or the failed step has no subsequent path), return 409 `resume_unavailable` according to §8.5.1, and do not treat the completed execution as a new process to restart from the entry point.
**Disconnect Step Group (Task #235)**: When the parallel branching wheel is interrupted, all targets within the wheel that have not been achieved and still have subsequent paths are considered disconnect steps—the continuation plan carries the main disconnect step (derivation priority unchanged) along with the remaining disconnect branches (extra starts). The engine places them all back into the ready queue, each returning to its original wave. Completed branches are never rerun; outputs from agents of interrupted branches cannot be recovered, and the entire branch is rerun (semantically the same as serial continuation).
T2 Fork Extension: **Target steps with unconsumed pending activations are also considered disconnected steps** (voided ignored) — branch gap interruption (all jobs have reached a terminal state, but there are still branch activations in the fork round that have not started). It can also continue without misjudging a restart; when the disconnected step is a join step, its input is inherited along the continuation chain according to the declared key, and activations are recorded and reconstructed from multiple sources (only including completed arrivals, voided ignored; when a join step is entered multiple times, use the most recent round of arrivals according to the entry boundary, historical arrivals are not rendered repeatedly).
#### 8.5.3 How to Run Continuation
When a continuation turn re-enters from a disconnected step, the step's provider candidates start again from the first one (§2.3), without inheriting how many have been attempted in the previous turn; the native session of the candidates is still searched according to the existing binding rules.

- The user's new input generates a **new turn object**, with turn entry 'resumed_from = < previous turn id>',
  Forming an explicit continuation chain (both turn records exist, linkage can be traced);
- The engine **does not start from the entry step, but from the disconnect step**:
  - Break the step job **rerun** (it failed to meet the goal last time; rerunning is a semantic requirement for continuation);
  - Three-segment concatenation: "User input" = new input this time (usually including human answer); If reverted to the old subtemplate call,
    Followed by '# Saved Call Input' and the original task and selected content saved by this call. This turn enters later
    The agent step also carries this input, and the call created in this turn is not concatenated repeatedly. Additional input press
    The disconnect step itself declares 'extra_inputs' **non-consuming** to read the inherited value on the continuation chain (disconnect).
    The step retrieves exactly what it saw in the previous ring, including the once value it has already consumed at that time; There is no implicit
    Source job output section, requires upstream full text reading '<step_id>.step_response');
  - In terminate scenarios, the output of the question steps (original question text) does not enter rerun concatenation — provider
    When the same happens, the conversation slot continues the payload (the agent remembers what it asked); if the provider is different, it is not brought in;
  - After breaking the step, the path proceeds as usual according to the transfer rules;
  - All unused pending activations in the previous turn are restored to the ready queue (click registration).
    Sequence, waiting for the collection to be rebuilt by activation registration): Start step, your old activation line is the starting item
    Consumption (entered), old activations from sibling branches are restored and executed one by one—not just the first one
    and silently discard the remaining branches;
  - **Branches that have entered but not yet completed, re-enter all branches by disconnect step group** (Task #235): disconnect each time
    Each branch has a starting term and belongs to the original wave (wave mode derived from the shunt source step), with the same input
    Non-consumption snapshot read; Reentrancy does not register new activated rows, for_each cursors are unaffected. Known approximation
    (Following T3 handover conclusions R2/R5): The parent-child relationship of the reconstruction wave is null, and it is triggered again after continuation
When the subtree of join=any is canceled, the cancellation range does not include these rebuilt waves—the result still finishes correctly, but the cancellation range is incomplete.
#### 8.5.4 Inheritance of Products and Cycle Budgets
- **Product inheritance across turns** (limited to the continuation chain): Keys declared in a step will inherit the most recently written value from the continuation chain; keys without values on the chain are omitted according to the omit-if-missing rule (valid form for first run / rework entry, not a bad continuation—defensive checks from the old version 'missing value means restart' have been removed in line with this rule).
- **The accumulation scope of append is 'within the current continuation chain'** (previously 'within the current turn'): A continuation chain is a segmented execution of the same logical process, and appended products accumulate continuously along the chain.
- **Loop budgets are consumed continuously across continuations**: Budgets are reconstructed cumulatively according to audits of **all steps** along the continuation chain (using the same mechanism as existing recovery paths: counts are rebuilt according to `step_id matched`). Taking only the latest step would lose counts from earlier steps, so accumulation is necessary.
- **The static guarantee of 'mandatory path' still holds in continuation scenarios**: The template structure has not changed, and writers remain within the template; only the actual execution occurs in the previous turn on the chain.
#### 8.5.5 Maximum Length of Connection Chains
`max_resume_depth` is a template-level configuration, default is 3. The continuation chain length = number of turns in the chain (including the new turn): when there is already 1 turn in the chain, the 2nd turn is added, then the 3rd turn; beyond that, it exceeds the limit, continuation is refused, and the limit is indicated, without creating an entry step. This restriction still counts all turns in the chain (including cancellations), which is not equal to the number of failures; changing the limit of the current template will not affect existing execution snapshots.
#### 8.5.6 When the disconnect step is a human step
Re-enter waiting: New user input **is not automatically treated as** submission for this step—the manual submission of the human step follows existing endpoints and contract verification (§7).
#### 8.5.7 The Boundary with Restart
| | Resume | Restart |
| --- | --- | --- |
| Process Output | Inherit within the resume chain (append continuously on the chain) | New turn starts from zero (engine only reads output of this turn) |
| Loop Budget | Accumulate and inherit across all steps on the chain | Reset (independently counted each turn) |
| Job Chain | Multiple records on the chain, explicitly linked via `resumed_from` | Split into two independent records (new turn restarts from seq 1, old turn remains viewable) |
| Step Execution | Disconnect the step and rerun subsequent steps | Rerun all steps from the entry step |
| Agent Conversation Memory | Retained (continued in the same provider slot) | Retained (continued in the same provider slot) |
| Message History | Retained across turns | Retained across turns |
restart replays the process but **does not destroy the context**: session memory (dialogue slots) and disk files are all intact, and all old turns are fully recorded and can be queried; only the process-level state is reset—loop budget, the scope of products entering the new process, and unfinished intermediate executions.
#### 8.5.8 Effectiveness Rules and Limitations of Multi-Step Blending
- **Template-level unified effect**: `on_abnormal_exit` has only one value for the entire template, treating the abnormal termination of all steps uniformly.
- **Known limitations (explicitly stated)**: The template-level continuation method **cannot be distinguished by steps** — the template author cannot express "continue after the question step terminates, but restart from the beginning if other steps fail." If such a requirement exists, use two templates to handle it (the template containing the question and the subsequent template, bridged and coordinated through orchestration); step-by-step continuation strategies are considered model extensions and are not included in this phase.
## 9. Quick Reference for Validation Rules (Violation 400 template_invalid)
| Category | Rules |
| --- | --- |
| Structure | 'entry' must be a declared step; 'to' only allows declared step IDs / step ID lists / '"end"'; Top-level 'transitions' and 'deliverables' reject; At least one end-state path can be reached from entry; There is no fixed limit on the number of steps and routing rules; '"end"' / '"failed"' is reserved step name |
| Naming | Step names must start with lowercase letters, followed by lowercase letters, numbers, or underscores, with no fixed length limit; Must not be reserved characters 'main' / '_main' / 'failed', and must not end with '__formatter'; Template names must not start with '__' |
| Routing | 'when' Three forms: 'true' **Can only monopolize one table**; '"otherwise"' Up to one per step, must be last, cannot declare 'continue'; Condition references non-object entries declared in this step, operator and value type must match; List operands are non-empty and non-repeated, with no fixed number limit; Constraints on rule-level 'reset' are specified in §4.4 |
| Command | 'config' is required and not empty (pure blank is considered empty) |
| Read/Write | Each key in `extra_inputs` must exist on the writer side (the name of an outputs entry, or a built-in entry of a declared step `<step_id>.step_response` / detector's `<step_id>.loop` / auto_reply step's `<step_id>.auto_reply`), with the exception of the system input `OriginalRequirement`; keys must not repeat, and the array order follows the prompt sequence. `extra_input_titles` must be an object and can only reference keys in the same step's `extra_inputs`; titles must be non-empty single-line strings and cannot contain control characters or Unicode line separators. Entry names must be unique within templates; `update_mode` only allows `overwrite` or `append`; `consume` only allows `always` or `once`. **No mandatory path requirements** (missing values are valid, cyclic loops are allowed, and values not retrieved at read time are omitted) |
| final_response | Only `{"artifact": key}` is allowed; the key must exist in the artifacts pool (including built-in entries); after deleting a write step, the entry must not be reachable via a success-type terminal path |
| outputs | Entry names must be non-empty and unique, must not be `step_response` or end with `.step_response`; `format` must be a valid structure declaration object; entry-level `via` / `routing` and the string `origin` are rejected |
| format | `type` has six kinds; enum values must be non-empty and unique; number `min ≤ max`; string `max_length` must be a positive integer; list `items` is required and element types are restricted to four scalar types, conditional values are checked according to the element type |
| Execution Body | `formatter` only allows two keys: `provider` (non-empty string) and `agent` (nullable) (semantic formatting fallback path execution body, §6.3) |
| human | Must not declare provider / providers / agent / thought_level / model; at most one enum output entry; `input_prompts` is a non-empty mapping of enum values to non-empty prompts, `default_value` cannot be a mapping key, and this field must not appear in other step types |
| auto_reply | Only accepts the five fields `type` / `max_reply_count` / `auto_reply_content` / `step_response` / `routing`; others are rejected (§4.4.4); `max_reply_count` is an integer from 0 to 9007199254740991, boolean values are not counted as integers; `auto_reply_content` must contain at least one non-whitespace character and preserve the original text; routing must have exactly two rules with conditions `true` and `false` of `auto_reply`, targeting a declared step or `end`, unconditional rules, `otherwise` and `continue` are not accepted; entry names of other steps must not be the same as any built-in output name `<step_id>.auto_reply` of an auto_reply step in this template (conflict with built-in boolean output is rejected, checked per instance id, no global reserved words are set) |
| providers | agent step-specific (declare rejection for human / loop_count_detector / for_each / auto_reply); Must be an array of non-empty objects; Each entry only allows four keys: 'provider' / 'agent' / 'model' / 'thought_level'; 'provider' must be a non-null string and not repeated within the same step; optional overrides must be strings or null; mutually exclusive with four single fields (provider / agent / thought_level / model) and used interchangeably to reject; The step to declare providers prompts for unknown agent IDs one by one (if metadata snapshots are available, only a warning is returned, rules are the same as step level §2.2). 'providers: null' is considered undeclared (old notation) |
| Manual request | 'on_human_request' only allows 'terminate' / 'pause'; human steps must not declare ('max_human_requests' has been removed, and residual fields are ignored with unknown keys) |
| Continuation | 'on_abnormal_exit' only allows 'restart' / 'resume'; 'max_resume_depth' must be a positive integer |
| Aggregation | 'join' values are only allowed for 'all' / 'any'; 'entry' steps are not allowed to declare 'join'; Steps with fewer than 2 possible source steps (only from entries reachable) declare 'join' rejection (rules for unreachable steps do not count toward source counts) |
| Diverting | 'to' list is non-empty, has no duplicate IDs, and does not mix '"end"'; 'continue' must be a boolean; Declare the rule for 'continue' that its 'to' must not be '"end"'; The fan-out template must explicitly declare 'final_response'; The 'limit' of loop_count_detector and the template-level 'max_parallel' must be positive integers; For other constraints, see §4.4 |
| Sub-template | References, input mapping, and reference chains of the `sub_template` step are checked at write time; `extra_inputs` can optionally call caller-visible outputs and do not require the referenced template to declare inputs with the same name; `extra_input_titles` uses the same set of keys; there is no fixed upper limit on the number of expanded steps and rules; updating a referenced template re-checks the parent template, and deleting a referenced template returns the reference locations and rejects deletion |
| Deletion Semantics | When deleting a step, the target list removes the entire routing rule of the deleted step (targets cannot be split); single-target rules only remove that target. Reachability checks for `final_response` follow the deletion semantics (success-type terminal paths must pass through the writer) |
| Others | The value ranges for `timeout_seconds` / `first_token_timeout_seconds` / `format_retries` / `max_parallel` / `loop_count_detector` `limit` are shown in the table |
## 10. Complete Example

This example plans a change and then implements it. The `plan` artifact is
available to the implementation step and is also the final response.

```json
{
  "name": "dev-pipeline",
  "entry": "plan",
  "final_response": {"artifact": "plan"},
  "steps": {
    "plan": {
      "provider": "opencode",
      "config": "Prepare an implementation plan for the requested change.",
      "outputs": [
        {"name": "plan", "format": {"type": "string"}}
      ],
      "routing": [{"when": true, "to": "implement"}]
    },
    "implement": {
      "provider": "opencode",
      "config": "Implement the approved plan and verify the result.",
      "extra_inputs": ["plan"],
      "extra_input_titles": {"plan": "Implementation plan"},
      "routing": [{"when": true, "to": "end"}]
    }
  }
}
```

The data dependency is explicit: `plan` writes the artifact and `implement`
declares it in `extra_inputs`. The successful path always passes through the
writer, so the `final_response` reference is valid.

### 10.1 Fixed Shunt Example (to List, Competitive Mode)
```json
{
  "name": "compete-serial",
  "entry": "brief",
  "final_response": {"artifact": "chosen"},
  "steps": {
    "brief": {"provider": "...", "agent": "archer", "config": "Please organize the user's requirements into a candidate proposal brief.",
              "routing": [{"when": true, "to": ["plan_a", "plan_b"]}]},
    "plan_a": {"provider": "...", "agent": "cody", "extra_inputs": ["brief.step_response"], "extra_input_titles": {"brief.step_response": "Planning brief"}, "config": "Use the planning brief to prepare a conservative proposal.",
               "outputs": [{"name": "proposal_a", "format": {"type": "string"}}],
               "routing": [{"when": true, "to": "judge"}]},
    "plan_b": {"provider": "...", "agent": "faker", "extra_inputs": ["brief.step_response"], "extra_input_titles": {"brief.step_response": "Planning brief"}, "config": "Use the planning brief to prepare an alternative proposal.",
               "outputs": [{"name": "proposal_b", "format": {"type": "string"}}],
               "routing": [{"when": true, "to": "judge"}]},
    "judge": {"provider": "...", "agent": "clara", "extra_inputs": ["proposal_a", "proposal_b"],
              "extra_input_titles": {"proposal_a": "Proposal A", "proposal_b": "Proposal B"},
              "config": "Compare the two proposals and select the better one.",
              "outputs": [{"name": "verdict", "format": {"type": "enum", "values": ["Chosen", "All Rejected"]}},
                          {"name": "chosen", "format": {"type": "string"}}],
              "routing": [
                {"when": [{"output": "verdict", "op": "match", "value": "Chosen"}], "to": "end"},
                {"when": "otherwise", "to": "manual_review"}
              ]},
    "manual_review": {"provider": "...", "agent": "hoster",
                      "config": "All candidate solutions are unqualified. Please summarize the defects for manual processing.",
                      "routing": [{"when": true, "to": "end"}]}
  }
}
```

Key points: It is legal for the judge to read the products from a fixed diversion branch (the deletion semantics follow the 'remove the entire entry according to the target list rule' standard); the judge's routing table is a single-step table (selected → end, default → manual_review). Business closure is successfully completed once manual_review is finished.
### 10.2 Tag Routing Example (contains continue, data determines subset)
```json
{
  "name": "tag-dispatch",
  "entry": "analyze",
  "final_response": {"artifact": "final"},
  "steps": {
    "analyze": {"provider": "...", "agent": "archer", "config": "Please analyze the request and list the matched checklist items in the tag list.",
                "outputs": [{"name": "tags", "format": {"type": "list", "items": {"type": "string"}}}],
                "routing": [
                  {"when": [{"output": "tags", "op": "contains", "value": "Risk"}], "continue": true, "to": "risk_check"},
                  {"when": [{"output": "tags", "op": "contains", "value": "Compliance"}], "continue": true, "to": "compliance_review"},
                  {"when": "otherwise", "to": "summarize"}
                ]},
    "risk_check": {"provider": "...", "agent": "hugo", "config": "Please conduct a risk check.",
                   "routing": [{"when": true, "to": "summarize"}]},
    "compliance_review": {"provider": "...", "agent": "clara", "config": "Please conduct a compliance review.",
                          "routing": [{"when": true, "to": "summarize"}]},
    "summarize": {"provider": "...", "agent": "hoster", "config": "Summarize the available review results.",
                  "outputs": [{"name": "final", "format": {"type": "string"}}]}
  }
}
```

Routing conditions refer to the independent `tags` artifact. Object fields cannot be referenced directly by conditions, so every field used for routing must be declared as a separate artifact. To run an archive step for every outcome, include `archive` in each condition's `to` list. In v4, a routing table that uses `when: true` cannot also contain conditional rules.
## 11. Error Codes
| code | Meaning | Source |
| --- | --- | --- |
| `template_invalid` | Template static validation failed (message contains all violation descriptions) | Template creation / update |
| `prompt_assembly_error` | The result of the three-part assembly (including item prompts) exceeds `PODIUM_MAX_PROMPT_BYTES`; default 1 MiB, `0` to disable | Runtime (delivered) |
| `output_format_error` | Item processing failed: submission missing / validation failed and retry budget exhausted, or HTTP failure on semantic formatting direct path (does not consume budget) | Runtime (delivered) |
| `artifact_overflow` | Item content (including accumulated append) exceeds `PODIUM_MAX_ARTIFACT_BYTES`; default 2 MiB, `0` to disable | Runtime (delivered) |
| `artifact_missing` | Reading an unwritten item key (runtime defense for static validation) | Runtime (delivered) |
| `artifact_not_found` | Item declared but job has no assistant messages to write | Runtime (delivered) |
| `provider_missing` | Step cannot resolve provider | Runtime (delivered) |
| `sub_template_snapshot_missing` | sub_template step missing embedded template copy (runtime defense against snapshot corruption) | Runtime |
| `sub_template_input_missing` | Configured sub-template call entered its child flow without the saved assembled user input | Runtime |
| `template_ref_missing` | Name reference cannot be resolved when accepting task (referenced template has been deleted) | Task publishing (api.md §4.1 / §4.2) |
| `no_transition` | After the step is completed, all routing rules are not matched and there is no default rule | Runtime (v3) |
| `join_deadlock` | The branching flows are waiting on each other, forming a loop and unable to proceed (error message lists the steps being waited on and their blocking sources) | Runtime (T2 branching delivery) |
| `step_failed` / `step_error` / `step_cancelled` | Step job mechanism failed (three cases in v3 1/2, no routing; if there is its own error code, the job's error code takes precedence) | Runtime (v3) |
| `turn_timeout` | Orchestration turn exceeds the template's total time limit | Runtime (delivered) |
| `engine_error` | Unified handling of internal engine exceptions | Runtime (delivered) |
