# Provider Catalog Reference
> Status: Continuously updated as stages progress. This article records built-in catalog entries, compatibility patch guides, and real device test records.
## Built-in catalog
| Entry | Mode | Command | Arguments | `compat_patch` | Fidelity |
| --- | --- | --- | --- | --- | --- |
| opencode | acp | `opencode` | `["acp"]` | auto | full |
| traex | traex | `traex` | `["acp", "serve"]` | traex | full |
| zcode | zcode | `zcode` | `["app-server", "--stdio"]` (display value; the startup chain resolves the actual arguments) | none | partial (missing `image_prompt`) |
| kimi | acp | `kimi` | `["acp"]` | auto | full |
| cursor | cursor | `cursor-agent` | `["-p", "--trust", "-f", "--output-format", "stream-json", "--stream-partial-output"]` (print-mode arguments for the run channel; the session layer appends `--resume`, `--mode`, and `--model`, and sends the prompt through standard input) | none | full |
| codex | codex | `codex` | `["app-server"]` | none | full |
| pi | pi | `pi` | `["--mode", "rpc", "--approve"]` | none | partial (missing input images, subagent attribution, and terminal-only extension UI) |

The Pi entry uses `metadata_collectors=("pi-rpc",)` and checks these launcher candidates after PATH lookup: `~/.local/bin/pi`, `~/.pi/agent/bin/pi`, `/opt/homebrew/bin/pi`, and `/usr/local/bin/pi`. It does not use an authentication-file probe because Pi supports more than one authentication method; model authentication failures are reported during execution.
Extended fields of codex entries (selection and practical testing are detailed in the following section "codex provider"): `metadata_collectors=("codex-rpc",)` (single channel, i.e., main channel: model/list skills/list, same-source collection), `auth_probe=codex` (an `auth.json` under `$CODEX_HOME`, or a model provider selected by `model_provider` in `config.toml` that carries its own credential configuration).
Two extended fields of the kimi entry (for acp entries only, definitions see the `catalog.py` module description):
`default_mode=yolo` (the permission mode switched after each session creation when there is no `--agent`),
`auth_probe=kimi` (offline login state probe added after installation detection passes).
Extended fields of cursor entries (model selection and actual measurement see the section 'cursor provider' below):
`metadata_collectors=("acp", "cursor-fs")` (run uses the print private dialect, collection uses the ACP channel and disk skill channel), `metadata_acp_args=("acp",)` (argv dedicated to spawn for the collection channel — entry args are print parameters, collection must go through the `acp` subcommand),
`auth_probe=cursor` (presence of macOS Keychain `cursor-access-token` entry),
`auth_method="cursor_login"` (declarative authenticate before building a session in the collection channel).
Extended fields for traex entries:
`metadata_collectors=("traex-acp", "traex-models")` (ACP main channel collects current models / agents / thought_levels / commands / skills, `traex debug models` supplements model variants), `auth_probe=traex` (executes non-interactive `traex login status`), `builtin_candidates=("~/.local/bin/traex",)`. run still uses ACP transport / normalizer, but settings are applied in the order of model → thought_level → agent by an independent `TraexProvider` after session creation; new `configOptions` returned by model switching responses will replace the session capability snapshot for the last two settings to read, while the sequence of the general `AcpProvider` remains unchanged.
Full access explanation (test conclusion): The ACP mode of opencode **does not have a dedicated full access flag**;

