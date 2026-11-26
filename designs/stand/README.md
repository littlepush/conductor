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
ST1 A single drawing board shows the five Conductor account statuses side by side in the menu, while the rest of the menu items remain unchanged. The overall menu maintains the native macOS `.menu` appearance (line height, font, and highlighting are rendered by the system; use Inter in the drawing board to approximate the system font, light system appearance). There are eight fixed items that remain unchanged: header row (Conductor version), podium status row, two statistics rows for Turns / Tokens in 7 days, Open Web Console, Operator submenu, Settings..., and Quit Conductor.
The newly added Conductor group is inserted after the statistics row and before Open Web Console, with five states:
| Status | Account Status Line (disabled state grayed out) | Clickable Items |
| --- | --- | --- |
| 1 · Remote Off, Not Signed In (Default) | `Conductor: Not signed in` | `Sign in...` (open browser for device authorization), `Enable Remote Access` (unchecked) |
| 2 · Remote Off, Signed In | `Conductor: Signed in` | `Sign out`, `Enable Remote Access` (unchecked) |
| 3 · Remote On, Not Signed In | `Conductor: Sign-in required` | `Sign in...`, `Enable Remote Access` (checked) |
| 4 · Remote On, Connected | `Conductor: Connected` | `Sign out`, `Enable Remote Access` (checked) |
| 5 · Remote On, Disconnected | `Conductor: Disconnected` | `Sign out`, `Enable Remote Access` (checked) |
The account status row corresponds one-to-one with the `connection_status` of the local interface `GET /api/conductor/account`: `disabled` with no account = Not signed in; `disabled` with an account = Signed in; `login_required` = Sign-in required; `connected` = Connected; `disconnected` = Disconnected. The three-state enumeration (Not signed in / Connected / Disconnected) in the design document §8 is extended to five states accordingly.
State 2 is the normal state after logging in: after a successful login, remote connection is not automatically enabled (design specification §8). State 3 is the transitional state of 'remote switch turned on, but account authorization not yet completed': the account row indicates that login is required, and the only clickable items are `Sign in...` and the switch itself.
**Exported Image Description**: The five-state final version in this section has been generated according to the design definition [ST1-stand-menu-states.png](screens/ST1-stand-menu-states.png)
(1940×400, five menus side by side). The Penpot artboard (Conductor — iPhone file, 07 · Stand menu page,
ST1 / Stand menu states) has been rebuilt into five states according to the same standard (synchronized on 2026-11-23, the artboard is aligned 1:1 with the exported image).
Behavior criteria (consistent with design documentation §6 / §8):
- Enabling remote connection is a separate switch, which is off by default; logging in successfully does not automatically enable remote connection.
- `Sign in...` opens the device authorization page `/activate?code=...` on the conductor website (the menu URL only carries `user_code`, see the mockup in designs/web S4.4); podium polls the authorization result locally, while stand displays the status via the local interface.
- `Sign out` deletes the local device and service records and disconnects outbound connections after confirmation from conductor; if conductor is unreachable, an error is reported and the authorization is retained, allowing retries.
- Platforms without stand use podium CLI commands `podium account login/status/logout` to provide the same process.
The account email does not appear in the menu (the details visible when hovering over the row are consistent with the existing row); real-time connection details are not expanded in the menu and are handled through system notifications.
