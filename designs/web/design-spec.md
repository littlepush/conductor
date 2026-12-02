# Design Specification (design spec)
This document compiles all the design requirements from the design drafts: design principles, layout states, control specifications, and skin composition. The content is organized from four finalized draft images: S0 (navigation map and control list), S0.2 (layout state description), S0.3 (control specifications), and S0.4 (skin composition specifications). The color and font size values in the specifications can be found in `design-tokens.md`.
## 1. Design Principles (Effective for the Entire Page)
1. **Interface language in English**: All navigation, buttons, labels, prompts, statuses, and menus should be in English; contents from users and agents remain in the original language (conversation titles, messages, reasoning content, conclusion values, template instructions). Interface copy should use sentence case (capitalize only the first letter), not all caps; fixed abbreviations like `I/O` and `ID` are exceptions.
2. **All controls must have a destination**: Every clickable element must have a clear destination or action (page, popup, overlay, status, action); interactions without destinations are not allowed. Every field displayed on a page must reference its data source (api.md / templates.md); do not fabricate events or copy, and if there is no data, do not show that section.
3. **Message events arranged at the same level**: The timeline is an event list sorted by time, with each entry being an independent event (user input, thinking, tool_call, message, agent question, artifact, conclusion values, etc.), using the corresponding row component for each event type, laid out sequentially. thinking, tool_call, message, formatter, artifact are first-level messages at the same level; nested group containers are prohibited. Items should have a unified card: `bg-panel` background color, no border, rounded corners r3, padding [6,10]. Collapse arrows are always on the right (collapsed ▸ / expanded ▾). Message text in prose is not wrapped in a card.
   - **Subagent nesting is the only allowed nested grouping**: Events belonging to the same subagent are grouped into a subagent row (C/Subagent Group Row, default collapsed), maintaining chronological order within the group; events not belonging to any subagent are laid out flat.
   - **Job is a section header, not a container**: For multiple job rounds, jobs are inserted into the timeline as section headers (C/Job Section Header) by start time; entries from the section header to the next section header belong to that job; section headers can collapse, hiding entries within; job failure information is displayed as an error row following the section header. For a single job, direct dialogue rounds do not render a section header, entries are laid out flat. The old job card format (thinking/content/error box inside card) is deprecated.