Tests (v2.0.18, with no permission key in global configuration) show that bash / write / edit are executed directly, without any `session/request_permission` round trips. If the user's opencode configuration enables permission confirmation, baton will handle it according to the protocol: after receiving `session/request_permission`, it will suspend and report a `human_request` event, then respond only after the server's `human_request_resolve` command (protocol document §7.1).
The full access semantics of zcode = `yolo` in the execution mode vocabulary (default value when creating a session); the vocabulary is `plan / build / edit / guarded / yolo` (switched with `--agent`, unknown values are decided by the backend, refusal triggers a self-check failure exit code 2). `providers list` lists the fully resolved startup chain for zcode (node interpreter, CLI entry, provider table path); if unavailable, it lists the entire candidate chain.
## Shared Input and Manual Decision Processing
Cursor and exec share `protocol.prompt.prompt_text` and `providers.process_io.drain_stderr_lines`, while keeping their own process startup parameters, stdout parsing, exit code mapping, and diagnostics. Codex and zcode share `HumanRequestGate.await_decision`, continuing to use their respective request normalization and response translators; decline is still converted into recommended answer text, and terminate and agent self-closure are still handled according to the reporting protocol. The location and responsibilities of common functions can be found in [architecture.md §2.1](architecture.md#21-Shared Logic AND-provider-border).
## Managed Provider Token Authentication
Managed enterprise sessions use the official runtime authentication component and accept only `auth_mode=token`. The official base image preinstalls the tested Codex and OpenCode versions declared by `/opt/conductor/runtime-contract.json`; managed execution must use the corresponding protected executables under `/opt/conductor/providers/`. Local command overrides, `BATON_PROVIDER_BIN_*`, and PATH lookup do not select another provider executable in managed mode. An enterprise image cannot replace these executables or versions, and a runtime contract or version mismatch prevents the Pod from becoming ready.

The authentication component prepares a separate provider home for each session and gives each Baton process an isolated environment. `CONDUCTOR_LLM_API_KEY` contains the Token for that process only; the endpoint URL, protocol, model, provider, and provider-home path are supplied by the corresponding `CONDUCTOR_MANAGED_*` variables. Database credentials, Site credentials, instance credentials, and unrelated provider credentials are removed from the child environment. The Token is not written to provider configuration, native history, a checkpoint, or a log.

The supported mappings are:

| Provider | Protocol | Generated configuration | Runtime selection |
| --- | --- | --- | --- |
| codex | `openai_responses` | `$CODEX_HOME/config.toml` sets top-level `model_provider="enterprise"` and `model`; `[model_providers.enterprise]` contains `name`, `base_url`, `wire_api="responses"`, `env_key="CONDUCTOR_LLM_API_KEY"`, and `requires_openai_auth=false` | Baton supplies the same endpoint, model, and provider fields as explicit app-server configuration overrides |
| opencode | `openai_responses` | `<XDG_CONFIG_HOME>/opencode/opencode.jsonc` defines `providers.enterprise.package="@opencode/ai/providers/openai-compatible/responses"`, `settings.baseURL`, `settings.apiKey="{env:CONDUCTOR_LLM_API_KEY}"`, and the selected model entry | The top-level model is `enterprise/<model>` |
| opencode | `openai_chat` | `<XDG_CONFIG_HOME>/opencode/opencode.jsonc` defines `providers.enterprise.package="@opencode/ai/providers/openai-compatible"` with the same `settings` and model structure | The top-level model is `enterprise/<model>` |

Configuration preparation validates the stored endpoint snapshot before every provider start. System and project configuration may keep unrelated settings, including MCP entries, but they cannot redefine the managed `enterprise` provider or change its URL, protocol, Token source, package, or model. A conflicting effective configuration fails with `provider_config_conflict`.

Managed Codex login probing does not treat `auth.json` as a valid login. It requires the enterprise provider configuration, a non-empty process Token, the selected model, and the Responses protocol. Managed OpenCode does not run `/connect`. Both providers reject account files, browser login, device-code login, OAuth access or refresh tokens, subscription state, and any change from Token authentication to account authentication. These restrictions do not change login behavior in ordinary non-managed sessions.

Authentication failures use stable public error codes. A missing Token fails with `provider_auth_missing`; an unsupported provider, protocol, account credential, or login request fails with `provider_auth_unsupported`; an explicit 401 or 403 response from the configured provider fails with `provider_auth_failed`. A managed model selection failure is terminal and does not select a different model or endpoint. Token content is treated as opaque: Baton verifies the configured Token path and the provider response, not the Token's string format.
## Skill Segmentation Processing (`/SkillName` → provider dialect)
The musical input box supports using `/skill_name` (the user's original input) at any token position in the message. The text is stored and delivered as-is via podium. After baton receives the prompt command and before invoking the agent, it processes **each `/token` of all matched skills in the first text block** in two steps (implementation: `src/baton/skill_token.py`, the main run process is connected after `wait_prompt()`; it shares the same token definition with the front-end inline rendering — whitespace-separated, exact whole-word match):
1. **Member Verification**: Reuse the disk scanning channels of metadata (channel names ending with `-fs`, e.g., zcode-fs / kimi-fs, pure directory read; the main channel and opencode-server channel need to spawn processes, which are not within the cost scope of this layer). Names are counted as skill tokens only if they appear in the actual skill list. Scan only once when candidate tokens appear; construction/collection failures are regarded as misses, **do not interrupt the turn**.
2. **Translate by provider**:
| provider | Processing | Description |
| --- | --- | --- |
| zcode | `/name` → `$name` | The `$` prefix is a skill syntax within the zcode session (see the header of the metadata/zcode_fs.py module) |
| pi | Expand confirmed `/name` tokens | Baton reads the live Pi command inventory and expands each confirmed skill file once in the first text block. Native extension and prompt commands keep precedence. A leading `/skill:name` remains native Pi input. |
| opencode / kimi / traex / codex / exec | Pass through as is | Currently no in-session skill syntax needs rewriting; Traex's ACP command notifications use the input hint to indicate the skill has been loaded; Codex has a `skills/list` inventory but the in-session invocation syntax is not confirmed (pending verification; the missing condition is "confirming the input form that triggers the skill within a real Codex session"); once mapping is confirmed, register in `skill_token.TRANSLATIONS`, the front end and Podium do not need to change anymore |
Non-skill names (such as `/etc/hosts`) do not hit validation and are passed through as-is. Translation only affects the content sent to the agent for invocation, **it does not write back to events or storage** — the timeline `user_input` and the podium database always contain the user's original text.
## Parsing and Deployment Requirements of Executable Files
When starting the provider with baton, it must be able to find its executable file. The parsing order is fixed in three layers (as of 2026-10-22):
| Order | Layer | How to Configure | Explanation |
| --- | --- | --- | --- |
| 1 | Local Override | In `[providers.<name>]` of `~/.config/baton/baton.toml`, write the absolute path in `command` | Highest priority; if a path is specified, it takes precedence. If the file does not exist, it fails (will not look further) |
| 2 | Environment Variable | `BATON_PROVIDER_BIN_<PROVIDER_NAME_IN_UPPERCASE>` (e.g., `BATON_PROVIDER_BIN_KIMI`) | Value must be an absolute path; if it's not absolute or the file does not exist, skip this layer |
| 3 | PATH Lookup | No configuration needed | Default behavior: looks for `command` in PATH |
| 4 | Built-in Candidates | No configuration needed (Issue #174) | Each `builtin_candidates` entry declares an official install location, checked one by one for existence (supports `~` expansion, first declared, first matched) — zero-configuration fallback: for official installs not in PATH (kimi / cursor) or bundled in app packages (e.g., codex's ChatGPT.app embedded version), this layer makes them directly available |
Built-in candidates for each item (official default installation location, released with the catalog; custom installation directory is considered advanced configuration, specified using environment variables or local overrides):
| provider | Built-in candidates |
| --- | --- |
| codex | `/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex` (system level), `~/Applications/ChatGPT.app/...` (user level, isomorphic path), `~/.codex/bin/codex` |
| kimi | `~/.kimi-code/bin/kimi` (official installation does not add to PATH, practical records see the kimi section) |
| cursor | `~/.local/bin/cursor-agent`, `~/.local/bin/agent` (symlink locations created by the official installation script) |
| traex | `~/.local/bin/traex` |
| pi | `~/.local/bin/pi`, `~/.pi/agent/bin/pi`, `/opt/homebrew/bin/pi`, `/usr/local/bin/pi` |
| opencode | `~/.opencode/bin/opencode` (official installation script), `/opt/homebrew/bin/opencode`, `/usr/local/bin/opencode` |
| zcode | — (uses its own startup chain for resolution, already includes built-in candidates within the installation package, this mechanism is the model example) |
**zcode does not apply to these four layers**: zcode has its own startup chain resolution (see the “Startup Chain” table in the “zcode provider” section below — the CLI entry is `ZCODE_BIN` environment variable → zcode on the PATH → built-in location in the installation package, while the node interpreter has a separate set of candidates). The four layers in the above table apply to ACP entries (opencode / kimi) and private dialect entries (cursor / codex / pi); zcode's executable resolves according to its own chain, and `BATON_PROVIDER_BIN_ZCODE` does not take effect.
When all four layers fail and an error is reported (exit code 2), it will specify: the provider name and the commands tried, the four layers attempted, and the fix (confirm installation / set environment variable / write local override), and it indicates that if the built-in candidate layers are not hit, it usually means they are not installed or installed in a custom directory.
`baton doctor` outputs the hit layer and absolute path of the executable file for each provider (`local override` / `environment variable` / `PATH search` / `built-in candidate`), and if not found, lists the fix methods as well — the problem can be seen at the deployment check stage, no need to wait until the turn fails.
**Deployment Requirements (Issue #174 Final Version: Zero Configuration)**: After DMG installation, users do not perform any configuration—baton automatically scans the official default installation location (the fourth-layer built-in candidate) and does not rely on user-configured PATH/environment variables/local overrides; these three are only means for troubleshooting and customizing the installation directory. zcode resolves according to its own chain (see the zcode exception note above).
## Compatibility Patch Guide
- Patch protocol: see `baton/src/baton/providers/acp/patches/__init__.py` (five hooks
  interpret_background); principle: 'only translate, do not invent';
- `compat_patch` ternary states in catalog: `auto` (matches according to agentInfo.name, case-insensitive) /
  patch name / `none` (disable patch, only fallback to built-in generic mapping, no crash);
- Four-layer mapping priority: explicit patch mapping → built-in toolmap → ACP kind → other fallback;
  if action is not other, it is fixed, targets are recalculated with the new complete rawInput snapshot (never revert);
- New patches can be discovered by `auto` once registered in the `PATCHES` registry.
## traex provider(0.216.0)

TraeX provides native ACP through `traex acp serve`. The `agentInfo.name` in `initialize` is `traecli-acp`; a compatibility patch interprets `sessionCapabilities.resume={}` as supporting resume, and writes the observed `update._meta.traex` sub-agent tags (`subagent_control` / `subagent_child`, prioritizing `agent_name`, fallback to `agent_id`) into a unified event `subagent` field. Child sessions without observed stable fields and background sessions are not inferred.
Conversation settings cannot follow the fixed sequence of the general ACP: models like Seed-Code do not provide a thought option. Only after switching to `gpt-6.1-sol` does the model response of `session/set_config_option` return the `reasoning_effort` vocabulary. Therefore, independent adapters first create a pure ACP session, then apply settings in the order of model → thought_level → agent; model and thought failures follow existing recoverable errors, while illegal agent mode still results in startup failure.
Metadata uses two dedicated channels. `traex-acp` retains the ACP's model, mode, and thought parsing, and classifies non-built-in items in `available_commands_update` with input hint `Optional skill instructions` as skills; `traex-models` performs the read-only `traex debug models`, uses `config_name` as the selectable id for ACP, and fills `models[].variants` from `supported_reasoning_levels[].effort`. `ultra` exists in the debug catalog of version 0.216.0, but after model switching, the ACP `reasoning_effort` vocabulary does not accept this value, so it is not output as a `--thought-level` variant.
Login status is only checked by calling `traex login status`: exit code 0 means logged in, non-0 means not logged in;
baton does not actively start interactive login, nor does it read credential contents. Version 0.216.0 on a real device verification:
`traex login status` outputs `Logged in using Trae` when logged in, and exit code 1 when `TRAE_HOME` is isolated.
## Actual Measurement Record Standard
- **Any conclusions involving agent behavior must specify the tested version number**; "does not exist" should be written as "does not exist in vX.Y.Z." Agent upgrades often change these behaviors, and negative conclusions without a version number can mislead future users — the P0 conclusion about "opencode's question-asking tools not generating reverse requests under ACP" was documented in authoritative documents this way, but it only applied to v2.0.18 – v2.0.21 (starting from v2.0.22, opencode switched to `elicitation/create` to ask questions);
- When behaviors differ between versions, **record them by version on separate lines**, do not merge into one line;
- Conclusions without real-device data should be marked as "to be verified," and specify which conditions are missing for verification;
- **For items to be verified, clearly state the missing conditions**, not just "to be verified." For example, "the multi-select form field type has not been verified"—the missing condition is "opencode needs to produce question fields with `type` as `array`" —in the current 9 real payloads, all field `type`s are `string`, and array types have never appeared;
- When the 'Real Device Triggered' column appears, the same row must include a version number — 'Real Device Triggered' only indicates 'tested on this version,' it does not mean 'true for all versions.' Without a version number, the amount of information conveyed is not much more than 'source code inference.'
## Test Record: opencode v2.0.18
Test environment: macOS, opencode v2.0.18 (`opencode acp`), 2026-10-15.
Tool samples: read / write / edit / bash (including sed, background) / subagent.
### Capability Detection (initialize response)
- `agentCapabilities.loadSession = true`; `sessionCapabilities` include `resume`, `list`, `fork`, `delete`, `close`;
  ⚠️ The resume broadcast of the same binary is observed inconsistently across sessions (earlier tests only loaded loadSession),
  baton prioritizes according to §2.3: if there is resume, use resume; otherwise, load swallows replay—both paths have been tested;
- `promptCapabilities`: embeddedContext, image;
- `agentCapabilities._meta`: `{"opencode/child-session-updates": true}` (private signal declaration for child agent updates).
### Differences in Tool Invocation and Patch Translation
| Actual Observations | Original opencode Form | Patch Translation |
| --- | --- | --- |
| ToolCall.name is always null | Tool name is in `title` (read / write / edit / subagent); bash-type title is a command string (`ls -la`) or `shell` | For bash, sniffing is based on `rawInput.command` |
| bash streaming rawInput | pending frame `{"cwd":...}` (no command), later frames carry full `{"command":...}` | Temporarily classify pending frames as other without guessing; upgrade when command arrives (`sed -n` → read_file, `sed -i ''` → edit_file, distinguish correctly) |
| sed script expression leakage | In `sed -i '' 's/a/b/' f.txt`, the empty backup parameter causes the script expression to mix into path candidates | Sniffing skips empty string tokens and script expressions; targets only keep `f.txt` |
| read / write / edit | rawInput keys are `path` / `{content, path}`; read carries locations (**relative path**, violating ACP absolute path convention) | Targets are absolutized according to workdir (including normalization of locations) |
| subagent tool | title `subagent`, kind `think`, rawInput `{agent, description, prompt}` | → `spawn_subagent` (kind may be misclassified as think) |
| Sub-agent Affiliation | Sub-agent chunk / tool_call carries '_meta.opencode/child-session: {id, parentID, depth, title}'; Main proxy no _meta | → 'envelope.subagent = title' (id back-up); Tested 8 sub-agent chunks all have correct attribution |
| Tags of reused subsessions | Tested (2026-11-05 online incident): When the subagent tool reuses an existing subsession with 'sessionID', the child-session's 'title' remains at the title of **first creation**, while all subproxy events in the reuse wheel still carry the old title. Grouping the timeline by label merges the reuse wheel's tool_call/messages into the history grouping | → When the patch recognizes the subagent tool, registering 'rawInput.sessionID → current description' (override), 'interpret_meta' / 'child_session_of' prioritizes returning the registered tag (rawInput.sessionID is the same as child-session id, confirmed by toolCallId prefix testing); First call (no sessionID) is not registered; title is the current description |
| Manual requests for sub-agents | v2.0.x tested with '_meta.opencode/child-session'; v2.1.2 tested with 'elicitation/create' without '_meta', only with the sub-agent session prefix 'toolCallId' ('ses_xxx:call_yyy') | → 'human_request' event envelope 'subagent' with same attribution (Issue #51 Stage C): payload with '_meta' directly translated; If not, revert the 'sessionCallId' prefix to check the 'session/update' registered 'session id → name' table (online incident fixed on 2026-11-04); Main agent bare ID not found, actually null |
| Backend Command | bash rawInput with `background: true`; the launcher tool_call completes immediately, the process stays in the background, output does not return | → Marked with `background: true` (Decision 21); `open_tool_calls` is truly empty (launcher has completed, no fictitious long lifecycle) |
| messageId | Most chunks come with a messageId (including `:reasoning:0` form variants) | The agent's own ID is used directly, synthetic_message_id=false |
### Interleaving and Diversion
Sub-agent output and the main process arrive interleaved, as measured to be normal: messages are shunted according to `(message_id, subagent)`, tools are shunted according to `tool_call_id`, and each of the two streams is continuously appended without mixing with the other (Rule 2 of §2.6.2).
### Patch disables rollback (compat_patch=none)
Actual rollback path: behavior determination degrades to built-in mapping (the command string title of sed -n is not recognized → execute rough mapping), subagent attribution is lost (subagent=None), no annotation in the background—the event flow is complete, no crash, turn ends normally.
### Residual Observation
- `sessionCapabilities.resume` broadcasting is unstable (different observations at different times for the same binary), relying on a preference logic rather than capability assumptions — this is the current implementation;
- opencode occasionally starts and then immediately exits (exit=1, suspected brief interruption in the upstream model service); baton reports connection errors truthfully, with retries handled by the server by reassigning turns;
- bash pending frames can determine the action, relying on the observed fact that "commands always arrive with the streaming rawInput"; if future versions of bash frames consistently carry no command, the action will remain `other` (the cost of not guessing) — verify when upgrading versions.
### Legacy Observations in exec Mode (P4)
- There is a theoretical deadlock window when sending a large prompt through stdin: if the child process does not consume stdin and its own output fills the pipe buffer, both sides will wait on each other. The current production CLI all use a "read first, then write" pattern and do not trigger this; when enabling a real exec target agent, it should be modified to "write to stdin in a background thread" as needed to eliminate this.
## Test Record: metadata Collection Channel (opencode v2.0.18)
Test environment: macOS, opencode v2.0.18 (`/opt/homebrew/bin/opencode`), 2026-10-16.
Collected objects: conductor project directory (project perspective) and neutral directory (global perspective).
### ACP Main Channel Behavior (Snapshot Solidification Defect Verified by Practical Measurement)
- `session/new` response `configOptions`: only 8 models (from auth.json providers: kimi × 4, zhipuai × 4; `currentValue` is the default kimi-for-coding),
  **the 12 `opencode/*-free` models in the backend cannot enter the snapshot**—within the 5-second window, the first time the condition “there is a default model and a main agent” is met, it is solidified (`catalogs` Map is cached per cwd, never refreshed; known issue in v2.0.18); baton serves as a supplementary channel to complete the union, tested to fill up to 20;
- `configOptions[category=mode]` only has two primaries: build / plan; global custom main agents like hoster / lucy are not in the snapshot—similarly completed by the supplementary channel;
- skills have no ACP source at all (structural missing); `available_commands_update` notification does not arrive with session/new in local environment (behavior in v2.0.18)—commands actually come from the supplementary channel (when ACP baseline is empty, all take data from the supplementary channel according to union rules).
### serve --stdio Supplementary Channel Field Test
spawn parameters: `opencode serve --stdio --port 0`, environment variable `OPENCODE_PASSWORD` injects a random password, Basic auth username `opencode`; the first line of output is `{"url":"http://127.0.0.1:<port>"}`. Four endpoint test results (v2.0.18):
| Endpoint | Data Content | Actual Measurement |
| --- | --- | --- |
| `GET /api/model` | 20 items (including 12 `opencode/*-free`), the first request on cold start may return `[]` | Poll until non-empty |
| `GET /api/agent` | 16 items (4 primary, 9 subagent, 3 hidden) | Collection layer filters hidden → 13 |
| `GET /api/command` | 2 items: init, review | Complements scenarios missing ACP notifications |
| `GET /api/skill` | 8 items (including large content objects, output trimmed) | Only source of skills |
⚠️ **Endpoint Format Revision (v2.0.18 Actual Test)**: The four endpoints now return an envelope structure `{"location": {"directory": ...}, "data": [...]}`, with the data under the `data` key — In the early design documents, the shorthand record `/api/model → 18 lists` should refer to this section; the collection layer uniformly unpacks `data`, keeping the list in bare form for compatibility.
### Dual-Perspective Measurement (scope semantics)
- **Project Perspective** (`--workdir .` = conductor): 20 models (default kimi-for-coding), 13 agents (main 4 / sub-agents 9), 8 skills, 2 commands, taking about 2.2s;
- **Global Perspective** (default neutral directory): the number is the same as the local/project perspective — environmental facts: 9 custom agents (archer / clara / cody / dalaran / faker / hoster / hugo / lucy / saber) and all 8 skills are installed in the global `~/.config/opencode/`, and the conductor project's `.opencode/` has no project-level agent/skill overlay;
- **Controlled Overlay Experiment** (verifying scope propagation): placed project-level `.opencode/agent/m5-demo-agent.md` and `.opencode/skill/m5-demo-skill/` in a temporary directory outside the repo, pointing `--workdir` to this directory for collection → agents 13→14, skills 8→9, project overlay takes effect in reality, single-line normalization for description, SKILL.md content not leaked.
### Random Inspection of Sensitive Information (Practical Test)
- auth.json vendor key values: do not appear in any output;
- The content body of `/api/skill` and the internal paths of path: do not appear in any output (output only id / name / description);
- The permissions matrix of `/api/agent`: do not appear in any output (output only id / name / kind / description / source).
### Known Boundaries
- **stderr Drain Timing**: The stderr drain task of the supplemental channel only starts after the first line (URL) is ready; if serve outputs excessive stderr before readiness, it may fill the pipe buffer and block writing, appearing as a readiness timeout. In version 2.0.18, actual tests show that stderr is empty before serve is ready, so the real risk is very low — note it as a boundary, and adjust the drain timing as needed if behavior changes in future versions.
- No residual processes after collection (`pgrep -f "opencode serve|opencode acp"` is empty as confirmed by tests); the neutral directory `metadata-sandbox/` is still empty after collection (the implicit assumption that opencode does not write files to cwd is confirmed in practice).
## zcode provider (app-server private dialect)
zcode does not have native ACP support; the CLI is `zcode.cjs` within the desktop installation package, providing a private protocol of "line-separated JSON without a jsonrpc field" via the `app-server --stdio` subcommand. The implementation refers to the zcode-acp project (github.com/martty/zcode-acp) and verified fact rules, with all the following key points checked in practice on a native machine (macOS, Desktop 3.15.3 and 4.1.2, installed CLI). Desktop 4.x encrypts the credential store as `enc:v2`; baton reads it with the credential key described in the Credential Key row below (Issue #323).
### Startup Link (providers/zcode/resolve.py)
| Segment | Rules |
| --- | --- |
| CLI entry | 'ZCODE_BIN' environment variable → the built-in location of the zcode → installation package on the PATH (macOS:'/Applications/ZCode.app/Contents/Resources/glm/zcode.cjs' is isomorphic to '~/Applications').
| node interpreter | When the entry is a JS file, you must explicitly specify: 'ZCODE_NODE' → '/opt/homebrew/bin/node' → '/usr/local/bin/node' → PATH → Zed Built-in node (newer version first) → ZCode.app embedded Electron master binary ('ELECTRON_RUN_AS_NODE=1', the last candidate when there are no nodes on the machine). For each candidate, use 'node -e "new (require('node:sqlite'). DatabaseSync)(':memory:')"' Tested (Node < crashed immediately after starting 22), resulting in process cache |
| node runtime parameter | '--no-network-family-autoselection --dns-result-order=ipv4first' (Happy Eyeballs on networks without IPv6 routing will cause all model requests to fail; 'ZCODE_KEEP_HAPPY_EYEBALLS=1' closes this compatibility parameter) |
| Subcommand | 'app-server --stdio --disallowed-tools "CronCreate CronList CronUpdate CronDelete"' (Cron* requires the host to implement automation/* reverse request; baton does not implement it so it is disabled by default; 'ZCODE_ENABLE_AUTOMATION_TOOLS=1' returns to the user's own expense) |
| Required Environment Variables | `ZCODE_BUILTIN_PROVIDER_CONFIG_FILE` (zcode-builtin.json under `provider/` or `../config/provider/` next to the entry) and `ZCODE_PERSONAL_PROVIDER_CONFIG_FILE` (`~/.zcode/v2/provider_config.json`, it is also valid if it does not exist) **must be injected simultaneously**: setting only the former will make the CLI take the resync path and rewrite the provider table version, after which all account models will report 'Model does not exist in Provider Registry'; if neither is set, the CLI inside the installation package will exit within one second of startup. |
| Data Directory | Baton does not set `ZCODE_HOME`; if the user sets it and the directory name is `.zcode`, it is translated to `ZCODE_DATA_BASE_DIR` recognized by the backend (the backend contract is "the parent directory of .zcode"), otherwise a warning is not translated. |
| Credential Key | Since zcode 4.x, credential values are encrypted as `enc:v2:<source>:<keyId>:<iv>.<tag>.<cipher>` (AES-256-GCM, keyId = the first 24 hex chars of sha256(key)). In `os` mode the key lives in the system credential store (macOS Keychain service `ZCode Credential Encryption`, account = sha256 hex of the absolute credentials file path); the first read triggers a system authorization prompt — choose "Always Allow". In `env` mode the key is sha256 of `ZCODE_CREDENTIAL_SECRET`, `ZCODE_CREDENTIAL_SECRET_FILE`, or the `credential-secret` file next to the credentials file (0600, 32-4096 bytes). The credentials file path can be overridden with `ZCODE_CREDENTIALS_FILE`. Baton only reads credential data (providers/zcode/credential_key.py and os_keychain.py); legacy `enc:v1` values from 3.x remain readable. |
| Failure | If both the entry and node are empty → startup self-check error (exit code 2), error message lists all candidate paths |
### Conversation Lifecycle (Dialect Differences with ACP)
| Dimension | ACP (opencode) | zcode |
| --- | --- | --- |
| Handshake | initialize | None |
| Create Session | `session/new {cwd, mcpServers}` | `session/create {workspace{workspacePath,workspaceKey}, mode}`, id is in `result.session.sessionId` |
| Resume | resume / load (swallow replay) | `session/resume`   `session/read`   `session/subscribe` (events only go through subscription stream; omit afterSeq on first subscription to avoid backend fully replaying the window) |
| Prompt | `session/prompt {prompt: blocks}` (response includes stopReason) | `session/send {content: string}` (response is only accepted; **for final turn state, watch events**) |
| Final State | response arrival indicates final state | `turn.completed` (resultType=success → end_turn)/`turn.failed` events |
| Cancel | `session/cancel` | `session/stop` notification |
| Events | `session/update`   `update.sessionUpdate` | `session/event`   `type/payload` (model.streaming / tool.updated / turn.* / session.updated), events include turnId
| agent / gear / model | configOptions   set_config_option (three categories: mode / thought_level / model) | `session/setMode` / `session/setThoughtLevel` / `session/setModel` |
Event normalization fully reuses acp/normalizer: providers/zcode/events.py translates zcode events into ACP-style update dictionaries (field mapping, turn ownership, tool input parameter caching, background task cards), and then passes them to the existing Normalizer. Key rules: `model.streaming` tool_call frames declare input parameters in a streaming manner before scheduled frames (the latter may omit input and rely on the cache to fill in); automatically triggered turns from completed background tasks (inputSource=background_task) are discarded as a whole (except for the end-state frames of turns with clear ownership); internal backend turn events (changing turnId) are discarded until their end-state; for sub-agent stopped lifecycle frames, any tool calls under that sub-agent without an end-state are finalized (adding `cancelled`) — zcode's batch closing frames (tool.updated kind=batch) do not forward sub-agent calls, and only a portion of sub-agent-parallel declared calls may be executed, while the rest stop at scheduled and have no subsequent frames (as tested in session cs_01m6pd39 on 2026-11-06), without this settlement the display will forever show 'in progress'.
### Runtime Link (required for headless, all are migrations of zcode-acp validation rules)
- **Account Snapshot Push**: When headless starts without a desktop host, it does not push `provider/updateAccountConfig`. All account providers remain with `entitled:false`, and the model list is empty. Baton constructs and pushes the snapshot before creating a session (the push is implemented in `account.push_account_config`; the metadata main channel zcode-rpc shares the same push helper before session creation starting from 2026-11 (Issue #38); the create response is the actual model list): revision hash = `zcode-builtin:<revision>:<sha256(injection path)>` (the hash covers the path, not the content); entitlement evidence has five layers—desktop availability determination (coding-plan-cache.json, 3.x) → config.json's builtin:* enabled apiKey (3.x) → encrypted credential store (individual plan key; on 4.x this layer needs the enc:v2 credential key, see the Credential Key row) → OAuth login state (oauth:active_provider, baton can use it to obtain project tokens, see next item) → setting.json selection record (`modelProviderFamilySelectedKeys` on 3.x, `providerFamilyConnectionSelections` on 4.x);
- **Default Model Binding**: After create, the session is not bound to any model (settings.model.current is None), and sending a prompt directly is rejected with "Select a model before continuing." Baton selects the first item from settings.model.available (which only has content after the account snapshot push; if none, falls back to the disk model list), following the `session/setModel` tiered downgrade ladder: `--thought-level` → without tier → by candidate models one by one (models declaring a tier must include options.reasoningLevel, otherwise the backend rejects);
- **Explicit --model Injection** (Issue #21): When `--model` is specified, all of the above default selections are skipped.
Using the requested value as the unique candidate, follow the same setModel demotion ladder (value = metadata model entry).
  id, 'provider_id/model_id' form; Session bound to other models will also be overridden as usual). Morphology is illegal
  (No '/') No request, direct downgrade; All candidates rejected, write the reasons to model_apply_error for reporting
  'model_apply_failed' error event, turn does not block; exec mode has no injection capability, with
  '--model' Always downgrads and leaves traces. Arrange (template steps) paths No model is issued this issue. Model — step level
  The model field is a follow-up extension of the template DSL, and after deployment, podium transmits it step-by-step;
- **Reverse Request Response** (the two methods respond differently, tested schema on 3.15.x):
  `interaction/requestProviderRuntimeHeaders` →
  '{headersApplied: true, requestAuth: {apiKey}}' or honestly reject
  `{headersApplied: false, errorMessage}`; `session/requestRuntimePreferences`
  → `{nativeSearchEnhancementsEnabled: false}`. Credential keys are tried in order
  config.json. Encryption Credential Library (AES-256-GCM, machine-bound key, cryptography dependency),
  OAuth login mode exchange (next item);
- **Manual request response** ('interaction/requestUserInput' and 'interaction/requestPermission'): Unlike the two methods above—these are manual requests,
  After baton receives it, **suspend and report the 'human_request' event**, waiting for the server
  'human_request_resolve' command response (protocol document §7.1); the rest
'interaction/*' always returns "Method does not exist," the agent takes the failed path and does not hang.
  **Exception (2026-11-09, '--decline-mode-switch' enabled by default; Override from 2026-11-14
  ACP, Issue #220)**: ExitPlanMode mode switching approval requests are directly pressed before being pending
  The provider's rejection response does not generate request_id or report manual request events—this is the case
  Approval does not match unattended automated execution and defaults to all sessions (orchestration steps, single rounds, probes).
  Close this approval interaction. Two identification lines:
  - zcode:'requestUserInput' has 'prompt' as fixed copy
    'Tool ExitPlanMode requires user interaction' (tested on real machines in zcode 3.15.x).
    and 3.17.x; the only option is Approve), reject the form '{"action": "decline"}';
  - ACP: 'toolCall.title' in 'session/request_permission' is exactly equal to '
    'ExitPlanMode' (tested on kimi 2.4.x, live site).
    cs_01m7d8erpw4kke8snh9qg17bvx; Options are semantic options like "Revise / Implement Implementation"),
    The rejection form is the cancellation of the ACP specification '{"outcome": {"outcome": "cancelled"}}'.
  Trajectory: One line in the baton log with one 'notice' event; **Toolframe synchronization suppression (2026-11-15,
  Issue #237)**: ExitPlanMode toolframe (zcode 'tool.updated' / ACP).
  The tool_call) of 'session/update' is also not reported—rejected calls never have a final frame again,
  Reporting it means a line of call that is always pending; normalizer ignores calls entirely by call ID
All frames (including update frames without a title), `turn_finished.open_tool_calls` are not recorded. This suppression is unrelated to the `--decline-mode-switch` switch (the manual approval path is inherently a fixed-text blind approval and does not require tool invocation). The actual questions in AskUserQuestion, as well as inquiry-type and general authorization requests, do not trigger this suppression and will be reported as usual; setting `--decline-mode-switch=false` restores manual approval. Other providers (cursor does not have manual request capability, codex/exec have not been tested for this request) ignore this parameter (tool frame suppression is implemented once in the normalizer and applies to all providers). When the agent changes the text or tool name, the recognition fails and behavior reverts to suspended reporting (current situation); there will be no erroneous rejections (implemented in: `ZCODE_MODE_SWITCH_PROMPT` / `is_zcode_mode_switch_request` / `ACP_MODE_SWITCH_TOOL_TITLE` / `is_acp_mode_switch_permission` / `MODE_SWITCH_TOOL_NAME` in providers/human_request.py, interception branches in providers/zcode/session.py and providers/acp/session.py, and tool frame suppression in providers/acp/normalizer.py; tested in tests/test_decline_mode_switch.py and tests/test_normalizer.py).

The two principles for deduplication and attribution (Issue #51, Stage C): zcode's `tool_call_id` is always null, and when the same question is rejected and retried, deduplication is based on the text key according to §7.1.6 (each question is reported only once); if a decision has not been made (during the pending period) and the agent resubmits the same question, it is also reported only once (according to the pending retry rule in §7.1.6 of the protocol document, verified on real devices in Stage E).
The request payload has no sub-agent signal; the envelope 'subagent' of the 'human_request' event is true
  null, no false attribution;
- **OAuth project token exchange** (providers/zcode/project_token.py): None on disk
  Machines with planned API keys (typical OAuth login in GUI) can also be active. Using credential databases
  'oauth:{family}:access_token' runs the same protocol on desktop (reverse zcode.cjs test).
  The credential store holds values as plaintext (3.x test data), `enc:v1:` (3.x,
  AES-256-GCM with the locally derived fallback secret), or `enc:v2:` (4.x; the key
  comes from the system credential store or a managed secret, see the Credential Key
  row in the Startup Link table):
  getCustomerInfo locates the institution/project (names containing "default institution" or "default project" are preferred) → find
  Or create a project key(usageScene=1=CODING_PLAN) → 'name=="zcode-api-key"'
  POST access_tokens Swap out project tokens for backend supply. Tokens and institution/project positioning are only cached
  In-process (refresh 120~180 seconds in advance); access_tokens Discard location rebuild and rerun when returning 404.
  Instantaneous failure auto-retry (Issue #112): Network class failure (connection exception / timeout / 5xx / 429)
  After retreating for 1.5 seconds, the entire chain retraces once (only once, timed from the first attempt, exceeding 30 seconds).
  Budgets are no longer retried — the session establishes callbacks waiting for the party to timeout itself); Response patterns to local issues
  If conditions are missing (such as no login state, etc.), retries will not change and will indeed fail.
  origin:bigmodel uses environment variables BIGMODEL_API_BASE_URL or https://bigmodel.cn,
  zai uses https://api.z.ai. HTTP uses the standard library urllib (synchronization), timeout 20 seconds;
  Tokens / keys only live in process memory and request headers, without writing logs.
### Known boundaries (not done / impossible for the first phase)
- **Image prompt**: session/send only accepts plain text (catalog missing=image_prompt
  unique item); zcode has attachments mechanism, which can be connected as needed;
- **OAuth Exchange Boundaries**: Individual coding plan uses OAuth login mode to exchange for project tokens
  can be activated (see runtime link); start-plan requires Alibaba Cloud captcha, in exchange for not implementing it,
  runtime headers honestly reject; OAuth tokens expired and machines with GUI long unlogged in and refreshed still remain
  Unavailable—probe only performs offline checks (checking login family and token freshness), resulting in failure
  Errors are truthfully reported during the turn phase;
- Differentiation signals used by internal sub-agent tools (Corrected on 2026-11-05; original conclusion "no discrimination signal" was incorrect):
  Signal present — zcode forwards the child proxy toolframe to the parent session event stream and payload
  `source="subagent"` / `agentId` / `agentType` / `childSessionId` /
  'description', callId rewritten to '<agentId>tool_subagent__<childToolCallId>';
  Lifecycle frames (spawned / stopped) are mapped to the generic 'session.updated' (payload).
  `agentId`   `childSessionId`   `description`). Previous surveys only verified the direction of requests
  (The manual request payload indeed has no signal) and event type enumeration (lifecycle frames have no dedicated type name, from The enumeration appears to be nonexistent, missing payload content. The translation layer has been merged by payload attribution ('events.py'
  '_subagent_meta' lifecycle frame registration tag, read by 'ZcodePatch'); Sub-agent
  **Text stream** does not forward (only tools and authorization), chunk attribution is indeed not possible; Backend task card
  (Agent casting new cards / backend Bash reusing boot cards) has been implemented;
- Metadata collection without skill text (trimming principle); `state.updated` / `turn.steer*` / `turn.terminal` quietly ignored (forward compatible). `session.titleUpdated` will be modeled starting from 2026-11-06 (→ `session_title` event, see below).
### Conversation Title (Modeling on 2026-11-06)
- Payload verification on real device (zcode CLI 3.15.3 package schema `Nkr`, strict validation for `m.object`):
  `{title: string, previousTitle: string, source: "default"|"first_input"|
  "generated"|"custom", messageID?: string}`, belongs to a persistent event set (replayed on resume);
- Timing of backend generation: `first_input` is pushed immediately after the first input (reachable within the turn);
  `generated` is asynchronously generated by the backend, often after the process exits in this turn — baton relies on the next resume's `session/read` (`session` object in the response carries `title` / `titleSource`, is isomorphic to create) to read it back, only reporting `generated` / `custom` (`first_input` / `default` duplicates with server-derived truncation, not re-reported);
- On the ACP side: `session_info_update` is an UNSTABLE RFD (`{title?, updatedAt?}`, no capability gating), removed from the unmodeled ignore list, same translation as `session_title`. Real device conclusions of each provider (2026-11-06, kimi 2.4.1 / opencode 2.1.2 package reverse check, ACP probe tests):
  - **kimi**: ACP adaptation layer does have push (metadata title changes → `session_info_update` carries the current title, no capability gating), but all triggers for title "generation" are in its own UI layer
    (TUI `handleTurnEnded` → `maybeAutoGenerateSessionTitle`; desktop session view handles firstTurn at the end) — headless ACP mode (`kimi acp`) has no generation trigger points,
'titleKind' stops at 'replaceable' (original prompt placeholder). And session lock is exclusive (tested:
    When the in-transit instance is held, 'session/resume' reports "in use by another Kimi Code CLI."
    instance"), Baton, other kimi instances in the active window cannot change their title—the title is generated
    Pushing on this link is equivalent to not receiving it. Note that placeholder pushes are real arrivals (2026-11-06 Real machine).
    Empirical evidence: When creating a session, kimi writes the full prompt as replaceable and pushes immediately,
    'session_title' event source=null) — Translation as is bypasses the server's placeholder filtering
    (Ignore only headings with source first_input/default), and cover them with the entire prompt
    50-character cutoff of derived titles; Therefore, acp/normalizer must first be translated by providers/kimi_title.py
    Checking local state.json, only 'generated' / 'custom' are allowed, with placeholders and no state read
    are skipped. **Read back implemented**: catalog declaration 'title_read="kimi-state"'
    (providers/kimi_title.py), resume/load reads local when establishing a link
    '~/.kimi-code/sessions/*/<sid>/state.json' 'title' / 'titleKind' /
    'isCustomTitle' (path positioning is the same as kimi-wire telemetry multiplexing), only 'generated' is reported
    / 'custom','replaceable' does not report placeholders. The actual source of the title generation: user on Kimi
    TUI / The session was opened on the desktop (occurred between two turns). 'session/list' (capability).
Already declared) also has a title but no kind field, cannot distinguish placeholders, not used; HTTP endpoint generation (`POST /sessions/{id}/title/generate`) only exists in `kimi web` / desktop services, cannot be relied upon in headless mode;
  - **opencode**: `session_info_update` exists in the schema, but in practice it is only used as a private carrier of compaction state (`_meta` contains `{status, messageId, reason}`, without a title) — the ACP channel has no concept of titles, and the baton side neither needs nor can collect a title for it.
- Unified generation plan (decided on 2026-11-06, implemented on the podium side): Kimi’s headless mode does not generate titles. The trigger points and opencode channels do not have a title concept, and relying on the provider to generate titles cannot cover all providers. Podium will be changed so that when creating a session, it uses a self-built LLM endpoint (`$PODIUM_HOME/llm.json` configuration) to uniformly generate short titles, consistent across all providers; for providers with generation capability, their titles (Zcode’s `generated` / Kimi read back from state.json `generated`) take precedence—if the provider is first, the LLM result is discarded; if the LLM is first, providers arriving later will still overwrite it (the arrival order is determined by podium’s `title_source` condition, see podium api.md §4.1 / §4.3). No changes on the baton side; the push filtering and read-back logic in this section remain unchanged.
### Question Auto-Response and Operation Preferences (Modeled on 2026-11-07, Issue #66)
zcode 3.17.x has a built-in 300-second auto-response timer for `AskUserQuestion` (in the package `zcode.cjs`, `V4InteractionRegistry` has `autoResolutionMs = 300000`, and also `hiddenGraceMs = 60000`; on the desktop, it is made into a user preference `askUserQuestionAutoResolutionEnabled`, **enabled by default**). When the time is up, the CLI automatically wraps up the question with `{action:"accept", content:{answers:{}}}` and continues execution—the tool result writes "The user did not provide answers to these questions. Continue using your best judgment..." At this time, the baton `interaction/requestUserInput` request is **locally aborted and no cancellation notification is sent**, and any answers submitted by the user late are written back by baton but silently ignored by the CLI as "request ID does not exist" (session cs_01m6s3n5q2x25qa1p48d7s7b1f actual test: question asked at 19:05:08, CLI auto-responded at 19:10:08 (`permissionWaitMs=300012`), user submitted at 19:10:16, 8.16 seconds late).
Circuit for turning off the switch (implemented on the baton side):
- The CLI uses the client method 'session/requestRuntimePreferences' to the baton during session setup
  Ask about running preferences (materialization / user-execution both scopes appear), and respond
  schema(inside the package 'Uon','m.object(...)). strict()`):`nativeSearchEnhancementsEnabled`
  (Required boolean), 'askUserQuestionAutoResolutionEnabled' (boolean, **default true**),
  'toolSearchMode' / 'memoryEnabled' / 'modelContextBudgetStrategy' (with default values),
  `additionalDirectories` / `subagentRuntimeConfigEnabled` / `integratedTerminalShell`
  (Optional). After receiving the response, the CLI uses 'initializeAskUserQuestionAutoResolutionEnabled'
  Determines timer mounting; After setting to 'false', all code paths no longer time out. The client does not support this method
  (-32601 / -32020), CLI handles as default (switch on); Response parsing failed (strict mode).
  Multiple unknown keys / key types do not match), CLI **throws incorrectly, session establishment fails** — this is the basis for version protection;
- baton response ('providers/zcode/session.py' for '_serve_zcode_builtin'): Verified
  Version line (3.17.x) adds '"askUserQuestionAutoResolutionEnabled": false'; Not verified
  Version keeps '{nativeSearchEnhancementsEnabled: false}' unchanged and logging. Version source:
When the entry point is located inside the .app installation package, read `CFBundleShortVersionString` from `Contents/Info.plist` (read during the resolve stage, cached within the process; the entry point outside the installation package is of unknown version and will not be allowed);
- The set of verified version lines is in `providers/zcode/resolve.py` under `AUTO_RESOLUTION_OFF_VERIFIED_LINES` (currently only `("3", "17")`, actually tested as 3.17.2);
  **New version lines must be retested on a real device before being added**: 1 The response schema still accepts this key; 2 After closing, questions pending over 300 seconds will no longer be answered automatically. The environment variable `ZCODE_E2E_ASK_USER_QUESTION_CLOCK_SCALE` only takes effect when `ZCODE_ENV=test`; in production, this 300-second limit cannot be adjusted;
- Protection layer (versions where the switch is not effective / future similar behavior): baton recognizes "question pending, no decision received, and AskUserQuestion tool has reached terminal state" → closes the pending request and reports a `human_request_closed` event (reason=agent_self_resolved, protocol §5.2 / §7.1.5), the server removes the waiting state, and the interface shows "agent has continued independently."
### Test Record (This Machine, 2026-10-17)
Environment: macOS arm64, Desktop 3.15.3, CLI `/Applications/ZCode.app/Contents/Resources/glm/zcode.cjs`, node nvm v24.21.0.
- `baton providers list`: zcode correctly lists the node/entry/provider path three ways;
- `baton metadata zcode --json`: ok=true, 30 models (runtime built-in tables, GLM-5.3 variants=low/high/max correctly), 5 thought_levels, 6 skills, 10 commands (4 built-in slashCommands, 6 skills projected), 5 agents (mode vocabulary, yolo with default tokens); took about 0.7s;
- `baton probe` end-to-end: session established, account snapshot pushed (providerCount=10 received), default model setModel successful (first available item, high tier preferred matched), send accepted, turn entered model request stage; event stream complete, no hangs;
- Credential link tested (2026-10-18, same machine): credential store only has bigmodel OAuth login state, no scheduled keys on disk. Probe a real turn: reverse request triggers project token exchange (getCustomerInfo → default organization / default project → zcode-api-key → access_tokens, expiresIn=18000), exchanged token accepted by backend, model request actually sent; the account had reached weekly quota, turn ended with backend returning quota error (weekly/monthly limit) — credential link itself fully functional, event stream complete, no hangs. Two real-test differences from early assumptions: api_keys list entry identifier field is apiKey (not apiKeyId); access_tokens response activation field is enabled (not enable), default treated as available;
- List entries only have apiKey, responses only have enabled, both forms have been fixed in test_zcode_project_token.py.
#### Retest Fix (2026-11-02, Issue #38)
Environment: macOS arm64, Desktop 3.17.1, local account BigModel Personal Plan.
- Before the fix (tested on 2026-11-01): `baton metadata zcode --json` reported 30 models, belonging to 10 `account:*` providers — the disk supplement channel merged the built-in static package directory (builtinProviderModelRules) as if it were a full available list; on the desktop client, the actual interface only shows 1 provider with 2 models for BigModel Personal Edition.
- After the fix: the metadata main channel pushes an account snapshot before `create`; `settings.model.available` returns 2 entries (`account:bigmodel-individual-coding-plan/GLM-5.3` and `/GLM-5.3-Flash`, each with low/high/max tiers, GLM-5.3 marked as default), thought_levels are low/high/max (max marked as default), fully consistent with the desktop interface, and warnings are empty.
- Comparison script (app-server launched once before and after pushing): without pushing the snapshot, `create` response shows available=0; after pushing, available=2 — confirming the list comes from the account snapshot push.
- Run link regression: `baton probe` successfully completes a real turn (session establishment, snapshot push, default model binding, model request, turn completes normally).
- Root cause and solution detailed in Issue #38; starting from this fix, the disk supplement channel keeps only two layers for user-configured third-party providers, and the built-in static package directory no longer enters the model list.
#### Retest Fix (2026-11-05, Issue #64)
Re-testing of zcode channel for frontmatter block scalar parsing fix (zcode-fs switches to the common parser shared with kimi-fs, scanning rules remain unchanged):
- 'Barton Metada Zkode -- Jason': Skiers still has 7 (computer-Yous, Jitrab-Si,
  Grab Kerry, Inna Kebas, Jagon Broklist, Peng Desigun, Plaitt Klee),
  'Oak: Tru' and Varnings are empty;
- The pen-design description is corrected from the pre-fix '">"" (the block scalar marker itself) to normalized
  Complete description text; The remaining 6 single-line scriptions have unchanged skill output;
- '$' command number of projections remains unchanged: 7 projections correspond one-to-one to 7 Skiers (main channel).
  Slash Commons ten strips remain unaffected);
- For root causes and schemes, see Issue #64 (private line-by-line parsers do not support YAML block scalars, after publicization).
  Kimi-fs and zcode-fs share one implementation).
#### Sub-agent Attribution Measurement (2026-11-05, three Explore sub-agents of podium session cs_01m6nhe07)
Troubleshooting starting point: In the podium timeline, calls to the Bash / Read tools by subagents are mixed with the main agent (the envelope `subagent` is always null), and musical cannot be grouped; on the desktop GUI, the same session can display grouping by subagent. Verify segment by segment against the source code of zcode.cjs (/Applications/ZCode.app/Contents/Resources/glm/zcode.cjs) and the local zcode database (`~/.zcode/cli/db/db.sqlite`, `~/.zcode/cli/agents/`).
- **Forwarding Mechanism**: Within zcode, 'mirrorSubagentToolEvent' makes every tool call from the sub-agent
  Re-release to parent session event stream — payload supplement 'source="subagent"', 'agentId', 'agentType',
  `childSessionId`, `childToolCallId`, `parentToolCallId`, `description`,
  'toolCallId' is rewritten as 'tool_subagent_<agentId>_<childToolCallId>';
- **Protocol Definition**: The wire layer tool.updated payload structure (zod '$ge') explicitly includes the above optional fields;
- **Lifecycle Frame**: SubagentSpawned / SubagentStopped are executed in the event type mapping function
  The default branch becomes a generic 'session.updated' (no dedicated type name), and payload is propagated as is
  (agentId / agentType / childSessionId / description / status / error );
- **podium empirical evidence**: The 'tool_call_id' of the tool_call of the event period is shown as 'tool_subagent_agent_38a201bd-..._call_55cf65bd...' — identity always arrives with the frame baton;
- **Text Stream Not Forwarded**: 'mirrorSubagentToolEvent' only mirrors two types of events: tool and authorization,
  The child agent's model text stream does not enter the parent session event stream (during this period, Podium has no child agent chunk and
  Desktop behavior is consistent);
- **Local storage** (GUI session list / for recovery, event flow independent): zcode database session
  One row per child proxy ('parent_id' points to the parent session, 'task_type='subagent_child''),
  '~/.zcode/cli/agents/<Parent sessionid>/agent_<uuid>/metadata.json' contains
  agentId / childSessionId / parentToolUseId / profileId / status / usage.

Fix: The translation layer (`events.py`) reads the payload signal and merges it into update's `_meta` (key `zcode/child-agent`). Lifecycle frames are registered on a first-come, first-served basis as "agentId → tag" (description → agentType → agentId prefix). `ZcodePatch.interpret_meta` reads the tag → envelope `subagent`; unit tests can be found in `tests/test_zcode_events.py`.
## cursor provider (print stream-json private dialect)
The official Cursor CLI is installed separately (`curl https://cursor.com/install | bash`), not as part of the desktop version: it installs to `~/.local/share/cursor-agent/versions/<version>/`, and two equivalent symbolic links are created in `~/.local/bin/`: `agent` (main name) and `cursor-agent` (compatible name). Baton entries use `cursor-agent` (less likely to conflict with other programs in PATH). Login is done via `agent login` (browser), with credentials stored in the macOS Keychain (under the `cursor-access-token` entry).
### Channel Selection (Finalized on 2026-11-11)
Cursor has two available channels. Based on the three criteria of 'real-time feedback, full functionality, and complete data,' after testing on a real device, **print stream-json was selected as the main run channel**:
| Dimension | ACP Channel (`cursor-agent acp`) | Print Channel (`cursor-agent -p`, selected) |
| --- | --- | --- |
| Real-time feedback | chunk streaming | thinking segment by segment, assistant incremental per segment (`--stream-partial-output`), tool events instant |
| Tool event information | abstract (title / rawInput / rawOutput) | structured by key (diff full text, command parse tree, sub-agent replies full text) |
| Sub-agent | Task tool frame only, completion notification | taskToolCall with full sub-agent output |
| Usage | **None** (see below) | **Each turn result event has five categories** |
| Session recovery | load swallows replay | `--resume` (context retained in practice) |
| Manual request (permission / pending question) | ✓ (request_permission / cursor/ask_question) | ✗ (`-f` always allow = yolo semantics, kimi default_mode precedent) |
| Cancellation | session/cancel notification | SIGTERM kills process (exit code 143), composite cancelled |
| Title | session_info_update push | None (podium LLM generated uniformly, overrides) |
| Metadata collection | configOptions / available_commands | No direct source |
The missing ACP channel of usage is an established fact supported by triple evidence: All 4 rounds of real-device tests returned 0 usage fields in the original frames; multiple independent community reports observed the same phenomenon (the same binary print path behaves normally, but ACP never reports, e.g., 2389-research/tracker #167); the root cause in the protocol is that the ACP specification's turn-end usage (End-Turn Token Usage) is still in the RFD draft stage (opencode implemented it ahead of schedule, while kimi/cursor have not implemented it). The ACP mode also features **zero local persistence** (chats/agent-transcripts only log print sessions, ai-tracking is just a line-of-code count), and kimi-wire style local supplementation has no readable data.
### run main link (providers/cursor/)
Each turn involves a print process (naturally fits the baton-one-process-per-turn model):
```
cursor-agent -p --trust -f --output-format stream-json --stream-partial-output \
  [--resume <agent_session_id>] [--mode plan|ask] [--model <modelId>]   # prompt via stdin
```
- **spawn inside prompt()** (tested: CLI blocks before writing to stdin, session_id is generated with the first turn's system/init event) — open_session only records parameters; therefore the binding is written back in two stages: if it can be written in the establish phase, write it (skip if agent_session_id is empty), and write the rest after the turn ends (the existing PUT logic in app.py was modified to skip empty values and write after the turn);
- stdout line-by-line JSON events are translated into ACP-style updates via `providers/cursor/events.py` and then normalized by the existing `acp/normalizer` (zcode uses the same path for reuse);
- `session_id` in events is backfilled into `agent_session_id` based on the process-observed value (new scenarios generate an id here; resumed scenarios on a real device return the same id, overriding it seamlessly).
### Test Record (2026-11-05-86047df, macOS arm64, logged in)
**Event Form** (stdout line-by-line JSON):
| Event | Format | Translation Destination |
| --- | --- | --- |
| `system/init` | `session_id` / `model` / `permissionMode` | Session ID capture (no event output) |
| `user` | Echo user message | Ignore (server already has original text) |
| `thinking/delta` `completed` | Streaming thought increments | agent_thought_chunk |
| `assistant` (incremental frame) | **Has `timestamp_ms` but no `model_call_id`** | agent_message_chunk |
| `assistant` (complete frame) | With `model_call_id`, or neither present | Only mark message closure (no chunk) |
| `tool_call` started/completed | Payload keyed by tool type | tool_call / tool_call_update |
| `result` success/others | Final reply usage five-category | Turn final state turn_finished.usage |
**Assistant Frame Determination (Real Device Review on 2026-11-11)**: The ending paragraph will first be sent as an incremental frame, and then **the same content will arrive again as a full frame without any markers** (neither timestamp_ms nor model_call_id) — processing incrementally will render the ending twice. Determination must use the official distinction method: 'incremental = has timestamp_ms and no model_call_id,' full frames only close and are not resent.
**Tool Event Segmentation** (contains more abstract information than ACP):
| Key | args (started) | result (completed) |
| --- | --- | --- |
| `editToolCall` | `path` `streamContent` | `success.path/linesAdded/diffString` (diffString translated into ACP diff content block) |
| `shellToolCall` | `command` `workingDirectory` parsed command tree | command output |
| `readToolCall` | `path` | file content summary |
| `taskToolCall` | `description` / `prompt` / `subagentType` / `agentId` | `success.conversationSteps[].assistantMessage.text` (**full sub-agent reply**) `isBackground` |
Unrecognized type key (added in CLI upgrade) is generally kept in the `_toolBody` of rawInput (actions go through other, without crashing); toolCallId contains newline characters (`call-...
fc_..._0` form), retained as-is according to opaque identification without rewriting.
**Usage Caliber Empirical Evidence**: result event
`{"inputTokens", "outputTokens", "cacheReadTokens" (none d), "cacheWriteTokens", "reasoningTokens"}`; Sample `inputTokens=76, cacheReadTokens=12288` — 76 < 12288
Mathematically cannot contain it, proving **inputTokens do not contain cacheReadTokens** (same caliber as opencode, opposite to zcode), direct mapping does not require subtraction; The inclusion relationship between `outputTokens` and `reasoningTokens` in the sample cannot be determined (29 vs 28), so map directly as disjoint, and verify total quantity equation in upgraded version. The key table of `build_turn_usage` has recognized both real machine key names simultaneously (`cachedReadTokens` / `cacheReadTokens` → cache_read_tokens).
**Behavioral Testing**:
- resume: `--resume <sid>` continues the previous context (correctly recalling previously created files across processes), maintaining the session_id; `baton probe` hits the debug cache on the second round → resume verification passes;
- cancel: SIGTERM → exit code 143, no result event → synthesized as cancelled;
- crash: non-zero exit with no result → error cleanup and agent_connection_lost event (including stderr tail); there is a race between process exit and EOF sentinel arrival, final state determination is done outside the loop (attaching to a single path may miss error events);
- prompt mode requires `--trust` (will exit immediately if started in an untrusted directory); `-f` allows non-whitelisted commands (find / wc / git status) to run directly, with no permission round trips throughout.
### Metadata Collection (ACP Main Channel, Cursor-FS Supplementary Channel)
run Go print but **collect through the ACP channel** (read-only short connection, separated from the run channel):
- Main channel acp: 'authenticate {methodId: "cursor_login"}' (entry auth_method
  Declaration injection; **No authentication directly reports session/new -32000**) → session/new response is required
  configOptions[category=model](47 models, modelId is parameterized in bracket form, such as
  'grok-4.7[context=256k,reasoning_effort=high,fast=true]') and configOptions[category=mode](agent / plan / ask );
  The 'availableCommands' field of 'available_commands_update' → commands(32,
  description ends with '(global)' / '(builtin skill)' tags);
  **Collect spawns using 'metadata_acp_args=("acp",)'** — the entry args is the print parameter,
  If not declared, the collector will missend the print parameter (processes waiting for stdin never respond and collect it).
  If the time limit is over, the real machine has stepped on it);
- initialize response **No agentInfo** (both opencode and kimi are available) → metadata output
  agent_name / agent_version Empty as it is;
- thought_levels Constant space (the range is set in square brackets in the modelId parameter);
- Supplementary channel cursor-fs: Scan source and sequential copying of the cursor CLI skill source list (2026.11.11-b912975).
  Version index.js skill source definition), first-come, first-served with the same name (Issue #173, starting from 2026-11-13):
  '<cursorRoot>/skills/' (user's personal skills)→ '~/.claude/skills/' →
`~/.codex/skills/` → `~/.grok/skills/` → `~/.agents/skills/` (cross-tool shared directory, fixed real system home directory, does not move with CURSOR_CONFIG_DIR) → `<cursor root>/skills-cursor/` (CLI built-in skills, automatically updated with CLI, directory contains .sync-manifest.json as sync marker). If the directory does not exist, treat it as empty (the existence of directories varies across machines); if all source directories do not exist (CLI not installed), record a warning.
Real device `baton metadata cursor --json` (2026-11-13, after scanning source extensions): ok=true, models 47 / agents 3 / skills 31 / commands 32 / thought_levels 0, warnings empty (skills 31 = built-in 20, shared directory 11; no overlay in local .claude / .codex / .grok / skills user directory).
### cursor's Recognition of Shared Skill Directory (Review on 2026-11-13, Issue #173)
Background: cursor-fs originally only scanned `~/.cursor/skills-cursor/`, based on the reasoning that "skills in the shared directory `~/.agents/skills/` are not recognized by cursor" (tested on 2026-11-11, version tested 2026.11.05-86047df). Item 5 of the upgrade review checklist requires verifying this during upgrades. Review conclusion on 2026-11-13: **This conclusion is outdated**, the current version of cursor now recognizes the shared directory.
| Version | Recognition of `~/.agents/skills/` | Basis |
| --- | --- | --- |
| 2026.11.05-86047df | Not recognized in actual test (at the time); the skill source definition in index.js already included this directory | The real device command list did not show shared skill names (2026-11-11); static skill source definition checked against this section's script (2026-11-13). The two pieces of evidence are contradictory, speculated to be controlled by a statsig feature flag, **pending verification** (missing condition: after cursor account has available quota, re-test the old version for ACP detection) |
| 2026.11.11-b912975 | **Recognized**, all 11 skills in the shared directory appeared in the command list marked as `(user skill)` | Real device (2026-11-13, ACP channel session without sending prompt, no quota consumed): initialize → authenticate → session/new → `session/update` notifies nested payload `sessionUpdate=available_commands_update`, `availableCommands` include all shared skills (gitlab-ci / glab-cli / how-to-* / inner-k8s / jargon-blocklist / playwright-cli / take-actions) and built-in skills (`(builtin skill)`) |
Two additional points:
- The capabilities of cursor are not limited to shared directories and built-in directories: the capability sources defined in index.js also include `~/.cursor/skills/` (user's personal skills) and `~/.claude/skills/`, `~/.codex/skills/`, `~/.grok/skills/` (third-party tool directories). The scan sources of cursor-fs have been fully integrated according to this definition (scan order copied exactly, the first one with the same name takes priority, consistent with cursor's own merge order);
- Whether the print channel (the main channel for run) similarly recognizes shared skills **needs verification** (missing conditions: cursor account has available quota, real turn detection); the skill catalog is on the same chain during session establishment (merged-agent-skills), and the print and ACP channels most likely coincide.
### Login Probe (auth_probe=cursor)
macOS: `security find-generic-password -s cursor-access-token` without `-w` (only checks for the existence of the entry, does not read the credential content, does not trigger the authorization prompt); if the entry is missing / the command fails, treat as not logged in (prompt `agent login`). Non-macOS returns "available but not verified" (no probing is done, login status is reported truthfully based on authentication errors during the turn phase — Linux credential storage form has not been researched, falsely marking as not logged in is worse than falsely marking as logged in).
### Known boundaries (not done in phase one / cannot be done)
- **Manual Request**: The print channel has no interaction (`-f` is always allowed), permission confirmation and prompts do not suspend, and no human_request events are generated (musical does not show permission banners for cursor) — yolo semantics, with kimi default_mode=yolo as a precedent. The ACP channel has full manual request capability and is retained as an evolutionary backup for practical knowledge;
- **thought_level**: This capability is absent; `--thought-level` follows the existing fallback path (reports thought_level_apply_failed error events without blocking the turn);
- **Title**: No title events; podium's unified LLM generation scheme applies;
- **embeddedContext / Images**: The prompt via stdin only transmits text blocks; image input is not supported this period (ACP channel image=true, naturally obtained when evolutionary backup is enabled);
- **Plan Mode Constraints**: In `--mode plan`, the agent can switch modes autonomously to continue execution (ACP practical test shows switch_mode tool behavior without manual approval); orchestration templates that rely on plan read-only semantics should be aware;
- **Sub-agent Attribution**: The tool frame for taskToolCall belongs to the main agent timeline (envelope subagent is null); sub-agent full responses are included in the tool result; internal steps of sub-agents are not visible (ACP channel also provides no attribution signal);
- **ACP Channel Evolutionary Backup**: Officially supplement ACP with usage (End-Turn Token Usage RFD implementation, cursor follow-up) or when business needs require permission confirmation suspension, it is possible to evaluate switching the run channel to ACP — at that time, the build_turn_usage general path automatically connects (note cacheReadTokens key names are already in the key table) and gains full manual request capabilities for cursor/ask_question/cursor/create_plan.
### Version Upgrade Review Checklist
1. **Usage field check** (mandatory): After upgrading, run a round of ACP real machine detection and full scan
   Session/prompt responses and notifications indicate whether the usage field appears (the community is already pushing for it, and it is evaluated as soon as it appears).
   switching ACP channels);
2. Event Morphology Drift: Assistant frame tags (timestamp_ms / model_call_id) determination,
   Tool type key (editToolCall / shellToolCall / taskToolCall... ) is there a new or
   Rename (unrecognized key _toolBody, does not crash but action degenerates other);
3. The inclusion relationship between 'outputTokens' and 'reasoningTokens': Review using the equation for total amount
   (Sample shortage, pending supplementary verification as of 2026-11-11);
4. Login criteria: Whether the Keychain entry name has changed (CLI may falsely report login when changing storage);
5. Skills directory: layout of '~/.cursor/skills-cursor/' (.sync-manifest.json
   whether the synchronization mechanism has changed; whether the CLI skill source list has been added or deleted from the directory (accessed 2026-11-13).
   On 2026.11.11-b912975, the list was accessed with six source scans, and cursor-fs listed sources and CLI skill source definitions are item-by-item comparison).
## Pi provider (native RPC dialect)

Pi uses its native RPC mode. Baton starts one `pi --mode rpc --approve` process per session and waits for `agent_settled` before completing a turn because `agent_end` can be followed by automatic retry or compaction recovery. Pi command responses are correlated by ID while session events and extension dialogs continue to be read independently.

Install Pi separately and configure a working model credential in Pi. Baton uses the installed launcher and does not manage credentials or upgrades. `--approve` trusts Pi resources in the task working directory. Native tools and extensions execute with the host user's privileges; Pi RPC is not a sandbox.

Pi session bindings contain an absolute session-file path. A later turn passes that exact path through `--session`. The adapter checks the session header working directory and the path returned by `get_state`; a missing, unreadable, or mismatched file produces a startup error instead of silently starting a new conversation. Adapter-owned session arguments are rejected in `extra_args`. Pi has no agent-mode list, so a nonempty `--agent` value is also rejected.

Model IDs use the exact `provider/id` returned by metadata. Baton applies the model before querying and applying the requested thinking level. The `pi-rpc` metadata collector queries every model in a temporary `--no-session` process and publishes the measured levels as `models[].variants`. It publishes extension and prompt commands without native paths, and publishes `skill:` commands as skills.

Text and reasoning deltas retain Pi content indexes. Tool execution records reuse the standard Baton tool events. Pi reasoning token counts are optional. When a response lacks a reasoning breakdown, Baton reports partial token usage and no complete total. A complete response converts native `output` into exclusive text output and reasoning categories and checks the native total before reporting a complete value.

Pi reuses Baton's existing human-request controls, timeout policies, error codes, and restart behavior. Native `select`, `confirm`, `input`, and `editor` dialogs become ordinary question requests. Exact choices are returned to Pi directly; supplementary text continues the same Baton turn after aborting the native dialog run. Native dialog expiry becomes `human_request_closed` with reason `agent_self_resolved`. Terminal-only extension interfaces and subagent attribution are not supported by this adapter.

The adapter was checked against installed Pi 1.8.0 on 2026-12-07. Read-only metadata collection and session establishment succeeded. Live model prompts and real tool execution were not accepted because the configured Kimi OAuth refresh was unauthorized, so those cases remain unverified on a real model and are covered by the deterministic RPC process in the test suite.

## codex provider (app-server private dialect)
OpenAI Codex CLI does not have native ACP; the CLI provides a protocol through the `app-server` subcommand that features "line-separated JSON-RPC 2.0, with responses and notifications omitting the jsonrpc field" (requests with the jsonrpc field are accepted). The protocol comes with an official JSON Schema generation command (`codex app-server generate-json-schema --out <dir>`, 0.167.0-alpha.4.1 tested with 39 files) and official documentation. All of the following points have been verified through local testing (macOS arm64, Codex CLI 0.167.0-alpha.4.1 embedded in ChatGPT.app, logged in to a ChatGPT account / pro plan), with multiple rounds of direct detection and full-chain testing through baton.
### Channel Selection (Finalized on 2026-11-13)
codex has two available channels. After evaluating the three standards accessed via the cursor (real-time feedback, fully functional, complete data) on a real device, the **app-server native channel** was selected:
| Dimension | Official ACP Adapter (zed-industries/codex-acp) | app-server (selected) |
| --- | --- | --- |
| usage | None (ACP's End-Turn Token Usage is still draft) | Five-category tokenUsage   quota window   context window ✓ |
| skills | No ACP source | `skills/list` directly available (recognizes `~/.agents/skills/` shared directory) ✓ |
| tool events | ACP abstract form | Structured subkeys (command / exitCode / aggregatedOutput / changes[].diff) ✓ |
| sub-agent signals | Tool frames only | `subAgentActivity` / `collabAgentToolCall` specific item ✓ |
| dependencies | node   npm adapter layer (adds an extra intermediate dependency) | Direct single-binary ✓ |
The adapter solution is retained as an evolutionary backup (following the practice of retaining ACP channel backups with the cursor).
### Conversation Lifecycle (Dialect Differences with ACP)
| Stage | ACP (opencode, etc.) | codex |
| --- | --- | --- |
| Handshake | initialize (including agentInfo / capabilities) | `initialize {clientInfo}` (responds with `userAgent` / `codexHome`, no capabilities negotiation)  `initialized` notification |
| Create Session | `session/new {cwd, mcpServers}` | `thread/start {cwd, approvalPolicy, sandbox}`; id is in `result.thread.id` (UUIDv7) |
| Resume | resume / load (swallow replay) | `thread/resume {threadId}` (there are also history / path methods, not used in this release) |
| Prompt | `session/prompt {prompt: blocks}` (response includes stopReason) | `turn/start {threadId, input[], model?, effort?, sandboxPolicy}` (response is just an acceptance confirmation with turn id; **turn final status according to events**, zcode is isomorphic; sandboxPolicy see below “Approval Policy and Manual Requests”) |
| Final State | Response arrival means final state | `turn/completed` notification, status ∈ completed / interrupted / failed / inProgress |
| Cancel | `session/cancel` notification | `turn/interrupt {threadId, turnId}` request |
| Model / Gear | configOptions   set_config_option | The `model` / `effort` fields in `turn/start` (overrides at the turn level and persists; `--model` is a directory id (provider_id/model_id format), restored to the native codex bare name before being sent — codex's model/list returns bare id and only recognizes bare names; prefixed names will be rejected as modelNotFound, Issue #179; if rejected, the downgrade ladder is used: as-is → remove effort → remove model → remove sandboxPolicy, and the downgrade reason is reported according to existing semantics) |
| Event | `session/update`   `update.sessionUpdate` | Independent notification set: `item/started` / `item/completed` / `item/agentMessage/delta` / `item/reasoning/*Delta` / `thread/tokenUsage/updated` / `thread/name/updated` / `turn/started` / `turn/completed` / `thread/status/changed` / `account/*` / `mcpServer/*`, etc. (notifications include `emittedAtMs` by default) |
Event normalization fully reuses acp/normalizer: providers/codex/events.py translates codex notifications into ACP-style update dictionaries (item lifecycle → tool card, delta → message stream, tokenUsage → usage_update), and then hands them to the existing Normalizer. Key rules: the completed frame of agentMessage carries the full text and aligns with the already streamed delta by "diff compensation" (cursor full frame uses the same approach, without resending already streamed portions); commandExecution has a fixed title "Bash", rawInput carries the command (shell semantic analysis of toolmap accurately determines action/targets); fileChange has the title "Edit", and changes[].diff is translated into the resulting content; userMessage echoes and reasoning/plan static frames do not produce events; unrecognized item types go entirely into rawInput (action goes as other, following the same cursor _toolBody convention); turn assignment is checked according to the turnId in the notification, and events from different turns as well as final-state frames are discarded.
### Dosage Accumulation and v2 Mapping
The `thread/tokenUsage/updated.tokenUsage.total` in Codex is a cumulative snapshot of the thread, and you can't directly add up the `last` from each notification. Baton saves the starting point and the latest snapshot according to the thread and the current native turn:
1. A new thread starts with all six native cumulative fields set to 0. When resuming a thread, only a complete `total` matching the thread ID that arrives after `thread/resume` but before `turn/start` is accepted; if there are multiple notifications, take the latest one.
2. If the starting point is not received during resumption, the first notification that clearly includes the current turn ID can use `total − last` to restore the starting point; if there is no current turn affiliation, write `usage_error=missing_baseline`.
3. The usage for the current native turn is always “latest complete `total` − starting point.” If the same snapshot arrives again, the result remains unchanged; if cumulative fields are smaller than in the previous snapshot, write `counter_reset`; if fields are incomplete or the relationship doesn’t hold, write `inconsistent_usage`. Only having a complete `last` but no `total` should write `partial` and `missing_baseline` and not generate `total_tokens`.
4. Codex native `inputTokens` includes `cachedInputTokens` and `cacheWriteInputTokens`, and native `outputTokens` includes `reasoningOutputTokens`. Version 2 maps as: `input_tokens = inputTokens − cachedInputTokens − cacheWriteInputTokens`, `output_tokens = outputTokens − reasoningOutputTokens`; cache reads, cache writes, and reasoning output each take the corresponding native field.
5. When a single baton report contains multiple native turns due to manual continuation, only add up the values of the five token types and numeric `cost` per turn; `usage_schema_version` remains 2, and `used` / `size` is taken from the last turn.
`usage_status` / `usage_error` are generated according to the completeness of each turn. Repeating `turn_finished` will not increase usage again.
Example: When the original `inputTokens=1000`, `cachedInputTokens=800`, `cacheWriteInputTokens=100`, `outputTokens=200`, `reasoningOutputTokens=50`, the v2 result is input=100, cache read=800, cache write=100, output=150, reasoning=50, `total_tokens=1200`, not 2150.
Sub-agent attribution (first phase, pending supplemental verification): `subAgentActivity` item carries agentPath / agentThreadId (registration tag, no card issued — activity stream is not a tool call); `collabAgentToolCall` issues an other card and goes through `_meta["codex/child-agent"]` CodexPatch, translated into envelope.subagent (same channel as zcode's child-agent). The visibility of internal steps of the sub-agent and text stream attribution have not been verified on a real device.
### Approval Strategy and Manual Requests
- Session fixed `approvalPolicy=never sandbox=danger-full-access` (following the same principle as kimi default_mode=yolo, cursor `-f`, zcode default yolo: orchestration scenarios take priority without human supervision, aligning with non-sandbox form); testing shows that under this combination, commands and file writing proceed entirely without approval round-trips;
- **Full sandbox release (Issue #187, replacing #182's workspace-write open network)**:
Limited sandbox testing blocks too many normal operations—Chrome subprocesses inherit seatbelt profiles and crash immediately (affecting playwright/computer use), `swift test` nested in sandbox is denied (`sandbox_apply: Operation not permitted`), `.git` being read-only prevents `git worktree`; making the root writable doesn't help Chrome (write locations are scattered across `~/Library`), so the only solution is not to use a sandbox. thread/start is fixed at `danger-full-access`, and each `turn/start` carries `sandboxPolicy {dangerFullAccess}` (even threads restored from older version bindings are elevated to full release—thread/resume continues with the sandbox set at thread creation). If the old codex rejects this field, downgrade ladder removes retry (new threads with full release are unaffected), and the downgrade reason is reported with `sandbox_apply_failed` error event (semantically consistent with thought_level/model downgrade, sent upstream before session_started);
- **Forced blocking user prompt (Issue #193, spawn parameter injection)**: codex prompts have two mechanisms—blocking `request_user_input` tool (native only available in Plan mode, using `item/tool/requestUserInput` reverse request, fully implemented by this provider) and
Execution mode default injected asynchronous tool 'request_user_input_async' (return immediately).
  '{"accepted":true}', no reverse request is generated, and the reply will be sent as a subsequent new user message;
  For asynchronous questions, only one agentMessage with delivery=async is left in the item stream,
  Previously unmodeled — 2026-11-13 Real machine verification: Session cs_01m7a9j19n4nxt6w51b8q8jbq0
  No question cards were asked in the orchestration chain, and the model was polled about 1.5 minutes later
  Continue assuming this). Injection is always before the subcommand when baton spawn
  '-c features.default_mode_request_user_input=true' (process-level override, do not write
  User config.toml), bringing blocking tools into default execution mode. Real machine validation
  (0.169.0-alpha.11.1): After the switch is on, execute mode and ask the question
  'item/tool/requestUserInput' Reverse request (payload pattern consistent with normalization layer); Hold
  330 seconds without answering codex, zero action throughout (no auto-answer, no reposting, no turn without wrapping,
  'autoResolutionMs: null') — Wait time is managed by the server side, with no new timeout mechanism.
  In older versions, if you encounter unfamiliar feature keys, silently ignore them (genuine device verification does not reject opening), no version needed
  Judgment; After opening the last two tools, the model can still select asynchronous tools — complete asynchronous forms
  Handle as follows;
- **Asynchronous Query to Block Escalation (Issue #194, continued on the same thread)**: Model after opening the feature
  'request_user_input_async' may still be called. Asynchronous question item(agentMessage and
  'delivery=async' and the questions is not null; item id is the call_id of the query call;
  0.167 / 0.169 are the same on the real machine, and the questions[] entry is '{title, options}'—title
That is, the full text of the question, without independent text / id / item-by-item explanation) no longer goes through ordinary message translation (problem manual).
  Question cards are presented, repeating the main text is meaningless), the translation layer generates a dedicated signal and passes it to the conversation layer:
  Detected means 'turn/interrupt' interrupts the current turn (real machine tests within about 0.1 seconds).
  turn/completed (interrupted) Finishing, on-the-way sleep aborting immediately; The wheel has naturally ended
  In race mode, interrupts are harmless while in progress), and after interruption, the wheel boundary clears the queue (old round delayed frames are not used).
  Polluting the next round), all asynchronous questions collected in the window are merged into one 'human_request'
  Submit (kind=question, questions[] question by question, tool_call_id get item ID) and hang
  Waiting for the server to decide. Decide the branch: answer / decline (DECLINE_TEXT, Issue #102) →
  Continuation text (multiple questions one question per line "Title: Answer", single question choice/text) to
  After the role=user message chunk (human_input mark) is reported, it is reported on the same thread 'turn/start'
  Thread persistence, no need to end or rebuild the session—real test models carry a complete history
  Reply "Received, select A."  ); Terminate and wait period cancel → combination
  turn_finished (cancelled) Close (can return -32001 without reverse request). Wheel boundary not reported
  turn_finished, only one turn is visible at the top (codex version of protocol §7.1.7); Each turn follows the above rules first
  Convert to v2 five types of tokens, then explicitly add them (used / size takes the last round usage_update). Known boundaries:
  An extreme combination where blocking and asynchronous questions in the pending question arrive simultaneously, with the asynchronous side yielding (recorded).
  Log ignored) — blocking type as the main path;
- Question class 'item/tool/requestUserInput':questions[]{id, header, question,
options[{label, description}], itemId normalized as tool_call_id (pending deduplication uses it as the identifier key), response `{answers: {questionId: {answers: [array of text]}}}` (array form naturally supports multiple choice, normalized as questions[].multi=True); suspension reporting and other server-side decisions follow existing provider behavior;
- **autoResolutionMs Risk and Protection**: requestUserInput payload carries autoResolutionMs (schema marked as deprecated, semantics now handled by isBlocking) — there is a history of agents auto-responding (zcode 3.17.x AskUserQuestion 300 seconds similar case). Protection follows the established zcode procedure: if the item reaches a terminal state but the corresponding question is still pending (accurately associated by itemId, more reliable than zcode text matching) → close all pending questions and report `human_request_closed` (reason=agent_self_resolved). Requests with isBlocking=false are also pending (released at turn end by release_all, not left hanging);
- Authorization-type `item/commandExecution/requestApproval` and `item/fileChange/requestApproval`: requests have no option list (decision is fixed protocol enum accept / acceptForSession / decline / cancel), options are constructed by the normalization layer according to the enum (allow this time / allow for this session / deny / deny and terminate this round), selections respond with decision from raw_options. The workflow follows protocol implementation (changes in policy take effect naturally);
- `item/permissions/requestApproval` (permission profile response format) and
`mcpServer/elicitation/request`: Constructed to be complex and does not trigger under the never strategy; the first term is terminated. Semantic response (agent receives -32001 and follows the failure path without hanging), truthfully recorded as a known boundary;
- `--agent`: Codex has no mode/agent vocabulary (execution form is determined by approval policy and sandbox). Explicitly passing a value immediately triggers a self-check failure (exit code 2, unknown value semantics aligned with review decision 11).
### Metadata Collection (codex-rpc main channel, single channel)
- 'model/list' (page cursor complete): The entry includes 'supportedReasoningEfforts[]'
  (value description) and 'defaultReasoningEffort', 'isDefault' — model list
  Same origin as the gear list and **no session** (no thread/start adjustment, zero side effects in collection);
  The ID of the Models entry is the bare model name, composed of the collection layer plus the fixed provider prefix
  'openai/<model>' (the protocol entry does not have the provider dimension);
- 'skills/list {cwds: [Collection Perspective Directory]}': Responses grouped by cwd; Measured recognition
  '~/.agents/skills/' shared directory (skill names with namespace format, e.g., 'documents:documents');
- agents/commands have no corresponding sources (codex does not have a mode list, and slash commands do not work).
  app-server), which is empty as it is;
- Login probe (auth_probe=codex): under '$CODEX_HOME' (environment variable, default '~/.codex').
  'auth.json' existence, otherwise the model provider selected by 'model_provider' in
  'config.toml' must carry its own credential configuration (offline, does not read credential content);
- Real machine 'baton metadata codex --json': ok=true, models 8 (default).
  'openai/gpt-6.1-sol'), thought_levels 6 (low is the default file, and defaultReasoningEffort alignment), skills 23, takes 35–65ms.
### Known boundaries (not done for the first phase / pending verification)
- **Image Input**: UserInput supports '{type: "image", url | fileId}' (schema confirmed),
  The real machine hasn't been verified (fileId may need to go to 'thread/attachment/add' first), and only a text block is sent in the first issue,
  Other block types are recorded as obstacle removal tails;
- **Relative workdir**: When passing a cwd for 'thread/start', the tool returns 'workspace path' when passing relative paths
  is unavailable" — '--workdir' must be an absolute path (metadata command resolve; probe
  The /run command continues to use existing behavior and does not resolve; it is handled by a common path and is not within the codex access scope
  Edit);
- **thread/name/updated titleSource enumeration**: Not triggered on real machine, pass as is
  (session_info_update), handing over the override policy to the server; generation timing (like zcode).
  Asynchronous lag) to be observed;
- **isBlocking=false form of requestUserInput**: The true behavior of non-blocking questions (agent).
  Whether to continue running without waiting for the answer) unverified, suspending release_all is safe for both forms;
- **Between fileChange started → completed**: 'item/fileChange/patchUpdated'
  Notification streams include patches; the first issue uses only completed frames (patch content is based on the final state), and intermediate frames
  Ignore;
- **Reasoning level and model binding**: effort hangs on turn/start (no session-level set API),
  Missing range precheck (metadata variants can be verified, no prefetching in the first phase, backend refuses to downgrade).
  ladder).
