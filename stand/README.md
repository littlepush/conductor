# Stand

Stand is Conductor's macOS menu bar application. It starts or observes a local
Podium process, opens the web console, reports recent activity, and provides
settings for local and remote connections.

Stand is an independent Swift package and is not part of the uv workspace.
Release packaging, signing identities, notarization credentials, and private
distribution destinations are managed outside the public product repository.

## Requirements

- macOS 13 or later
- Xcode command-line tools
- A built Musical web package when assembling a complete application bundle

## Tests

Run the Swift tests from the package directory:

```bash
cd stand
swift test
```

## Build the application

From the repository root, run:

```bash
stand/scripts/build-app.sh
```

The script assembles `Conductor.app` with the Stand executable and the required
Podium and Baton resources. Before signing, it removes Swift debug data and
rejects an application bundle that still contains the build user's home path or
the repository path. Other readable user-directory paths must match a reviewed
rule in `release-path-allowlist.txt`; unmatched paths and inspection errors stop
the build. It supports a local development build without a private signing
identity. Run `stand/scripts/make-icons.sh --check` to verify that committed icon
assets match their source.

See [docs/architecture.md](docs/architecture.md) for bundle layout, process
management, and state-machine details.

## Runtime behavior

Stand edits Podium's complete configuration in
`$HOME/.conductor/podium/stand.json`. When Podium is running, it validates the
complete object and atomically replaces the owner-only file. If Podium is not
available, Stand can still save non-remote fields without adding defaults over
legacy remote settings. The file includes the local listener, authentication,
optional LLM title settings, and remote-access permission and Site address.
Stand uses the login shell environment when starting Podium so user-installed
provider tools remain available.

At startup, Stand checks the configured Podium health endpoint:

- If no process owns the port, Stand starts and supervises Podium.
- If a compatible Podium process is already running, Stand enters observation
  mode and does not take ownership of that process.
- If another process owns the port, Stand reports an error and does not stop or
  modify that process.

The Quit action and termination signals use the same cleanup path: Stand asks a
managed Podium process to stop, waits for the configured grace period, and then
terminates the application. Observation mode never stops an externally managed
Podium process.

## Menu and settings

The menu displays:

- application and service status;
- seven-day turn and token totals;
- local account and remote connection state;
- actions to open the web console, start, stop, or restart Podium;
- sign-in or sign-out actions when available;
- Settings and Quit actions.

The Conductor account row and remote-access row report separate state. Account
state is one of Not signed in, Waiting for approval, Signed in, or Sign in
again. Remote access is independently Off, Sign-in required, Disconnected, or
Connected. A Site account token may expire while an already registered reverse
tunnel remains connected, so Stand does not combine these values into one
status.

`Sign in…` asks the local Podium to create a five-minute device-code request,
then opens the returned Site link in the default browser. The Site retains the
short code while the user signs in with password, Google, GitHub, or configured
OIDC and approves this Podium. Login does not change the saved remote-access
preference. If that preference is on, Podium registers and starts its outbound
connection after approval; if it is off, Podium remains disconnected. If the
browser cannot be opened, Stand shows the same link and
expiry and offers a Copy Link action. A missing Site address points the user to
Settings; local authentication, Podium availability, rate-limit, and Site
errors are shown without reporting a successful login.

`Sign in again…` replaces an expired account token for the same Site account.
`Re-enable Remote Access` appears when Site has rejected the reverse-tunnel
credential; it requests a replacement without discarding the account. Signing
out removes this Podium registration and account token through Podium before
the local state is cleared.

The settings window controls local host and port values, authentication, LLM
title settings, and the optional remote connection. One Apply validates and
saves these Podium settings together. Remote access can be saved while signed
out; account login changes credentials and running state, not the saved
configuration. Site account and reverse-tunnel secrets are stored through the
platform credential store, not in repository files or command output.

## Manual verification

Changes that affect the application bundle, menu, settings, or process
supervision require these checks in addition to `swift test`:

1. Build the application with `stand/scripts/build-app.sh` and launch the
   resulting bundle.
2. Verify start, stop, restart, observation mode, and port-conflict behavior.
3. Verify menu and settings layout in light and dark appearances.
4. Verify that Quit and termination signals leave no managed Podium or Baton
   processes running.
5. Verify account and connection behavior separately: save remote access as
   enabled while signed out, sign in through a Site page, and wait for
   Connected without applying the settings again. Also verify that signing in
   while the saved preference is off does not register or connect. Repeat with
   the browser-opening operation forced to fail; copy
   the displayed link into a browser and confirm that approval still completes.
   Also verify sign-in again for an expired account and re-enable after a
   rejected reverse credential, without exposing any credential.
6. Verify login-item behavior only from a standard application location; a
   development build must not replace an installed application's login item.

## Security notes

Stand is intentionally not sandboxed because Podium and provider command-line
tools must access user-selected project directories and user-installed tools.
The default service address is loopback-only. Expanding the listening address
is an explicit user choice and should be paired with authentication.

Temporary build and verification files belong in a unique directory under
`$HOME/.agents/tmp/`.
