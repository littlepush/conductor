# metadata protocol (capability detection)
> The external contract and implementation rules of the `baton metadata` command. The `--json` output is a **stable contract for server/program consumption** — fields can be added or removed directly during the development phase without versioning each change. `baton_version` is adjusted uniformly with official releases (currently 1.0.0).
> Design source: "Baton Metadata Capability Detection Design" v1.6 (planned document outside the repository).
## 1. Imperative Form
```bash
baton metadata                                  # Full mode: traverse all catalog entries, exit code always 0
baton metadata opencode                         # Single provider mode: exit code 0 / 2 / 4
baton metadata opencode --workdir /path/to/x    # Project perspective (overlay project-level configuration of this directory)
baton metadata pi --workdir /path/to/x --json   # Pi native RPC inventory
baton metadata opencode --json                  # JSON envelope (default is human-readable)
```
## 2. JSON Contract (`--json`)
Top-level envelope:
```json
{
  "baton_version": "1.0.0",
  "generated_at": "2026-10-16T16:02:14 08:00",
  "providers": [ /* One entry per provider, see below */ ]
}
```
Successful entries (key order corresponds to contract order):
| Field | Type | Description |
| --- | --- | --- |
| `provider` | string | Catalog entry name |
| `ok` | bool | Whether collection was successful |
| `config_layout` | object \| null | Static declaration of sync layout (centralized management of extended configuration, see docs/provisioning.md § Layout Table): three dimensions `agents_md` / `mcp` / `skills`, values are `{path, write_mode}` (`mcp` also has `format` / `key_path`), unsupported dimensions are null; **both successful and failed entries carry this** (purely static output, independent of collection success); paths retain `~` as-is, expanded by the consumer |
| `agent` | `{name, version}` | agentInfo extracted by initialize (may be null) |
| `scope` | `{mode, workdir}` | Collection perspective: `global` (neutral directory, workdir=null) or `project` (workdir=absolute path) |
| `duration_ms` | int \| null | Total collection duration |
| `models` | ModelEntry[] | Available models |
| `agents` | AgentEntry[] | Main agent and sub-agents |
| `skills` | SkillEntry[] | List of skills |
| `commands` | CommandEntry[] | Slash commands |
| `thought_levels` | ThoughtLevelEntry[] | Reasoning strength levels (default selector when collecting for missing models; variation after switching models see `models[].variants`) |
| `warnings` | string[] | Downgrade and exception warnings (e.g., additional channels unavailable) |
Failed entries (placed in the `providers` array isomorphically with successful entries; also carrying `config_layout`):
```json
{ "provider": "x", "ok": false,
  "config_layout": { "agents_md": { "path": "...", "write_mode": "whole-file" }, "...": "..." },
  "error": { "code": "agent_start_failed", "message": "..." },
  "warnings": [] }
```

```json
{ "provider": "x", "ok": false,
  "error": { "code": "agent_start_failed", "message": "..." },
  "warnings": [] }
```