### Version Upgrade Review Checklist
1. **Usage specification**: Verify using the total quantity equation whether `inputTokens` still do not include `cachedInputTokens`, `reasoningOutputTokens`, and `outputTokens` (insufficient sample items);
2. Whether the `turn.tokenUsage` of `turn/completed` starts carrying usage (actually always null, can switch data fetch location when it appears);
3. Event morphology drift: whether there are additions/renames in the list of item types (19 types); unrecognized types go into rawInput, which does not break but causes action to degrade to other; whether the titleSource enumeration of `thread/name/updated` has taken shape;
4. Whether `autoResolutionMs` of `requestUserInput` is completely removed, and whether the semantics of isBlocking have changed (protection logic depends on the final state associated with the item, stable morphology means safety);
5. Login criteria: the probe accepts `$CODEX_HOME/auth.json`, or a model provider selected by `model_provider` in `$CODEX_HOME/config.toml` that carries its own credential configuration (bearer token, `env_key`, `auth.command`, an `Authorization` header, or an `Authorization` header environment variable); re-check the recognized credential forms after CLI upgrades (the CLI may falsely report not logged in when storage is changed);
6. Protocol version drift: app-server marked [experimental], after upgrading run `generate-json-schema` and compare with the existing 39 files (differences are the review points).
## Test Record: kimi 2.1.1 (Re-inspection on 2026-10-20)
Test environment: macOS, kimi code CLI 2.1.1 (`~/.kimi-code/bin/kimi acp`), official installation location, PATH not added to the shell configuration. Verification method: directly run the minimal JSON-RPC client script on `kimi acp`, with a total of 4 detection rounds (initialize / session/new / two real turns / cross-process resume experiment).
### Capability Detection (initialize response)
- `agentInfo`: `name="Kimi Code CLI"`, `version="2.1.1"` (patches match by this name);
- Session capabilities: `agentCapabilities.loadSession=true`, `sessionCapabilities` include `resume / list / close / delete / fork / additionalDirectories` → recovery strategy prefers resume, same as opencode, existing acp logic can be used directly;
- Prompt capabilities: `promptCapabilities = {image: true, audio: false, embeddedContext: true}` (image is not considered for judgment, confirmed in v2);
- Authentication: `authMethods=[{id: login, type: terminal}]` (device-code method);
- Turn terminal state: `stopReason=end_turn`, same as opencode.
### Permission Mode Experiment
| Experiment | Result |
| --- | --- |
| default mode | Bash call triggers a `session/request_permission` reverse request; P1 takes the baton, suspends, and reports a `human_request` event, then waits for the server's decision command before responding (previously, P1 would reply “method not found,” kimi would log a warning and reject the tool (status=failed), and the turn would still end normally with end_turn—failure does not hang). Option naming (re-verified on 2026-10-21 P0): **optionId = approve_once / approve_always / reject, kind = allow_once / allow_always / reject_once**—ACP specifies a set for kind, optionId is a name assigned by kimi itself |
| Command-line arguments | `kimi acp --yolo` → exit 1 (unknown option); `kimi --yolo acp` → can start but session/new response still reports `currentModeId=default`, behavior is similarly ignored. Both forms are invalid |
| set_mode | `session/set_mode {modeId:"yolo"}` response is normal; afterwards, Bash executes normally without authorization round trips |
| resume Cross-process | Process A creates a session and switches to yolo before shutting it down; Process B resumes the same session directly prompting without authorization (yolo behavior persists); However, in resume responses, 'modes.currentModeId' and 'configOptions[mode].currentValue' still return 'default'. Conclusion: The reported value is unreliable and cannot be skipped for switching. default_mode repeat the process every session (new / resume / load) (set_mode can be executed repeatedly, but the result remains unchanged). **2026-11-14 Correction (Issue #211)**: The previous sentence only holds true in the yolo mode; Plan mode is non-repeatable—resending set_mode when the session is already in plan will be rejected, '-32603' and 'data={"details": "Already in plan mode"}' (this appears every time a step with '--agent plan' is executed the second time in the same session). baton treats such "already in target mode" rejections as switching successfully; all other errors fail as usual |
### Tool Frame Forms and Patch Translation
Complete frame sequence (tested with Bash tool):
| Frame | sessionUpdate | Form | Patch Handling |
| --- | --- | --- | --- |
| 1 | tool_call (pending) | toolCallId in the form `0:tool_xxx`, title="Bash", kind=execute, content is nested empty text, no rawInput | Temporarily classified as other (no command string yet, do not guess; to be upgraded in later frames) |
| 2..N | tool_call_update (in_progress) | no rawInput, content (nested text) is a full cumulative snapshot of the input JSON (each frame repeats all text so far, not incremental), about 9~10 frames | Discard whole frame (complete input will arrive later with rawInput, information not lost) |
| K | tool_call_update (in_progress) | title changes to `"Running: <command>"`, complete `rawInput={"command":...}`, content still cumulative JSON | Sniff command string to judge behavior and goal (title is overwritten losing the tool name reference; distinctions like `sed -n` -> read_file are maintained this way) |
| Last | tool_call_update (completed) | content (nested) is the real output, also has `rawOutput` string | Remove outer wrapper to extract inner content block |
Nested content explanation: Kimi wrapped the content block with an extra layer
`content: [{"type": "content", "content": {"type": "text", "text": ...}}]`
(The ACP specification requires content to be directly a list of content blocks; opencode is flat). The patch uniformly extracts the inner content block and reassembles it into the standard flat form. When not translating, the tool_call event will pass through with the outer layer intact.
### Message Chunk Form (Kimi 2.4.1 Real Device Verification, 2026-11-06)
- Chunks do not carry a messageId (synthetic_message_id is always true);
- Kimi inserts a large number of empty strings / single-space think blocks between the main text and thoughts (inside its loop, think / text parts alternate very frequently, empty parts are forwarded as-is). The normalizer skips this kind of empty text block entirely (no events, no message switching)—before the fix, a regular response could be split into a bunch of fragmented messages, and the display would render a batch of empty THINKING lines;
- Blocks with line breaks ("

" paragraph spacing) are considered meaningful content and are not skipped.
### Metadata Command Notification Timing and Waiting Window
The `available_commands_update` from kimi arrives later than the session/new response (in actual tests, it arrives immediately after the response, containing 21 commands), while the collector finishes up as soon as it gets the response, which may result in missing collection. Solution: Within `acp_collector.collect`, after receiving the session/new response but before finishing up, if command notifications have not yet been received, wait for `COMMAND_NOTIFICATION_GRACE_SECONDS = 1.5` seconds (the read loop is still running, and notifications arriving during this period are naturally added to the list; stop after the wait time, do not wait indefinitely). Providers (like opencode) whose notifications were received before the response do not enter the wait, incurring no extra cost.
### skills Disk collection (kimi-fs additional channel, tested on kimi 2.4.1)
kimi's skills have no ACP source (main channel structurally always empty), collected from disk via the supplementary channel kimi-fs (Issue #64, tested on 2026-11-05, `baton metadata kimi --json` shows `ok: true` throughout, with no warnings). Scan sources and order (first come, first served, duplicates with the same name removed):
1. `$KIMI_CODE_HOME/skills/` (default `~/.kimi-code/skills/`; if the environment variable is not set or is an empty string, it is treated as unset, completely consistent with the “login detection criteria” below);
2. `~/.agents/skills/` (cross-tool shared directory, fixed to the actual system home directory, does not move with `KIMI_CODE_HOME`);
3. Enabled plugin skills (parsed one by one according to the order declared in `$KIMI_CODE_HOME/plugins/installed.json`, only `enabled: true` are included).
12 reconciliations (snapshot from this machine on 2026-11-05, consistent item by item with the first 12 entries in the `/skill:` list within the corresponding kimi session; the session list also contains 3 built-in kimi skills — check-kimi-code-docs / update-config / write-goal, which are part of the kimi CLI itself and not within the scope of user-level collection):
| id | Source |
| --- | --- |
| gitlab-ci / glab-cli / inner-k8s / jargon-blocklist / pen-design / playwright-cli / pmo-routing-rules | Shared directory (7, bare names) |
| kimi-datasource:kimi-datasource | Plugin kimi-datasource (manifest has no skills key → the root-level SKILL.md is the only skill root) |
| kimi-cu:kimi-cu / kimi-cu:cu-drawing | Plugin kimi-cu (skills string `"./skills/"` → skill parent directory with subdirectories for each skill) |
| modern-web-guidance:modern-web-guidance / modern-web-guidance:chrome-extensions | Plugin modern-web-guidance (skills array with two paths, each being a skill directory) |
Plugin skill ID carries the `<plugin id>:` prefix (within the kimi session, it is listed and called with a qualified name; a bare name will not resolve the plugin skill); description does not carry the prefix.
Practical test of the three forms of the 'skills' field in the plugin manifest (summary of three plugins on 2026-11-05): String points to the parent directory of skills (when SKILL.md is not included, each subdirectory is recorded); Array lists each path individually (if the directory directly contains SKILL.md, it is recorded as a single skill); When omitted, the SKILL.md at the plugin root is the only skill root. The first two explicit forms are covered by the same rule: `<plugin root>/<path>` directly containing SKILL.md is a skill directory, otherwise the parent directory of skills is recorded through its immediate subdirectories.
**The root field in installed.json is always an absolute path** (tested with three plugins on 2026-11-05) — collection layer
Pass it to path handling as-is, without performing relative path parsing; if other forms appear in future versions, verify according to this record.
Block scalar sample: 5 out of the 12 skill SKILL.md in the machine use YAML block scalar descriptions
('|' Three — kimi-datasource, kimi-cu, modern-web-guidance; '>' Two —
pen-design for shared directories and chrome-extensions for plugins). Fixed the line-by-line parser before repair
Parse the value into the marker itself (for example, in pen-design's description output '">"", the block body line is also
Mistakenly split into independent key-value pairs); After repair, output the unified, complete text.
### Login Detection Criteria (auth_probe=kimi)
Only check for 'presence or absence', do not read the content of the credentials (safety red line). Either condition being met is sufficient to use:
1. Any `*.json` file under `credentials/` in `$KIMI_CODE_HOME` (default `~/.kimi-code`) (OAuth login credentials);
2. Any `[providers.*]` entry in `config.toml` with a non-empty `api_key` (custom services with built-in keys). Note: Kimi comes with `[providers."managed:kimi-code"]` by default, this entry has an empty `api_key` and uses OAuth; an empty key does not count as available—otherwise, a brand new unlogged-in installation would be incorrectly considered available;
3. Neither → not logged in. If `config.toml` does not exist or fails to parse, treat as not logged in, do not throw exceptions.
### `--agent` Semantic Description
The values of kimi's `--agent` are the permission mode list (default / plan / auto / yolo), and the agents list in metadata is exactly these four items (`default` carries the default tag). Note: the default in the metadata target is `default` reported by kimi itself, whereas after baton establishes a session, it switches to `default_mode="yolo"` — this difference is stated here, the metadata output is not changed (just translating, not inventing).
Every time a session is created (including restored sessions), baton will reissue a mode switch; the mode is saved with the session. If the restored session is already in the target mode, kimi will reject it and return `-32603 "Already in plan mode"`. Baton treats this "already in target mode" rejection as a successful switch (the mode did not change, Issue #211). Other errors still fail according to the original rules.
### Installation and PATH
The tested version **kimi 2.1.1** (retested on 2026-10-22), binary official installation location `~/.kimi-code/bin/kimi` (approximately 188MB native single file), the official installation **does not** add it to the shell configuration PATH.
**Historical issue (already resolved by the built-in candidate layer, Issue #174)**: Early versions of baton only had one layer for PATH lookup.
For general parsing, `~/.kimi-code/bin` was not in the PATH — processes started via service methods (launchctl / Conductor desktop applications) do not read `~/.profile`, which led to the problem of "kimi command not found even though it is installed."
Starting from 2026-11-13, the kimi entry declares a built-in candidate `~/.kimi-code/bin/kimi` (fourth layer, see the previous section "Executable resolution and deployment requirements"); installation at the official default location works out-of-the-box, no longer relying on user PATH configuration.
Custom installation directory (`KIMI_CODE_HOME` pointing to a non-default location) is an advanced configuration: when the user explicitly sets the environment variable, they can also set `BATON_PROVIDER_BIN_KIMI=/absolute/path` or write a local override `[providers.kimi] command = "/absolute/path"`.
### Known Boundaries and Version Upgrade Review Checklist
- The command notification waiting window adds a fixed 1.5 seconds each time metadata is collected for ACP providers that never issue command notifications, which is an established cost; in the future, if the number of entries increases and this cost becomes an issue, consider an entry-level switch, but not for now.
- Version upgrades require review in five areas: tool frame format, command notification timing, resume response reporting, login criteria, and the key format of usage.record in wire.jsonl and the semantics of usageScope (the data retrieval basis supplemented by local telemetry).
## Test Record: Manual Request Initiated by Agent (2026-10-21, P0)
> **2026-11-10 Behavioral Change Note (Issue #102)**: Recorded in this section and the provider tables below
> is the historical tested behavior. Changes in baton handling after Issue #102: (1) decline issued by the server
> Decide not to follow the native rejection patterns of each provider (see table below: 'User Abandonment / Dismissed' / Cancellation)
> type reactions only automatically refuse continuation of internal basic component continuations, clean exits and mode switches that the agent ends on its own
> Established), it was converted into a fixed text response "User refuses to make a choice, please use the recommended answer" to go to the answer format
> Delivery path; (2) Kimi's old question reject_once option (Skip) does not go into the options list;
> (3) Zcode's protocol prompts are no longer used as titles; (4) Duplicate reports of the same underlying request are no longer removed (as usual).
> Each should report separately). The following tables are retained based on the behavior at the time and will not be re-tested.
> **2026-11-10 Second Revision (Issue #106)**:(4) Undo — **Pending Deduplication Recovery**: zcode
> For unanswered requestUserInput, tests show that after 1/2/4/8 seconds, it continuously retransmits every 10 seconds (2 minutes 17
> Item, timeout abandonment, on-site cs_01m70v2btm86z17pats6wwdjhy), same-key request while waiting for decision
> Shared pending and not submitting twice; When abandoned, baton closes all pending questions in the same batch (previously only one was closed,
> Turn freezes all other permanent unresponsive changes). After deciding, replaying the same key is still not reused (reuse is maintained).
> Removal of Issue #102).
This section records which reverse requests each provider issues, the payload shape, and the result of returning error `-32001` ("This environment does not allow waiting for human input, please end this round and include the issue in the final response"). Local packet captures contained session data and are intentionally not published. The normalized method mapping is defined in `report-protocol-v1.md` §7.1.
OpenCode question requests were tested on 2026-10-21 with v2.0.22 and v2.1.2. Versions v2.0.18 through v2.0.21 did not issue question-type reverse requests; support first appeared in v2.0.22.
OpenCode v2.1.2 and Zcode 3.15.3 were tested again on 2026-10-22. OpenCode completed the question sequence, and Zcode issued the authorization-related `interaction/requestPermission`. Kimi 2.1.1 was verified in a separate run on the same date. The table below records the resulting behavior for each provider and version.
| provider | Reverse request method | Category | Response of dedicated error code | turn final state | Based on |
| --- | --- | --- | --- | --- | --- |
| opencode v2.0.18 | `session/request_permission` | Authorization | This tool failed, no subsequent output | 'cancelled' (no final response) | Triggered on real machine |
| opencode v2.0.18 – v2.0.21 | None (those versions of question-type tools do not generate reverse requests under ACP) | Question | The tool fails directly, reporting "The user dismissed this question" | `cancelled` | Real device trigger (tested in v2.0.18 and v2.0.21 confirmed not to exist) |
| opencode v2.0.22 | `elicitation/create` (form mode, requires the client to declare `elicitation.form`) | Question | Pending validation; this version confirmed the request but not the response to error `-32001` | Pending remediation | Tested on a real installation; the response after the error still requires verification |
| opencode v2.1.2 | `elicitation/create` (form mode, requires the client to declare `elicitation.form`) | Question | Treats the result as the user abandoning the question; the tool fails with `The user dismissed this question` | `cancelled` (no final response) | Tested on a real installation on 2026-10-22; Baton produced `turn_finished` without hanging |
| kimi 2.1.1 | `session/request_permission` | Authorization | The tool failed, and the model wrote a sentence: "Permission denied" | `end_turn` | Real machine triggers |
| kimi 2.1.1 | `session/request_permission` (same method, `toolCall.title` is "AskUserQuestion"); when the client declares `elicitation.form` (standard form `{"form": {}}`), the question is redirected to `elicitation/create` | Ask | The question is judged as dismissed (agent logs warn: `requestPermission (question) failed; dismissing`), tool status remains completed; the model writes a sentence "I have asked the question but you have not answered it yet" | `end_turn` | Triggered on real device (kimi 2.1.1, retested on 2026-10-22: all three capability declaration forms were practically tested) |
| zcode 3.15.x | `interaction/requestUserInput` | Ask | The tool is marked as failed, **the model writes the original question text into the final reply** | `turn.completed` (successful) | Triggered on real device |
| zcode 3.15.3 | `interaction/requestPermission` | Permission | To be further tested (retest on 2026-10-22 only checked the release path after giving an answer, did not test response to specific error code `-32001`) | To be further tested | Triggered on real device (zcode 3.15.3, session execution mode `build` / `guarded` only; does not trigger under `yolo`) |
Key points:
- **OpenCode query requests depend on the version**: v2.0.18 – v2.0.21 'question' tool in ACP
  No reverse requests are generated in mode—the tool call proceeds as usual into the 'tool_call' event
  ('rawInput.questions[]' with header / question / options), then immediately fails and reports
  "The user dismissed this question"; turn ends with 'stopReason=cancelled' and is not present
  Final reply. **Starting from v2.0.22, changed to 'elicitation/create'** (form mode), provided the client is involved
  Declare 'elicitation.form' in initialize—baton is now declared (according to ACP specifications, the form is).
  object '{"form": {}}', not a boolean). Even in v2.0.18 and v2.0.21, declarations are made according to the specification
  No question requests sent (ran once on v2.0.18 and v2.0.21 on 2026-10-22, retested and confirmed),
  Therefore, the statement "OpenCode does not support questions" only applies in v2.0.21 and earlier;
- **The query link on OpenCode v2.1.2 has been retested item by item**: capability declaration with 'elicitation.form',
  Requesting questions, reporting to a unified system, issuing answers, and terminating with a dedicated error code—all five tasks were completed (2026-10-22).
  Re-test). **During re-testing, the model must be fixed and prompts clearly written** (That time we used
  'opencode/minimax-m3.1-flash-free')—if the model is not fixed, the model may be out of tune at all
  The 'question' tool only asks a question in the main text, and the test results are 'model intuition tool', not 'model'
  "agent does not support questions";
- **OpenCode multi-choice field not yet validated**: The 'Question' tool in OpenCode v2.1.2 only outputs it
  Single selection field—9 real loads (3 on 2026-10-22, 6 from the previous round).
'requestedSchema.properties' only has 'q0' ('type' is 'string') and can be filled in freely
  The field 'q0_custom' has never appeared once when 'type' is an array field. Handle arrays in baton
  The code for the field is a protected syntax for JSON structures, and there is no corresponding real payload on OpenCode
  Verification, as it should be recorded, as pending supplementation—the missing condition is that "the opencode side must be able to produce 'type' as 'array'."
  Question field;
- **OpenCode sends two requests in quick succession when paired with 'permission.question=ask': first one
  'session/request_permission' ('toolCall.title' is "question", with the payload carrying the complete message
  Original question) to grant permission, and another 'elicitation/create' (the real issue). The first point
  baton will automatically release the request once (allow_once, never allow_always), and will not be reported as a manual request;
  Item 2 was suspended and reported as usual. v2.1.2 Retest and confirmation: After release, OpenCode immediately raised a question
  request, with only one 'human_request' event in the entire round;
- **Kimi's question class and authorization class follow the same method **('session/request_permission'), damn
  'toolCall.title' distinguishes: equals "AskUserQuestion" as the question class, the rest as authorization classes. Question class
  The option 'optionId' is in the form 'q0_opt_0' / 'q0_skip', and 'name' is the question option text
  (e.g., "continue" / "pause" / "skip"), the problem body is in the nested text of 'toolCall.content';
- **Kimi's question has two paths, depending on client capability statements** (2026-10-22 Real device retest,
  kimi 2.1.1): The client declares 'elicitation.form' in initialize (**specification form**
`{"form": {}}`, this is exactly what baton uses) when declaring, the question goes through `elicitation/create`; when not declared, it goes through `session/request_permission` (`toolCall.title` is "AskUserQuestion"). The Boolean form `{"form": true}` doesn't count—kimi recognizes only "`form` is a non-empty object". Declaring it as Boolean still goes through the old method. **On kimi 2.1.1**, both paths have been tested to trigger;
- **After `elicitation/create` is rejected, kimi falls back to the old path** (real device retest on 2026-10-22, kimi 2.1.1): kimi uses **the same `toolCallId`** to fall back to `session/request_permission` and ask again (kimi's own stderr: `acp: elicitation/create failed; falling back to request_permission`), so **the same question may trigger two manual requests**, and the option lists differ (`["Continue","Pause"]` vs `["Continue","Pause","Skip"]`). baton handles it according to the protocol documentation §7.1.6: the same `toolCallId` is reported only once and no further user prompt is made;
- **kimi's forms differ from opencode's forms in three places** (real device retest on 2026-10-22, kimi 2.1.1): no free text fields (no `<field_name>_custom`), non-empty `required`, no `description` in fields (main text is in `params.message`)—when normalizing, if description is empty, it falls back to using `params.message`;
- **zcode has 7 `interaction/*` methods total**, among which only 2 are for manual requests (`requestUserInput` for questions, `requestPermission` for authorization); the others
'requestProviderRuntimeHeaders' (get runtime credentials) and 'session/requestRuntimePreferences' (takes runtime preferences, twice per round,
  'session/create' will arrive before the response) are non-manual requests and maintain the current response;
- **Zcode authorization method triggered on real machine** (2026-10-22, zcode 3.15.3): executes the session
  The mode changed from 'yolo' to 'build' (ask before editing files) or 'guarded' (when encountering a recognized dangerous command).
  Just asked), 'interaction/requestPermission' appears; 'yolo' (baton when creating the session).
  Default) does not trigger. **The previous round of statements was reversed**: headless auto-release lists only overwrite
  'CreateWorkflow' / 'AmendWorkflow' are the two tools; all other tools perform genuine authorization requests,
  It's not "automatic release except these two"—the real reason was that the session execution mode was not triggered in previous rounds
  `yolo`. The measured load and response patterns are exactly the same as the previous inference from source code ('title' is taken).
  'toolName', 'description' take 'reason', 'options' take 'options[].name', and the response is yes
  The 'response' object included with the selected option is returned to zcode as is);