4. **Stroke only conveys semantics**: Only state highlights (see the state semantics table in design-tokens.md) and input states (focus, error) use strokes; all others only use background color layering (`bg-panel` / `bg-elevated`).
5. **There are two types of overlays**: Modals use `scrim`; drawer backdrops use `scrim-soft`. The overlay color is fixed and does not change with themes. All floating layers use absolute positioning aligned with the trigger position, without affecting layout.
## 2. Layout Status (S2 Task Execution Console)
### Four Layout States
- **A · Default**: Left sidebar 264, middle content, right panel 296.
- **B · Sidebar Collapsed**: Left sidebar collapsed to a 52-width icon narrow bar, with a » button on the narrow bar to expand.
- **C · Dual Sidebar Collapsed**: Both sides collapsed, content maximized, with a « button on the edge to expand the panel.
- **D · 21:9 Ultra-Wide Screen**: Message and input columns max 800 and centered, page frame (top bar, etc.) full width.
### Four States of the Send Button (Same Button Position, Fixed Width)
| Current turn status | Is there content in the input box | Button |
| --- | --- | --- |
| No execution | No input | SEND (disabled) |
| No execution | Has input | SEND |
| Executing | No input | STOP |
| Executing | Has input | QUEUE (enter queue) |
| Takeover (declared input waiting) | Has response text | SUBMIT (disabled for empty text, label always SUBMIT) |
The send button has a fixed width of 88 × 29, with a single-slot deformation (SEND disabled / SEND / STOP / QUEUE / SUBMIT, Issue #204 adds a fifth state). The width does not change with the text, and the input area does not jump when switching states.
Takeover mode (Issue #204): Template default manual step (declared · input) During the waiting period, the main input area switches to manual step response input—all selection boxes are disabled (template mode TEMPLATE AUTO CHOOSE two boxes; value retention), attachment line and 📎/🎤 hide (draft freeze), shared input box carrying response text, button slot changes to [INTERRUPT][SUBMIT] (SUBMIT solid accent and SEND activation state; INTERRUPT cancels the entire round). Component definitions can be found in components.md "C / Composer · Human Takeover>.
After selecting a template, the input area only shows TEMPLATE and AUTO CHOOSE; AUTO CHOOSE is OFF by default, and turning it on only affects this turn. The human step can configure the DEFAULT VALUE of the enum; if not configured, it continues to wait for manual input and only shows a prompt. See the finalized diagrams in S2.4.2 and S3.3.2.
### Layout Rules
- Collapse and expand are managed by their respective panels: sidebar header « (collapsed narrow sidebar » expanded); panel tab row » (collapsed sidebar « expanded). The top bar is a global area and does not contain layout buttons.
- **Three-column header line alignment**: sidebar header, conversation header, and right panel tab row all share a height of 48 (below the 50-pixel top bar), with the three-column divider line on the same horizontal plane; active tab underline sticks to the bottom of the tab row.
- Top bar global consistency: S2 and S3 share the same specifications (Logo group 14/700/letter-spacing 2.5, version number mono 10 vertically centered; right-hand badges and icon buttons on the same vertical center line), and page navigation does not cause jumps.
- Remove the independent STOP button for turns in the input area; during ongoing sending, it changes to QUEUE and enters the queue.
- Content column (message/timeline) maximum width is 800, centered horizontally within the main column; collapsing the sidebar or panel only adds blank space, content column width remains unchanged.
- Scrollbar is floating and overlay-style: hidden by default, fades in on scroll or hover, does not occupy content width, content width remains unchanged when appearing or disappearing (same behavior as macOS). See the scrollbar section in the control specifications for details.
- Global bottom panel location (Terminal): page-level full width, below the top bar and three columns, height 280, toggle with the topbar >_ button. File Viewer: top-right full-height drawer, width 720, Explorer content area, `scrim-soft` backdrop, entry points are file links, product rows, FILES rows.
## 3. Control Specifications
Globally unique control style definitions. Each page only renders the default state, and interactive states (hover, pressed, disabled, focus, error) all follow this section.
### Button
| Type | Default | Hover | Pressed | Disabled |
| --- | --- | --- | --- | --- |
| primary (main button) | Solid `accent` | Outline highlight | Pressed state | No hover state |
| ghost (ghost button) | Transparent background | Background highlight | — | — |
| danger (danger button) | Solid `err` | Darken | — | — |
Positioning rules: Block-level operations are right-aligned (danger zone); main action buttons in pop-ups are placed at the bottom and full-width; inline operations are at the end of the line (icon buttons); form submissions are at the bottom of the form.
### Dropdown Selector
closed / focus (opening) / disabled three states; the opened panel has four item states: default / hover / selected / disabled.
### Input Box
default (placeholder) / filled / focus (cursor) / error (error text `err` outline, e.g., path does not exist, bad_request) / disabled.
### S3 Page Skeleton and Header Row
All pages in the S3 series (Appearance / Templates / Providers / Storage / Statistics / Extensions / Debug / About) share the same page skeleton (unified on 2026-11-11, GitLab Issue #124; DEBUG added as work item #271):
The interface reads from the single current Podium. Multiple-Podium access belongs to the Conductor site, so S3 has no Servers page and no Podium selector.
- **Page Skeleton**: Content area padding-top 22 (left and right 28); the first row is the page title row; immediately beneath the title row is the first content block, without any subtitle, mechanism explanation, module navigation hints, or other annotation text.
- **Page Title Row**: `[Title   Count]` (left)  flexible space  `[Main Page Action Button]` (right, optional), single-line horizontal layout, vertically centered, line height 28.
- **Title**: body 15, 700, letter spacing 2, all caps, `text-primary` (revised 2026-11-11: originally mono, changed to body per font-mixing principle below; in design drafts shown in Inter Tight, implemented as `font-body`).
- **Count**: positioned 6 to the right of the title, same font size, 400, `accent`; only displayed when the page has main list data.
- **Main Action Button**: primary variant (accent solid background  dark text  dark outline icon), height 26, horizontal padding 14, font size 10.5. Page-level add/new/refresh actions go into the title row (`Templates NEW TEMPLATE`, `Providers REFRESH`); dangerous actions and form submissions do not go into the title row; pages without page-level actions do not have placeholder buttons.
- **Column Header Row** (NAME/ENTRY etc. for template lists) stands as a separate row, placed under the title row, not in the same row as the title.
- **Block-Level Header** (ALL ACTIVE TURNS, MCP SERVERS, SKILLS, BROWSER, DAILY TURNS, etc.) follows the small header style, does not apply the title row structure standard, but font obeys the mixing rules below.
- **Font Mixing (2026-11-11 principle expanded to all S3 pages, from Issue #83)**: mono is reserved only for code and data values—session IDs, URLs, version numbers, latency, count numbers, timestamps, template names, provider names, percentages, etc.; table column headers and data columns align in width, maintain mono; button text is part of the control, maintain mono; status badges maintain mono. Narrative text is always in body font: page titles, page title row counts, block-level headers and header counts.
- Design draft font description: The body font in Penpot is displayed as Inter Tight (a variation of the same family available in the Penpot font library), achieving the use of `--font-body` (Inter) for visual consistency.
### S3.2 Template Import and Export
On the right side of the Templates header row, place the `IMPORT` ghost button followed by the `NEW TEMPLATE` primary button. The operation order for each row in the list is fixed as Edit, Delete, Export; Export uses a download icon, with a hover tooltip and accessible name as `export <template name>`. An empty list still displays IMPORT and NEW TEMPLATE.
Export opens the standard modal with the title `Export template`. The body displays the template name and an `Include provider settings` checkbox, which is unchecked by default; the supplementary note clarifies that the included fields are provider, agent, model, and thought level. The exported file structure will not include account credentials, server addresses, provider installation configurations, or metadata. Except for deleting or replacing the agreed-upon provider configuration fields when the checkbox is unchecked, other fields in the template body remain the same as on the canvas; any sensitive information written by the author in these fields will not be checked or removed, so it must be reviewed before sharing. At the bottom, right-aligned Cancel / Export buttons; closing and duplicate submissions are disabled during reading; if reading fails, it will be displayed in the popup, retaining the current selections for retry.
Import uses the same Modal location to handle file errors, provider selection, and confirmation:
- File error status displays the filename, 'Choose a valid template JSON file.', field path, and specific reason,
  Provide Cancel / Choose another file; Selecting the same file again must also trigger the read.
- The top of the provider selection page displays the file name, 'Provider n of m', and a progress bar. One
  The agent step occupies one page, and candidates for the same step are listed in their original order on the same page, with explicit formatter listed last.
  Bottom operations are fixed as Back, Cancel, Next; Disable Next when the required option is not completed.
- The provider row simultaneously displays source, target Select, original override summaries, and match status. Preselect if the same name is available and available;
  After reselecting, the summary changes to 'Use provider defaults'. The same step cannot be used to select the same provider repeatedly; Multiple candidates
  Can be deleted from the end or middle, but at least one is retained, with the remaining order unchanged. formatter additionally provided
  `Use template default`.
- Provider metadata Loaded, failed, ingesting, available, and empty lists are all displayed in the content area. Retry only restarts
  Read cache; 'Refresh providers' is displayed only when no available providers are available and no ingestion has been collected. Received current
  The Podium metadata refresh option shows an error and blocks confirmation when the selected provider is invalid.
- The confirmation page progress copy is 'Review', with an editable name input box; The final provider for each step is listed below,
  The validation result includes canvas errors and warnings. Errors block import, warnings do not.
  409 Duplicate name error appears in the name input box; keep all selected and move focus to the name.
After the modal is opened, the focus is limited to the popup; after closing, it returns to the original Import or Export button. When creating a request is in progress, closing and resubmitting are prohibited. When the transfer result is unclear, lock the name, provider selection, Back and Cancel, only allowing retries with the same content. On narrow screens, follow the same steps and button order, use `ScrollViewport` for the main content, and keep the bottom operations always visible; in the 390px finalized design, candidate cards and tooltip text are allowed to wrap without adding horizontal scrolling.
### S3.7 Statistics: Chart Geometry and Responsiveness
The final draft diagram of S3.7 is `S3.7-settings-statistics.png` (1440 × 1100). `S3.7.1-statistics-states.png` includes 30 days, data table, empty data, insufficient coverage, refresh failure, provider expansion, and narrow screen states. The first screen at 1440 × 900 must fully display the four summary cards and the first row of main charts. The page continues to use `ScrollViewport` from the Settings content area; charts, provider lists, and data tables do not add internal vertical scroll containers.
#### Page and Chart Geometry
- The content area continues to use S3’s top padding of 22 and left and right padding of 28. Only common spacings `space-md` and `space-lg` are used: the spacing between cards and grid columns is `space-md`, and the spacing between main blocks is `space-lg`. Panel padding is `space-md`.
- Four summary cards have equal width and a fixed height of 96, using `bg-panel` and `radius-page`, without a regular border. Card values use 20px `font-mono`; labels use the existing 9.5px font size and `font-body`.
- The two rows of main charts use the same three-part grid: the left chart occupies two parts, and the right chart occupies one part. Token trend and Task time trend are in the left column, while Time breakdown and Duration distribution are in the right column. Each main chart panel has a fixed height of 256, with a drawing area height of 168; the title, filter controls, and Data table operations are on the same row. Legends and explanatory text use the existing 11.5px or smaller font sizes, with no new font sizes added.
- Token trend and Task time trend share linear y-axis rules, with zero at the bottom of the drawing area; bar segments are drawn proportionally to the original values. Task time trend’s P95 dashed line uses the same y-axis. Duration distribution uses equal-width bars, with the first bar representing zero-duration tasks separately and the remaining bars corresponding to Podium-returned fixed intervals.
- The single horizontal stacked bar of Time breakdown and the three rows of details are within the same 256-height panel. Provider usage and Activity are located after the two rows of main charts and occupy the full content width; when a provider expands, the height increases with the page and is not limited to an internal scroll area.
- When the Data table expands, the chart panel occupies the entire row and grows in height according to content; the chart remains above the table. Both the 30-day chart and Data table must be laid out within the content width without adding a horizontal page scroll bar.
#### Content Width Rules
Responsive judgment uses the width of the Statistics content container, not the entire browser window width.
| Content Width | Summary Card | Main Image | Provider usage and Activity |
| --- | --- | --- | --- |
| `>= 960` | Four cards in the same row | Two columns 2:1, two rows keep the same column width | Full width; provider name, stacked bar, and total on the same row |
| `640–959` | Two cards per row | Four panels change to a single column, order remains Token trend, Time breakdown, Task time trend, Duration distribution | Full width; legend can wrap, expanded content still increases page height |
| `< 640` | Two cards per row, secondary values in the card can move to the next line | Single column; title, legend, and type buttons can wrap, column spacing reduced but data ratio unchanged | Provider expanded details change to a key-value list; Activity becomes multi-line, text not compressed horizontally |
Change the left and right padding of the narrow screen to `space-md`, while keeping other colors, fonts, border-radius, and commonly used spacing unchanged. The minimum review width is 390px. Both the 7-day and 30-day trends use the available width; in the 30-day view, reduce the x-axis date labels, but keep the first day, last day, and evenly spaced dates, without hiding any data bars.
#### Corresponding Existing Design Variables
- Panels and tracks use `bg-panel` and `bg-inset` respectively; dividers use `border-subtle`; keyboard focus uses `border-strong`. Do not use gradient backgrounds or decorative shadows.
- Token order and colors are fixed as Input / `accent`, Cache read / `info`, Cache write / `text-secondary`, Output / `ok`, Reasoning / `warn`. If an `accent` in a skin is hard to distinguish from `ok`, use solid and hatched textures for differentiation, without adding new colors.
- Time sequence and colors are fixed as Agent execution / `accent`, Tool calls / `info`, Wait for human / `warn`; Total in Duration distribution uses `text-secondary`.
- Narrative text uses `font-body`, numbers, dates, units, and data tables use `font-mono`. Cards and chart panels use `radius-page`, short tracks use `radius-row`, buttons and prompts use `radius-panel`.
- The eight built-in skins and custom skins all reuse the above variables. This page does not add or modify colors, fonts, border radii, spacing, or skin variables in `design-tokens.md`.
### Setting Class Form Row
For setting-type panels (S3.3 Step Check Panel, Template Setup Drawer, Transfer Rule Panel, etc.), use a stacked layout for field rows: label on top, control below. Use the same Select and Field specifications for the Items in For each; for Agent's Conversation, use the existing Segmented specifications, and the spacing between labels and controls follows the rules specified on this page.
- Field rows = vertical stacking: top tab row (left label, right short note), bottom control bar filled. All controls form a straight line with the left and right edges.
- Label styles: body 11, regular weight, 'text-dim', sentence-style case (e.g., 'Name', 'Timeout (s)'), letter spacing 0; short note body 9.5, 'text-dim', placed on the right side of the label line (e.g., '0-2 · default 1`).
  **Font Mixing Principles (Revised on 2026-11-09, musical Issue #83)**: mono only retains code and data values (step names, provider · agent, timeout numbers, etc.), labels, descriptions, comments, blanks, and other narrative text must be in body font—set form fields of varying lengths and cannot be perfectly aligned; mono-width small text is the source of a "loose" feeling (user quote: mono needs long, neat code snippets to feel comfortable).
- Control uniform 34px high: input boxes, dropdowns, and segment selectors are all aligned to 34px within the setup form (segment selectors = 4 margins inside the segment 30 container, input boxes and dropdowns align to it).
- Spacing rhythm: 10 between field rows; label lines and controls 6; blocks 20 times the previous field, block headers 8 times the first field.
- Block titles: body 11, 600, 'text-secondary', sentence form ('Step', 'Advanced'), letter spacing 0.2.
- Auxiliary notes: short notes are placed on the right side of the label line; long notes that cannot be placed are placed below the control bar (body 11, line height 1.5, 'text-dim').
- Value control division: mutually exclusive values (choose one or three) are all used by segmented selectors, strictly splitting within the control line; Tabs only perform page-level tabs and do not handle field value retrieval.
- List content (text field, list editor, rule line, chip multiple) is not constrained by field rows and is placed in the entire column.
- Hazard actions (delete steps) are fixed at the bottom of the panel footer: the danger button for the bar is topped with a separator; The danger button for deleting rules is right-aligned inside the transfer rules panel with a separator line above.
### Additional inputs Ordered List
The agent, human, and Sub-template I/O tabs share the same Additional inputs list. The array order corresponds to the prompt order; each entry moves the index, source, and Prompt title as a whole. The desktop version supports drag-and-drop sorting and provides Move up / Move down icon buttons as an equivalent keyboard-operable option; Move up is disabled for the first item, and Move down is disabled for the last item. Add input appends a new source to the end and moves focus to the Prompt title of that entry. Remove deletes the entry along with its title.
Prompt title uses a single-line input box, with the final title preview always shown below
`# Additional Input: <title>`. An empty input box displays the `Add a descriptive title` placeholder;
The preview switches to using the artifact key and shows `Using artifact name. Add a descriptive title.` When the title contains ASCII punctuation, the preview displays the backslash-escaped text actually passed to the agent. If the server returns a title error, the corresponding input box uses the error state and shows the full error below; the Locate option in the error footer opens the I/O and locates the step, while the title box retains the user's input.
When the list is empty, display `No additional inputs selected.`, and 'Add input' remains available in the empty state. On narrow screens, maintain the same field order, keep action buttons clickable, and allow line breaks for source, preview, and error text, with item height increasing according to content. The right-hand check panel and mobile sheet continue to use their existing `ScrollViewport`s, and the list does not add an inner scroll container. Colors, fonts, border radius, and spacing all reuse existing design variables.
### Text
| Purpose | Style |
| --- | --- |
| Field label (for setting-type forms, e.g., Name) | body 11, `text-dim`, letter spacing 0 (revised on 2026-11-09, Issue #83) |
| Field label (uppercase labels in the console right sidebar, e.g., PROVIDER) | mono 9.5, `text-dim`, letter spacing 1 |
| S3 page row title (e.g., TEMPLATES) | body 15, 700, letter spacing 2, `text-primary` (revised on 2026-11-11, Issue #124) |
| S3 page row count | body 15, 400, `accent` (revised on 2026-11-11, Issue #124) |
| S3 block-level header (e.g., MCP SERVERS, DAILY TURNS) | body 11, 700, `text-secondary` (header count: body 400, `accent`; revised on 2026-11-11, Issue #124) |
| Block title (for setting-type forms, e.g., Step) | body 11, 600, `text-secondary`, letter spacing 0.2 (revised on 2026-11-09, Issue #83) |
| Block title (console right sidebar, e.g., JOBS / ARTIFACTS) | mono 10, 700, `text-secondary`, letter spacing 2 |
| Body text | Inter 13, `text-primary`, line height 1.6 |
| Auxiliary / source note (console) | mono 9, `text-dim` |
| Auxiliary explanation (long sentences in setting-type forms) | body 11, `text-dim`, line height 1.5 (revised on 2026-11-09, Issue #83) |
| Data value (e.g., sess-8F3K2A) | mono 11, `text-primary` |
The mechanism explanation and navigation hint annotation text do not appear under the S3 page title row (2026-11-11, Issue #124): The mechanism annotations under the original Providers / Storage / Statistics titles and the baton/generated/scope/cache/TTL meta-information row above the Providers table have all been removed.
The right-side panel tabs (TURN / FILES) themselves are block titles: the content area under the TURN tab **no longer repeats** the block title, and the status chip is placed at the top (the tab row keeps the text tab, removing the duplicated uppercase TURN title in the content area).
### Borders and Rounded Corners
- Border three levels: panel separation, input default (`border-subtle`); overlay, emphasis (`border-strong`); focus (`border-strong` highlight); error (`err`).
- Corner radius four levels: r3 rows, small blocks; r4 buttons, panels; r8 page cards; r14 capsule chips.
### Tabs and Chips
- tab: active / inactive states, used in popup tabs and similar places.
- chip: selected / default / disabled states, used in provider, date-window, and status filters.
### Icon Button
default (`text-dim`) / hover (`text-secondary`) / danger (`err`) / disabled (40% opacity). For dangerous operations, use a confirmation modal (ConfirmModal: title, a brief consequence description, bottom-right aligned Cancel and Danger buttons; Esc and clicking the overlay = cancel, finalized by the user on 2026-11-09, replacing the original inline small confirmation box, see components.md “C / Confirm Modal”).
### Link
default (`accent`) / hover (underline). The entire row is highlighted on list row hover.
### Scroll Bar
- Implementation requirements: All containers that generate scrolling such as 'div', 'main', and lists on web pages must be provided by the shared 'ScrollViewport' for both scrolling and floating thumbs; Native scrollbars must be hidden via '.overlay-scroll'. Controls for text fields and similar components cannot be applied; thumbs of the same specification must be implemented. Only 'overflow: auto' or 'overflow-y: auto' must be written before the browser displays native scrollbars.
- Floating overlay, does not occupy layout width: No track slots, content width remains constant when appearing or disappearing, never pushing the layout.
- By default, hide and fade in when scrolling or hovering over a scrolling area, then fade out about 1 second after stopping scrolling.
- Only thumbs without tracks: thumb width 8 (hover 10), rounded corners 4, color 'border-strong' 60% opacity, hover 100%; no arrows, no track background color.
- Text fields also apply (WalkChapi G4, 2026-10-31): When S2 input area text fields exceed 5 lines of scrolling, follow this specification—text fields themselves are scrolling containers, do not apply ScrollViewport's div structure, and are implemented separately with the same specification thumb (Composer implementation is inlined, geometry and fade-in exit diameters are consistent with this section).
- Mobile pages also apply (2026-11-15, Issue #222 Update): The native mobile scrollbar is always hidden with '.overlay-scroll'; Touchscreen devices scroll by gesture, without requiring a floating thumb (existing mobile implementations use this caliber; this time only the overlaid containers are filled).
- Scrolling container affiliation: In S2, the message area scrolls to the timeline viewport (the middle column area between the top bar and input area), with thumbs touching the right edge of the viewport, inset by 2px, and not following the right edge of the 800 content column; The sidebar session list and the right panel content scroll independently. S3 settings pages scroll uniformly from the right content area; On the statistics page, the provider list expands with content and no longer applies a second scroll. The layout canvas pans freely and has no scroll bars.
- Page-level protection: All scrolling occurs within internal scroll containers while the page itself does not scroll, and this must be enforced by CSS rather than just by convention. Set `overflow: hidden` on html/body (any body overflow caused by defects will not affect layout width, 2026-11-09, Issue #86: mermaid rendering pushing out the page-level scrollbar causing the entire page to shake) and add `overscroll-behavior: none` (on touch devices, the whole page cannot be dragged and bounced with a finger, 2026-11-15, Issue #240: entire page can be dragged outside content area on iPad); internal scroll containers uniformly use `.overlay-scroll`, which, besides hiding the native scrollbar, sets `overscroll-behavior: contain` so that leftover inertia will not pass to the page when the container reaches the end; the native scrollbar of the html element is hidden according to this specification (`scrollbar-width: none` and `::-webkit-scrollbar` set to zero).
- Nested horizontal scrolling: code blocks, tables, etc., use the common `HorizontalScroll`, with `overscroll-behavior-x: contain` and `overscroll-behavior-y: auto`, allowing vertical wheel and touch gestures to continue to propagate to the outer scroll viewport. This rule takes precedence over the dual-axis limit of `.overlay-scroll`, and the outer viewport is responsible for restricting scroll propagation at vertical boundaries (2026-11-17, Issue #252).
### Syntax Highlighting (File Viewing, Code Blocks)
All syntax highlighting colors reuse skin variables, no new colors are added:
| Element | Color |
| --- | --- |
| keyword | `info` |
| string | `ok` |
| type | `warn` |
| comment | `text-dim` |
| default | `text-primary` |
| punctuation | `text-secondary` |
Markdown file = PREVIEW / SOURCE toggle (preview renders with the interface font, code blocks use `bg-panel`). Code file = SOURCE / DIFF (DIFF only appears when opened from an editing-type tool_call).
## 4. Skin Composition Standards
- A skin set = 16 values for skin color variables + 2 fixed mask colors. Skins only change colors, without altering fonts, font sizes, border radii, spacing, or layout.
- Eight built-in skins (expanded from three on 2026-11-11): terminal (default), phantom, paper, ember, orchid, glacier, dusk, slate. Definitions are in the color variable table in `design-tokens.md`.
- The selected skin is stored in the browser's local storage under `conductor.skin`; value = built-in skin name or custom skin ID (with `skin_` prefix), switching takes effect immediately without refresh.
- Custom skins (musical Issue #123, finalized 2026-11-11): stored in the current Podium's `custom_skins` table (api.md §4.8, `GET/POST /api/custom-skins`, `PUT/DELETE /api/custom-skins/{id}`), so every browser connected to that Podium sees the same skin library; the appearance page entry points are the "New custom skin" dashed card (editor subpage `/settings/appearance/custom/:skinId`, copy template, full 16-color editing, hex input is the single authoritative value) and the "Import skin file" dashed card (import `.skin.json` file, export in editor footer — format `type: "conductor-skin"` version name base_skin 16-key colors, import is pre-filled in editor and only saved to the database upon SAVE). Custom skin CSS variables are injected at runtime by the frontend (`:root[data-skin="..."]` and `.skin-def[data-skin="..."]` dual selectors, isomorphic with tokens.css); if the selected custom skin no longer exists on the current Podium, fall back to terminal and clear the local cache, never showing partial color sets.
- Density settings were completely removed on 2026-11-11 (musical Issue #123): line height / control padding / body font size are set to fixed values (original STANDARD setting), and there is no longer a toggle entry.
- System fixed items (cannot be changed by themes): font (JetBrains Mono Inter, built-in and not open for customization), font weight levels, corner radius levels, and spacing.

## StepResponse Consume(Issue #183)

In the Step Inspector of agent / human → I/O → Outputs, under the StepResponse builtin row, add a Consume field; the StepResponse row and Consume should be within the same outer frame, with the frame style consistent with custom outputs. The detector remains only Basic, and after Limit, add StepResponse consume. All should use existing Field and Segmented, with values always / once, default is always; only configure the built-in behavior of the original text. Reading behavior, name, format, and deletion are not available. Color, font, spacing, and size follow existing design variables and form controls, with no new values added. The mobile version reuses the same StepInspector.

### Sub-template panels (Issue #248)

The 296 px inspector uses the existing fixed header, tab row, and delete footer. PanelShell delegates scrolling to ScrollViewport. Input mappings use stacked fields and shared Select controls. The mobile sheet uses the same three tabs at full sheet width, with one content scroller; its header settings icon opens the Template level. Terminal and paper skins use the existing tokens. Missing-reference, no-input, and confirmation states are documented in S3.3.9.
## S2.11 Visual Execution View
### Scope and Mode Boundaries
Visual is an alternative view of Message within the same session and does not create a new execution model. The two views share the current session, turn, drafts, attachments, and queues; switching views does not restart tasks, resubscribe, or replay historical animations. Visual does not provide a session list or session switcher, so to switch sessions, you need to go back to Message. The current version only implements and accepts the desktop layout; S2.11.2, S2.11.5, and S2.11.6 are only recorded for future reference for narrow screens.
### Scene Objects and Output Blocks
- The ground, sphere, and output block use the same perspective camera projection, maintaining three-dimensional positional relationships during surround and scaling. Running individually
  Provider jobs use a sphere located in the center of the execution area; Parallel provider jobs each have their own independent execution regions.
- Human, for_each, loop detector, and subtemplate parent tasks use wait, data, or call tags and do not appear as providers
  Sphere. Only the actual provider job inside the subtemplate uses the central sphere, which belongs to the true calling identity that reads only server records.
- In the same step, only the currently running or most recently completed provider jobs are retained. Each Focus area can fully display up to 8 peripherals
  Object; Messages exceeding the limit are carried by a 'More outputs' sphere with the actual output block.
- Message, Reasoning, and Tool use peripheral half-size spheres. Message identities include 'job_id', subagent, and `message_id`; Output blocks fly from the respective provider to the corresponding sphere with full identity. Displayed when ownership is missing
  'Unassigned output' cannot be attributed by order, quantity, color, or position.
- A standardized 'message_chunk' event produces only one cube. Trajectories are calculated based on actual start and end points, and are used
  'h = 0.6R', 'g = 30R/s2', common flight time is about 0.4–0.5 seconds; Only the flight position is displayed before arrival, only after arrival
  Fixed to the surface of the crystal sphere. Cube size is determined by event identity stability and does not express tokens, word count, quality, or success rate.
- Up to 96 flying blocks can be drawn on the same screen, with peripheral spheres retaining up to the nearest 512 real chunks. Ended messages missing chunks
  Displays 'Chunk history unavailable' during history; Messages in progress that have not yet generated the first block do not display this prompt. Each stable block
  All can open events, messages, jobs, creators, time, and body details.
- Running turn reads all event pages in order; it cannot read only the home screen or latest page. Nearest block interfaces can be drawn up to 512
  In addition to chunks, you must also return the identity of all messages that have saved chunks. The full identity of completed messages is not returned by the interface
In `identities`, it shows `Chunk history unavailable`; it cannot be inferred based on drawing count limits, message time, or whether it is currently visible.
- Historical loading, reconnection recovery, and late historical data do not play trajectories; they only play newly arrived chunks during the current connection. The end state of messages and tools only reads the saved facts, without inferring from idle time or the activities of other jobs.
### Messages, Turn info, and Input area
The Messages on the left side are a fixed-height, independent card list, without using a full-column background color, and the desktop height does not exceed 40% of the available area. Original inputs, attachments, and non-text blocks are submitted using a fixed `User input` entry; each closed message or terminal tool invocation uses a separate card, and `prompt_summary` cannot replace the original input. New records are pinned at the top, old records move downward and gradually fade out at the bottom. When users are reading history, the current card position is maintained and scrolling is paused; adding older records does not count as new records, and card movements are not played. The content area uses a unified `ScrollViewport`, and `New messages` returns the latest entries.
When the pointer enters the card list, the keyboard focus enters, the touchscreen taps a card, or the user manually scrolls the history, pause the card movement, restore the normal text contrast of the currently visible card, cancel the bottom text fade, and retain the reading position. Leaving the pointer hover cannot automatically resume following; only when the user clicks `Following latest` or `New messages` will it return to the latest records and resume card movement and bottom fade. The reading follow status of Messages is saved separately from the Follow live setting of the scene camera, and changing one does not affect the other.
The Messages title area must always provide a `Final response` entry, unaffected by card movement, fading, or visibility quantity limits.  Once the actual result arrives, the entry opens the full text or locates the corresponding card; if the result is already associated with an existing message, only the message type or mark is updated, without creating duplicate cards or increasing the record count. When the server provides an independent result, only a single stable turn result record is created. If the result has not yet been generated, `Pending` is displayed; if the turn has ended but the result is still being read, `Loading final response` and retry operations are displayed; if reading fails, an error and retry operations are displayed. Failures, cancellations, and manual interruptions show the real status and any existing results, without displaying success messages.
The right-side Turn info uses a lower-right offset layer to represent thickness, with the top displaying the turn identifier, template, and status, as well as showing the actual elapsed time, job status count, an entry for all provider execution records, and token classification reported by the provider. The execution record entry can temporarily display old jobs that have incomplete records. Missing classifications are shown as `Not reported`; when partially reported, `PARTIAL USAGE` must be directly next to the reported token total, and unknown values should not be displayed as 0.
The numbers in Turn info are calculated according to the following rules:
- Elapsed takes precedence over saved 'duration_ms'; If the final state is missing this field, use 'finished_at - started_at';
  Running computed from 'started_at' and updated every second. Displays '—' when not started or when the final state lacks sufficient time information, parallel job
  Time is not added up. When the connection is disconnected, the connection status and data update time are displayed, and the time-consuming refresh is stopped; After resuming the connection, the saved state is recorded
  Recalculation.
- Reported tokens only apply to the input, output, cache read, cache write, and other inputs reported by the current 'turn.usage'
  Reasoning output is classified summation, without overlaying 'job.usage', without cumulating duplicate snapshots, and without 'used', 'size', or 'OR'
  'cost' is used as a token classification.
- The denominator of each bar chart is the sum of the categories reported by the current turn. Missing categories show 'Not reported' and do not participate in the denominator as 0;
  If the classification is incomplete, display 'PARTIAL USAGE' next to the known total. If all known classifications are truly 0, display 0 and an empty bar chart,
  Do not perform division.
In the normal state, reuse the Message Composer and overlay it on the complete scene without reducing the 3D canvas. S2.11.3 defines four states:
| Current turn | Draft | Button |
| --- | --- | --- |
| Not running | Empty | SEND (disabled) |
| Not running | With content | SEND |
| Running | Empty | STOP |
| Running | With content | QUEUE |
When waiting for a human, Visual does not copy options, confirmation buttons, or response forms, only showing the request quantity and `Open Message`; existing regular drafts remain unchanged. `Open Message` returns to the waiting interface of the same session and moves the focus to the existing input controls. Unfinished human requests do not enter the completed card list; processed requests must display results and processing time according to the same job and `request_id`.
### Camera, State Preservation, and Accessibility
The scene supports Focus, Overview, Fit, Follow live, drag-around, scroll wheel zoom, and keyboard object selection. After the user manually positions, Follow live is turned off; scrolling cards, reading details, or editing drafts does not change the camera. Camera, selected objects, recorded reading positions, camera Follow live, Messages read-follow status, and unread counts are saved separately by browser tab and session, and are deleted when the corresponding instance is closed.
Orbs and labels must have readable text and cannot convey state solely through color, size, or motion. When the details popup opens, move focus into the popup, limit Tab focus within the popup, and restore focus to the triggering control after closing. When reducing motion is enabled, stop orb, output block, and list movement animations; scrolling completes immediately, but all states, object labels, and actions are still provided through text and the DOM structure. S2.11.4 serves as the desktop standard reference for keyboard focus, pause following, `New messages`, and reducing motion.
## S3.9 Debug Page (work item #271)
The DEBUG subpage of Desktop Settings uses the route `#/settings/debug` and appears before ABOUT. It is not available on mobile. The page contains one WEB ROOT section and follows the standard S3 page structure, with no descriptive text between the title row and the first section. It temporarily changes the directory from which the active Podium process serves web files. All requests go to the local Podium instance that serves the page.

- **Structure**: Display the DEBUG title, the WEB ROOT section heading, the current directory, the editable directory field, the RESET and SAVE actions, the read-only startup directory, and the message `Temporary setting. Restarting podium restores the startup directory.` in that order. Show directory values in the monospaced data style. Truncate long paths with an ellipsis and provide the complete path in the hover title. Align the action buttons to the right; RESET uses the ghost style and SAVE uses the primary style. Display validation or request errors below the directory field with the `err` color.
- **Directory candidates**: Reuse the S1 working-directory completion list. Open the list below the field as part of the document flow so that later content moves down. Each row contains a folder icon, directory name, and full path. Use the standard scroll behavior when the list exceeds its maximum height. Selecting a candidate fills the field and closes the list; it does not save the value or select a nearby working directory.
- **Interaction states**: S3.9.1 defines four states. SAVED shows the standard success notice with a monospaced checkmark. CANDIDATES shows the expanded directory list. SUBMITTING disables RESET and SAVE and gives SAVE the `accent-soft` background. SAVE FAILED keeps the entered value, outlines the field with `err`, shows the original `code · message` response, and moves the startup-directory row down to make room for the error.
- **Tokens and measurements**: Use the existing Input, Button, Toast, and directory-completion components and their existing color, typography, radius, and spacing tokens. Do not add design variables for this page. When an artboard measurement has no matching token, retain the measured pixel value and cite the artboard beside the rule. The [current calibration table](../../musical/frontend/visual/calibration/README.md#current-target-allowances) records the measurements from the previous S3.9 and S3.9.1 references and confirms that the current references require no exception.
## S4 conductor website (work items 288, 302)
The separate `conductor-site` repository serves these pages (homepage, login, registration, and service list) and owns their implementation, public protocol at `docs/api.md`, and approved exports under `designs/web/screens/`. This repository retains the shared design record. See the artboard IDs and repository paths in [README.md](README.md) "Conductor Website (S4 Series)", and see the destination of the controls in [navigation.md](navigation.md) "S4 conductor website". Unlike the Musical consoles of S1–S3, these pages are provided directly by the site service.
- **Value Selection**: Color, font, rounded corners, and spacing are all set to 'design-tokens.md', with no new variables added. Home page S4 and Login page S4.1 Fixed use of paper; The dark ability bar on the homepage uses the corresponding terminal color separately.
  Other S4 pages such as registration, service list, and device authorization confirmation continue to use the terminal.
- **Homepage and Login Top Bar**: height 82 when 1440 mm wide, maximum content width 1312 cm, leaving 64 cm on each side; left end 40 × 40 cm
  Logo and CONDUCTOR font. The center of the homepage is Product, Templates, Task flow, Download; the right side is
  Sign in and Get Conductor; Only Create account is displayed on the right side of the login page. When the content width is less than 1200, both sides
  Leave 32, leave 16 if below 600; if below 1024, the homepage navigation starts on a new line and allows line breaks. Other S4 pages continue
  Use the original 50-pin bar, 18 × 18 flags, and the right page operations.
- **Homepage Main Screen (S4)**: 1440 × 2200 Final images are size sources. Left column of the homepage is 430, column spacing 70; Main title
  “One template. Every agent. One result." Use Inter 600, 61px, line height 1.04, and letter spacing
  -3px, the middle row is set to 'accent'. The right column shows the copy of the website resource 'S3.3-template-editor.png', click below the image
  Plan, Review, Build, Approve, Deliver are arranged accordingly. Below the header are macOS downloads and templates
  Location links, provider lists are for illustration only.
- **Homepage Tasks and Downloads**: After the template description, the left column of the task area uses 'S2.2-console-completed.png' for websites
  Resource copy, with the right column indicating execution records, manual input, and artifacts. Followed by a dark capability bar. Download directory by macOS,
  Linux, Windows, iOS, iPadOS, Android arrangement; Only macOS arm64 DMG and Linux x86_64
Yes is a link and displays a download arrow; other platforms do not have links, arrows, or keyboard focus. Footers retain branding and separators.
- **Narrow Homepage**: When the content width is less than 1024, the main screen is arranged by title, actions, and template image; Task description and task image
  Arranged adjacently; Download directory has three columns. When below 600, leave 16 on each side, process steps wrap lines, task area changed to single column,
  Ability entries are arranged vertically, and the download directory is now split into two columns. Images scale with the container; pages must not overflow horizontally.
- **Login Card (S4.1)**: Desktop is a 400mm wide centered card, with 'bg-panel' r8 and 'border-subtle' borders; Small screen
  Maximum width is viewport minus 32. Title Sign in uses Inter 26/600. Enabled Google, GitHub,
  Custom OIDCs appear in this order before the password form; Buttons are column-wide and at least 44 tall, with a 22px mark on the left,
  The center is Continue with {display name}, and the right side is the jump arrow. When the button group exists, display an "or" separator,
  When zero is enabled, both the button group and the separator line are omitted. Email, Password, and Sign in are all 44 inches high, input boxes are selected
  'bg-elevated', the submit button takes the 'text-primary' base and the 'bg-panel' letter.
- **Login Status Diagram and Narrow Screen**: S4.1 main image shows three providers; S4.1.1 shows only password form; S4.1.2 displays
  Single provider; S4.1.3 shows "Sign-in options could not be loaded.", Retry, and still available
  Password form. Third-party callback errors are displayed below the button group and reported by 'aria-live'. Buttons are disabled during request;
  429 shows the remaining wait seconds before recovery. When below 600, the top bar icon shrinks to 34, card interior margin is set to 24, card is off the top
  32; Long custom names can be wrapped and cannot be pushed out of buttons.
- **Register Authentication Card (S4.2)**: Continue using the original 400mm wide terminal card. Title mono 20/700; input box
34 high, submit button 34 high, card bottom link Inter 12 `accent`. Under Password display “Use 12–128 characters.”
- **Service List (S4.3)**: Header row follows “S3 Page Skeleton and Header Row” — SERVICES (body 15/700/ letter spacing 2/ all caps) accent count; column headers NAME / STATUS / LAST SEEN (mono 9.5/700/ letter spacing 1/`text-dim`); service row 1160 × 48, `bg-panel` r3: name mono 11/600 `text-primary`, status = 6px dot (Online uses `ok` (same value as `accent` under terminal skin), Offline uses `text-dim`) mono 10 text, last connected mono 10/`text-dim` (empty displays `—`), row end “Open Web” 26 high small button (online primary, offline same size disabled: `bg-inset` `text-dim`) and delete icon (12 wide simple trash, `text-secondary`, hover `err`). Row footnote mono 9.5/`text-dim`.
- **Empty State (S4.3.1)**: 40px accent logo mark centered, No services yet (Inter 13/600/ `text-primary` centered), two lines of guidance (Inter 11.5/`text-dim` centered).
- **Delete Confirmation (S4.3.2)**: Reuse “C / Confirm Modal” — `scrim` overlay 420 wide `bg-elevated` r8 popup: title mono 12/700 all caps, body Inter 12.5/ line height 1.6 `text-secondary`, bottom right aligned Cancel (ghost) Delete service (danger), both 29 high.
- **Device authorization confirmation (S4.4, '/activate?code=...')**: When initiating login with stand or podium CLI
  The confirmed page that opens. If not logged in, you will skip '/login'; after successful login, return to this page. Page reuse authentication card skeleton:
  400 wide centered card 'bg-panel' r8, padding 28, title mono 20/700. Two pieces of information inside the card—
  Device tag (body 11 'text-dim') Device name (mono 12 'text-primary', take the number 'GET /api/conductor/device-codes/{user_code}', Design Scheme §6 Finalized: read-only query,
  Website session cookie protection, 404 code missing or expired, isolated IP throttling 'device_info_ip');
  Access description (Inter 12.5 / line height 1.6 / 'text-secondary'), clearly explaining the scope of access granted after approval:
  The account accesses the podium's web console, API, and WebSocket via conductor). Button bar:
  Authorize device (primary 34 high) on top, Cancel (ghost 34 high) below, spacing 8.
  Approval = 'POST /api/conductor/device-codes/approve' (with Cookie and 'user_code'),
  After success, a confirmation message (Inter 12/'accent') will be displayed on the card, and the page will no longer have a clickable button; 409 Used,
  When 404 has expired or 400 is invalid, the card displays 'code · message' error line (Inter 12/
  'err') and only keep Cancel. Opening the page itself does not trigger an approval action (approval is not completed via GET).
- **Errors and Sessions**: Field error = 'err' Stroke below the field 'code · message' (Interface error original text,
  Entirely in English); 429 Includes remaining seconds; 401 Session expires and jumps '/login', login successful returns to the original page; Log in clearly
Cookie returns to the homepage. The S4 page scrolls as a whole (the marketing page and account page are not restricted by in-app scroll components), and no independent scroll containers appear within the page.
