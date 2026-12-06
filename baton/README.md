# baton

baton is the **agent wrapper** of the conductor: it connects various agents (each agent is a **provider**, giving priority to the ACP protocol), normalizes the different inputs and outputs into a unified event stream, and reports them to the local server.
## Positioning
- baton is an **internal subprocess of the server**: users only interact with the server / web UI / mobile client, and never use baton directly. It has no user interface and is not responsible to end users, keeping everything simple.
- **Each turn is an independent process**: the server spawns a baton process for each turn, and the only required startup parameters are `chat_session_id` and `provider`. The process exits after completing the turn; there is no resident process.
- An agent must wait within the current turn for any child agents it started, background commands, and other asynchronous work, and handle the results before finishing; once baton exits, it does not continue monitoring or automatically recover these tasks. Podium will attach English execution rules when sending prompts; see `podium/docs/api.md` §10.5 for details.
- **baton does not store any content**: in production mode (run) it does not save any local state. Context continuity across turns relies on server-side persistent **bindings** (`chat_session_id` `provider → provider_session_id`) and the agent’s own session persistence.
## Installation
baton is a member of the uv workspace repository and is installed along with the repository in the development environment:
```bash
# Execute in the root directory of the repository
uv sync
# Check availability
uv run baton --help
```
Officially release using the `baton.spec` in the repository root to build the PyInstaller onedir directory; the executable and dependencies must be distributed together. The Linux release package is assembled by [installer](../installer/README.md), and the macOS release package is assembled by [stand](../stand/README.md) into a DMG containing baton and podium.
## Command
All six commands have been implemented: run / probe / providers / doctor / metadata / sync.
### run (official entry)
```bash
baton run --provider opencode --session cs_7f3e --workdir /path/to/project [--server-url URL] [--agent ID] [--thought-level VALUE] [--model ID]
```