- **The number of options for zcode authorization classes is not fixed at three**: In 'build' mode, there are three (Allow once /
  Always allow in this project / Deny ); There are only two high-risk commands in 'guarded' mode
  (Allow once / Deny), **No "Always allow in this project"**;
- **Termination semantics are conveyed by error message text**: three agents for dedicated error codes and for 'method not existing'
  The behavior path is the same; the only difference is in the message text—zcode writes the question into the final reply according to the message,
Kimi and OpenCode v2.0.18 – v2.0.21 do not (when Kimi's question class was canceled, the model said yes).
  "You haven't answered yet," the original question was not included in the final reply). Starting from opencode v2.0.22
  'elicitation/create' to raise a question, but when terminating with a dedicated error code (tested in v2.1.2), opencode
  Questions are treated as user abandonment, and the final state is 'cancelled'; the original question also does not receive a final reply. So
  "Issues must reach users" must be supplemented by the original event text from baton and server, not by the agent alone;
- **All three agents receive dedicated error codes without hanging**, and the round ends normally (timeout protection still retained).
## Test Record: TURN Usage Report (2026-10-26)
The `turn_finished.usage` mapping was verified with live provider tests. The normalized object uses `usage_schema_version=2` and includes `total_tokens`, `usage_status`, and `usage_error`; the five token categories and optional `used`, `size`, and `cost` fields are defined in `report-protocol-v1.md` §5.2. The packet captures contained local session data and are intentionally not published. Each test used the short prompt "Reply with exactly one word: OK" and did not invoke tools.
Unified meaning of token keys (finalized on 2026-11-06, expanded on the same day to five mutually exclusive categories, aligned with kimi-builders/usage local snapshot v1): `input_tokens` = input excluding cache reads and cache writes, `output_tokens` = output excluding reasoning output, `cache_read_tokens` = cache reads, `cache_write_tokens` = cache writes, `reasoning_output_tokens` = reasoning output (the last three each have separate keys and are not included in input/output; total = sum of the five categories). Before unification, zcode counted cache reads as input_tokens, and single-turn reported values were three orders of magnitude larger than opencode/kimi. Podium's provider_share was compressed to 100% / 0% / 0%, which is the direct motivation for unification.
### opencode v2.1.2(macOS,`/opt/homebrew/bin/opencode acp`)

