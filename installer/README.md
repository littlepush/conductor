# installer — Podium installation and uninstallation script
> **macOS now uses DMG for installation**: macOS users please download `Conductor-<version>-macos-<arch>.dmg`,
> drag it into Applications to use (see [stand/README.md](../stand/README.md)). The
> `install.sh` / `uninstall.sh` in this directory **are for Linux only** — running them on macOS will explicitly error out and
> prompt you to use the DMG. Linux (tar.gz + install.sh) and Windows (zip + scheduled tasks) workflows remain the same.
This directory contains the script source code for the official installation solution of podium, distributed with the release package (see the repository root `podium.spec` / `baton.spec` and the release package assembly process). The structure after the release package is extracted:
```
conductor-<version>-<platform>-<architecture>/
├── podium/             # PyInstaller onedir application directory (executable at podium/podium; Windows at podium/podium.exe; musical not embedded)
├── baton/              # onedir application directory (executable at baton/baton)
├── musical/            # standalone musical directory (Web interface build output, includes .musical-version version file)
├── install.sh / uninstall.sh    # Linux (for macOS use DMG, see instructions above)
├── install.ps1 / uninstall.ps1 / podium-start.ps1   # Windows
└── README.txt          # README included in the release package (three steps: unzip → install → open interface)
```
The release output of macOS is not this directory, but a DMG image (`Conductor-<version>-macos-<arch>.dmg`, containing Conductor.app and an "Applications" shortcut inside the volume), produced by `stand/scripts/build-app.sh`.
Packaging podium and baton with PyInstaller onedir (directory mode): dependency files are directly distributed with the directory, they are not unpacked to the temporary directory at runtime, `--version` / `-h` returns instantly, and it will not leave `_MEI*` residues in the system temporary directory.
Installation tasks (idempotent, safe to execute repeatedly, can be used as an upgrade method): environment check (port occupation and identity determination) → deploy application directory to `~/.local/lib/conductor` and create a symbolic link in `~/.local/bin` (leave a `.old` before overwriting for rollback) → initialize data directory → copy web assets to `<home>/share/web` → generate credential holder → generate service configuration → register and start user-level service → poll `/api/health` for verification (up to 30 seconds) and output results.
No administrator privileges are needed for the entire installation process: everything is installed in the current user's directory, and the service is a user-level service.
## Release Package Assembly (make-release.sh)
On the build machine (a development machine with uv and Node installed), assemble the release package from the build artifacts:
```
installer/make-release.sh                       # Produces DMG on macOS, tar.gz on Linux
installer/make-release.sh --platform windows    # Cross-builds a Windows zip
```
- macOS: The product is `dist/Conductor-<version>-macos-<arch>.dmg`, produced by
  `stand/scripts/build-app.sh` **from source through the full chain** (baton → podium → musical →
  Swift compilation, .app assembly, signing and notarization, hdiutil disk image creation; must be executed on a macOS build machine,
  DMG architecture always matches the build machine architecture; the build machine requires uv, Node ≥ 20.19, and Xcode command line tools,
  no prebuilt artifacts are needed);