- An internal subprocess **spawned by the server per turn**, not used directly by the user; the server associates the startup parameters, received commands, and events reported on the baton with each turn.
- Startup parameters (argv) only pass short fields such as id, **do not pass prompt content**:
  - `--provider`: built-in catalog entry name;
  - `--session`: chat session id;
  - `--workdir`: required, the working directory of the agent session (the cwd of the process spawned by the server is the installation directory, must be explicitly passed);
  - `--server-url`: server address, can also be injected via the environment variable `BATON_SERVER_URL`;
  - `--agent` (optional): switch to this agent—valid values = the ids of **mode-type (primary)** entries in the metadata's agents list (including the marker `default` for provider default); omitted = no mode switch; unknown id → startup self-check fails (exit code 2);
  - `--thought-level` (optional): set reasoning intensity level—valid values = the domain of `thought_levels` in metadata; omitted = no adjustment; if ineffective, report a `thought_level_apply_failed` error event (including available domain) and degrade gracefully without blocking the turn;
  - `--model` (optional, Issue #21): specify model—valid values = ids of entries in metadata's `models` list (`provider_id/model_id` format); omitted = provider's default behavior (for ACP channel, use the agent configuration's current model, for zcode channel, use default model binding); if ineffective, report a `model_apply_failed` error event and degrade gracefully without blocking the turn;
- `--decline-mode-switch` (optional, default `true`): Automatically reject mode switch approval requests—when the agent calls ExitPlanMode (plan approval before switching from plan mode to execution mode), it sends a reverse request, and baton directly responds according to the provider's rejection type, without suspending or reporting manual requests. After receiving the rejection, the agent continues on its own path (different from unattended automated execution; by default, this approval interaction is disabled for all sessions; see the exception note in §7.1.1 of the protocol documentation). The tool frame of ExitPlanMode is also entirely unreported (Issue #237: a rejected call never has a terminal frame, reporting it results in a permanently pending call; suppress all frames by call id, `turn_finished.open_tool_calls` does not record it, and it is unrelated to the switch). Passing `--decline-mode-switch=false` restores manual approval (current behavior). **Effective for zcode and ACP (kimi/opencode, etc.)**, while other providers (cursor has no manual request capability, codex/exec have not been observed to make this request) have no effect when passed (tool frame suppression is implemented in the normalization layer and affects tool frames of all providers).
- `--new-session` (optional, default `false`, Issue #289): Ignores existing bindings and creates a native session as if it is a miss (codex equivalent: thread/start). The new session id overwrites the old binding via the existing write-back path. Used by Podium as a fallback attempt after startup failure (task never executed); default false, normal operation still restores existing sessions.
- Prompt content is issued through protocol interaction: after baton reports the `session_started` event, the server organizes the final prompt and issues the prompt for this turn via WebSocket commands (Decision 11).
### probe (debug entry)
```bash
baton probe --provider opencode --session cs_t1 --workdir . --prompt "text" [--fresh] [--agent ID] [--thought-level VALUE] [--model ID]
```
Local debug mode without connecting to the server: all output is sent to the console, making it easy to manually verify normalization results. Session continuity relies on the local debug cache (`~/.conductor/baton/debug/`); using `--fresh` ignores and clears the cache for that session, starting anew. `--prompt` is the only debugging exception to the 'argv not passing content' rule. `--agent` is supplementary (initial review decision 11 only provided a run implementation, probe was omitted); `--thought-level` / `--model` behave the same as in run (if ineffective, a downgraded error line is printed without blocking); `--decline-mode-switch` behaves the same as in run with the same default (mode switch approvals are automatically rejected, default is enabled).
### providers

```bash
baton providers list
```

Internal troubleshooting: Check the status of the built-in catalog and local installation. The current built-in entries are opencode / traex / zcode / kimi / cursor / codex / pi. traex is accessed through the native `traex acp serve`, and Pi is accessed through its native RPC mode.
### doctor

```bash
baton doctor
```

Internal troubleshooting: self-check server accessibility / installation status / log directory writability.
### metadata (capability detection)
```bash
baton metadata                     # Full mode: traverse all catalog entries (exit code always 0)
baton metadata opencode            # Single provider mode (exit code reflects this collection: 0 / 2 / 4)
baton metadata opencode --workdir . --json
baton metadata pi --workdir . --json
```
Read-only detection of a provider's supported **models / agents / skills / commands / thought_levels** five types of capabilities:
- Default output is in a human-readable format (sectioned layout); `--json` outputs a stable contract for server/program consumption.
- `--workdir` collects capability views under this directory (project-level configuration overlay); defaults to a neutral directory (`$BATON_HOME/baton/metadata-sandbox/`), loading only global configurations.
- Dual-channel collection: ACP main channel, opencode dedicated supplementary channel (serve --stdio temporary instance), authoritative by category, unionly complemented, source annotated; if the supplementary channel fails, it automatically downgrades to a warning.
- `thought_levels` describes the default model through each provider's main collection channel. Model-specific values are available in `models[].variants` when the provider can report them.
- Output does not include large objects such as model vendor keys, SKILL.md content, or agent permission matrices.
- Field contracts, exit code matrix, and timeout parameters are detailed in the [metadata protocol](docs/metadata.md).

Pi must be installed separately and configured with a working model credential. Select a Pi model with its exact `provider/id` metadata value and optionally select one of that model's `variants` with `--thought-level`:

```sh
baton run --provider pi --session cs_t1 --workdir . --model kimi-coding/k3 --thought-level high
```

Baton uses the installed Pi launcher. It does not install Pi, manage Pi credentials, or update Pi.
### sync (extended configuration synchronization)
```bash
baton sync --manifest staging/manifest.json [--provider opencode]... [--dry-run] [--json] [--home <dir>]
```

- Read the manifest generated by podium and write MCP / AGENTS.md / skills into each provider's native configuration file according to the layout table; **do not connect to the server or spawn any agents**, purely local file operations;
- Three writing methods: full file rewrite (AGENTS.md), key-level merge (MCP sections in each provider's config file, other keys remain unchanged), directory alignment (`~/.agents/skills`, etc., nothing outside the manifest is touched);
- Automatically back up `<name>.conductor-bak` before each modification/deletion; writes are all atomic replacements;
- Exit codes: 0 all successful / 2 manifest missing or invalid / 4 target write failed;
- See `docs/provisioning.md` for details.

## Document
- [Architecture Description](docs/architecture.md)
- [Reporting Protocol v1](docs/report-protocol-v1.md)
- [Provider Catalog Reference](docs/providers.md)
- [Metadata Protocol](docs/metadata.md)
- [Extended Configuration Synchronization (Layout Table and Manifest Contract)](docs/provisioning.md)
