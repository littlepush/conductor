# Conductor Native Mobile Design Mockup
The only valid design under `designs/mobile/` is located at [`screens/campus/`](screens/campus/README.md). This directory contains pages, components, and interaction states for native iPhone and iPad, totaling 568 PNGs; the index records the relative path, size, and Penpot artboard ID for each image.
The original `screens/` directly under the M series images and `native/` directly under the N series images have expired and been deleted, and must not be used for implementation or acceptance. The mobile Web still retains 34 historical cropped images, of which only M2.14 and M3.4 regression cases continue to use; these cropped images are only used to check that existing Web pages have not undergone unintended changes and are not the basis for the design of the current native client.
## Final Draft Source of the Native iPhone Client (c_major_ios)
The native iPhone and iPad client is implemented under `c_major/`; see [`c_major/c_major_ios/README.md`](../../c_major/c_major_ios/README.md) for project instructions. The authoritative visual source is the current branch's [Campus index and PNG files](screens/campus/README.md). Commit `38a6ed84` records the import of those files and can be used to confirm that they have not been replaced. Old Glass exports and the removed M and N series are not acceptance references. The two remaining mobile-web regression cases read their historical crops directly from the repository. The native iPad workspace, input, terminal, settings, and shared design-system scope are documented in [`designs/web/README.md`](../web/README.md) under "Final Sources for the Native iPad Client."
The groups directly related to iPhone in the Campus index are as follows:
| Group | Quantity | Content |
| --- | ---: | --- |
| `iphone` | 123 | Connections, sessions, manual requests, queues, attachments, files, products, and terminals of 402 × 874 |
| `message-options` | 76 | Shared controls, keyboard, and interaction states for creating sessions and options within sessions |
| `in-app-browser` | 100 | Full-page mobile web pages, multiple pages, collapse, login, failure, and recovery |
| `design-system` | 86 | Brand, controls, spacing, keyboard, focus, animations, and accessibility |
Each image must be positioned with grouping, PNG relative path, artboard ID, and logical size. The component examples are accepted on the actual page, and the process frames are accepted according to their respective operation branches. Pages that can be navigated independently must be accessed from the normal application entry and returned. As of 2026-11-25, a detailed checklist of 568 items has been established according to the index; among them, `iphone` has 2 items with directly locatable product screenshots that have passed, and 121 items are pending comparison. The item-by-item requirements and the paths of the existing product screenshots can be found in Section 6 of the design document.
### Current Native iPhone Entry and Response Range
- The first connection page provides both manual direct connection and **Sign in to Conductor**. Account login, account page, service list, empty list, and token expiration page are current features, corresponding to the Campus index images `iphone/03-iphone/conductor-sign-in-campus.png`, `iphone/03-iphone/conductor-sign-in-campus-night.png`, `iphone/03-iphone/conductor-account-campus-night.png`, `iphone/03-iphone/conductor-services-campus-night.png`, `iphone/03-iphone/conductor-services-empty-campus-night.png`, and `iphone/03-iphone/conductor-services-token-expired-campus-night.png`.
- Single-question requests support single choice, statement judgment, and free text, accessible from the waiting summary under the session title. Corresponding images: `iphone/03-iphone/human-request-waiting.png`, `iphone/03-iphone/human-request-answer.png`, `iphone/03-iphone/submit-verdict.png`, and pages in the same directory with names starting with `iphone-answer-`.
- Multiple-question requests are displayed one by one in the original order. Single-choice and multiple-choice questions use circular markers and checkboxes, respectively, with all answers submitted at the end. Corresponding images: `iphone/03-iphone/iphone-batch-request-waiting.png` and pages in the same directory with names starting with `iphone-batch-request-`.
- In the session, **Files** opens a summary of session files, then allows entry into the file tree or specific files; tool records of
Files directly open the file, and when there is a unified diff, switching between source and diff is allowed. Corresponds to `iphone/03-iphone/file-viewer-session-files.png`, `iphone/03-iphone/browse-files.png`, `iphone/03-iphone/file-viewer-core-py.png` and other pages with names starting with `file-viewer-`.
## Conductor Account and Services
All six page states of the account and services use the original images from the Campus index:
| Page | Penpot ID | Campus Original Image |
| --- | --- | --- |
| Conductor sign-in / Campus Night | `370e516b-7936-80c2-8008-fc7ac22ac8d3` | [`conductor-sign-in-campus-night.png`](screens/campus/iphone/03-iphone/conductor-sign-in-campus-night.png) |
| Conductor sign-in / Campus | `370e516b-7936-80c2-8008-fc7ac21537d4` | [`conductor-sign-in-campus.png`](screens/campus/iphone/03-iphone/conductor-sign-in-campus.png) |
| Conductor account / Campus Night | `370e516b-7936-80c2-8008-fc7ad0ac55c5` | [`conductor-account-campus-night.png`](screens/campus/iphone/03-iphone/conductor-account-campus-night.png) |
| Conductor services / Campus Night | `370e516b-7936-80c2-8008-fc7adfbbd337` | [`conductor-services-campus-night.png`](screens/campus/iphone/03-iphone/conductor-services-campus-night.png) |
| Conductor services / Empty / Campus Night | `370e516b-7936-80c2-8008-fc7aea195c2e` | [`conductor-services-empty-campus-night.png`](screens/campus/iphone/03-iphone/conductor-services-empty-campus-night.png) |
| Conductor services / Token expired / Campus Night | `370e516b-7936-80c2-8008-fc7af455e008` | [`conductor-services-token-expired-campus-night.png`](screens/campus/iphone/03-iphone/conductor-services-token-expired-campus-night.png) |

