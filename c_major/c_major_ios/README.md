# C Major for iOS and iPadOS

C Major is Conductor's native universal client for iPhone and iPad. One Xcode
project builds a single application target with shared, phone-specific, and
iPad-specific sources.

## Source layout

- `Sources/Shared/` contains models, networking, persistence, and reusable
  views.
- `Sources/Phone/` contains phone-specific presentation.
- `Sources/Pad/` contains iPad-specific presentation.
- `Sources/Assets.xcassets/` contains application assets.
- `Tests/` contains unit and integration tests.
- `Support/` contains project support files.

The app uses Podium's public HTTP and WebSocket interfaces. It does not embed
Podium or Baton.

## Connection flow

The first-connection screen accepts a Podium URL and optional credentials. A
connection test verifies the health endpoint, opened-session list, and client
WebSocket before storing the profile. Credentials are stored in the platform
credential store. Repository files and logs must never contain credentials.

The app supports:

- session creation, listing, opening, renaming, and deletion;
- supplementary turns and queued input;
- message, job, event, snapshot, and artifact views;
- declared human-step and agent-question responses;
- turn cancellation and queued-item control;
- provider metadata and template selection;
- local account and remote connection state exposed by Podium.

## State and persistence

Connection profiles and non-secret preferences use local application storage.
Secrets use the credential store. The current session, draft input, and view
selection are restored only when the corresponding server resource still
exists.

The client treats Podium as the authority for session, turn, queue, template,
and account state. It does not reimplement server write validation. Conflicting
template saves retain local edits and require the user to reload before another
write attempt.

The session home reads its first page and the opened-session list concurrently.
The opened-list request includes session summaries, so sessions outside the
first page do not require separate detail requests. On an older Podium server,
the client fetches missing details in groups of eight. The first HTTP refresh
starts immediately on entry and on return to the page. The WebSocket
acknowledgement refreshes again so changes made while connecting are included.
Each response updates the visible list when it arrives; missing details from
older servers appear in groups rather than delaying all rows. Once both list
responses arrive, opened-session summaries take precedence and only entries
still missing from the page require detail requests.
While the list is visible, it refreshes opened-session status every eight
seconds without showing a loading indicator. Leaving the page stops these
requests.

The console shows recently viewed turns from memory as soon as it reopens,
including the running turn. A fresh page then fills missed changes without
clearing those rows. After an app restart, completed turns can be shown from
disk before the server responds. A first visit fetches the latest turn first,
then the next two together. A running turn appears after its first 100 events;
later event pages update the visible timeline. A completed turn appears after
its snapshot is ready. Live frames keep updating the model during those
requests. Older groups still appear as one batch to preserve scroll position.
Pull down at the top to fetch each older group of three turns. Fetching and
assembling a group finishes before it appears in the native table. The table
reuses cells per message and tool record, including records inside a long turn.
It keeps measured row heights as estimates and invalidates only rows whose
content changes or when the available width changes. Older pages insert table
sections without rebuilding the rows already displayed.
Tool disclosure state belongs to the timeline rather than reusable cells.
The table uses the system's interactive keyboard dismissal without a separate
drag threshold. A reconnect updates the existing
timeline in place while it fetches missed changes; only the first load replaces
the table with a loading view. Collapsed tool rows use the shared 28-point data
row height without additional vertical padding or a hosting cell minimum height.
Tool status and disclosure content share the row's vertical center; pending
calls show a static indicator, running calls show progress, and terminal calls
use their recorded outcome. Long Raw tool output scrolls
inside a bounded native text view, leaving its collapse control visible; the
formatted JSON is created only when Raw is open. The composer always opens the
same attachment panel, including when the list is empty, and that panel keeps
its full height as attachments are added or removed. The Photos picker accepts
images and videos; both use the same attachment upload path as Files.
Streaming text and tool calls keep their original row positions. A tool call
pauses the earlier message's Writing marker until a new message chunk arrives.
The table follows new content, including text added to an existing row, while
the reader stays at the bottom. When the keyboard changes the visible height,
focusing the composer moves to the latest row, and the table keeps that row
visible as its height changes.
Live new rows fade in; older history still appears as one batch. Dragging into
history pauses following and
shows New messages; returning to the bottom or tapping that button resumes it.
Opening a tool's details does not change the follow state.
Long queued prompts show up to three lines inside each card, and attachment
names show one line. Each card keeps its actions beside the status in the top
row, so the actions do not add an empty row below the message. The queue header
stays directly above the composer.
Dragging that header reveals or hides cards continuously. Expansion stops at
the cards' content height; a long queue scrolls inside a 320-point limit.
Message option menus match the width of their fields. The menu border and
shadow separate the choices from the sheet, and longer labels wrap at words.
Complete terminal turns are cached individually in the system caches directory,
with a device-wide limit of 500 turns. Cache reads refresh the least recently
used order. The disk session cache keeps only the newest three completed turns
for an offline reopen; the in-memory cache holds the eight most recently viewed
sessions and includes running turns while the app is open.

## Build and test

Open the project from the repository root:

```bash
open c_major/c_major_ios/c_major_ios.xcodeproj
```

Run tests from `c_major/c_major_ios`. Select simulator names and operating
system versions installed on the local machine:

```bash
xcodebuild -project c_major_ios.xcodeproj -scheme c_major_ios \
  -destination 'platform=iOS Simulator,name=<iPhone simulator>,OS=<version>' test

xcodebuild -project c_major_ios.xcodeproj -scheme c_major_ios \
  -destination 'platform=iOS Simulator,name=<iPad simulator>,OS=<version>' test
```

`DEVELOPMENT_TEAM` is intentionally empty in the public project. Select a local
team in Xcode only when installing on a physical device.

Start the local backend from the repository root when exercising live API
behavior:

```bash
uv run podium serve
```

## Visual verification

The current mobile design references are under
[designs/mobile](../../designs/mobile/README.md). For a layout or control change,
update the relevant design reference first and verify the application on both
phone and iPad simulators. Automated tests do not replace page-by-page visual
and interaction checks, including compact iPad window sizes and safe areas.

## Page control rule and check scripts

Pages stack the shared components only (`CampusButton` / `CampusTextField` /
`CampusSearchField` / `CampusToggle` / `CampusSelect` / `CampusDataRow` /
`CampusMenuPanel` and friends); rewriting a control inside a page is not
allowed:

- `scripts/check_icon_assets.py` verifies that the `symbolAssets` map,
  Assets.xcassets and `designs/mobile/icon-assets.md` stay consistent. A new
  icon is first drawn on a registered Penpot layer and exported as a template
  SVG asset; drawing icons in code is forbidden.
- `scripts/check_page_controls.py` rejects new `Image(systemName:)`, raw
  `TextField` / `Toggle` / `Picker` usage in page files (everything outside
  the component implementations). `page_control_baseline.json` records the
  current per-file counts as a ratchet that may only shrink; after migrating
  a page, refresh it with `--update-baseline`.