Five types of entry fields (**Trimming principle: only serve "capability discovery", excluding large objects**):
| Entry | Field | Content Removed |
| --- | --- | --- |
| ModelEntry | `id` (= `provider_id/model_id`), `provider_id`, `model_id`, `name`, `default`, `variants`, `source` | Internal details such as cost / limit |
| AgentEntry | `id`, `name`, `kind` (primary / subagent), `description`, `source`; `default` only appears for primary with default flag, omitted for subagents | Permissions / request permission matrix |
| SkillEntry | `id`, `name`, `description`, `source` | Main content, internal path in `path` |
| CommandEntry | `name`, `description`, `source` | —— |
| ThoughtLevelEntry | `value`, `name`, `source`; `default` only appears in default level (omitted in other levels) | Internal details such as settings |
**Sorting Convention (Part of the Contract)**: The five types of entries are uniformly sorted according to their identifier in dictionary order — models / agents / skills by `id`, commands by `name`, thought_levels by `value`. The outputs from two collections can be directly diffed, and tests can make precise assertions.
The `source` field indicates the origin of each piece of data (= the channel that produced it, see §4), and the consumer can trace it.
## 3. Human-Readable Format (Default Output)
Section layout: title row   five sections   warning row, for example (excerpt from actual test samples):
```
== provider: opencode (OpenCode 2.0.18) viewpoint: project(workdir: /path/to/conductor) took 2.2s ==
[models] 20 items (default kimi-code-plan-cn/kimi-for-coding)
  kimi-code-plan-cn/k3                         kimi-code-plan-cn/Kimi K3
  opencode/big-pickle                          Big Pickle  [opencode-server]
[agents] 13 (main agent 4 / sub-agent 9)
  build    main      Build: The default agent. ...
  archer   sub-agent  archer: Software architect, responsible for writing design and planning documents [opencode-server]
[skills] 8 items
  glab-cli GitLab user manual, ...  [opencode-server]
[commands] 2 items
  init guided AGENTS.md setup
[thought_levels] 4 levels (default default)
  default  default
  high     high
  low      low
  max      max
[config] Synchronized layout (static declaration, path preserved ~)
  AGENTS.md  ~/.config/opencode/AGENTS.md  entire file overwrite
  MCP        ~/.config/opencode/opencode.jsonc  key-level merge  format=opencode-jsonc  key=mcp
  skills     ~/.agents/skills  directory alignment
(warning) Downgrade prompt when the supplementary channel is unavailable
```
Rules (consistent with implementation):
- **Sorting exceptions**: In the human-readable version, only the agents section is grouped by 'main agent → sub-agent', with entries within groups sorted in dictionary order; the other four categories follow the same order as in JSON (all using identifier dictionary order, with thought_levels sorted by `value`).
- **[thought_levels] section**: Located after the commands section; the default tier is marked at the top (
`(default <value>)`), with lines in the format `value   name`. Semantics = captures the default model tier selector for the session; differences after switching models are shown in `models[].variants`.
- **[config] section**: Located after the thought_levels section (successful entries have all five sections, this section follows; failed entries contain only error text and warning lines). One line per dimension: label   path   write mode
(full file rewrite / key-level merge / directory alignment), MCP dimensions add format and key; unsupported dimensions show 'unsupported'. The content comes from the layout table static declaration (§7), unrelated to data collection.
- **Source notation**: For entries whose source channel is not the main channel (acp), the channel name is marked at the end of the line (e.g., `[opencode-server]`); main channel entries are not annotated.
- **Text normalization and truncation**: All display text fields (including command names) collapse line breaks and consecutive spaces into a single space during collection (normalization layer, shared between JSON and human-readable); the human-readable side further truncates each field to 160 characters, with overlong text ending with `...` (truncation layer, **JSON side is not truncated**, the server holds the full value).
- **Ending newline**: Both formats are controlled by the app layer, output always includes exactly one newline (consistent with pipe redirection and terminal behavior).
## 4. Dual-Channel Acquisition and Synthesis Rules
Catalog entries declare collection channels according to `metadata_collectors` (ordered, the first is the **primary channel**, which determines the exit code upon success or failure; the rest are **supplementary channels**, failures are downgraded to warnings):
```python
# catalog.py
"opencode": ProviderEntry(..., metadata_collectors=("acp", "opencode-server"))
```