- Inputs (Linux/Windows; macOS full-chain build does not require): `dist/podium/`, `dist/baton/` (onedir application directories for the local platform, missing ones will report an error and prompt for pyinstaller commands), `musical/src/conductor/musical/` (musical build artifacts, missing ones will report an error), and the installation scripts in this directory;
- `--platform windows` uses cross-assembly: the script and musical directory are packaged into a zip on the local machine, Windows binaries need to be built on a Windows machine and placed in `dist/windows/` (the directory can be changed with the environment variable `WINDOWS_DIST_DIR`);
- Version number is taken from the root package `src/conductor/__init__.py` `__version__` (unified versioning scheme, all four packages share one version, see `VERSION.md` in the root directory), the same version is written to `musical/.musical-version`, can be overridden with `--version`;
- Output: `dist/Conductor-<version>-macos-<arch>.dmg` (macOS), `dist/conductor-<version>-linux-<arch>.tar.gz` (Linux) or `.zip` (Windows).
## Three-Platform Service Comparison
| Project | macOS | Linux | Windows |
| --- | --- | --- | --- |
| Service Carrier | Conductor.app hosts subprocesses   SMAppService login item (see [stand/README.md](../stand/README.md)) | systemd user unit | Scheduled Task (triggered at login) |
| Service Name | Login item `org.example.conductor.stand` (Conductor.app, bundle id) | `podium.service` | `ConductorPodium` |
| Configuration File | `~/.conductor/podium/stand.json` (0600, containing credentials) | `~/.config/systemd/user/podium.service`   `<home>/podium.env` (0600, credentials) | Scheduled task definition   `<home>\podium.env` (ACL restricted to current user)   `<home>\podium-start.ps1` (launcher) |
| Startup at Boot | SMAppService login item (toggle in the panel, manageable in system settings) | `WantedBy=default.target` | `/SC ONLOGON` |
| Crash Restart | In-app auto restart (1 → 2 → 5 → 10 seconds gradually increasing) | `Restart=on-failure`, `RestartSec=3` | **Not supported** (see limitations below) |
| Status Check | Menu bar panel | `systemctl --user status podium` | `schtasks /Query /TN ConductorPodium` |
| Stop / Start | Menu bar panel (or quit application) | `systemctl --user stop podium` / `start podium` | `schtasks /End /TN ConductorPodium` / `schtasks /Run /TN ConductorPodium` |
For details on macOS (login environment analysis, port identity determination, observation-only mode, exit cleanup chain, etc.), see [stand/docs/architecture.md](../stand/docs/architecture.md).
## Installation Parameters Table
On Linux, execute `install.sh`, on Windows, execute `install.ps1` (PowerShell parameter names correspond one-to-one with the shell version, `-HomeDir` corresponds to `--home` — in PowerShell, `$Home` is a system read-only variable, so the parameter name cannot be `Home`):
| Parameter (sh) | Parameter (ps1) | Description |
| --- | --- | --- |
| `--home <dir>` | `-HomeDir <dir>` | Data root directory (default `~/.conductor/podium`), writes service configuration |
| `--port <n>` | `-Port <n>` | Service listening port (default 4099), writes service configuration |
| `--auth-user <u>` | `-AuthUser <u>` | Basic authentication username; if omitted, prompts interactively (can be skipped) |
| `--auth-password <p>` | `-AuthPassword <p>` | Basic authentication password; if omitted, prompts interactively (input hidden) |
| `--api-token <t>` | `-ApiToken <t>` | API token; if omitted, prompts interactively (can be skipped) |
| `--append-path` | `-AppendPath` | Automatically appends `~/.local/bin` to shell configuration (used on macOS if PATH does not include this directory; usually not needed on Linux/Windows) |
When running in an interactive terminal without credential parameters, the script will ask questions one by one (all can be skipped by pressing Enter); in non-interactive environments (such as CI), if no credential parameters are provided, it will proceed as if installing without credentials and output a prominent warning at the end.
## Uninstall Parameter Table
| Parameter (sh) | Parameter (ps1) | Description |
| --- | --- | --- |
| `--remove-binaries` | `-RemoveBinaries` | Deletes the symbolic links under `~/.local/bin` and the application directories under `~/.local/lib/conductor` (kept by default) |
| `--purge` | `-Purge` | Deletes the entire data directory (data is kept by default; double confirmation before execution) |
The data directory location for the uninstall script is primarily retrieved by looking up the existing service configuration (custom `--home` installations can also be correctly uninstalled); if it cannot be found, it falls back to the default value.
## Upgrade
After obtaining and extracting the new version release package, simply run the installation script again. The database, logs, and upload directories remain unchanged:
1. The installation script will first detect if an old instance managed by this script is running, stop the old service (if a foreign process occupies the port, it will block and prompt, and will never mistakenly stop a foreign process);
2. Overwrite the application directory under `~/.local/lib/conductor` and rebuild the `~/.local/bin` symbolic links (the old ones will be kept with `.old`, and can be manually reverted);
3. Clear and rebuild `<home>/share/web` and refresh the version marker `.podium-web-version`;
4. Regenerate the service configuration and restart it, outputting a comparison between the new and old versions at the end.
## Certificate Storage and Security
- **Credentials not entered process command line**: The service start command only has
  `--home / --webroot <home>/share/web / --port <n>`. The command line can enumerate all processes on the same machine
  (Windows can verify with 'Get-CimInstance Win32_Process'), but credentials cannot be carried with you;
- Linux: credential written '<home>/podium.env', permission 0600, read from the unit file's 'EnvironmentFile';
- macOS (DMG route, not this directory script): Credential writes '~/.conductor/podium/stand.json', permission
  0600, read by Conductor.app and injected into the Podium subprocess via environment variables (see stand/README);
- Windows: The credential writes '<home>\podium.env' (ACL limited to the current user), by the initiator
  'podium-start.ps1' is injected into its own process; The task definition only contains the initiator path, no credentials;
- **Risk warning for credentialless installation**: When Basic/API Token is not configured, Podium grants all requests,
  Terminal channel '/ws/terminal' allows anyone who can connect to execute commands. Single-machine local use risk is controllable,
  As long as the listening address can be accessed by the local area network, credentials must be configured.
