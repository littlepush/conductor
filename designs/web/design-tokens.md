# Design Variables (design tokens)
This document lists all the design variables defined in the design draft: colors, fonts, border-radius, and spacing. When implementing the web interface, colors, fonts, border-radius, and spacing must be taken from here, and no new values are allowed.
Color variables are divided into eight groups according to the skin and can be switched through the theme axis `skin`. There are eight built-in skins: `terminal` (default, fluorescent green), `phantom` (dark, electric cyan), `paper` (light, paper), as well as five dark skins: `ember` (based on Monokai), `orchid` (based on Dracula), `glacier` (based on Nord), `dusk` (based on Tokyo Night), and `slate` (based on One Dark Pro) added on 2026-11-11. Changing the skin only changes the colors, not the fonts, font sizes, border radii, spacing, or layout. Custom skins (stored in podium) reuse the same set of 16 variable keys, and the rules for values can be found at the end of this section.
## 1. Color Variables
### 1. Variables That Change with Skin (16)
The usage of 16 variables under each skin is fixed, and their values are listed in separate tables for each skin:
| Variable Name | Purpose |
| --- | --- |
| `bg-base` | Page background color |
| `bg-panel` | Sidebar, card background, message item background |
| `bg-elevated` | Floating layer, dropdowns, selected row |
| `bg-inset` | Input box, inset |
| `border-subtle` | Divider, default border |
| `border-strong` | Emphasized border, floating layer border |
| `text-primary` | Primary text |
| `text-secondary` | Secondary text, block title |
| `text-dim` | Auxiliary text, placeholder |
| `accent` | Main accent, focus, primary action button |
| `accent-soft` | Selected background (tab, chip, row) |
| `ok` | Online, success |
| `warn` | Warning, draft mark, manual request |
| `err` | Error, failure, danger |
| `err-soft` | Dangerous operation background (danger button hover, confirm dialog button hover) |
| `info` | Information, link auxiliary |
#### terminal (default, fluorescent green)
| Variable Name | Value |
| --- | --- |
| `bg-base` | `#0A0E0A` |
| `bg-panel` | `#0E140E` |
| `bg-elevated` | `#141C14` |
| `bg-inset` | `#070A07` |
| `border-subtle` | `#1D281D` |
| `border-strong` | `#2E4030` |
| `text-primary` | `#D8E6D8` |
| `text-secondary` | `#8DA68D` |
| `text-dim` | `#54684F` |
| `accent` | `#4AFF8A` |
| `accent-soft` | `#16301F` |
| `ok` | `#4AFF8A` |
| `warn` | `#FFB84A` |
| `err` | `#FF5F5F` |
| `err-soft` | `#FF5F571F` |
| `info` | `#4AC8FF` |
#### phantom (dark, electric cyan)
| Variable Name | Value |
| --- | --- |
| `bg-base` | `#0B0B14` |
| `bg-panel` | `#10101C` |
| `bg-elevated` | `#171728` |
| `bg-inset` | `#080812` |
| `border-subtle` | `#24243E` |
| `border-strong` | `#38385C` |
| `text-primary` | `#E4E4F6` |
| `text-secondary` | `#9595BA` |
| `text-dim` | `#5D5D82` |
| `accent` | `#5AE0FF` |
| `accent-soft` | `#12303C` |
| `ok` | `#5AFFC8` |
| `warn` | `#FFB84A` |
| `err` | `#FF6A8A` |
| `err-soft` | `#FF6B8A1F` |
| `info` | `#8A7AFF` |
#### paper (bright color, paper surface)
| Variable Name | Value |
| --- | --- |
| `bg-base` | `#F2F0E9` |
| `bg-panel` | `#FAF8F2` |
| `bg-elevated` | `#FFFFFF` |
| `bg-inset` | `#E9E6DC` |
| `border-subtle` | `#DCD8CC` |
| `border-strong` | `#C2BDAE` |
| `text-primary` | `#242720` |
| `text-secondary` | `#5D6152` |
| `text-dim` | `#9A9E8B` |
| `accent` | `#0E7A3D` |
| `accent-soft` | `#DDEEDD` |
| `ok` | `#1D8A4C` |
| `warn` | `#B06900` |
| `err` | `#C23A3A` |
| `err-soft` | `#C6282814` |
| `info` | `#2266CC` |
#### ember (Reference Monokai: warm charcoal background, fluorescent yellow main highlight)
| Variable Name | Value |
| --- | --- |
| `bg-base` | `#1D1E18` |
| `bg-panel` | `#242520` |
| `bg-elevated` | `#2E2F27` |
| `bg-inset` | `#161711` |
| `border-subtle` | `#34352B` |
| `border-strong` | `#4A493E` |
| `text-primary` | `#F4F4EE` |
| `text-secondary` | `#A6A499` |
| `text-dim` | `#75715E` |
| `accent` | `#FFD866` |
| `accent-soft` | `#383115` |
| `ok` | `#A6E22E` |
| `warn` | `#FD971F` |
| `err` | `#F92672` |
| `err-soft` | `#F926721F` |
| `info` | `#66D9EF` |
#### orchid (reference Dracula: deep purple night base, violet as the main highlight)
| Variable Name | Value |
| --- | --- |
| `bg-base` | `#191A24` |
| `bg-panel` | `#1F202B` |
| `bg-elevated` | `#2A2C3A` |
| `bg-inset` | `#14151E` |
| `border-subtle` | `#303348` |
| `border-strong` | `#44475A` |
| `text-primary` | `#F1F1F7` |
| `text-secondary` | `#A3AAC6` |
| `text-dim` | `#6272A4` |
| `accent` | `#BD93F9` |
| `accent-soft` | `#302A4D` |
| `ok` | `#50FA7B` |
| `warn` | `#FFB86C` |
| `err` | `#FF5555` |
| `err-soft` | `#FF55551F` |
| `info` | `#8BE9FD` |
#### glacier (Refer to Nord: cool blue-gray base, icy teal as main accent)
| Variable Name | Value |
| --- | --- |
| `bg-base` | `#262B35` |
| `bg-panel` | `#2E3440` |
| `bg-elevated` | `#3B4252` |
| `bg-inset` | `#20252E` |
| `border-subtle` | `#3A4150` |
| `border-strong` | `#4C566A` |
| `text-primary` | `#ECEFF4` |
| `text-secondary` | `#A7B1C2` |
| `text-dim` | `#6F7D94` |
| `accent` | `#88C0D0` |
| `accent-soft` | `#2C3E49` |
| `ok` | `#A3BE8C` |
| `warn` | `#EBCB8B` |
| `err` | `#BF616A` |
| `err-soft` | `#BF616A1F` |
| `info` | `#81A1C1` |
#### dusk (Reference Tokyo Night: deep night blue background, clear blue main highlight)
| Variable Name | Value |
| --- | --- |
| `bg-base` | `#14141D` |
| `bg-panel` | `#1A1B26` |
| `bg-elevated` | `#24283B` |
| `bg-inset` | `#0F0F16` |
| `border-subtle` | `#292E42` |
| `border-strong` | `#414868` |
| `text-primary` | `#C8D3F5` |
| `text-secondary` | `#9AA5CE` |
| `text-dim` | `#565F89` |
| `accent` | `#7AA2F7` |
| `accent-soft` | `#20304F` |
| `ok` | `#9ECE6A` |
| `warn` | `#E0AF68` |
| `err` | `#F7768E` |
| `err-soft` | `#F7768E1F` |
| `info` | `#7DCFFF` |
#### slate (Reference One Dark Pro: neutral slate background, clear sky blue main highlight)
| Variable Name | Value |
| --- | --- |
| `bg-base` | `#21252B` |
| `bg-panel` | `#282C34` |
| `bg-elevated` | `#333842` |
| `bg-inset` | `#1B1E24` |
| `border-subtle` | `#353B45` |
| `border-strong` | `#4D5566` |
| `text-primary` | `#DCDFE4` |
| `text-secondary` | `#9DA5B4` |
| `text-dim` | `#5C6370` |
| `accent` | `#61AFEF` |
| `accent-soft` | `#26344A` |
| `ok` | `#98C379` |
| `warn` | `#E5C07B` |
| `err` | `#E06C75` |
| `err-soft` | `#E06C751F` |
| `info` | `#C678DD` |
#### Custom Skin Color Key
Custom skins (stored in podium, api.md §4.8) reuse the above 16 variable keys, with the key names consistent and without addition or deletion; each value is a 6- or 8-digit hexadecimal color starting with `#` (8 digits are used for values like `err-soft` that have transparency). The five sets of skins added on 2026-11-11 derive color schemes from the iconic background colors, accent colors, and status colors of various brands, and are redefined according to the 16-variable structure and contrast requirements of this project, without copying any theme files byte by byte.

