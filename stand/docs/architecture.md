# Stand Architecture Description
This document explains Conductor.app's process model, managed state machine, environment assembly, polling and API mapping, exit cleanup, console URL rules, and settings persistence. See [../README.md](../README.md) for user-facing instructions.
## Process Model
There are only two channels between stand and podium: **parent-child process relationship** (environment injection, signals, process monitoring) and **HTTP API** (status and statistics). There is no private protocol, and podium is unaware of the existence of stand.
```mermaid
flowchart TB
    subgraph macOS["macOS (after DMG installation)"]
        Login["Boot login"] -->|SMAppService login item| APP["Conductor.app (stand, Swift)<br/>Resident in menu bar · LSUIElement"]
        APP -->|"1$SHELL -il -c printenv<br/>Parse login environment"| ENV["Login environment<br/>(PATH / API Key, etc.)"]
        ENV -->|"2Inject environment variables<br/>PODIUM_HOST/PORT/credentials/BATON_EXEC"| PODIUM["podium subprocess<br/>(embedded onedir inside .app)"]
        PODIUM -->|"spawn per turn"| BATON["baton subprocess"]
        BATON --> AGENT["agent command-line program<br/>(PATH from login environment)"]
        APP -->|"3HTTP polling<br/>health 5s / sessions 15s / stats 30s"| PODIUM
        APP -->|Open browser| WEB["Web console<br/>/web/#/session/&lt;sid&gt;"]
        APP -->|System notification| USER(["User"])
    end
```
Division of labor within the app (`Sources/Stand` is the interface layer, `Sources/StandKit` is the core logic layer):
| Component | Responsibility |
| --- | --- |
| `StandApp` / `AppDelegate` | Program entry, MenuBarExtra ('.menu' style, native system dropdown menu), one-time registration login entry for first startup, single-instance lock access, signal processor installation |
| `Supervisor` | Podium subprocess hosting: start, stop, auto-restart during crashes, health polling, port identity determination, observe mode only |
| `ShellEnv` | Log in to shell environment to resolve |
| `PodiumEnvironment` | Assemble subprocess environment variables, adding Stand's managed values to the login environment |
| `PodiumClient` | HTTP client for health, sessions, and statistics requests and responses, including `tokens_7d` |
| `StatusPoller` | Scheduled polling of menu statistics rows (sessions 15 seconds, stats 30 seconds) |
| `SettingsStore` / `SettingsValidation` | stand.json Read and write (0600, atomic replacement) and field validation |
| `RestartPolicy` | Crash restart interval policy (1 → 2 → 5 → 10 seconds) |
| `SingleInstanceLock` | Exclusive file lock |, stand.lock in the data directory
| `HealthProber` | '/api/health' port probe (podium / foreign process / idle tristate determination) |
| `Notifier` | System notifications (authorization request, waiting for manual input, crash and restart, self-initiated registration failure) |
| `Views/*` / `SettingsWindowController` | Menu content view and standalone settings window |
## Supervisor State Machine
State Definition (`SupervisorState`):
| Status | Meaning |
| --- | --- |
| `stopped` | Not hosted (not started, stopped, or idle after an error) |
| `starting` | Starting (checking port / parsing environment / launching subprocess) |
| `running(version, pid)` | Hosted and running; version number and others are available only after first health poll response |
| `restartPending(attempt, delay)` | Waiting to automatically restart after a crash, with the crash count and waiting time |
| `observing(version)` | An external podium is already running on the port: observing only, no hosting operations |
| `error(description)` | Unable to host (e.g., port occupied by another process), with description text |
State transitions (all occur on the Supervisor's serial queue, with the UI mirroring published by the main thread):
```
                 ┌────────────┐  Port Free   ┌──────────┐
   start() ───▶ │  starting  │ ─────────▶ │ running  │ ──▶ Health check every 5 seconds
                 └─────┬──────┘            └────┬─────┘      3 consecutive failures
                       │ Port is podium        │ Process unexpectedly exits │ (after grace period)
                       ▼                        ▼                 ▼
                 ┌──────────┐            ┌──────────────┐   Hang: SIGTERM
                 │observing │            │restartPending│ ──▶ SIGKILL after 10 seconds
                 └────┬─────┘            └──────┬───────┘        │ Follow crash path
                      │ Reevaluate on config change │ Wait for time / preempted by new config
                      ▼                        ▼
   Port occupied ──▶ ┌──────────┐            ┌──────────┐
   (never interfere │  error   │            │ starting │ ...
    with external   └────┬─────┘            └──────────┘
    processes)          │ Port free after config change
                      ▼
stopped ──▶ start() back to starting
```
Key points:
- **Port identity determination takes precedence over all startup actions**: Probe `/api/health`; if a podium-feature response is detected (version/protocol fields) → observe only; if the port is occupied but not podium → error state, prompt to change port, never interfere with external processes; if idle → normal startup. The judgment principle is the same as in install.sh;
- **stop() cancels queued automatic restarts** (waiting tasks in restartPending are withdrawn, backoff count reset);
- **Reassessment after configuration changes** (`reassessAfterSettingsChange`) only applies to observe-only/error states: Re-probe the port based on the new host/port — if still an external instance, continue to observe-only; if still occupied, update the prompt; if idle, return to stopped and wait for user manual "start." Saving configuration does not equal starting the service.
## Environment Assembly Sequence
Re-parse once every time podium **is started** (or restarted) to ensure that you get the latest environment. Two-layer assembly:
**Layer 1: Login Environment (`ShellEnv.resolve`)**
1. Take `$SHELL` (default `/bin/zsh`) and execute `$SHELL -il -c '/usr/bin/printenv'`, with a 5-second timeout;
2. Parse the output line by line, splitting each line into key and value at the **first `=`**; discard lines without `=` (multi-line environment variable values are not supported and are a known limitation);
3. **Skip shell-private variables** (these reflect the temporary shell used for this parsing, not the user environment, and injecting them as-is would pollute subprocess semantics): `SHLVL`, `PWD`, `OLDPWD`, `_`;
4. If parsing fails or times out → fall back to the application's own environment and patch PATH with the static default `/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin`.
**Layer 2: stand management variables (`PodiumEnvironment.make` override)**
| Variable | Value |
| --- | --- |
| `PODIUM_HOST` / `PODIUM_PORT` | host / port from stand.json |
| `PODIUM_AUTH_USER` / `PODIUM_AUTH_PASSWORD` / `PODIUM_API_TOKEN` | Credentials from stand.json; **if not configured, they are not only not injected but also removed from the base environment if any residual variables with the same name exist**, to avoid using old values |
| `PODIUM_BATON_EXEC` | Absolute path `<app>/Contents/Resources/baton/baton`, avoiding PATH lookup ambiguities |
| `PODIUM_WEBROOT` | Absolute path `<app>/Contents/Resources/musical` (injected from M-4 onward). The order podium uses to derive webroot is "explicit configuration > `$PODIUM_HOME/share/web` > sys.path detection", with explicit configuration having the highest priority—the old `share/web` left in the data directory is always bypassed, and the web console always equals the embedded musical in the app. Variables with the same name left in the base environment are also overridden here |
Child process specification: argv contains only `podium serve` (all parameters are passed via environment variables, credentials are not included in the command line); cwd = `~/.conductor/podium` (create it if it doesn't exist, contents are initialized by podium itself).
**Integrity Guard (M-4)**: Verify the existence of `Resources/musical/index.html` before launching the child process (along with the podium/baton executables). If missing, enter an error state `app bundle incomplete (missing musical)` and do not launch the child process — musical is the only source for the web console. Its absence indicates a packaging error, and it must fail loudly, never silently falling back to another web root.
## Build Pipeline (build-app.sh Full Chain Orchestration)
`stand/scripts/build-app.sh` is a command that produces a .app / DMG from the source code (the macOS branch of make-release.sh calls it directly, without needing any pre-built artifacts):
```mermaid
flowchart LR
    S1["1 baton<br/>uv run pyinstaller baton.spec<br/>→ dist/baton"] --> S4
    S2["2 podium<br/>uv run pyinstaller podium.spec<br/>(explicitly remove PODIUM_WEBROOT)<br/>→ dist/podium"] --> S4
    S3["3 musical<br/>npm ci   npm run build<br/>→ musical/src/conductor/musical"] --> S4
    S4["4 Assemble Conductor.app<br/>Swift release   Resources trio<br/>podium / baton / musical   .musical-version"] --> S5["5 Sign/Notarize/Package<br/>→ hdiutil to make DMG<br/>→ Sign DMG → Notarize and package"]
```
- Each stage can be skipped by reusing ready-made products with '--podium-dir' / '--baton-dir' / '--musical-dir'
  (Only Swift reassembles in seconds); Default full-chain construction, products are always fresh;
- **Duplicates are hard constraints**:p Remove 'PODIUM_WEBROOT' when building odium; embedding is not allowed in onedir
  `conductor/musical`; Verify 'Resources/podium/_internal/conductor/musical' during assembly
  If it doesn't exist, an error is rejected if hit;
- Pre-checks: 'uv', 'node' (20.19 or 22.12, required by Vite 7, only when building musical on site).
  Xcode command-line tools, missing times to clearly indicate errors;
- Version number: Unified version scheme (see root directory 'VERSION.md') — four packages share the root package
  '__version__' in 'src/conductor/__init__.py' (cognate with make-release.sh),
  '.musical-version' writes the same version to 'Resources/musical/'.
## Polling Cycle Table
| Polling | Cycle | Timeout | Purpose |
| --- | --- | --- | --- |
| `/api/health` (Supervisor health poll) | 5 seconds | 2-second probe request | Runtime monitoring: after three consecutive failures, if the child process is still running and the 15-second startup grace period has elapsed, treat it as unresponsive and terminate it with SIGTERM, followed by SIGKILL after 10 seconds |
| `/api/sessions?limit=1000` (StatusPoller) | 15 seconds | 5-second request | Retrieve active turn details for manual-input notifications and read each turn's `wait_kind` |
| `/api/stats`(StatusPoller) | 30 seconds | Request 5 seconds | Menu statistics line (Turns / Tokens in 7 days) "Wait for manual input" trigger (sessions.waiting changes from 0 to greater than 0 to send system notification) |
Crash restart interval (`RestartPolicy`): 1 second for the 1st time, 2 seconds for the 2nd time, 5 seconds for the 3rd time, and 10 seconds thereafter; if it runs stably for 60 seconds, the count is reset, and the next crash will restart from 1 second.
Each time the menu body is opened, it is re-evaluated and rebuilt by the system according to the latest state of the SwiftUI view (the native behavior of the `.menu` style), so no "refresh on open" mechanism is needed — the onAppear/window visibility notifications introduced by UI-2 for window panels to provide fallback refresh have been removed along with the panel.
## Correspondence with the podium API
podium has zero modifications, stand only uses existing interfaces (authoritative definition see `podium/docs/api.md`):
| Stand Purpose | Endpoint | Description |
| --- | --- | --- |
| Port identity check, running status, version number | `GET /api/health` | No authentication required (api.md §3), returns version / protocol / baton_version; responding with podium characteristics determines whether it is "own or external podium" |
| Pending details awaiting human notification | `GET /api/sessions?limit=1000` | Retrieve sessions from the list where `active_turn != null` (limit set to maximum 1000 to avoid missing alerts), check each turn’s details to fill `wait_kind`; clicking notification navigates to `#/session/<sid>` |
| Menu statistics row | `GET /api/stats` | Turns in 7 days (`turns_7d.count`) and Tokens in 7 days (`tokens_7d.total`, fixed 7-day window; if available=false or not retrievable, display “—”) |
| "Waiting for human input" notification | `sessions.waiting` from `GET /api/stats` | Trigger system notification when 0 → greater than 0 |
| Confirm saved in-progress tasks | `sessions.active` from `GET /api/stats` | When hosting running tasks and saving restart-effective fields, show interruption confirmation if greater than 0 |
| Open Web console | Access `/web/` directly in browser | Static resources do not require authentication; authentication for data requests is detailed in the table below |
## Exit Cleanup Chains and Signal Handling
There is only one cleanup chain, and the trigger source is shared:
```mermaid
flowchart LR
    A1["Menu 'Quit Conductor'/ Cmd Q"] --> CLEAN
    A2["signal SIGTERM"] --> CLEAN
    A3["signal SIGINT"] --> CLEAN
    CLEAN["Unified cleanup chain<br/>1 Send SIGTERM to podium<br/>2 Wait up to 10 seconds, if still running then SIGKILL<br/>3 Release stand.lock (last)<br/>4 Exit application"]
```
- stand installs its own SIGTERM / SIGINT signal handlers: When an external signal arrives, one cannot assume the main thread can still run the AppKit event loop normally. The handler executes the same cleanup sequence as quitting from the menu;
- Locks are released **last**: Within a maximum 10-second window to stop podium, if a third instance acquires the lock, it will only observe the state—stop cleanly first before allowing the new instance to proceed;
- **Logout / shutdown scenarios**: macOS first follows the AppKit termination process for GUI applications, and after the grace period, sends SIGKILL to any remaining processes, which is not equivalent to "sending each process a SIGTERM that can be handled slowly." When stand receives a termination request within this process, it executes the cleanup sequence, aimed at **shutting down as gracefully as possible**; if cleanup isn’t completed within the grace period, podium is SIGKILLed, and SQLite WAL crash safety ensures data integrity—this is the last line of defense, not a "guarantee of graceful shutdown."
## URL Construction Rules for Opening the Web Console
All three types of credentials must be able to open directly, and it is not allowed for all data requests to return 401 after opening.
| stand.json Credential Status | Opened URL | Behavior |
| --- | --- | --- |
| No credentials | `http://<host>:<port>/web/` | Direct access |
| Basic only | `http://<host>:<port>/web/` | The first `/api/*` request after the page loads receives a 401 `WWW-Authenticate: Basic`, the browser pops up a native password prompt, after entering once subsequent requests to the same origin automatically include it |
| Configured with api_token | `http://<host>:<port>/web/?token=<api_token>` (token before `#`; direct session link is `...?token=<api_token>#/session/<sid>`) | musical startup guide reads this parameter, upgrades the LOCAL server entry to token authentication, and clears the token from the address bar using `replaceState` (musical/README “Startup guided by `?token=`”) |
In observation-only mode, URLs are constructed according to the same rules (the console of external instances can be opened); in an error state (when there is a foreign process on the port), 'Open Web Console' is disabled — if the port is not podium, it cannot be opened even if clicked. In observation-only mode, when the stand.json credentials do not match those of the external instance, the statistics row shows '—' and no error dialog is displayed.
## Set Window Save Semantics
Fields are divided into two layers (`SettingsValidation` inline validation, the only blocking items remaining are ports 1–65535 and Basic username-password pairs; after §3.10 revision, non-loopback hosts no longer require credentials, replaced by the notification line under the Service group — when non-loopback and without credentials, it shows "Will listen on <host> without credentials — everyone on the network can access this podium, including the terminal channel," which disappears once any credential is configured, Apply remains available; when saving, port occupancy is checked and only a warning is given without blocking):
- **Fields that take effect after restart**: host, port, auth_user, auth_password, api_token — changing these alters the injected environment of the podium subprocess and requires a restart to take effect;
- **Fields that take effect immediately**: LLM title settings, `remote_enabled`, `conductor_url`, `auto_start_podium`, and `notify_waiting_human`. When Podium is running, Stand sends it the complete configuration. Podium validates every known field and checks the Site against login and account state before one atomic replacement of `stand.json`, then applies the remote values. Login and registration never rewrite this configuration. If Podium is unavailable, Stand saves non-remote edits locally and preserves absent remote fields from older files.
Click 'Apply' → Validate and save stand.json (keep 0600, atomic replacement) → Split according to current running status:
| Current Status | Behavior When Fields Requiring Restart Are Changed |
| --- | --- |
| Managed Running | First check `/api/stats` `sessions.active`: if greater than 0, prompt confirmation “N active turn(s) will be interrupted. Apply anyway?” (Apply / Cancel); after confirmation, gracefully stop (SIGTERM → up to 10 seconds → SIGKILL) → re-parse login environment → spawn according to new configuration; if canceled, do not restart, configuration is saved and will take effect on next restart |
| Stopped | Only save, do not start automatically (respecting the meaning of `auto_start_podium`) |
| Observe-Only Mode | No managed process, do not restart; recheck port for new host/port, if still an external instance continue observe-only, if port is free can manually “start” |
| Restart Pending (Crash Backoff Interval) | Cancel pending restart, immediately spawn according to new configuration (backoff count restarts) |
| Error State (Port Occupied, etc.) | After writing, recheck port for new host/port, do not start automatically; if new port is still occupied, maintain error state and update prompt — this is exactly the scenario where users are most likely to change the port, after changing it can directly “start” |
When only fields that take effect immediately are modified, skip the full restart chain. After clicking 'Apply', the window will show the results in real-time (e.g., 'Restarted — running' / 'Saved — podium is stopped', all in English, see the 'UI Copy' section in the README). Credentials are only written to stand.json and the subprocess environment: the settings window does not show plaintext, does not write to logs, and does not enter the command line. Startup on boot is neither in the settings window nor in the menu — on first launch, it automatically registers once (see the next section), and afterwards it is only managed in system settings.
## Single Instance, Boot Startup, and Directory Layout
- At startup, apply an exclusive file lock (flock) to `~/.conductor/podium/stand.lock`. If it cannot be obtained, it indicates that an instance is already running—show a system prompt "Conductor is already running." and exit; this also prevents two copies of the .app from launching two podium instances simultaneously. The lock is automatically released when the process exits;
- **Startup at login = one-time registration on first launch** (menu revision §3.3): When stand.json is created for the first time, this startup calls `SMAppService.mainApp.register()`, and the login item automatically appears in "System Settings → General → Login Items"; any subsequent launches do not register again—if the user removes the login item in System Settings, the app respects that choice and does not repeatedly register. Registration failure does not interrupt startup but only sends a system notification (`Could not enable launch at login` / `Add Conductor in System Settings › Login Items`). There is no auto-start toggle or status display within the app;
- The .app contains a PyInstaller onedir product of podium / baton (one product per management, upgrade = replace the .app); the data directory is shared across versions at `~/.conductor/podium` (database, logs, uploads, stand.json, stand.lock), and DMG upgrades do not touch the data.
## Visual Resource Pipeline
There is only one authoritative source for icon assets, used in two places, and hand-drawn new icons are prohibited:
```
musical LogoMark17 component coordinates (exported from designs/conductor-web.pen via Pencil)
  → stand/Resources/logo/conductor-mark.svg   (merged into a single SVG, only convert format, do not change coordinates)
    → scripts/make-icons.sh (uv run --with cairosvg to pull as needed)
      → Sources/Stand/Resources/MenuBarMark.pdf  Menu bar template vector graphic (18pt, pure black)
      → Resources/logo/AppIcon.icns              Application icon (dark background #0E140E, green #4AFF8A)
```
- SVG Merge Instructions: pencil export is not available in this release (pen.dev quota limitation), follow the alternative path in the plan document §4.1 — map the div positioning in LogoMark17.tsx nested with svg (preserveAspectRatio=none) to equivalent path coordinates in a single SVG: apply full affine transformation (scale and translate) for absolute commands, scale only without translation for relative commands; keep stroke thickness (1.2), rounded corners, and opacity (0.12) as-is; translate the 17×17 geometry 1:1 to center it on an 18×18 canvas. Verification: render with the same parameters in Chromium and compare to the real component on the musical dev preview page (`_dev/component/logo-mark-17`), pixel-by-pixel alpha difference = 0;
- Menu bar PDF uses points as the root unit (18pt), generated by cairosvg. Note: cairosvg embeds generation time in PDF, so bytes may not be consistent — this is expected; `make-icons.sh --check` compares PDFs by rendering to BMP with sips, while icns files are compared byte-for-byte;
- AppIcon: on a 1024 base, draw a rounded rectangle background (corner radius 229) and center the silhouette based on the content area (~80% of the canvas); generate 10 PNG sizes and package them into icns with iconutil. Both icns and PDF are committed to the repository, allowing .app to be built without cairosvg.
### Menu Bar Status Icon (MenuBarMark.swift)
A template silhouette   The view overlays six states, the entire image remains pure black   alpha (template),
The light and dark menu bar is automatically inverted by the system, the corner mark does not need to be colored (the colored "attention" meaning is conveyed by the menu state line and system notifications):
| StandStatus | Silhouette Opacity | Top Right Corner Badge | Meaning |
| --- | --- | --- | --- |
| running / observing | Solid | None | Service available (self-hosted running and observing look the same; see menu status line for details) |
| starting | 45% | None | Transitional state |
| stopped | 30% | None | Service unavailable |
| waitingHuman | Solid | Solid dot (about 4pt) | Task waiting for manual input |
| error | 45% | Exclamation mark in circle | Needs attention (e.g., port occupied); reason in menu status line |
Supervisor's `restartPending` (backoff waiting to restart after a crash) is merged into the `starting` display in AppState (also 45% transparent): it expresses 'starting up but not ready yet', synonymous with starting; after the backoff ends and the actual restart occurs, it returns to running. The badge is filled with an evenOdd hollow (exclamation mark punched out), keeping a single-layer template. Composited images are cached by state (`MenuBarMark.cache`), while the badge silhouette is cached separately (`plainCache`, used in the menu header row). Opacity is drawn using NSImage draw's fraction. The mapping between opacity and badge is asserted one by one across six states in `MenuBarMarkTests`.
## Menu Structure (MenuContent.swift, `.menu` system native style)
Clicking on the menu bar icon pops up the system-native dropdown menu (the `.menu` style of `MenuBarExtra`, macOS 13.0, introduced at the same version as window styles, minimum system version remains 13): width, line height, font, highlighting all follow system standards, with no custom layout applied. The items and order are fixed (menu revision §3.1):
```
 Conductor v0.1.0            ← Top line: silhouette logo (template)  Title   Version, disabled state
 ─────────────────────────
 Running — 127.0.0.1:4099    ← Status line (§3.1 status copy table, all in English), disabled state
 Turns in 7 days: 38         ← Stats line 1 (turns_7d.count), disabled state
 Tokens in 7 days: 1.4M      ← Stats line 2 (tokens_7d.total, large number abbreviated k/M), disabled state
 ─────────────────────────
 Open Web Console            ← Running / waiting for human / view-only available, open according to §4.7 rules
 Operator ▸                  ← Submenu: running = Stop   Restart; stopped / error =
                             ←   Start   Restart (disabled); view-only mode submenu does not appear
 ─────────────────────────
 Settings...                   ← Open settings window (window title and form English-localized in M-3)
 Quit Conductor              ← Quit through unified cleanup chain (behavior unchanged)
```
- The header row and status/statistics rows are disabled menu items (greyed out, unclickable, no highlight); statistics that cannot be retrieved (not yet polled / 401 credential mismatch) are displayed as "—";
- The wording in the status row and the derivation of Operator entries are pure functions (`MenuLine.status` / `OperatorEntry.operatorEntries`), six statuses and disable rules are asserted one by one by `MenuContentTests`;
- Functions not listed in the checklist (in-progress task list, auto-start switches, data/log directories) are not displayed; the outlets for real-time information are the menu bar icon badge (waiting for manual action / error) and system notifications (click to go directly to the conversation page);
- Each time the menu is opened, the system rebuilds it according to the latest view state, and the statistics row is updated along with the status within a maximum of 30 seconds (stats polling cycle), so there is no need for a "refresh on open" mechanism.
### Set Window Visual Consistency (SettingsView.swift)
Set the window and menu to share the `Palette` (UI iteration plan §4.5), lightly unified, without rearranging the layout:
- Three block titles (Service / Credential / Action) use caption secondary;
- The main button for 'App' uses accent tint;
- Inline validation error messages use the err color (replacing the system .red);
- Form controls maintain the system default style; all semantics, validation rules, and branching behaviors remain unchanged (§4.13).
Color tokens are centrally defined in `Palette.swift` (NSColor dynamicProvider light and dark mapping), with values consistent with `designs/web/design-tokens.md`, and taking new values is prohibited:
| Token | Light (paper) | Dark (terminal) | Usage |
| --- | --- | --- | --- |
| accent | `#0E7A3D` | `#4AFF8A` | Tint for main 'Apply' button |
| accentSoft | `#DDEEDD` | `#16301F` | (Reserved, currently unused) |
| ok | `#1D8A4C` | `#4AFF8A` | (Reserved, currently unused) |
| warn | `#B06900` | `#FFB84A` | (Reserved, currently unused) |
| err | `#C23A3A` | `#FF5F5F` | Inline validation error description |
