# Conductor Web Final Design Drawings and Design Specifications
This directory stores the finalized design drawings and design specifications for the Conductor Web interface. The visual styles, control states, color variables, and layout rules of all web pages are based on this directory.
The editable design source is maintained outside this public repository. Export approved boards into this directory before changing the implementation. A layout change must update its reference image; do not raise a visual threshold to keep an outdated image.

`designs/conductor-web.pen` (pen.dev format) was deleted on 2026-11-01: After the pencil tool was discontinued, all finalized drafts were migrated to Penpot and revised according to review batch G, with the Penpot files serving as the sole source.
Export Instructions: The images in this directory are exported using Penpot's artboard export feature at 1x clarity (artboard size equals image size, e.g., 1440x900). Old images before batch G on 2026-11-01 are at 2x clarity; pay attention to the resolution difference when redoing pixel comparison calibration.
## Table of Contents
| Path | Content |
| --- | --- |
| `screens/` | 72 finalized page images, each corresponding to a page or page state in the design draft (starting with S) |
| `components/` | 24 finalized component images, each corresponding to a reusable component (starting with C) |
| `design-tokens.md` | All values for color variables, fonts, border radius, and spacing |
| `design-spec.md` | Design principles, layout states, control specifications, skin composition, density specifications |
| `navigation.md` | Page navigation map: what controls each page has and where clicking goes |
| `components.md` | Component list: size, usage, and placement of each component |
## Final Page Layout List (screens/)
| Files | Contents |
| --- | --- |
| `S0-navigation-and-controls.png` | Overview of navigation maps and controls on all pages |
| `S0.1-skins-and-tokens.png` | Three sets of skin previews, font display, and terminal skin color variables |
| `S0.2-layout-states.png` | Four layout states (default, sidebar collapsed, dual-column collapsed, ultra-widescreen) and four send button modes |
| `S0.3-control-library.png` | Default and interactive state styles for all controls (buttons, dropdowns, input boxes, text, borders rounded corners, tabs, icon buttons, links, scrollbars, syntax highlights) |
| `S0.4-appearance-spec.png` | What color variables make up a set of skins, fixed and unchanging items, where the skin comes from, density standards |
| `S1-open-session-new.png` | Create a new session popup (blank tab) |
| `S1.1-open-session-history.png` | New session popup (open the History tab and filter by server) |
| `S1.2-open-session-workdir.png` | Workdir completion float when input (local recent records pinned to the top server directory candidate) |
| `S1.3-open-session-history-empty.png` | Open the history tab in an empty state (the server has no sessions yet) |
| `S2-console-waiting-human.png` | Task execution console main interface baseline draft: Wait for manual input status |
| `S2.1-console-running.png` | Task execution console: Stream output status during execution (direct dialogue rounds, event tiling, no job segment header) | | `S2.2-console-completed.png` | Task execution console: execution completion status |
| `S2.3-console-failed.png` | Task execution console: execution failed status |
| `S2.4-console-draft.png` | Task execution console: Blank session (before first send) |
| `S2.4.1-console-model-groups.png` | Input area MODELS dropdown group display (models with the same name grouped by account/plan) |
| `S2.4.2-console-template-auto-choose.png` | When a template is selected, the input area only shows TEMPLATE and AUTO CHOOSE |
| `S2.5-console-collapsed.png` | Task Execution Console: sidebar collapsed, history turns folded |
| `S2.6-console-file-viewer.png` | Task Execution Console: file viewer drawer (code files) |
| `S2.7-console-terminal.png` | Task Execution Console: bottom terminal panel (height 280) |
| `S2.8-console-markdown-preview.png` | Task Execution Console: file viewer drawer (Markdown preview) |
| `S2.9-console-sidebar-empty.png` | Task Execution Console: empty state when sidebar has no open sessions |
| `S2.11-visual-running.png` | Task Execution Console Visual mode: running, output block traces, individual message cards, pinned results entry, and full turn info execution list |
| `S2.11.1-visual-waiting.png` | Task Execution Console Visual mode: waiting for manual input and Open Message entry |
| `S2.11.2-visual-narrow.png` | Task Execution Console Visual mode: 390 × 844 narrow screen reference (not part of the current desktop version implementation and acceptance scope) |
| `S2.11.3-visual-composer-states.png` | Visual input area: four states—idle with empty draft, idle with draft, running with empty draft, running with draft |
| `S2.11.4-visual-accessibility.png` | Visual keyboard focus, pause follow, new message entry, and reduced motion instructions |
| `S2.11.5-visual-narrow-messages.png` | Visual 390 × 844 narrow screen Messages drawer reference (for future versions) |
| `S2.11.6-visual-narrow-turn-info.png` | Visual 390 × 844 narrow screen Turn info drawer and execution list reference (for future versions) |
| `S3-settings.png` | Settings Center: Appearance (skin cards, density) |
| `S3.1-settings-servers.png` | Settings: Server management list |
| `S3.1.1-settings-server-add.png` | Settings: Add server panel (expanded state) |
| `S3.1.2-settings-server-edit.png` | Settings: Edit server panel |
| `S3.2-settings-templates.png` | Settings: Orchestration template list, including IMPORT, NEW TEMPLATE, and Export at the end of the row |
| `S3.2.1-template-export.png` | Settings: Template export popup, provider configuration checkbox is unchecked by default |
| `S3.2.2-template-import-provider.png` | Settings: Template import provider selection page, including single and multiple options |
| `S3.2.3-template-import-review.png` | Settings: Template import confirmation page, including name, provider summary, and validation results |
| `S3.2.4-template-import-errors.png` | Settings: Template import file, metadata, duplicate name, and save error states |
| `S3.2.5-template-import-responsive.png` | Settings: Template import empty list entry and 390px narrow screen state |
| `S3.3-template-editor.png` | Settings: Orchestration canvas (template editor) |
| `S3.3.1-step-inspector-agent.png` | Step Inspector Panel: all fields of the agent step (three tabs: BASIC / I/O / ROUTES) |
| `S3.3.2-step-inspector-human.png` | Step Inspector Panel: field differences of the human step |
| `S3.3.3-list-editor-states.png` | Five states of the list editor (static, row hover, edit, add, drag-and-drop sorting) |
| `S3.3.13-additional-inputs-editor.png` | Step Additional Inputs Editor: ordered entries, Prompt title, default title, save errors, and narrow screen state |
| `S3.4-settings-providers.png` | Settings: model providers list |
| `S3.5-settings-storage.png` | Settings: storage |
| `S3.6-settings-about.png` | Settings: About (version information, centered large Logo) |
| `S3.7-settings-statistics.png` | Settings: Statistics page 7-day window finalized chart; four summary cards, two rows of token and task duration charts, provider token details and Activity displayed on the same page, more content accessed through unified scroll on the settings page |
| `S3.7.1-statistics-states.png` | Settings: Statistics page 30-day data table, no data, insufficient coverage, refresh failure, provider expansion, narrow screen and duration distribution toggle states |
| `S3.8-settings-extensions.png` | Settings: Extension configuration baseline (2026-11-07 Issue #65 rework = synchronized status bar, AGENTS.md editing, MCP server, four Skills sections, fully in English; this image is still the old five-section version, awaiting re-release after Penpot return) |
| `S3.8.1-settings-mcp-editor.png` | Settings: MCP Edit Drawer (http Pattern Scene Stdio Pattern Dissection Strip; Value Tab Group = base Overwrite by provider; When Penpot returns and reloads, the tab originally labeled "Common Value" now uses English base) |
| `S3.9-settings-debug.png` | Settings: Debug (work item #271) — Temporary switching of static directories in the web interface: current directory, directory input, SAVE/RESET, read-only startup directory, and temporary settings documentation |
| `S3.9.1-debug-states.png` | Settings: Debug page with four states (SAVED success light prompt / CANDIDATES directory candidate / SUBMITTING in progress / SAVE FAILED error retention input) |
| `S4-site-home.png` | Conductor product homepage: Paper color schemes, template editing and task execution final screenshots, capability descriptions, and six platform download catalogs | | `S4.1-site-login.png` | conductor website login page: Google, GitHub, custom OIDC login buttons, and email password form |
| `S4.1-site-login-password.png` | conductor website login page: all third-party logins are closed, only mailbox password form |
| `S4.1-site-login-one-provider.png` | conductor website login page: enable only one third-party login provider |
| `S4.1-site-login-error.png` | conductor website login page: third-party login option failed to load, retaining email password form and Retry |
| `S4.2-site-register.png` | conductor website registration page: registration card (Email, Password, 12–128 character prompt, Create account, login link) |
| `S4.3-site-services.png` | Conductor website service list (logged in): top bar email Sign out, SERVICES title with count, NAME / STATUS / LAST SEEN columns, two service rows (online studio can be opened, offline build-box disabled), delete option at row end, and footer description |
| `S4.3.1-site-services-empty.png` | Conductor website service list empty state: logo, No services yet, and two guide notes |
| `S4.3.2-site-delete-confirm.png` | Conductor website delete service confirmation popup: overlay, confirmation card (DELETE SERVICE title, consequence explanation, Cancel and red Delete service) |
| `S4.4-site-device-authorization.png` | Conductor website device authorization confirmation page (`/activate?code=...`): Authorize device card (Device device name, Access authorization scope description, Authorize device main button and Cancel) |
## Final Component Drawings List (components/)
| File | Size (Design Draft Pixels) | Purpose |
| --- | --- | --- |
| `C-Session_Item.png` | 236 × 54 | Sidebar session item |
| `C-Step_Node.png` | 190 × 79 | Step node on the orchestration canvas |
| `C-Step_Node-For_Each.png` | 190 × 75 | Penpot variant of the For Each step node; the runtime interface is implemented according to 190 × 79 specification |
| `C-Field_Row.png` | 232 × 46 | Form item row (label + input box) |
| `C-Skin_Preview.png` | 200 × 132 | Skin thumbnail preview |
| `C-ToolCall_Row.png` | 400 × 27 | Tool call row in the message area |
| `C-Thinking_Row.png` | 400 × 25 | Reasoning block row in the message area |
| `C-Artifact_Row.png` | 400 × 26 | Artifact row in the message area |
| `C-Queue_Row.png` | 700 × 28 | Queue entry row above the input area |
| `C-Msg_User.png` | 760 × 49 | User-sent message |
| `C-Human_Banner.png` | 760 × 131 | Human request banner |
| `C-Job_Section_Header.png` | 800 × 114 | Job section header in the message area (one image contains three states: expanded / collapsed in progress / error subsidiary row, line heights 28 / 26; used for multiple job orchestration rounds, not rendered for single job direct conversation round) |
| `C-Subagent_Group_Row.png` | 760 × 294 | Sub-agent group row in the message area (one image contains four states: collapsed in progress / collapsed completed / expanded / internally invisible description row, line heights 32 / 156 / 26) |
| `C-Human_Request_Row.png` | 760 × 483 | Message area question record line (one image includes four statuses: waiting for reply / answered / rejected / canceled, line height 123 / 104) |
| `C-Input_Detail_Drawer.png` | 720 × 3920 | Template steps Enter details drawer (one image contains eleven forms) Formatter line at mobile width (390): 'View prompt' enters viewport in narrow screen with line wrapping; Specifications see components.md "C / Input Detail Drawer") |
| `C-Logo_Conductor.png` | 400 × 400 | Main logo (for display) | | `C-List_Editor.png` | 320 × 85 | List value editor |
| `C-Logo_Mark_17.png` | 17 × 17 | Top bar icon |
| `C-Logo_Mark_40.png` | 40 × 40 | Empty state with icon |
| `C-Composer-Human_Takeover.png` | 800 × 158 | Manual step input area |
| `C-Human_Banner-Declared_Input.png` | 760 × 154 | Manual input step prompt |
| `C-Human_Banner-Declared_Verdict.png` | 760 × 167 | Manual enumeration selection |
| `C-Additional_Input_Item.png` | 720 × 500 | Add the first and last entries, default titles, and save error status |
## Final Draft Source of the Native iPad Client (c_major_ios)
The native iPhone and iPad client is implemented under `c_major/`; see [`c_major/c_major_ios/README.md`](../../c_major/c_major_ios/README.md) for project instructions. Its authoritative visual source is the current branch's [`designs/mobile/screens/campus/README.md`](../mobile/screens/campus/README.md) and the PNG files indexed there. Commit `38a6ed84` records their import and can be used to confirm that the files have not been replaced. Old Glass exports and the S series in this directory are not native-client acceptance references. The S series remains the implementation and acceptance reference for the web client.
The groups related to iPad in the Campus index are as follows:
| Group | Quantity | Content |
| --- | ---: | --- |
| `ipad-workspace` | 117 | 1194 × 834 workspace, 600 pt narrow window, files, manual requests, and live inspection area |
| `ipad-input-terminal` | 37 | Wide-screen input controls, inline queue expansion, attachment overlay, terminal and process switching |
| `ipad-settings` | 29 | Eight categories of iPad settings, as well as edit, confirm, error, and statistics cycle |
| `message-options` | 76 | Shared controls for new sessions and in-session options, keyboard, and interaction state |
| `in-app-browser` | 100 | Side-by-side and full-screen web pages, multiple pages, collapse, login, failure, and recovery |
| `design-system` | 86 | Brand, controls, spacing, keyboard, focus, animation, and accessibility |
Each image must be positioned using grouping, PNG relative path, artboard ID, and logical dimensions together.
Component examples are validated on the actual page; process frames are accepted according to their respective operation branches. Pages that can be navigated independently must be entered and returned from the normal application entry. On 2026-11-25, an itemized list of 568 items was established according to the index; among them, `ipad-workspace` has 2 items with directly positionable product screenshots and have passed, with 115 items pending comparison.
The detailed requirements and existing product screenshot paths can be found in Section 6 of the design document.
## Rules of Use
1. When implementing a web page, first locate the corresponding finalized design image according to the checklist above, and implement the layout and content based on the image.
2. Colors, fonts, border-radius, and common spacing must be taken from the corresponding CSS variables in `design-tokens.md`; dimensions and positions explicitly marked on the artboard can be written into CSS according to the numerical rules in that file.
3. The default state and interactive states of controls must comply with the control specifications in `design-spec.md`.
4. When adding or modifying pages or controls, first draw the finalized version in the Penpot conductor-web file, then export images and update the checklist and documentation here. Scrollable areas must be implemented according to the unified components in `design-spec.md`.
### S2.11 Visual Drawing Board
The table below lists all the finalized Penpot artboards for S2.11. The current Visual version only implements and accepts the desktop artboards: `S2.11`, `S2.11.1`, `S2.11.3`, `S2.11.4`. The three 390 × 844 artboards are reserved as reference for future narrow-screen implementations, and this round must not expand the development and acceptance scope because of these artboards.
| Artboard | Penpot ID | Export Image | Current Scope |
| --- | --- | --- | --- |
| Running and queue | `5692d1be-897c-80fe-8008-f5d2b60579b5` | `screens/S2.11-visual-running.png` | Desktop Benchmark |
| Waiting and Open Message | `5692d1be-897c-80fe-8008-f5d2b7c9306a` | `screens/S2.11.1-visual-waiting.png` | Desktop Benchmark |
| Narrow screen | `5692d1be-897c-80fe-8008-f5d2b97543b2` | `screens/S2.11.2-visual-narrow.png` | Future Reference |
| Composer states | `e0a5f27e-c432-8029-8008-f6b693539bad` | `screens/S2.11.3-visual-composer-states.png` | Desktop States |
| Keyboard and reading | `e0a5f27e-c432-8029-8008-f6b6a3233dc3` | `screens/S2.11.4-visual-accessibility.png` | Desktop States |
| Narrow messages | `e0a5f27e-c432-8029-8008-f6b6dfe9548b` | `screens/S2.11.5-visual-narrow-messages.png` | Future Reference |
| Narrow turn info | `e0a5f27e-c432-8029-8008-f6b6e18bf67c` | `screens/S2.11.6-visual-narrow-turn-info.png` | Future Reference |
When implementing S2.11, it is necessary to read five design documents simultaneously: this document is responsible for the board registration; `design-tokens.md` is responsible for variables; `design-spec.md` is responsible for objects, data, and interaction rules; `navigation.md` is responsible for control destinations; `components.md` is responsible for the composition of scene objects and overlay information areas. Example text and numbers on the board are only for layout purposes; the actual interface must read real sessions, tasks, messages, output blocks, and usage data.
## S3.2 Template Import and Export (work item #301)
S3.2 Completed six finalized Penpot diagrams for the list, export, provider selection, confirmation, errors, and narrow screen, and exported them at 1x resolution. In the list diagram, IMPORT is fixed as ghost, NEW TEMPLATE as primary, with row operations in the order of Edit, Delete, Export. In the exported diagram, `Include provider settings` is fixed as unchecked by default.
The import state is implemented according to [design-spec.md](design-spec.md) 'S3.2 Template Import and Export' and [components.md](components.md) 'Template import wizard'. S3.2.2 registers both single and multiple candidate providers; S3.2.3 registers editable names, selects summaries, and verification results; S3.2.4 registers file reading, metadata, duplicate names, and save failures; S3.2.5 registers empty list entry and 390px layout. All six diagrams use existing colors, fonts, rounded corners, spacing, and Modal components, with no new design variables added.
## S3.7 Statistics Charts (work item #292)
S3.7 has removed the provider token ring chart and the old layout that displayed token types for each provider in five rows.
The current page uses four summary cards, Token trend, Time breakdown, Task time trend, Duration distribution, Provider usage, and Activity. Both Token trend and Provider usage are displayed according to five mutually exclusive types: Input, Cache read, Cache write, Output, and Reasoning; task duration is uniformly divided into Agent execution, Tool calls, and Wait for human.
Master final draft chart [S3.7-settings-statistics.png](screens/S3.7-settings-statistics.png) displays complete data for 7 days;
Status chart [S3.7.1-statistics-states.png](screens/S3.7.1-statistics-states.png) registers a 30-day data table, empty data, insufficient coverage, refresh failures, provider expansion, narrow screen and time-type switching. All charts update together with the page's server and 7d / 30d selection; trend charts share the selected date with Activity, and Time breakdown shares the selected time type with Task time trend. Each chart provides an expandable data table, precise control destinations can be found in [navigation.md](navigation.md) "S3.7 Statistics", component composition, colors, and keyboard operations can be found in [components.md](components.md) "S3.7 Statistics Chart Components".

## Providers Candidate Area Supplement (Multiple provider sequential switching, 2026-11-14)
Agent step adds a `providers` candidate list (interaction and writing specifications see [components.md](components.md)
The “Providers candidate area” and the “C / Step Node” and “C / Job Section Header” were supplemented on 2026-11-14:
The Basic tab’s old single-candidate format with four horizontal fields, Add provider entry, from the second row onward, switch to candidate cards
(grip drag-and-drop sorting, default mark in the first row, row deletion, four independent selections per row); canvas nodes and mobile nodes show the first provider and total number of candidates ×N in the executor row; timeline job chips attempt to append a{n} mark after switching.
**S3.3 / S3.3.1 / C-Step_Node board update and final drawing re-export pending Penpot revision**
(registered on 2026-11-14, musical/README discrepancy table same entry); the new form does not affect existing baseline diagrams—except for the Add provider button, the old format interface remains unchanged, without modifying other areas or existing pixel thresholds.
## StepResponse Consume Supplement (Issue #183)
In the Outputs of S3.3.1 / S3.3.2, add Consume (always / once) under the built-in StepResponse row;
The StepResponse row shares an outer frame with Consume, consistent with the custom output entries.
After the Limit of detector Basic, add StepResponse consume. Reuse existing form controls, with the exact field positions detailed in components.md. The corresponding old final draft diagram does not yet include this configuration; the newly added row and the content below it are considered explicit design deviations for this iteration; do not modify other areas or existing pixel thresholds, and acceptance requires actually opening the page.
### S3.3.4 — Template validation errors

Penpot board `a5f27f67-90b3-8038-8008-f233682c29d3`, exported as [S3.3.4-template-validation.png](screens/S3.3.4-template-validation.png), specifies the red error border and footer navigation. This state variant uses the existing S3.3 board; the previously documented full inspector redesign remains separate.


### Sub-template editor (Issue #248)

The saved-template call controls are specified by these editable Penpot boards on the S3 settings page:

| Board | ID | Export |
| --- | --- | --- |
| S3.3.5 Basic | `2b66c613-add9-80a6-8008-f5123e79852a` | [Basic](screens/S3.3.5-sub-template-basic.png) |
| S3.3.6 I/O | `2b66c613-add9-80a6-8008-f512608b667d` | [I/O](screens/S3.3.6-sub-template-io.png) |
| S3.3.7 Advanced | `2b66c613-add9-80a6-8008-f51261206b62` | [Advanced](screens/S3.3.7-sub-template-advanced.png) |
| S3.3.8 Template level without named inputs | `2b66c613-add9-80a6-8008-f512618cea1a` | [Template level](screens/S3.3.8-sub-template-inputs.png) |
| S3.3.9 States and mobile | `05b9aaf9-3994-8062-8008-f51b220d63c6` | [States](screens/S3.3.9-sub-template-states.png) |
| S3.3.13 Additional inputs | `ff478610-3b95-8076-8008-f73aa339d51d` | [Additional inputs](screens/S3.3.13-additional-inputs-editor.png) |

S3.3.6 places the ordered Additional inputs list before the legacy declared-name Input mapping. S3.3.8 shows Template level without a named inputs editor. S3.3.9 specifies a selected artifact for a called template with no declared inputs and the matching mobile form. The called template remains independent of parent step names.

### Additional inputs editor (Issue #270)

Penpot board `ff478610-3b95-8076-8008-f73aa339d51d`, exported as [S3.3.13-additional-inputs-editor.png](screens/S3.3.13-additional-inputs-editor.png), defines the ordered additional-input list shared by agent, human and sub-template steps. It includes the built-in `Original requirement · Turn input` source, its helper text, the current-turn startup note, two selected inputs, source keys, editable prompt titles, generated heading previews, move and remove actions, the empty state, the artifact-name fallback, the save error, a long value and the 390 px layout.

The S3.3.6 sub-template I/O board uses the same list before Input mapping. Its export now has a height of 890 px so both ordered items and the existing output controls remain visible.

The agent board `613007c9-e650-8079-8008-ded9ec6a825b` and human board `613007c9-e650-8079-8008-ded64dbd98c9` show the same ordered list in their I/O columns. The component board `ff478610-3b95-8076-8008-f73e9999cca3`, exported as [C-Additional_Input_Item.png](components/C-Additional_Input_Item.png), defines the first-item, last-item, missing-title and save-error states.

Issue #249 adds formatted outputs and Format retries to S3.3.6 / S3.3.7, plus:

| Board | ID | Export |
| --- | --- | --- |
| S3.3.10 Transition conversation | `a408edec-5827-8078-8008-f53229da1a6e` | [Transition](screens/S3.3.10-transition-conversation.png) |
| S3.3.11 Mobile transition | `fb34fdd6-5951-8011-8008-f534c01b54d4` | [Mobile interaction](screens/S3.3.11-mobile-transition.png) |
| S3.3.12 Human prompts and save conflict | `f4e31fe5-b60b-8025-8008-f6456431a9b6` | [Prompts and conflict](screens/S3.3.12-human-follow-up-prompts.png) |

Exports use Penpot-generated SVG rasterized at 1× in Chromium with embedded Inter and JetBrains Mono fonts, because the export service falls back to a serif font. The SVG geometry and text remain unchanged. S3.3.5–8 are pixel-comparison targets at the existing 1% threshold; S3.3.8 is 296 × 520 and the other inspector targets remain 296 × 620. S3.3.9 documents selected-input, missing, empty, confirmation, node and shared mobile states. These boards supplement the existing S3.3 canvas rather than changing its routing layout.

### Debug Page (S3.9 / S3.9.1, work item #271)
Desktop Settings adds DEBUG to the left navigation before ABOUT, using a terminal icon and the route `#/settings/debug`; mobile has no corresponding entry. The S3 Settings page in the Penpot `conductor-web` file contains two boards: `S3.9 / Debug` defines the default state and exports to [S3.9-settings-debug.png](screens/S3.9-settings-debug.png), while `S3.9.1 / Debug states` defines the four interaction states and exports to [S3.9.1-debug-states.png](screens/S3.9.1-debug-states.png).
The navigation update required new exports for 11 Settings boards: S3, S3.1, S3.1.1, S3.1.2, S3.2, S3.4, S3.5, S3.6, S3.7, S3.8, and S3.8.1. The S3.6 About board also removes the Web UI directory form and restores the version details with the large centered logo. See [navigation.md](navigation.md) under "S3.9 Debug," [design-spec.md](design-spec.md) under "S3.9 Debug Page," and [components.md](components.md) under "S3.9 Debug Page Reused Components." S3.9 and S3.9.1 remain in the visual comparison matrix with the default 1% limit. Before the current reference images were exported, the two targets measured 1.107% and 3.366% because the submit color, error text, and breadcrumb icon differed from the implementation. The [current calibration table](../../musical/frontend/visual/calibration/README.md#current-target-allowances) records those previous measurements and confirms that the current references require no exception.
## Conductor Website (S4 Series, work item 288)
The S4 series is the finalized version of the conductor website itself: the home page, login, registration, and the service list after logging in. It and the S1–S3 musical consoles are two separate product interfaces: the pages of S4 are directly provided by the conductor server, and the access rules are described in the repository protocol document (`/`, `/login`, `/register` do not require login, `/services` requires a website session cookie, and musical uses the `/p/{service_id}/web/` proxy prefix).
The artboard source file is maintained externally in the **Conductor — iPhone** design file (the same file as the iOS native side), on page **06 · Conductor site**; the musical console's artboard still follows the conductor-web file and remains unchanged. This round of Penpot MCP connections is attached to this file, so the artboards for S4, stand, and iOS are all in this file, with the following artboard IDs:
| Canvas | Penpot ID | Export Image |
| --- | --- | --- |
| S4 / Site home | `370e516b-7936-80c2-8008-fc7b3bb8f357` | [S4-site-home.png](screens/S4-site-home.png) |
| S4.1 / Login | `370e516b-7936-80c2-8008-fc7b5295a56b` | [S4.1-site-login.png](screens/S4.1-site-login.png) |
| S4.1.1 / Login · Password only | `6e8fd131-8b31-809b-8009-00062630516c` | [S4.1-site-login-password.png](screens/S4.1-site-login-password.png) |
| S4.1.2 / Login · One provider | `6e8fd131-8b31-809b-8009-000626341396` | [S4.1-site-login-one-provider.png](screens/S4.1-site-login-one-provider.png) |
| S4.1.3 / Login · Provider error | `6e8fd131-8b31-809b-8009-000626376f9c` | [S4.1-site-login-error.png](screens/S4.1-site-login-error.png) |
| S4.2 / Register | `370e516b-7936-80c2-8008-fc7b531e521c` | [S4.2-site-register.png](screens/S4.2-site-register.png) |
| S4.3 / Services | `370e516b-7936-80c2-8008-fc7b6c0ace4e` | [S4.3-site-services.png](screens/S4.3-site-services.png) |
| S4.3.1 / Services empty | `370e516b-7936-80c2-8008-fc7b6cae23dd` | [S4.3.1-site-services-empty.png](screens/S4.3.1-site-services-empty.png) |
| S4.3.2 / Delete service confirm | `370e516b-7936-80c2-8008-fc7b8e2ae20b` | [S4.3.2-site-delete-confirm.png](screens/S4.3.2-site-delete-confirm.png) |
| S4.4 / Device authorization | `d0445282-5e97-80a7-8008-fd2e6a5a696a` | [S4.4-site-device-authorization.png](screens/S4.4-site-device-authorization.png) |

The export method is consistent with existing agreements: Penpot artboards are exported at 1x resolution. The homepage is 1440 × 2200, while the main login image and three state images are 1440 × 900. Fonts used are Inter and JetBrains Mono. The S4 homepage and login artboards were updated with finalized designs on 2026-11-25; page specifications can be found in [design-spec.md](design-spec.md) under "S4 Conductor Website," the destination of controls is listed in [navigation.md](navigation.md) under "S4 Conductor Website," and reusable components are detailed in [components.md](components.md) under "Conductor Website Components."
Page-level key points (see the above specification items for details):
- The homepage and login pages in this round of updates will consistently use the 16 color variables of the Paper skin, and no skin change entry will be provided; Fonts,
  All rounded corners and spacing are taken from 'design-tokens.md', with no new additions. The remaining S4 pages retain their existing styles.
- Artboard Records: Registration, service list, and device authorization confirm that Artboard aligned with the final drawing on 2026-11-23; Home and Login
  The main image and three login status images were updated on 2026-11-25. Top bar and empty status
  The logo mark is a simplified vector chip (accent background, dark baton, simplified shape), and the same chip is already used in the artboard
  Replace the original 50×50 logo path. For subsequent changes, first change the Penpot artboard and then re-export; Finalize the SVG at the same time
  Reserved as the rebuild source (fault recovery path) of the artboard.
- Homepage display template editing, task execution, capability descriptions, and a download directory for six platforms; The top bar provides page positioning, login, and more
  Download portal. Only macOS arm64 and Linux installation packages display download arrows. Service list shows name, online status,
  Last connection time, opening the web, and deleting services; Offline services cannot be opened but can be deleted; When there is no service, the artboard is displayed in an empty state.
- Delete service reuse in Confirm Modal form, with the action 'DELETE /api/conductor/devices/{device_id}';
  After success, the list entry is removed, and Podium itself continues to run locally.
- Device authorization confirmation page (S4.4) service stand 'Sign in...' and Podium CLI login: Skips without login
  '/login', the page displays the device name and approved access scope, 'POST /api/conductor/device-codes/approve'
  Approval completed; Opening the page itself does not trigger approval, 409 / 404 / 400 shows error lines in the card. Control destination and
  Specifications are found in the "S4.4" entries for navigation.md and design-spec.md.
- Session expired (401) reverts to '/login'; after successful login, return to the original page; Form errors are displayed below the fields
  `code · message',429 shows the remaining waiting seconds.
