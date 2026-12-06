# baton Architecture (Finalized)
> Status: **P6 final draft, metadata extension (M1–M5 already implemented)**. This article is the implemented version of Chapters 2–4 of the "baton framework design" v4.5; implementation deviations have been updated item by item in §5. Protocol details can be found in [report-protocol-v1.md](report-protocol-v1.md) (the sole authoritative specification, now frozen); metadata capability detection contract can be found in [metadata.md](metadata.md).
## 1. Positioning and Core Model
baton is the **agent wrapper** of the conductor: it connects various agents (each agent is a type of provider, preferably using the ACP protocol), normalizes the different inputs and outputs into a unified event stream, and reports it to the local server.
- Users only interact with Server / Web UI / mobile and never use Baton directly (no interface, everything is simplified);
- **All providers' external behavior must be consistent**: inputs with the same business meaning must receive events of the same structure,
  Commands and processing results. The providers listed in the problem report are only examples of discovered issues; Repairs and testing must be checked
  All providers with the same capabilities sharing this processing cannot only modify one example. Provider native protocol
  If there are differences, they remain only in the access code, and the conversion rules are clearly written in the protocol documentation;
- **turn is a server object**: a prompt input to the agent returns the event; turn id does not issue baton
  (turn = baton process = WS connection);
- **One independent baton process per turn**; after completing that turn, the process exits without resident processes;
- **baton zero storage**: Official mode does not affect any local state (logs and debug caches are explicit exceptions,
  Return to '~/.conductor/baton/'); Server-side binding across turn contexts
  Maintain the persistence of the agent's own session;
- Change provider = change binding key = natural miss → new session; Switch back to old provider → old binding
  Hit → continues its context. The binding key starts from C2 as '(chat_session_id, provider,
  conversation)' Triple (conversation slot, optional parameter for '--conversation'; By default, main uses an existing one
  Freeze path, behavior unchanged) — different slots within the same provider are independently connected (orchestrating each step of the scenario).
  a slot, see protocol v1 §4).