- `session/prompt` responses **come with `usage`** (not previously received):
  `{"inputTokens": 7132, "outputTokens": 16, "totalTokens": 8193, "thoughtTokens": 21, "cachedReadTokens": 1024}`
  ——Positions for taking `input_tokens` / `output_tokens`; `cachedReadTokens` is mapped to `cache_read_tokens` starting from 2026-11-06 (opencode's native inputTokens do not include cachedReadTokens, 7132 16 21 1024 = 8193 = totalTokens can be verified);
  `thoughtTokens` is mapped to `reasoning_output_tokens` starting from the same date — the same equation verifies that it does not overlap with outputTokens (the four addends are mutually exclusive), mapped directly without subtracting first;
  The response has no cache write field, `cache_write_tokens` key is truthfully missing; `totalTokens` is not mapped;
- During the turn, a `usage_update` was received:
  `{"used": 8193, "size": 1048576, "cost": {"amount": 0, "currency": "USD"}}`
  ——Positions for taking `used` / `size` / `cost`. ⚠️ `used` is the **absolute token count** (8193 = totalTokens), not the 0–1 proportion per ACP specification, passed transparently (existing usage events are also passed through, semantics unchanged);
- This notification arrives **before** the prompt response (the pre-processing logic of baton’s response ensures the notification is handled first).
### kimi 2.1.1(macOS,`~/.kimi-code/bin/kimi acp`)

- `session/prompt` responses **only have `stopReason`**, no `usage` field (consistent across two rounds of testing);
- The presence of `usage_update` notifications **varies depending on the client's capability declaration** (as observed in two rounds):
  - Direct capture with minimal capability declaration (two rounds): no `usage_update` for the entire turn;
  - Sessions with full capability declaration via baton (fs / terminal / session.notices / elicitation.form): **one** `usage_update`: `{"used": 21999, "size": 262144, "cost": null}`
    ——only context usage (used / size), no cost data;
- Conclusion: kimi 2.1.1 **does not provide input/output tokens or cost**—these two keys do not appear, used / size appear according to the session agreement; `turn_finished.usage` only contains the keys actually observed in testing.
Pending verification condition: if future versions of kimi add tokens / cost fields in responses or notifications, they should automatically be accessed in the same way (reading inputTokens / outputTokens in build_turn_usage is a general approach), and should be checked during version upgrades. Verification conclusion on 2026-11-05: kimi 2.4.1 still does not add tokens / cost fields in responses or notifications; usage_update is now sent under both types of capability declarations and no longer includes the cost key, see section 2.4.1 for details.
### kimi 2.4.1 (macOS, `~/.kimi-code/bin/kimi acp`, direct connection tested on 2026-11-05)
Direct dialogue testing of JSON-RPC without going through baton (full capability declaration fs=false/terminal=false/session.notices/elicitation.form and one round with empty declaration), and corroborated by 22 turns in the podium database on 11-04/11-05:
- The 'session/prompt' response still **only has 'stopReason'**, without the 'usage' field;
- 'usage_update' notifications are sent in both forms of declaration (2.1.1 era: whether they appear depends on client capability).
  The conditional behavior of "declaring changes" no longer exists in 2.4.1); Notification key types are only 'used' / 'size'
  (Tested '{"used": 27795, "size": 1048576}'), **no longer with the 'cost' key**
  (2.1.1 Era notification strip 'cost: null');