The function description is as follows:
- **Login**: Email Password to exchange for account tokens ('POST /api/conductor/app-tokens'),
  The token only stores the device keychain; The card back link points to the conductor website registration page (no registration is done within the app).
- **Account Page**: After logging in, displays account email, token expiration date (30 days after issuance), and number of services; Your
  services to advance service list; Sign out and set 'DELETE /api/conductor/app-tokens/current'
  Revoke the current token and remove the remote service records for that account saved locally; Error and merge when conductor is unreachable
  Retain tokens, retryable. Podium devices and their services are not affected by iOS exits; Only on Podium
  Devices and services are deleted only upon exit.
- **Service List**: Row = Status Point (Online Good / Offline Soft) Service Name Most Recently Connected Time
  Line end action (Added = Added, Not added = Add). After selecting the service, use 'app_base_url' as the existing one
  Service address access: API and WebSocket use the '/p/{service_id}' prefix and use the same account token.
- **Empty State**: When there are no services under the account, the logo, No services yet, and the prompt message are displayed.
- **Token invalid**: When the interface returns to a 401, a wait-colored banner reading "Your session" appears at the top of the list
  expired. Sign in again.' The line content is grayed out, and the main button changes to Sign in again to return to the login page; Log in again
  Issue a new token.
Implementation Notes (2026-11-25): The login page reuses the service address that was filled in on the previous page or saved with the account. The Campus diagram only shows Email and Password for the corresponding status. The Server input is displayed only when both address sources are empty, to avoid sending the account password to a guessed address. The current implementation and acceptance only use the original Campus diagram above and do not use the pixel difference threshold from the Web.
## Rules of Use
1. Native pages only search for design files by Campus index, while simultaneously recording the group, relative path, size, and artboard ID.
2. Component examples are verified on actual pages; process frames are verified in the corresponding operation sequence, and complete pages are entered and exited through the normal entry point.
3. When adding or modifying pages or controls, first update the Penpot artboard, then export the affected Campus original files and update the index.
4. Historical cropped images from Mobile Web must not be used for native client verification, nor should they be regenerated to previously deleted old paths.