## Responsibilities Boundary Between Windows Launcher (podium-start.ps1) and Scheduled Tasks
- Scheduled Task `ConductorPodium`: Does only one thing—start `podium-start.ps1` in a hidden window at login (command: `powershell.exe -ExecutionPolicy Bypass -WindowStyle Hidden -File "<home>\podium-start.ps1"`);
- Launcher: Reads `podium.env` to inject credentials and ports into the process; explicitly injects the absolute path for `PODIUM_BATON_EXEC` (the scheduled task environment does not read the user profile, and failing to find the baton will result in an empty `baton_version` at `/api/health`); starts `podium.exe` in a hidden window; finally uses `Wait-Process` to maintain parent-child relationships—the Task Scheduler places the task process into a job object, and `schtasks /End` will terminate the entire process tree, so the launcher and podium exit together without leaving orphan processes;
- **Windows Limitations** (accepted this period): Scheduled tasks do not automatically restart failed processes—if a process crashes, you need to manually `schtasks /Run` or trigger a re-login; `/End` directly terminates the job object without a graceful shutdown signal (compared to macOS Conductor.app and Linux's graceful shutdown via SIGTERM). SQLite is in WAL mode, so crashes and direct terminations are crash-safe, with no data loss.
## PATH Snapshot Constraints (Important)
systemd user services do not read `~/.profile`, and scheduled task environments also do not read the user's profile, but baton requires the agent command-line programs in PATH (kimi, opencode, cursor-agent, etc.). The installation script writes a **snapshot of the PATH at the time of installation** into the service configuration (with `~` expanded to the absolute path).
**After installing the new agent command-line program, you need to rerun the installation script to refresh the PATH** (the upgrade process itself will also rewrite the service configuration, so it takes effect naturally after the upgrade). macOS does not have this problem: Conductor.app re-parses the login shell environment every time it starts podium, so newly installed command-line programs take effect after restarting podium (see stand/README).
Linux systemd user sessions include `~/.local/bin` by default, so `--append-path` is generally not needed; in some environments where it is not included, it can be used to add it to the shell configuration. Windows uses `-AppendPath` to add to the user PATH (takes effect after reopening the terminal).
## share/web Responsibilities and Boundaries
- '<home>/share/web' is managed by Podium: copied from the 'musical/' directory of the release package during installation,
  During upgrades, overwrite and refresh the file, with the '.podium-web-version' version tag placed inside. Users manually modify the files here,
  It will be overwritten during upgrades;
- To customize the interface, do not put files in 'share/web'; instead, use '--webroot' to point to your own directory
  (The local development 'UV run podium serve' for automatic detection is also unaffected);
- Service configuration explicitly passes '--webroot <home>/share/web'; Even if the service configuration loses this parameter,
  Podium's automatic lookup order (explicitly configured > '$home/share/web' > musical probe) can also hit targets.
## Identity Determination of Port Occupancy
The installation script will not blindly report 'Port is occupied':
- Port is free → Install directly;
- Port responds and the service registered by this script is running → Consider it an upgrade/re-run, stop the old service and continue;
- Port responds but is not the service of this script, or the port is occupied without a healthy response → **Block** and prompt, absolutely do not stop or interfere with external processes (you can install with a different `--port`).
## Linux's linger (optional)
Systemd user services by default run with the login session and stop after logout. If you want them to stay running even without logging in, execute:
```
loginctl enable-linger $USER
```

Disabled by default: The local podium runs with the login session, making the semantics more aligned with the usage scenario.
## macOS Instructions
macOS has switched to DMG installation (Conductor.app menu bar application), this directory script is not involved:
- The DMG is signed and notarized: double-click to mount, drag into the Applications folder, and click once to confirm when opening for the first time;
  If the certificate is missing, a fallback temporary signature will be built, and only those packages need to be allowed via right-click (this will be indicated in the build log);
- Installation, startup at boot, certificate configuration, and uninstallation are all done within the menu bar application. For details, see [stand/README.md](../stand/README.md);
- The `install.sh` / `uninstall.sh` in this directory will explicitly report an error and exit on macOS, prompting the use of the DMG.
## Platform Test Status
- Linux shell scripts are written according to the POSIX subset; on macOS, the script has been tested and shows a DMG rejection prompt (install.sh / uninstall.sh exits with an error and guides to the DMG). Linux physical machine installation cases are yet to be tested (the development machine for this repository is macOS, and syntax checks and static code analysis have been performed); Windows scripts require PowerShell 5 (built into Windows 10), and Windows use cases are yet to be tested.