By default, the agent steps in the orchestration template still use the step ID as the dialogue slot. When `conversation_scope: item` is set, Podium combines the original turn, step ID, `for_each` step ID, and current index to generate a slot name that complies with the 32-character limit and passes it to Baton via the existing `--conversation` parameter. Rework within the same item uses the same slot; the next item uses a new slot. Baton’s binding keys and storage structure remain unchanged.
**Subtemplate Invocation and Historical Selection (2026-11-17)**: The execution records and outputs of internal steps still use the namespace step IDs, such as `work#1#coding`. Podium separately stores the `conversation: new/reuse` selection for transitions: by default, it reuses the most recent history of each internal step at that call position, and 'New' creates a new set of history. Internal transitions can also independently rebuild the history of a specific step. Exception continuation restores the saved selection without rebuilding it again. Podium generates slot names that comply with the 32-character limit and passes them to baton via the existing `--conversation` parameter; the binding keys and storage structure of baton remain unchanged.
**Multiple Provider Candidates (2026-11-14)**: The agent steps in the orchestration template can declare a `providers` candidate list. Podium will sequentially switch to the next provider to respawn if the first one fails. The binding for each provider remains independent—as in, switching candidate providers means changing the binding key, and the new provider starts a new session; the native session identifiers of the two providers are not carried over. Podium handles task continuation: the prompt for the next attempt includes an English continuation note (previous provider / job ID / reason for failure and current session / turn / step), referencing it to continue the original goal after checking the status through Podium's read-only query interface (turn details, job details, messages, tool snapshots, event order) and the working directory. Baton transparently passes through this note; the reporting protocol does not add commands, and the exit code reconciliation matrix remains unchanged (switching or not is determined by the server according to the semantics in this section, and baton has no awareness).
## 2. Module Division (Actual Code Tree)
```
baton/src/baton/
├── __main__.py            # PyInstaller packaging entry
├── cli.py                 # six commands: run / probe / providers / doctor / metadata / sync
├── app.py                 # startup sequence orchestration (run / probe / doctor / providers / metadata / sync)
├── provision.py           # extension configuration synchronization: layout table (three parties × four dimensions)  MCP format translator  write engine (docs/provisioning.md)
├── catalog.py             # access gateway: built-in catalog   installation verification   local override   metadata_collectors declaration   mechanism fields default_mode / auth_probe / auth_method / metadata_acp_args
├── config.py              # parameters > environment variables (BATON_SERVER_URL) > local override (~/.config/baton/baton.toml)
├── debugcache.py          # local binding cache for probe (~/.conductor/baton/debug/)
├── events.py              # authoritative definition of event model (envelope   ULID   enumeration)
├── logging_setup.py       # rotating logs (5MiB × 3, ~/.conductor/baton/logs/)
├── output_mode.py         # message mode aggregation (§2.8 Same Source Specification)
├── turn.py                # single turn state machine   parent process death detection   SIGTERM entry
├── protocol/              # Shared data rules; no provider initialization
│   └── prompt.py          # Prompt write validation and text rendering
├── metadata/              # Capability detection (baton metadata, read-only, zero storage; contract see docs/metadata.md)
│   ├── model.py           # Data model and JSON serialization authoritative definition; normalization/truncation common implementation
│   ├── collector.py       # MetadataCollector protocol; route according to catalog declarations; channel error types
│   ├── acp_collector.py   # ACP main channel (reuses protocol layer three-piece set, bypass Provider/Session; declarative authenticate injection)
│   ├── opencode_server.py # opencode supplementary channel (temporary serve instance; HTTP API)
│   ├── zcode_rpc.py       # zcode main channel (spawn app-server, create response settings snapshot)
│   ├── zcode_fs.py        # zcode supplementary channel (skills/commands disk discovery, models use shared layer; frontmatter parsing uses common layer)
│   ├── kimi_fs.py         # kimi supplementary channel (skills disk discovery: user-level dual directories; enable plugins)
│   ├── cursor_fs.py       # cursor supplementary channel (skills disk discovery: built-in CLI skills directory)
│   ├── pi_rpc.py          # Pi native RPC models, skills, commands, and thinking levels
│   ├── skill_md.py        # SKILL.md frontmatter parsing (including block scalars) and common implementation for skill directory scanning (shared by kimi-fs / zcode-fs / cursor-fs)
│   ├── merge.py           # Pure functions for multi-channel synthesis rules (category authority, union completion, source annotation)
│   └── render.py          # Human-readable / JSON dual-format rendering
├── upstream/
│   ├── ws.py              # WS channel: attach / command dispatch / reconnection (retransmit with minimal overlap according to confirmed position)
│   ├── http.py            # Binding query / write-back (short backoff retries)
│   └── buffer.py          # Temporary storage for unconfirmed events (release upon write confirmation; limit 10000, discard if exceeded)
└── providers/
    ├── base.py            # Provider / AgentSession protocol: kill_child_sync, build_turn_usage
    ├── registry.py        # mode → Provider routing (acp | exec | zcode | cursor), mode-aware installation detection
    ├── kimi_login.py      # Offline detection of kimi login state (auth_probe dispatch implementation)
    ├── cursor_login.py    # Offline detection of cursor login state (existence of macOS Keychain entry, without reading credentials)
    ├── kimi_telemetry.py  # Supplementary local telemetry for kimi: wire.jsonl offset snapshots and incremental accumulation of usage.record (providers.md 'Supplementary Local Telemetry')
├── process_io.py      # Shared stderr line consumption for cursor and exec
├── human_request.py   # Human request: normalization / decision processing / response translation (protocol §7.1)
├── acp/
│   ├── transport.py   # Subprocess stdio line framing (PDEATHSIG registration, bad lines do not crash, optional env injection)
│   ├── rpc.py         # JSON-RPC Future association / reverse request response (human request pending etc. decision commands)
│   ├── handshake.py   # Initialize capability detection / recovery strategy selection by priority
│   ├── session.py     # Resume / load (swallow replay) / new / prompt / cancel   human request reporting
│   ├── normalizer.py  # Normalization core (messageId / block_index / tool lifecycle)
│   ├── toolmap.py     # General mapping table   shell command semantic analysis (action / targets)
│   └── patches/       # Compatibility patches (opencode / kimi)  registry
├── zcode/             # zcode app-server private dialect (no ACP support; see providers.md)
│   ├── resolve.py     # Startup link resolution (entry / node candidates / provider table environment variables)
│   ├── account.py     # Account snapshot push   runtime credential response   encrypted credential library reading
│   ├── disk_models.py # Disk model list and tier vocabulary (users can configure third-party providers in two layers; session and metadata share sources)
    │   ├── modes.py       # Execution mode vocabulary (plan/build/edit/guarded/yolo)
    │   ├── project_token.py # Exchange OAuth login state for project token (urllib synchronous; in-process cache)
    │   ├── events.py      # zcode session/event → ACP form update translation layer, background task queue
    │   └── session.py     # create / resume / subscribe / setModel tier ladder / send, manual request reporting
    ├── cursor/            # cursor print stream-json private dialect (see providers.md 'cursor provider')
    │   ├── events.py      # stream-json events → ACP form update translation layer (including usage five-category)
    │   └── session.py     # print process hosting (stdin prompt / --resume / cancel kill process)
    ├── pi/                # Pi native JSONL RPC dialect
    │   ├── rpc.py         # command correlation and independent session-event delivery
    │   ├── session.py     # exact-file resume, settings, settlement, cancellation, and dialogs
    │   ├── events.py      # text, reasoning, tool, title, retry, compaction, and usage conversion
    │   ├── prompt.py      # accepted block rendering and confirmed skill expansion
    │   └── human_request.py # extension dialog normalization and answer encoding
    └── exec_mode/
        ├── runner.py      # Stateless exception protection (subprocess, timeout, exit code mapping)
        └── parsers.py     # plain / jsonl
Responsibility boundaries: `catalog` access control; `app` orchestration; `upstream/*` only handles communication with the server; `acp/transport   rpc` is purely the protocol layer; `normalizer   patches` is the normalization layer; `events` is the sole definition of models; `turn.py` handles the state machine and process liveness.
### 2.1 Shared Logic and Provider Boundaries
`protocol.prompt` only relies on standard Python types. The write entry points for Podium and probe call the prompt validation within it; run only checks the command identity, status, and required fields, without repeating block type rules. Cursor and exec use prompt_text for plain text input, preserving the original text and resource URI.
`metadata.model.parse_named_commands` handles the common name/description format for opencode HTTP commands and zcode slashCommands; the parsing of requests and other fields for different collection protocols still remains in their respective collectors. `providers.process_io.drain_stderr_lines` handles the common reading, decoding, and canceling behavior of stderr, while each call site still decides which lines of errors to capture in reports.
Codex and zcode call `HumanRequestGate.await_decision` to handle registration, waiting, cleanup, and the branching of answer/decline/terminate/closed; the actual response format is determined by each provider's translator. ACP has an independent response and continuation process, which is retained. The construction, start, and close of the provider are their respective lifecycle interfaces, and brief initialization, binary parsing calls, and RPC closure operations are retained to avoid introducing inheritance structures that only serve the same statements.
## 3. Core Process (Implemented)
### 3.1 run full lifecycle (main link)
```
spawn (server by turn) → self-check (2) → WS attach (rejected 3) → binding GET
→ [hit] resume / load (swallow replay)  [miss] new PUT write-back
→ session_started upstream → server sends prompt command → turn_started
→ chunk / tool_call / plan ... (streaming, single output sequence)
→ turn_finished → graceful WS close → exit (0 / 4)
```
### 3.1b Manual Request-Response (Agent Initiates a Request Requiring Human Response)
```
agents reverse request (session/request_permission / interaction/requestUserInput / interaction/requestPermission)
→ baton suspend (no response to agent)  uplink human_request event
→ server issues human_request_resolve command
→ action=answer: translate options and additional instructions into the provider's response format, agent continues execution
→ action=terminate: respond with dedicated error code -32001, agent wraps up
```
Any method not declared by the provider will return 'Method not found' (-32601), behavior consistent with the pre-implementation. Details can be found in the protocol document `report-protocol-v1.md` §7.1.
### 3.2 Write Acknowledgment and Disconnection Reconnection
Events are first temporarily stored (only unconfirmed frames are kept) → after the server persists a batch of events, it sends an `ack` command (carrying the maximum `event_id` that has been persisted; if a message closing boundary appears within the batch, it is confirmed immediately; if there is no closing boundary for a long time, throttle according to a minimum interval of 1s) → baton releases the corresponding temporary frame upon receipt; when the connection is healthy, the temporary storage is always very small, and long turns will not reach the limit. If sending fails, it triggers reconnection (exponential backoff 1s/multiplying/up to 60s with jitter) → upon successful reconnection, reattach (same `baton_instance`) → release already confirmed frames according to the `last_event_id` from attach_ack, **only resend missing gaps (before new events)** → server deduplicates based on `event_id`. If the old server does not carry confirmation positions, the overall resend is triggered. If temporary storage exceeds the upper limit (true exception where the server has not confirmed for a long time) → try to report `buffer_overflow` and synthesize cleanup → exit code 4.
If the connection is broken, proactively reconnect without waiting for the next send — this is necessary in scenarios with pending human requests: the agent is waiting for a response, and at this time baton has no new events to send.
### 3.3 Cancel / Crash / Recovery
- **Cancel** (cancel_turn command or SIGTERM) → `session/cancel` → `turn_finished(cancelled)` → graceful shutdown → exit code 0;
- **Agent crash** → error synthesizes `turn_finished(error)` → exit code 4; binding retained;
- **Baton killed** → server marks turn as incomplete according to exit code → reassign new turn (binding hits auto-resume);
- **Server death** → parent process death detection (prctl best effort, poll getppid) → synchronously terminate agent → baton exit code 4, no orphans (PDEATHSIG kernel fallback).
### 3.4 Metadata Collection (Capability Detection, Read-Only, No Storage)
Distribute to collection channels according to the `metadata_collectors` declaration in the catalog entry (the first one is the main channel),
and synthesize according to 'category authority, union completion, source annotation'. There are two types of access:
- **opencode dual-channel**: The ACP main channel spawn `opencode acp` → initialize (agentInfo) → session/new (`available_commands_update` notification arrives before the response, collected independently; configOptions → models / primary agents / thought_levels, currentValue defaults to preset values); supplementary channel spawn temporary `opencode serve --stdio --port 0` (random password injected via environment variable). Kimi's command notifications arrive after the session/new response, the main channel has a 1.5-second wait window (see providers.md practical records); → first line URL → Basic auth pulls four endpoints (models polled until non-empty; agents / skills / commands). Models / commands are based on ACP, subagents and skills only come from the supplementary channel, thought_levels only trust the main channel when it's non-empty, hidden agents are removed; if the main channel model entry variants are empty, they are supplemented at the field level by entries with the same ID from the supplementary channel.
- **zcode dual-channel**: The main channel zcode-rpc spawns app-server → push account snapshot (provider/updateAccountConfig, sharing the push helper in the account module with the run path) → session/create, parsing settings (models / tiers / mode vocabulary / slashCommands); model list is authoritative only from the main channel, empty and warns truthfully if the push is ineffective. Supplementary channel zcode-fs is purely disk-discovery: skills are scanned in four layers (user-level / shared agents directory / latest enabled plugin version / project-level), commands are projected from skills with `$` prefix, models are the union of two disk layers.
- **Pi single channel**: `pi-rpc` starts the resolved launcher with `--mode rpc --approve --no-session`, reads state, models, commands, and model-specific thinking levels, then restores the initial model and level before closing. Runtime uses the same command correlation but keeps the process for the turn. It waits for `agent_settled`, because `agent_end` can precede automatic retry or compaction recovery. Pi records are converted inside Baton; consumers receive only the existing protocol version 1 events.
(config.json / provider_config.json, both are third-party providers configured by the user);
Built-in static package directories are not included in the list (Issue #38).
scope has two perspectives: by default, it uses the neutral directory (only loading global configuration), `--workdir` overlays the project; spawn cwd and protocol location are always consistent. Exit codes: single provider 0/2/4, all always 0. Contract and timeout parameters are detailed in [metadata.md](metadata.md).
## 4. Configuration and Deployment Forms
- Startup parameters only pass short fields like id (`--provider` / `--session` / `--workdir` / `--server-url` / `--agent` (optional, mode-type entry id, omitted = provider default) / `--thought-level` (optional, values = metadata `thought_levels`; omitted = no adjustment; if ineffective, downgrade to report error event, does not block turn) / `--model` (optional, Issue #21, values = metadata `models` entry id in the form `provider_id/model_id`; omitted = provider's own default behavior; ACP channel issues via configOptions category=model in set_config_option, zcode channel via session/setModel downgrade ladder injection, codex channel restores to native bare name before issuing (only recognizes bare name, Issue #179), exec mode always downgrades and leaves trace; if ineffective, downgrade to report model_apply_failed error event, does not block turn) / `--conversation` (optional, C2 addition: conversation slot, binding read/write addressed by slot — main follows existing frozen path, other slots follow slot form; default not passed = main slot, behavior identical to previous version; duplicate values / illegal values rejected at parameter parsing stage) / `--first-token-timeout` (optional, Issue #278, positive seconds: if no provider activity occurs within this many seconds after sending the prompt, end with agent_no_response error; default not passed = not enabled) / `--event-gap-timeout` (optional, Issue #278, positive seconds: maximum interval between consecutive activities after the first, exceeding it ends with agent_no_response error; default not passed = not enabled; two timers
All are distributed by the server (podium) based on the provider candidate scenario in the step; baton only executes;
  Manual request suspension timer pause during the pending period, and resume as soon as delivery is decided)/
  '--new-session' (optional, Issue #289, true/false pattern: skip binding query, persistent press.)
  miss opens the session—the provider takes their own new path (codex, i.e., thread/start), new
  native session id is written back and overwritten by the existing path resumed=="new". For podium in Used as a backup after startup failure (task never executed); Default false, normal operation resumes
  Saved session)), prompt content is issued via WS command;
- sync command parameter (extended configuration synchronization, docs/provisioning.md §3): '--manifest' (required,
  podium generated synchronous material) '--provider' (can be used multiple times, scope limited) '--dry-run' (calculates
  Action does not write to the disk) '--json' (machine-readable result) '--home'('~' expands the benchmark, tests, and isolates
  use). Location instructions: **Do not connect to the server, do not spawn any agent**, purely local file operations; Exit code
  0 All successes / 2 manifest does not exist or is illegal / 4 Target write failed;
- Align probe command parameters with run ('--agent' is a supplement: the original review decision 11 only allowed run implementation,
  probe omitted; '--thought-level' / '--model' synchronous support, error semantics exactly the same as run);
- Local override ('~/.config/baton/baton.toml'): Only command / append override is allowed
  extra_args / Set output_mode, cannot add providers outside the catalog;
- Delivery form: PyInstaller onedir application directory (`dist/baton/`, executable `dist/baton/baton`), spawned by the server per turn;
- Logs: `~/.conductor/baton/logs/baton.log` (5MiB × 3 rotations);
- Environment variables: `BATON_SERVER_URL` (server address), `BATON_AUTH_TOKEN` (optional, spawn-injected turn-level transport layer authentication token, protocol v1 'Transport Layer Authentication' section), `BATON_HOME` (local data root, default `~/.conductor`, used for testing and multi-environment isolation; the neutral probe directory for metadata `baton/metadata-sandbox/` also falls under this root, see §3.4).
## 5. Implementation Deviation Backwrite (Differences from the design document, all have been confirmed and accepted)
| # | Deviation | Description |
| --- | --- | --- |
| 1 | WS endpoint path `/ws/baton` | Path naming undecided; frozen to formal contract at P6 (Protocol §1) |
| 2 | binding PUT linear form | body `{"agent_session_id": ...}`, implemented according to §2.3 of the contract |
| 3 | Patch first-layer wiring timing | P1 review fix (dc30d27) completed normalizer wiring, P2 patched catalog compat_patch three-state match (originally planned at P3), including tests |
| 4 | Targets lifecycle refinement | Recalculated with new full rawInput snapshot (never rolled back) — stream rawInput tested in practice by opencode, design backwritten in v4.5 |
| 5 | `session_started` generated by app | Design assigned to startup sequence, implementation matches design; probe does not emit this event (prints equivalent info) |
| 6 | `mock server` is single-port aiohttp | Test infrastructure, implements server-side three prerequisites for reconciliation modeling |
| 7 | Environment variables `BATON_HOME` / `BATON_CONFIG` not included in CONFIG | Local data root can be moved (multi-environment isolation); local override file path fixed |
| 8 | PDEATHSIG double protection | Registered when agent subprocess spawns (kernel-level fallback); parent death callback synchronously kills child (user space), introduced in P5 review fix |
| 9 | plan / usage / notice events advance | plan landed normalized at P1 (1:1 pass-through); usage/notice landed at P2 |