- The official documentation (kimi acp subcommand reference) has no usage related extension methods in the capability matrix and method coverage table,
  All unlisted methods return methodNotFound; turn The terminal billing token belongs to ACP
  End-Turn Token Usage RFD, as of 2026-11-05, still in Draft, kimi not implemented
  (OpenCode responses come with usage as an advanced implementation of the draft strawman, with field names matching the draft,
  build_turn_usage Read exactly by the field name);
- Kimi's billable-grade token only writes local telemetry
  '~/.kimi-code/.../agents/<agentId>/wire.jsonl' (event name 'usage.record', field).
  inputOther / output / inputCacheRead / inputCacheCreation). Each event is a single event
  **Incremental** of assistant step (not cumulative aggregation): usageScope tag 'turn' indicates normal success
  step and 'session' are for retrys/compression and other real model calls; both types must be cumulatively counted; This semantic context
  Open-source parser (kimi-builders/usage) annotations verified against local samples. TUI via '/usage'
  Command display is not exposed by ACP; CLI layer does not have independent usage query commands.
### Local Telemetry Supplement (kimi, from 2026-11-05)
kimi does not provide billing tokens through ACP (see the real test in the kimi section), baton is modified to fill in from its local telemetry:
- Data source: session directory under '$KIMI_CODE_HOME' (default '~/.kimi-code').
  The 'usage.record' event in 'sessions/wd_*/session_<id>/agents/*/wire.jsonl',
  Fields inputOther / inputCacheCreation / inputCacheRead / output;
  'usageScope' counts both turn (normal step) and session (retry, compression, etc.),
  Each step is an increment of a single assistant step, accumulated by the semantic open-source parser
  Comments in kimi-builders/usage are double-checked against local samples);
