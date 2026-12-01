# Conductor Stand Menu Final Design Drawing
This directory stores the finalized design images of the stand (macOS menu bar application, Conductor.app) menu section. The editable design source is maintained outside this public repository. Export approved boards into this directory before changing the implementation.
The export method is consistent with other directories: the finalized SVG is rasterized at 1x in Chromium (artboard size equals image size). The ST1 artboard has been rebuilt to 1940×400 according to the five-state specifications below and aligned with the finalized image (synchronized on 2026-11-23).
## Table of Contents
| Path | Content |
| --- | --- |
| `screens/` | Finalized stand menu design |
## Drawing Board Registration (work item 288)
| Artboard | Penpot ID | Export Image |
| --- | --- | --- |
| ST1 / Stand menu states | `370e516b-7936-80c2-8008-fc7bacc34356` | [ST1-stand-menu-states.png](screens/ST1-stand-menu-states.png) |
ST1 is a single board showing the native macOS menu layout. The system renders
menu line height, font, highlighting, and disabled appearance; the board uses
Inter only as an approximation. The current implementation keeps the existing
header, Podium status, seven-day statistics, Open Web Console, Operator,
Settings, and Quit items. It inserts two disabled status rows plus the available
account and remote actions between the statistics and Open Web Console.

The two rows map independently to `GET /api/conductor/account`:

| API field | Value | Menu text |
|---|---|---|
| `account_status` | `signed_out` | `Conductor account: Not signed in` |
| `account_status` | `signing_in` | `Conductor account: Waiting for approval` |
| `account_status` | `signed_in` | `Conductor account: Signed in` |
| `account_status` | `expired` | `Conductor account: Sign in again` |
| `connection_status` | `disabled` | `Remote access: Off` |
| `connection_status` | `login_required` | `Remote access: Sign-in required` |
| `connection_status` | `disconnected` | `Remote access: Disconnected` |
| `connection_status` | `connected` | `Remote access: Connected` |

Account and connection state must remain separate. In particular, account-token
expiry can show `Sign in again` while an existing reverse tunnel still shows
`Connected`. A successful account login normally shows `Signed in` and `Off`;
it does not turn on remote access.

Action availability follows these rules:

- `Sign in…` is available for `signed_out`; `Sign in again…` is available for
  `expired`. Neither action is available while approval is pending.
- `Sign out` is available for `signed_in`; `Remove account` is available for
  `expired`.
- `Enable Remote Access` reflects `remote_enabled` and is unavailable while a
  login is pending or another Conductor action is running.
- `Re-enable Remote Access` appears when the switch is on and
  `connection_status` is `login_required`, allowing the user to replace a
  rejected reverse credential without discarding the Site account.

`Sign in…` asks Podium for a device code and opens
`/activate?code=<user_code>`. The Site keeps the code while the user chooses
password, Google, GitHub, or configured OIDC sign-in and approves this Podium.
If macOS cannot open the browser, Stand displays the same link and expiry and
offers Copy Link. The menu continues to read progress from the local Podium
interface; it never receives the private device code or account token.

`Sign out` asks Podium to remove this installation's device and revoke this
installation's PAT before clearing local state. If Site is unreachable, Stand
shows the error and retains the remaining account state for a retry. Platforms
without Stand use `podium account login/status/logout` and
`podium remote enable/disable` for the same operations.

The account email and credentials do not appear in the menu. The existing
[ST1 export](screens/ST1-stand-menu-states.png) records the earlier combined
five-state presentation; the field mapping and action rules above are the
authoritative description of the current split status rows.