### 2. Fixed masks that do not change with the skin (2 pcs)
| Variable Name | Purpose | Value |
| --- | --- | --- |
| `scrim` | Modal overlay | `#00000099` |
| `scrim-soft` | Drawer backdrop | `#00000066` |
### 3. Translucent Glass Effect Variables (3, not affected by skin)
| Variable Name | Value | Purpose |
| --- | --- | --- |
| `glass-fill` | `#FFFFFF12` | Glass background |
| `glass-fill-hover` | `#FFFFFF1E` | Glass background (hover) |
| `glass-stroke` | `#FFFFFF2E` | Glass border |
### 4. Server Group Colors (6, not skin-dependent)
The sidebar is grouped by server, with a different color for each service type:
| Variable Name | Value | Corresponding Service |
| --- | --- | --- |
| `svc-codebase` | `#A78BFA` | codebase |
| `svc-registry` | `#22D3EE` | registry |
| `svc-devbox` | `#34D399` | devbox |
| `svc-dns` | `#FBBF24` | dns |
| `svc-ce` | `#60A5FA` | ce |
| `svc-iam` | `#F472B6` | iam |
## 2. Fonts
| Variable Name | Value | Usage |
| --- | --- | --- |
| `font-display` | JetBrains Mono | Labels, data, terminal |
| `font-mono` | JetBrains Mono | Code, monospaced data |
| `font-body` | Inter | Body text, dialogue |
| `font` | Noto Sans SC | Global default fallback font |
The font is not open for user customization and comes built into the Web package, ensuring a consistent terminal texture.
### Font Size Hierarchy (Font Levels)
| Font Size | Usage |
| --- | --- |
| 8.5 | Notes |
| 9.5 | Field Labels (Sentence case, letter spacing 0; the all-uppercase with letter spacing 1 style is obsolete) |
| 10 – 11 | Data Values |
| 11.5 | Small Body Text |
| 13 | Body Text |
| 20 | Page Title |
Font weight: Use 700 (bold) for field labels, and regular for the rest.
## 3. Rounded Corners
Design draft variable value:
| Variable Name | Value |
| --- | --- |
| `radius-card` | 16 |
| `radius-ctl` | 10 |
| `radius-pill` | 99 (pill, fully rounded) |
| `radius-row` | 3 (row, small block) |
| `radius-panel` | 4 (button, panel) |
| `radius-page` | 8 (page card) |
| `radius-chip` | 14 (chip) |
| `radius-icon` | 22.5% of the side length (only static icons like favicons use corner radius as a percentage of side length; controls within the page do not) |
Corner radius levels in the control specifications:
For new pages, use `radius-row`, `radius-panel`, `radius-page`, and `radius-chip` according to their purpose. The existing `radius-card`, `radius-ctl`, and `radius-pill` are retained for controls using the old specifications; you cannot treat the 16 of `radius-card` as r8, nor the 10 of `radius-ctl` as r4.
| Gear | Usage |
| --- | --- |
| r3 | Lines, small pieces |
| r4 | Buttons, panels |
| r8 | Page tabs |
| r14 | Capsule chip |
## 4. Spacing
Design draft variable value:
| Variable Name | Value |
| --- | --- |
| `space-xs` | 8 |
| `space-sm` | 12 |
| `space-md` | 16 |
| `space-lg` | 24 |
| `space-6` | 6 |
| `space-10` | 10 |
| `space-14` | 14 |
| `space-20` | 20 |
| `space-32` | 32 |
| `space-44` | 44 |
Common layout spacing (from the skin composition specifications): 6 / 8 / 10 / 12 / 14 / 16 / 20 / 24 / 32 / 44. The existing `space-xs`, `space-sm`, `space-md`, and `space-lg` correspond to 8, 12, 16, 24 respectively; the rest use variables named after the numbers.
CSS writing: Colors and fonts should only use variables from this file; border-radius should use `--radius-*` according to its purpose; commonly used spacing above should use `--space-*`. Control dimensions, page padding, chart geometry, etc., clearly marked on the design board, can be written directly in `px`, but the design board and the source value must be noted in adjacent comments. Values added solely to match old screenshots are not considered design values and the Penpot board must be updated first. The `50%` border-radius and zero value for circular legends do not require variables.
Layout Reference Value:
| Item | Value |
| --- | --- |
| Sidebar width | 224 – 264 (264 for S2, can collapse to a narrow 52) |
| Maximum width of S2 content column | 800, horizontally centered within the main column |
| S3 content column | Full width |
| Right panel (inspector) | 296 |
| Bottom terminal panel | Height 280, full page width |
| File view drawer | Width 720, full height on the right |
## 5. State Semantics
The status colors correspond to the following meanings and should not be changed during implementation:
| Status | Color |
| --- | --- |
| Running | `accent` |
| Waiting for human | `warn` hollow ring with breathing animation (opacity alternates between 1 and 0.35, cycle 1.8s; sidebar dot outer diameter 10, border 2, session header and mobile status line prefix ring smaller version; animation stops when the system reduces dynamic effects, keeping the ring shape) |
| Failed | `err` |
| Human request | `warn` outline |
| Final delivery | `accent` outline |
| Input box focus / error | `border-strong` highlight / `err` |
Outline only conveys semantics: Only state highlights and input states (focus, error) use outlines, while all others use only background layering (`bg-panel` / `bg-elevated`).
## Visual Mode Values
S2.11 The series does not add new colors, fonts, rounded corners, or commonly used spacing. Visual uses the same set of semantic variables across all skins and cannot write the specific color values of the terminal skin into the components.
| Visual Content | Variable Rules |
| --- | --- |
| Scene base and ground grid | Use `bg-base` for the scene base, `bg-inset` / `border-subtle` for the ground and grid; the grid expresses only distance, not task status |
| Provider, Message, Reasoning, Tool orbs | Main color taken from `info` / `accent`; status is still overridden according to the status semantics table in this document, do not generate new colors based on the number of objects |
| Output cubes and trajectory hints | Reuse `accent` / `info`; cube size and transparency do not indicate tokens, word count, quality, or success rate |
| Messages standalone cards | Each card uses `bg-panel`, `border-subtle`, `text-primary` / `text-secondary` / `text-dim`; maintain transparency between cards without adding a full-column background |
| Turn info | Front uses `bg-panel`, offset layers expressing depth use `bg-elevated`, separators and bar graphs only use existing borders and status variables |
| Input area | Fully reuse S2 Composer’s colors, fonts, border radius, spacing, and SEND / STOP / QUEUE states; do not add Visual-specific variants |
| Selection and keyboard focus | Selection uses `accent-soft`, focus uses `border-strong` / `accent`; must retain text labels or accessible names |
| Manual wait, failure, completion | Use `warn`, `err`, `ok` respectively; stop animations when reducing dynamic effects, but keep colors, graphics, and text statuses |
Three-dimensional depth is expressed only through existing base color layering, outlines, transparency, scaling, and shadows. Shadows, transparency, and scaling cannot be used as the sole data indicators. The Visual canvas belongs to the content area; Messages, Turn info, scene control, and input areas use levels 1–20, while detailed pop-ups and subsequent narrow screen drawers continue to use global levels 40/50, without setting additional level values.
## 6. Layer Layering (z-index)
Floating layers are categorized by purpose and assigned levels. New floating layers will take the level from nearby entries in the table and are not allowed to introduce new values; elements of the same level do not overlap each other, and if they do overlap, the rendering order ensures that the element meant to be on top is rendered last.
| Value | Layer | Example Usage (Values are current; any changes must be synchronized with this table) |
| --- | --- | --- |
| 1 – 20 | Inside Content Area | Floating scrollbar in message area (5), internal overlay in input area (20) |
| 30 | Dropdown / Panel | Select dropdown, bottom terminal panel |
| 35 | Column Overlay | Collapsed narrow track/stripe of left and right columns in the console (including hover-expanded overlay) |
| 40 | Top Bar / Header Dropdown / Drawer | TopBar, conversation header menu (needs to cover column overlay, thus higher than 35), full-screen drawer backdrop (file viewer drawer, etc.) |
| 50 | Pop-up | Modal full-screen backdrop (confirmation popup, open conversation popup) |
| 60 | Full-Screen Overlay / Tooltip Follow | Settings center overlay, Tooltip |
| 90 | Global Light Notification | Toast |
Rules:
1. Full-screen overlays (drawers, pop-ups, settings center overlays) must cover both the left and right columns (including collapsed narrow track / narrow bar) and the content area. The narrow track / narrow bar was previously 60, covering the drawer (40) and pop-up (50) (issue #94, user feedback on 2026-11-09), and as of 2026-11-09, it is included in the 35 "column overlay" category.
2. Column overlays must cover all elements inside the content area (≤ 20) to ensure that panels are fully visible when expanded on hover.
3. On mobile pages (mobile/), the z-index values are determined independently and do not use this table.
## 7. S4 conductor website value conventions (work items 288, 302)
S4 series pages are provided directly by the service in the separate `conductor-site` repository, without offering a skin-change entry and without adding new design variables. The S4 homepage and the S4.1 login page use the 16 color variables of the 'One, 1' paper. The homepage capability bar, according to the finalized design, uses terminal's `bg-base`, `border-strong`, `text-primary`, `text-secondary`, and `accent` within its own scope. Other S4 pages, such as registration, service list, and device authorization confirmation, continue to use terminal and do not change with the homepage and login page.
The homepage and login page continue to reuse the fonts, font hierarchy, border radius, and spacing of this file. The homepage main title uses Inter 600; step numbers, captions, and provider labels use JetBrains Mono. The login page title and provider button text use Inter, while data input uses JetBrains Mono. The finalized design clearly specifies an 82px top bar, 40px homepage logo, 61px homepage main title, 430px above-the-fold text column, 70px column spacing, 400px login card, 44px login controls, and 22px provider labels as page measurements, with sources listed in the corresponding entries of `design-spec.md`. Page specifications can be found in `design-spec.md` under 'S4 conductor website', control destinations in `navigation.md` under 'S4 conductor website', and component states and finalized design indexes are listed in `components.md` under 'Conductor website components' and `README.md` under 'Conductor website (S4 series)' respectively. Current approved images are maintained under `designs/web/screens/` in the `conductor-site` repository.