| Category | Main Channel (ACP) | Supplementary Channel (opencode-server) | Synthesis Rules |
| --- | --- | --- | --- |
| models | `configOptions[category=model]` options   currentValue (default) | `/api/model` full (poll until non-empty; parse variants object array for `id`, compatible with string arrays) | ACP is the baseline, supplementary channel fills in by the union of ids; duplicates follow ACP (including default flag); **exception**: if main channel entry's variants are empty, fill fields using supplementary channel entry with same id (do not overwrite if main channel has value; if multiple supplementary channel entries share the same id and all have variants, take the last one in the channel list order) |
| agents | `configOptions[category=mode]` → primary (including default flag) | `/api/agent` filter hidden → primary   subagent | primary is merged; subagent only comes from supplementary channel; hidden agents are not output |
| skills | —— (ACP has no such concept) | `/api/skill` full | only trust supplementary channel; when main channel runs independently, it is an empty list |
| commands | `available_commands_update` notification | `/api/command` | ACP is the baseline, merge by name (this notification is optional; its absence is not considered authoritative) |
| thought_levels | `configOptions[category=thought_level]` options (currentValue indicates default level) | —— (no such source) | only trust main channel (ACP is the sole source, follows the same rule as skills); order by value alphabetically |
Implementation of the supplementary channel: Each time data collection starts, **temporarily** launch an opencode server (`serve --stdio --port 0`, with a random password injected via the `OPENCODE_PASSWORD` environment variable, not reusing a persistent instance, and not touching auth.json), and pull four HTTP endpoints using HTTP Basic auth (username `opencode`); finally, close stdin, send SIGTERM, and after 3 seconds fallback to kill, with the child process registering PDEATHSIG to avoid leaving orphan processes.
opencode v2.0.18 actual test notes: The endpoint returns an envelope format `{"location": {...}, "data": [...]}`, and the collection layer uniformly unpacks to get `data` (the bare list format is retained for compatibility); `/api/model` may return empty on cold start and should be polled until non-empty.
zcode dual-channel annotation (Issue #38): The model list uses the main channel (after account snapshot push `settings.model.available`) as the sole authority; zcode-fs only supplements skills/commands and personally configured third-party provider models. The built-in static package directory (builtinProviderModelRules) is a superset of all possible packages, does not represent what is available to the user, and is not included in the list. Since zcode 4.x the account snapshot push depends on enc:v2 credential decryption (key sources: see the Credential Key row in providers.md); when decryption is unavailable the primary channel returns an empty model list with a downgrade warning (Issue #323).
kimi dual-channel annotation (Issue #64): skills have no ACP source (main channel is structurally empty),
auxiliary channel kimi-fs is responsible for producing skills—scanning kimi's dedicated directories
(`$KIMI_CODE_HOME/skills/`, default `~/.kimi-code/skills/`) and cross-tool shared directories
`~/.agents/skills/` (both directory and flat forms), and parsing skills that enable plugins (id has
`<plugin id>:` prefix, aligned with the scoped name within the kimi session); main channel acp continues to produce models / agents / commands / thought_levels.
traex dual-channel annotation (0.216.0): The main channel `traex-acp` multiplexes ACP initialize/session/new, but TraeX puts the already loaded skills together with built-in commands in `available_commands_update`; the collector classifies them according to the input hint `Optional skill instructions`, so this main channel can produce both skills and commands simultaneously. The supplementary channel `traex-models` executes the read-only `traex debug models`, aligns the ACP model id with `config_name`, and fills in the reasoning variants for each model.

Pi single-channel annotation (1.8.0): `pi-rpc` starts the installed launcher with `--mode rpc --approve --no-session`. It reads `get_state`, `get_available_models`, and `get_commands`, then switches through each exact model to query its available thinking levels. The initial model and thinking level are restored before the process closes. `models[].variants` therefore contains measured model-specific values, `thought_levels` describes the initial model, `agents` is empty, and native paths, endpoint addresses, settings, credentials, and skill bodies are not published.
## 5. Scope Semantics (Global / Project)
- **No `--workdir` provided**: Every declared channel uses a **neutral directory** as its location—`$BATON_HOME/baton/metadata-sandbox/` (automatically created and kept empty; "neutral" = an empty directory not belonging to any project, the agent only loads global configurations). Output: `scope.mode = "global"`, `scope.workdir = null`.
- **`--workdir` provided**: **First `Path.resolve()` to an absolute path** before collection (relative to cwd may cause parameter parsing ambiguity after child process directory change). Output: `scope.mode = "project"`, `scope.workdir = absolute path`.
- **spawn cwd is the same as protocol location**: ACP channel spawn's cwd = `cwd` parameter of `session/new`; supplementary channel spawn serve's cwd = location — both are always the collection perspective directory.
- Assumption: Project-level configuration of opencode is discovered by searching upward from cwd for `.opencode` to the project root; neutral directories are not inside any project. Confirmed by experiment: project-level `.opencode/agent|skill` stack and take effect (1 agent / 1 skill experiment see providers.md §experiment).
## 6. Exit Code Matrix
| Scenario | Single provider form | Full form |
| --- | --- | --- |
| Collection completed (including supplementary channels downgraded to warning) | 0 | 0 |
| Provider not included / not installed / did not declare collection / unknown channel name | 2 | Entry marked with `ok=false`, traversal not interrupted, always 0 |
| Main channel failure (spawn failure / timeout / response error / overall deadline reached) | 4 | Same as above |
The full form is a capability inventory. The inventory itself does not fail due to the absence of individual items; failed items carry `ok=false` `error{code, message}`. Exit code 2 with `--json` also outputs the complete envelope (a single `ok=false` item, structurally identical to the full form); without `--json`, it only outputs human-readable error text.
error.code mapping (division of two paths, easy to confuse, hereby clarified):
| code | Trigger Point | Scenario |
| --- | --- | --- |
| `metadata_not_supported` | Pre-check at the app layer | The entry's `metadata_collectors` is empty (collection not declared) |
| `startup_check_failed` | Fallback when `build_metadata_collectors` throws StartupCheckError | Actually only triggered when the "channel name is unknown" (declared incorrectly during development); also occurs when catalog is not matched / not installed (app layer `prepare_entry`) |
| `agent_start_failed` | Collector throws MetadataCollectError | Spawn failure / initialize, session/new timeout / incorrect response / HTTP 401, etc. |
| `deadline_exceeded` | Overall deadline for `_collect_provider` | Main channel did not complete within the overall deadline |
## 7. Comparison between Channel Names and Catalog Declarations
| Channel Name | Implementation Module | Role | Declared Value |
| --- | --- | --- | --- |
| `acp` | `metadata/acp_collector.py` | Main channel | `"acp"` (authenticate before creating a session when the entry declares `auth_method`; Cursor requires `metadata_acp_args` for the collection arguments) |
| `opencode-server` | `metadata/opencode_server.py` | Supplementary channel | `"opencode-server"` |
| `zcode-rpc` | `metadata/zcode_rpc.py` | Main channel | `"zcode-rpc"` (account snapshot sent after session creation) |
| `zcode-fs` | `metadata/zcode_fs.py` | Supplementary channel | `"zcode-fs"` (skills, commands, and user-configured third-party provider models) |
| `kimi-fs` | `metadata/kimi_fs.py` | Supplementary channel | `"kimi-fs"` (skills discovered from the user-level and plug-in directories) |
| `cursor-fs` | `metadata/cursor_fs.py` | Supplementary channel | `"cursor-fs"` (skills discovered, in precedence order, from `~/.cursor/skills/`, `~/.claude/skills/`, `~/.codex/skills/`, `~/.grok/skills/`, `~/.agents/skills/`, and `~/.cursor/skills-cursor/`) |
| `codex-rpc` | `metadata/codex_rpc.py` | Main channel | `"codex-rpc"` (`model/list` and `skills/list`) |
| `traex-acp` | `metadata/traex_acp.py` | Main channel | `"traex-acp"` (ACP settings, commands, and the loaded-skills category) |
| `traex-models` | `metadata/traex_models.py` | Supplementary channel | `"traex-models"` (debug models supplement model variants) |
| `pi-rpc` | `metadata/pi_rpc.py` | Main channel | `"pi-rpc"` (native models, model-specific thinking levels, commands, and skills) |
Unknown / unimplemented channel name in `build_metadata_collectors` causes StartupCheckError (exit code 2).
Note: The `config_layout` field does not come from any channel—it is a static output of the layout table (CONFIG_LAYOUTS in `provision.py`) and is uniformly attached to each entry at the app level (including entries with ok=false), independent of the collection channels listed above.
## 8. Timeout Parameter Table
| Phase | Default Value | Timeout Semantics |
| --- | --- | --- |
| ACP initialize | 10s | Timeout = main channel failure (`agent_start_failed`) |
| ACP session/new | 10s | Same as above |
| TraeX debug models | 15s | Backup channel failure → downgrade warning |
| Serve first-line URL ready | 10s | Timeout = backup channel failure → downgrade warning |
| `/api/model` polling | Interval 0.5s, total limit 5s | **Ready if non-empty**; if still empty at limit → **accept empty list** and downgrade warning ("/api/model polling Ns still empty, model list may be incomplete"), no error reported |
| Single HTTP request | 10s | Timeout = backup channel failure → downgrade warning |
| **Total deadline per provider** | **20s** (wall clock, covers all channels) | Main channel not completed → `deadline_exceeded` (single provider exit code 4); backup channel not completed → downgrade warning; in-process collection canceled, child processes immediately recovered. Total deadline value can be injected (small value for testing) |
Timeouts in each link are only internal pruning measures before the overall deadline and do not constitute a guarantee of total duration.
## 9. Phase Two Planning
Accessing other ACP agents: Declaring a catalog entry `("acp",)` allows you to acquire models / primary agents / commands collection capabilities (skills are empty, output as is) — this is exactly the extension point reserved for 'unified entry and diversion.' Kimi has added a channel with kimi-fs to enable skills collection (Issue #64); the skills collection for subsequent ACP agents will have additional channels configured according to the disk layout specific to each agent.