- Ownership: Starting from turn (before issuing session/prompt), records all agents/*/wire.jsonl
  Byte offset; After turn ends, wait WIRE_FLUSH_GRACE_SECONDS (0.25 seconds) before offsetting from
  At the end of the file, a new record is added, i.e., the usage of this turn; Child agent files created mid-turn are counted from 0;
  Session directories are assigned directly to session_ by directory name<agent_session_id>; if not found, check again
  session_index.jsonl; If the file is truncated (current size less than the snapshot offset), it is handled as missing keys;
- Caliber: input_tokens = inputOther (excluding cache reads and cache writes—
  Starting from 2026-11-06, cache writes will no longer be merged into input, aligning with the five-category mutually exclusive caliber);
  output_tokens = output; cache_read_tokens = inputCacheRead,
  cache_write_tokens = inputCacheCreation(From 2026-11-06, each will issue a separate key,
  Compared to opencode's cachedReadTokens, zcode's cacheReadTokens/
  cacheWriteTokens alignment).
If ACP provides a response with usage, the response takes priority, and telemetry only fills in missing keys;
- Failure semantics: missing directories, format drift, and parsing exceptions should all reflect missing keys as they are (without fabricating 0); warnings are recorded in the baton file log and not reported as error events; turns ended with errors are not supplemented (consistent with existing behavior);
- Boundary: session records generated during session establishment (resume compression, etc.) do not belong to any turn and are not counted; usage.record has no turn-level identifier, and offset attribution uses the most precise current method;
- Trigger: when a catalog entry field declares usage_telemetry="kimi-wire", other providers are not affected.
### zcode 3.15.3 (macOS Desktop Version, CLI node v24.21.0)
- `turn.completed` event `payload.usage` (billing level, **summary for this turn**):
  `{"source": "provider", "modelRequestCount": 1, "inputTokens": 18567, "outputTokens": 3, "totalTokens": 18570, "cacheReadTokens": 12544, "cacheWriteTokens": 0, "reasoningTokens": 0, "webFetchRequests": 0, "webSearchRequests": 0}`
  ——⚠️ Differences in key names with opencode: zcode's `inputTokens` **includes** `cacheReadTokens`
  (18570 = totalTokens = inputTokens + outputTokens, cacheReadTokens not included
  in total, which proves it is a subset of inputTokens); starting from 2026-11-06, before reporting on baton, first do
  `input_tokens = inputTokens − cacheReadTokens`, `cache_read_tokens = cacheReadTokens`; zcode's `outputTokens` **includes** `reasoningTokens` (for zcode
  local session library, each message's statistics count input including cache reads, output including reasoning, as can be verified in the zcode parser and frozen test data of the open source project kimi-builders/usage; turn.completed and the local library are two outputs from the same statistics set, on actual local samples reasoningTokens is always 0, cannot directly verify inclusion relation on ACP frame, adopt the same statistics set and revert to original if the difference is negative), starting from the same date `output_tokens = outputTokens − reasoningTokens`.
`reasoning_output_tokens = reasoningTokens`; `cache_write_tokens = cacheWriteTokens` (mapped on the same day, not mapped previously); Defensive rule: if the two keys involved in subtraction are not both numbers or the difference is negative, report the route as is without emitting the corresponding sub-item key; - `session.updated` event `payload.usage` `contextWindow` (accumulated frames at the session level): `{"inputTokens": 18567, "outputTokens": 3, "totalTokens": 18570, "cacheReadTokens": 12544, "cacheWriteTokens": 0}`, the first frame may lack `contextWindow` (in practice, the first entry size=0, only the second entry has 1000000) — report as is, `used` / `size` takes the last entry during this turn; - zcode **has no cost data**, `cost` key is not emitted; - Previously, the original dictionary of `turn.completed` usage (native zcode key names) was passed entirely into `turn_finished.usage`. This time it is unified under protocol key format (original key names no longer appear).
### exec mode (no session)
- No agent session, `turn_finished.usage` is always `null` (maintains existing behavior).
### codex 0.167.0-alpha.4.1 (macOS, ChatGPT.app embedded version, tested on 2026-11-13; scope corrected on 2026-11-24)
- For the final turn notification `turn/completed`, the `turn.tokenUsage` was found to be `null` in practice; the metered usage is taken from `thread/tokenUsage/updated`. `tokenUsage.total` is a cumulative snapshot of the thread; the same snapshot may be notified again due to status changes that are not new usage, so `tokenUsage.last` cannot be summed entry by entry. Baton uses the latest full `total` minus the starting point of the turn, as detailed earlier in "Usage Accumulation and v2 Mapping".
- The native `TokenUsageBreakdown` includes `inputTokens` / `outputTokens` / `cachedInputTokens` / `cacheWriteInputTokens` / `reasoningOutputTokens` / `totalTokens`. In the Codex definition, cache reads and cache writes are subsets of input, and reasoning output is a subset of output; previously, interpreting them as mutually exclusive for a single sample caused cache reads and reasoning output to be added to the total again. In v2, subtraction is performed after taking the snapshot difference, and the five mutually exclusive fields are written.
- A complete native snapshot must satisfy `totalTokens = inputTokens + outputTokens`, the sum of cache reads and cache writes must not exceed input, and reasoning output must not exceed output. When `cacheWriteInputTokens` was missing in older versions, assume that version does not support writing 0; other missing fields are not supplemented with 0.
- Notifications also include `modelContextWindow` (the context window size) written as `size`, cumulative `total.totalTokens` written as `used`; if there is no cost data, the `cost` key is not present.
### codex 0.169.0-alpha.11.1 (macOS, ChatGPT.app built-in version, tested on 2026-11-13)
Special Probe for Questioning Pathway (Issue #193 Troubleshooting and Repair Verification, three rounds of direct connection to the app-server):
- The `codex features list` (215 items) contains `default_mode_request_user_input` (under development, default false) — when enabled, the execution mode can use blocking `request_user_input` (the tool description explicitly states 'only available in Plan mode'); there is no switch to remove `request_user_input_async` alone, so enabling it keeps both tools coexisting.
- `-c features.default_mode_request_user_input=true` is effective at the process level (flipping the `features list`); **unknown feature keys are silently ignored** (fake keys are handled normally by features list / app-server initialize handshake, do not block startup) — passing the parameter consistently requires no version check.
- When the switch is on, during execution mode prompting: `item/tool/requestUserInput` reverse request reaches the client, questions[] format is the same as recorded in 0.167.0 (id / header / question / options[].label); after responding, the turn normally completes in about 3 seconds.
- **If held for 330 seconds without response**: after the reverse request arrives, codex has zero action throughout — no automatic response, no retransmission, `turn/completed` does not appear (`autoResolutionMs: null`, payload `isBlocking: false` but the turn actually remains pending the response) — no built-in timeout, waiting duration is governed by the server.
- Calling the asynchronous tool `request_user_input_async` does not generate a reverse request; the question is presented as a single agentMessage item (`delivery=async`, structured `questions[]`, item id is the call_id of the request; no delta stream, one frame each for started/completed; 0.167 and
0.169 Morphology Consistency — Initially misrecorded as "does not generate any item," corrected upon rollout review (see the correction record in Issue #193); after the model is prompted, it enters a sleep polling wait (actual measurement: 60 seconds for a single time, multiple times consecutively). Starting from Issue #194, handled by an asynchronous continuation path (interrupt → synthesize human_request → continue in the same thread); `turn/interrupt` ends the waiting round in about 0.1 seconds as interrupted, and after interruption, the same-thread `turn/start` continues to send the response text, with the model confirming receipt with full history ("Received, choose A.").
### Baton Data Retrieval Mapping Summary
| provider | input_tokens / output_tokens | cache_read_tokens | cache_write_tokens | reasoning_output_tokens | used / size | cost |
| --- | --- | --- | --- | --- | --- | --- |
| opencode v2.1.2 | prompt response `usage.inputTokens` / `usage.outputTokens` | prompt response `usage.cachedReadTokens` | no data (field missing in response) | prompt response `usage.thoughtTokens` (does not overlap with outputTokens, directly mapped) | `used` / `size` of the last `usage_update` | `cost` of the last `usage_update` |
| kimi 2.1.1 | no data (field missing) | no data (field missing) | no data (field missing) | no data (field missing) | according to session negotiation: under full capability declaration, there is a `usage_update` (used / size); under minimal declaration, none | no data (field missing) |
| kimi 2.4.1 | no data (field missing) | no data (field missing) | no data (field missing) | no data (field missing) | sent under both declaration types: `used` / `size` (actual test: one round for full declaration and empty declaration each) | no data (field missing, note no longer includes cost field) |
| kimi 2.4.1   Telemetry Supplement | Incremental accumulation of usage.record in local wire.jsonl (inputOther / output; starting from 2026-11-06, cache writes are no longer included in input, see the 'Local Telemetry Supplement' section); ACP responses will prioritize the usage provided in the response in the future | Accumulation of inputCacheRead on the same path | Accumulation of inputCacheCreation on the same path | No data (telemetry does not have this field, missing key) | `used` / `size` of the last `usage_update` | No data (key not output) |
| zcode 3.15.3 | `usage.inputTokens − usage.cacheReadTokens` / `usage.outputTokens − usage.reasoningTokens` of `turn.completed` | `usage.cacheReadTokens` of `turn.completed` | `usage.cacheWriteTokens` of `turn.completed` | `usage.reasoningTokens` of `turn.completed` | `used` / `size` of the last `usage_update` (`session.updated` accumulated frames) | No data (key not output) |
| cursor 2026.11.05-86047df | `usage.inputTokens` / `usage.outputTokens` of print channel result events (inputTokens natively does not include cache reads, direct mapping without subtraction) | Same `usage.cacheReadTokens` (no 'd' key, recognized in `build_turn_usage` key table) | Same `usage.cacheWriteTokens` | Same `usage.reasoningTokens` | No data (print channel has no usage_update notification, key not output) | No data (key not output) |
| codex 0.167.0-alpha.4.1 | After subtracting the turn start from the latest cumulative `total`, `inputTokens − cachedInputTokens − cacheWriteInputTokens` / `outputTokens − reasoningOutputTokens` | `cachedInputTokens` for the same difference | `cacheWriteInputTokens` for the same difference (if the field is missing in older versions, use the known unsupported value 0) | `reasoningOutputTokens` for the same difference | Latest notified cumulative `total.totalTokens` / `modelContextWindow` | No data (key not displayed) |
| exec mode | — | — | — | — | — | — (overall `null`) |
General rules: For v2, `complete` includes all five categories, and `total_tokens` equals the sum of the five categories; `partial` only lists reliable items, and if the native total is reliable, it can also be retained as `total_tokens`; if the native total cannot be determined, then it is written as null; `unavailable` does not list token items, and `total_tokens` is null. Missing values are not treated as 0. When there is no agent usage source, `usage` can be null as a whole. Temporal boundary: `used` / `size` / `cost` take the last `usage_update` before the current turn’s prompt response (or the turn terminal event of zcode). Any update arriving after this point is not counted in `turn_finished.usage` (the protocol document §5.2 has been upgraded to a protocol commitment).
