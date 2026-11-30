# Campus Style · iPhone and iPad Design Draft
A total of 568 PNGs, arranged according to Penpot files and pages. Click on the artboard name to open a screenshot in its original size. The dimensions in the table are in PNG pixels, and the artboard ID is used to verify artboards with the same name or to update exported images.
| Penpot File | Number of Artboards |
| --- | ---: |
| [Campus · iPhone](#iphone) | 123 |
| [Campus · iPad Workspace](#ipad-workspace) | 117 |
| [Campus · iPad Input & Terminal](#ipad-input-terminal) | 37 |
| [Campus · iPad Settings](#ipad-settings) | 29 |
| [Campus · Message Options](#message-options) | 76 |
| [Campus · In-App Browser](#in-app-browser) | 100 |
| [Campus · Design System](#design-system) | 86 |
## Usage and Acceptance Status
This index is the only visual source for the native iPhone and iPad of `c_major_ios`. When approving an image, it is necessary to record the index grouping, PNG relative path, artboard ID, and logical size at the same time; files with the same name or reused artboard IDs cannot alone determine the approval object. Approval reads PNGs from the current branch; the submission `38a6ed84` is the import record of these PNGs and is only used to confirm that the files have not been replaced. Old Glass export batches, the M series for mobile web, and the S series for desktop web are not used for native client approval.
The figures in the index are divided into three categories:
- Component examples are used to check local styles, sizes, and control states, and do not require an independent navigation entry; they should be verified on the pages where the component is actually used.
- Process frames are used to check the state changes in a clearly defined operation branch; each branch should have a prepared starting state, and images from different pages or options must not be connected into a single operation sequence.
- Pages that can be navigated independently must be reached through the normal application entry, checking the full page structure and interactions, and then returning or closing to go back to the original position; standalone test views cannot be used as a substitute.
| Index Group | Component Example | Process Frame | Independently Navigable Page | Total | Acceptance Status as of 2026-11-25 |
| --- | ---: | ---: | ---: | ---: | --- |
| iphone | 8 | 12 | 103 | 123 | 2 items passed, 121 items pending comparison, 0 items differ |
| ipad-workspace | 11 | 8 | 98 | 117 | 2 items passed, 115 items pending comparison, 0 items differ |
| ipad-input-terminal | 11 | 0 | 26 | 37 | 0 items passed, 37 items pending comparison, 0 items differ |
| ipad-settings | 0 | 0 | 29 | 29 | 7 items passed, 22 items pending comparison, 0 items differ |
| message-options | 4 | 4 | 68 | 76 | 0 items passed, 76 items pending comparison, 0 items differ |
| in-app-browser | 12 | 0 | 88 | 100 | 0 items passed, 100 items pending comparison, 0 items differ |
| design-system | 56 | 23 | 7 | 86 | 0 items passed, 86 items pending comparison, 0 items differ |
| **Total** | **102** | **47** | **419** | **568** | **11 items passed, 557 items pending comparison, 0 items differ** |
The three full-page images prioritized for review are 'iPhone/03-iPhone/connection-test-passed.png',
'ipad-workspace/04-ipad/first-connection.png' and
'ipad-workspace/04-ipad/split-view-compact-ipad.png', all three passed. There are others
The remaining comparison set includes the Appearance, Templates, Extensions,
Storage, 7-day Statistics, 30-day Statistics, and About settings pages on iPad,
plus the Open Session flow on iPhone. The remaining items require product
screenshots captured in matching conditions and compared with this index.
The three Clear, Back to session, and Delete everything local buttons for Storage have been finalized according to this directory
Correction; The center spacing of three rows has been adjusted to 94 pt, the Clear size has been adjusted to 112 × 34 pt, and it has been adjusted
Retake the screenshot from the normal entry point for comparison.
Differences in system status bar, system keyboard, Home indicator, and system font rendering should be recorded separately and not used
Ignore the font size, word weight, line height, safe zones, or occlusion issues of the app.
<a id="iphone"></a>

## Campus · iPhone

### 00 · Campus / Live session

| Artboard | PNG Size | Artboard ID |
| --- | ---: | --- |
| [Session / Read · 00:02](iphone/00-campus-live-session/session-read-00-02.png) | 402 × 874 | `a24cd98e-8b66-4fc1-8ff1-229040ab5a52` |
| [Session / Write · 00:06](iphone/00-campus-live-session/session-write-00-06.png) | 402 × 874 | `529ccfea-15f1-40c8-b964-38098c881dd8` |
| [Session / Review · 00:10](iphone/00-campus-live-session/session-review-00-10.png) | 402 × 874 | `4a472de5-8976-40c9-b5b3-a15622b425fb` |
| [Session / Completed · 00:14](iphone/00-campus-live-session/session-completed-00-14.png) | 402 × 874 | `e7c700b6-b201-47a3-839e-cc557ecf64a1` |
| [Details / Read · 00:02](iphone/00-campus-live-session/details-read-00-02.png) | 402 × 874 | `d91ae384-981e-430f-964e-cbd5abedb9a4` |
| [Details / Write · 00:06](iphone/00-campus-live-session/details-write-00-06.png) | 402 × 874 | `2b976604-01ad-4286-8c29-470633b316f2` |
| [Details / Review · 00:10](iphone/00-campus-live-session/details-review-00-10.png) | 402 × 874 | `fbe22bc3-673a-4e90-b48c-9b967fc0d10f` |
| [Details / Completed · 00:14](iphone/00-campus-live-session/details-completed-00-14.png) | 402 × 874 | `187a69b8-5f39-42b7-b0a7-daa5359d56d3` |
| [Session / Completed · 00:14 · Auto choose On](iphone/00-campus-live-session/session-completed-00-14-auto-choose-on.png) | 402 × 874 | `41633a34-9198-4df5-a250-add0ee6854ba` |
| [Session / Read · 00:02 · Auto choose On](iphone/00-campus-live-session/session-read-00-02-auto-choose-on.png) | 402 × 874 | `7bfdf55a-53e9-4f61-a300-b95208b78703` |
| [Session / Write · 00:06 · Auto choose On](iphone/00-campus-live-session/session-write-00-06-auto-choose-on.png) | 402 × 874 | `07eb0c42-d06b-47ee-a471-9d3a942dfa1f` |
| [Session / Review · 00:10 · Auto choose On](iphone/00-campus-live-session/session-review-00-10-auto-choose-on.png) | 402 × 874 | `5e15aa79-e12f-40a1-a877-be3a417ec750` |

### 02 · Components

| Artboard | PNG size | Artboard ID |
| --- | ---: | --- |
| [Composer / iPhone / Campus Night] (iphone/02-components/composer-iphone-campus-night.png) | 382 × 78 | `9adac8f5-1fa2-407a-a4af-fd4c5eb8e599` |
| [Subagent group / iPhone / Campus Night] (iphone/02-components/subagent-group-iphone-campus-night.png) | 370 × 210 | `2926a834-da5a-488f-af53-ee3298c3b29b` |
| [User input / iPhone / Campus Night] (iphone/02-components/user-input-iphone-campus-night.png) | 370 × 58 | `38627c1a-c3ae-4d15-a448-13fc5a8a7d2c` |
| [Session title / iPhone / Campus Night] (iphone/02-components/session-title-iphone-campus-night.png) | 402 × 56 | `2513f1bf-46e8-438a-a9aa-e8617227a874` |
| [Composer / iPhone / Campus] (iphone/02-components/composer-iphone-campus.png) | 382 × 78 | `97117811-2f69-4685-a165-89a411acc22c` |
| [Subagent group / iPhone / Campus](iphone/02-components/subagent-group-iphone-campus.png) | 370 × 210 | `bd1dd6ef-8128-471f-a26a-7ab0062b3e68` |
| [User input / iPhone / Campus](iphone/02-components/user-input-iphone-campus.png) | 370 × 58 | `e4cc6ccd-c307-4b41-a919-989dead6dba5` |
| [Session title / iPhone / Campus](iphone/02-components/session-title-iphone-campus.png) | 402 × 56 | `7ff5ba57-a0fe-44ff-a9d7-0f4adbec08fa` |

### 03 · iPhone

The Sessions / Opened and Sessions / Empty boards place Sessions in the navigation bar. Settings and New session share the same system toolbar style as the two actions on the session detail page. Server selection is in Settings > Servers. The Settings boards use system navigation and keep account sign-in on a page with a back button.

| Artboard | PNG size | Artboard ID |
| --- | ---: | --- |
| [Running session / Campus Night] (iphone/03-iphone/running-session-campus-night.png) | 402 × 874 | `f957a49b-343e-4a6f-a37a-43d7ee310d96` |
| [Running session / Campus] (iphone/03-iphone/running-session-campus.png) | 402 × 874 | `f4fee6d8-3b2a-43e8-a647-6b5e397e127e` |
| [Sessions / Opened] (iphone/03-iphone/sessions-opened.png) | 402 × 874 | `cf36dac1-ca2c-4fe2-aed1-0d7e7a78b0f2` |
| [Sessions / Empty](iphone/03-iphone/sessions-empty.png) | 402 × 874 | `83d23478-60f6-46e9-a0db-167e31290b85` |
| [Settings / Campus](iphone/03-iphone/settings-campus.png) | 402 × 874 | `94aab3bb-269e-8097-8009-04f33c7d1e45` |
| [Settings / Campus Night](iphone/03-iphone/settings-campus-night.png) | 402 × 874 | `94aab3bb-269e-8097-8009-04f33d5085e8` |
| [Settings / Servers / Campus Night](iphone/03-iphone/settings-servers-campus-night.png) | 402 × 874 | `3714fe7d-167d-80ea-8009-056fed1bf668` |
| [Settings / Sign in to Conductor / Campus Night](iphone/03-iphone/settings-sign-in-conductor-campus-night.png) | 402 × 874 | `3714fe7d-167d-80ea-8009-056df730075e` |
| [Open session] (iphone/03-iphone/open-session.png) | 402 × 874 | `7a88577f-26fd-4ea3-a289-4f5f0a855ec6` |
| [Connection / Test passed] (iphone/03-iphone/connection-test-passed.png) | 402 × 874 | `fc86be61-55d4-45bd-a706-45b474bbed9e` |
| [Conductor sign-in / Campus] (iphone/03-iphone/conductor-sign-in-campus.png) | 402 × 874 | `370e516b-7936-80c2-8008-fc7ac21537d4` |
| [Conductor sign-in / Campus Night](iphone/03-iphone/conductor-sign-in-campus-night.png) | 402 × 874 | `370e516b-7936-80c2-8008-fc7ac22ac8d3` |
| [Conductor services / Empty / Campus Night](iphone/03-iphone/conductor-services-empty-campus-night.png) | 402 × 874 | `370e516b-7936-80c2-8008-fc7aea195c2e` |
| [Conductor services / Campus Night](iphone/03-iphone/conductor-services-campus-night.png) | 402 × 874 | `370e516b-7936-80c2-8008-fc7adfbbd337` |
| [Conductor services / Token expired / Campus Night](iphone/03-iphone/conductor-services-token-expired-campus-night.png) | 402 × 874 | `370e516b-7936-80c2-8008-fc7af455e008` |
| [Conductor account / Campus Night](iphone/03-iphone/conductor-account-campus-night.png) | 402 × 874 | `370e516b-7936-80c2-8008-fc7ad0ac55c5` |
| [New session / Working directory](iphone/03-iphone/new-session-working-directory.png) | 402 × 874 | `e2d3d008-4297-4069-adee-662c9624af72` |
| [Human Request / Waiting](iphone/03-iphone/human-request-waiting.png) | 402 × 874 | `27304fe7-78b5-4acf-a3d6-dde64d3223a5` |
| [Human Request / Answer](iphone/03-iphone/human-request-answer.png) | 402 × 874 | `397c5dbe-26a8-4a0f-a977-b53c70cebad2` |
| [Submit verdict](iphone/03-iphone/submit-verdict.png) | 402 × 874 | `2922cb69-dc1d-4b93-afea-447e4b7da319` |
| [Queue / Deck · open](iphone/03-iphone/queue-deck-open.png) | 402 × 874 | `fbd18630-4506-4278-aef7-0a4739b3f8ad` |
| [Queue / Deck · collapsing](iphone/03-iphone/queue-deck-collapsing.png) | 402 × 874 | `a808ce03-44eb-80d2-8008-fc75e47998e9` |
| [Queue / Deck · tall](iphone/03-iphone/queue-deck-tall.png) | 402 × 874 | `a808ce03-44eb-80d2-8008-fc75e4645cdc` |
| [Queue / Edit in composer](iphone/03-iphone/queue-edit-in-composer.png) | 402 × 874 | `0c6c715c-a18c-488c-a36b-755bfca4c55b` |
| [Stop this turn?](iphone/03-iphone/stop-this-turn.png) | 402 × 874 | `cc54a12b-ede3-4606-ad51-bee83cbe14b9` |
| [cody](iphone/03-iphone/cody.png) | 402 × 874 | `c1410908-ff23-4cb6-a537-af58253f414a` |
| [File Viewer / Session files](iphone/03-iphone/file-viewer-session-files.png) | 402 × 874 | `f45e81cc-1024-472f-af5d-ef4f4a8f3fc4` |
| [Browse files](iphone/03-iphone/browse-files.png) | 402 × 874 | `f2f0e910-f455-4ac1-a7df-d32d29f2f4a5` |
| [File Viewer / payment-refactor.md](iphone/03-iphone/file-viewer-payment-refactor-md.png) | 402 × 874 | `ea87357d-1025-4259-a6f2-e15e0f183cd2` |
| [File Viewer / migration.png](iphone/03-iphone/file-viewer-migration-png.png) | 402 × 874 | `9de41b64-0ee1-4ee8-ae81-fb7f33301137` |
| [Composer / Attachment list](iphone/03-iphone/composer-attachment-list.png) | 402 × 874 | `11d04df4-bfe9-4904-a8bf-0fba3cdbc6e3` |
| [Server terminal / ANSI output](iphone/03-iphone/server-terminal-ansi-output.png) | 402 × 874 | `c90788ef-5e36-4da5-a399-d96a3f657529` |
| [Server terminal / Exited](iphone/03-iphone/server-terminal-exited.png) | 402 × 874 | `b6b68847-7d76-49b8-a3de-5d2207c91016` |
| [Sessions / Empty](iphone/03-iphone/sessions-empty.png) | 402 × 874 | `83d23478-60f6-46e9-a0db-167e31290b85` |
| [Connection / Unauthorized](iphone/03-iphone/connection-unauthorized.png) | 402 × 874 | `3ca1f719-db3b-4950-a3ca-6d920ccbeed0` |
| [File Viewer / migration.png / Load error](iphone/03-iphone/file-viewer-migration-png-load-error.png) | 402 × 874 | `8f1e1f6d-5a54-4ad8-a9e3-ef294dca099e` |
| [Open session / Search results](iphone/03-iphone/open-session-search-results.png) | 402 × 874 | `698a8e6f-4418-470f-a230-09afb8b65d3a` |
| [Open session / No results](iphone/03-iphone/open-session-no-results.png) | 402 × 874 | `f1d77941-66f0-471e-af88-78f8e4de96ab` |
| [New session / First turn](iphone/03-iphone/new-session-first-turn.png) | 402 × 874 | `f8269101-c246-4c41-a73b-6a4e348d235e` |
| [Composer / Three attachments](iphone/03-iphone/composer-three-attachments.png) | 402 × 874 | `f15830c4-6401-4ddd-adba-a30338c1a02f` |
| [Message / Three attachments](iphone/03-iphone/message-three-attachments.png) | 402 × 874 | `7d787ae4-a1d5-4090-aa23-896578274c2a` |
| [Message / Attachment list](iphone/03-iphone/message-attachment-list.png) | 402 × 874 | `d7ad1dbb-e8f8-4f37-aa6a-90f9345c815b` |
| [Composer / Two attachments](iphone/03-iphone/composer-two-attachments.png) | 402 × 874 | `49638239-6798-4f99-aa87-52d2c8e20241` |
| [Choose files](iphone/03-iphone/choose-files.png) | 402 × 874 | `cb832bec-e695-4fa7-aa06-9b29f2e71653` |
| [Message preview / migration-check.png](iphone/03-iphone/message-preview-migration-check-png.png) | 402 × 874 | `0b71b696-c1ae-405b-afbe-c6179d2fa1cc` |
| [Message preview / spec.txt](iphone/03-iphone/message-preview-spec-txt.png) | 402 × 874 | `59c4abee-41ce-48fe-a869-729c6eaaf008` |
| [Message preview / ledger.bin](iphone/03-iphone/message-preview-ledger-bin.png) | 402 × 874 | `001052f8-7e32-47c4-a4b5-6cda12eae83d` |
| [Skills / Type slash](iphone/03-iphone/skills-type-slash.png) | 402 × 874 | `f75644f0-605b-4142-a719-89cfeb41feb8` |
| [Skills / Filter](iphone/03-iphone/skills-filter.png) | 402 × 874 | `62087200-14c2-48c9-a928-9bc3f85cd586` |
| [Skills / No matches](iphone/03-iphone/skills-no-matches.png) | 402 × 874 | `ee197205-2402-4c01-acee-449fb6285b55` |
| [Skills / Inserted token](iphone/03-iphone/skills-inserted-token.png) | 402 × 874 | `9186cc9c-9316-45d2-a957-a124a5957998` |
| [Skills / Project skill selected](iphone/03-iphone/skills-project-skill-selected.png) | 402 × 874 | `74953aaf-256b-4ffe-a591-493f30928a6f` |
| [Queue / Deck](iphone/03-iphone/queue-deck.png) | 402 × 874 | `862d973b-6059-459e-a331-24e48b0cc1ae` |
| [Queue / Dispatching](iphone/03-iphone/queue-dispatching.png) | 402 × 874 | `d7c01be0-cd2f-4d17-ae9c-b2a651b0c168` |
| [Queue / Run now](iphone/03-iphone/queue-run-now.png) | 402 × 874 | `8613dc88-d889-4e1f-a370-7a189ce34961` |
| [Queue / Withdrawn](iphone/03-iphone/queue-withdrawn.png) | 402 × 874 | `26dd8ae6-e315-44a6-ac94-53b9ee019f8a` |
| [Queue / Empty](iphone/03-iphone/queue-empty.png) | 402 × 874 | `54b15dca-7b4d-4b81-a565-cb5faae06ce1` |
| [Queue / Retry](iphone/03-iphone/queue-retry.png) | 402 × 874 | `6234cdc3-84ee-4523-a856-4c2d8dcfd7b1` |
| [Server terminal / Second PTY](iphone/03-iphone/server-terminal-second-pty.png) | 402 × 874 | `05a1b3e1-f0f8-4dee-a417-7caaf5ae3b21` |
| [Server terminal / Campus](iphone/03-iphone/server-terminal-campus.png) | 402 × 874 | `6812e824-dbb6-4b7e-a652-bf68fc472d76` |
| [File Viewer / core.py](iphone/03-iphone/file-viewer-core-py.png) | 402 × 874 | `40d77bd8-ea71-4c0d-ae09-33cb05627528` |
| [Artifact preview / Plan](iphone/03-iphone/artifact-preview-plan.png) | 402 × 874 | `19550d80-18c7-48f3-a5c0-c6e60f4b40e7` |
| [Artifact preview / Pending verdict](iphone/03-iphone/artifact-preview-pending-verdict.png) | 402 × 874 | `690452fe-36d4-4e46-a5d3-df6f39da6f67` |
| [Turn / Artifacts](iphone/03-iphone/turn-artifacts.png) | 402 × 874 | `8afcaedd-8aeb-408b-a461-da4fbecfaae7` |
| [iPhone / Human request · Type a message](iphone/03-iphone/iphone-human-request-type-a-message.png) | 402 × 874 | `cf6f865e-5e29-4596-af21-e536c23a1ae0` |
| [iPhone / Answer request · Edit context](iphone/03-iphone/iphone-answer-request-edit-context.png) | 402 × 874 | `d59ac6d2-41d3-48ea-a73a-e43194493ace` |
| [iPhone / Answer request · MySQL](iphone/03-iphone/iphone-answer-request-mysql.png) | 402 × 874 | `daacc75d-7901-4f47-a044-9e53281026a8` |
| [iPhone / Answer request · Edit context · MySQL](iphone/03-iphone/iphone-answer-request-edit-context-mysql.png) | 402 × 874 | `c6856e00-abc7-48a4-a174-ea6f4fd7d719` |
| [iPhone / Verdict · Type a message](iphone/03-iphone/iphone-verdict-type-a-message.png) | 402 × 874 | `9187b15f-011d-4576-a4a9-244207dd663c` |
| [iPhone / Human request · Waiting · MySQL](iphone/03-iphone/iphone-human-request-waiting-mysql.png) | 402 × 874 | `4d6cc38f-5213-4507-ad9c-ef5cfe8418f2` |
| [iPhone / Human request · Type a message · MySQL](iphone/03-iphone/iphone-human-request-type-a-message-mysql.png) | 402 × 874 | `5ceb8f6f-4aa8-42be-a184-731b34c5ad44` |
| [New session](iphone/03-iphone/new-session.png) | 402 × 874 | `09037d81-d8a0-80a0-8008-fc8169eb6d45` |
| [iPhone / Answer · Question · Choice 1](iphone/03-iphone/iphone-answer-question-choice-1.png) | 402 × 874 | `bcecf97a-fe0d-40b2-aa70-a43e0cd9a783` |
| [iPhone / Answer · Question · Choice 3](iphone/03-iphone/iphone-answer-question-choice-3.png) | 402 × 874 | `56ead4f5-0795-4539-a9c0-98a476c7f1af` |
| [iPhone / Answer · Question · Choice 4](iphone/03-iphone/iphone-answer-question-choice-4.png) | 402 × 874 | `66001c8b-bd07-4388-aee3-be123ab89ecc` |
| [iPhone / Answer · Question · Choice 5](iphone/03-iphone/iphone-answer-question-choice-5.png) | 402 × 874 | `f9311ae1-db99-4265-a6ae-96e2598c0daa` |
| [iPhone / Answer · Scrolled · No selection](iphone/03-iphone/iphone-answer-scrolled-no-selection.png) | 402 × 874 | `ccbdce3f-f98a-483f-aec8-f31deeec258b` |
| [iPhone / Answer · Scrolled · Choice 1](iphone/03-iphone/iphone-answer-scrolled-choice-1.png) | 402 × 874 | `7e3046af-798d-4727-a952-478b32187cb0` |
| [iPhone / Answer · Scrolled · Choice 2](iphone/03-iphone/iphone-answer-scrolled-choice-2.png) | 402 × 874 | `db0543ce-494d-458e-a9ff-441a139a3ffc` |
| [iPhone / Answer · Scrolled · Choice 3](iphone/03-iphone/iphone-answer-scrolled-choice-3.png) | 402 × 874 | `54184a1a-66cc-45f3-a366-75726ca22b4f` |
| [iPhone / Answer · Scrolled · Choice 4](iphone/03-iphone/iphone-answer-scrolled-choice-4.png) | 402 × 874 | `6e813ed0-6065-4dc9-a035-483e2c845704` |
| [iPhone / Answer · Scrolled · Choice 5](iphone/03-iphone/iphone-answer-scrolled-choice-5.png) | 402 × 874 | `b2a48ed1-8d34-4ae4-a267-ed5a35fdd011` |
| [iPhone / Answer · Additional context · Choice 1](iphone/03-iphone/iphone-answer-additional-context-choice-1.png) | 402 × 874 | `1a950702-4784-4b04-a18d-f9c3d3197294` |
| [iPhone / Answer · Additional context · Choice 3](iphone/03-iphone/iphone-answer-additional-context-choice-3.png) | 402 × 874 | `44ccfda2-c1cb-4be0-a9c8-ce73e67a2c7c` |
| [iPhone / Answer · Additional context · Choice 4](iphone/03-iphone/iphone-answer-additional-context-choice-4.png) | 402 × 874 | `56908f7c-da85-48bc-acaa-bc7de18d9a92` |
| [iPhone / Answer · Additional context · Choice 5](iphone/03-iphone/iphone-answer-additional-context-choice-5.png) | 402 × 874 | `4e689a53-3e23-4c2d-a437-5680c8314260` |
| [iPhone / Batch request · Waiting](iphone/03-iphone/iphone-batch-request-waiting.png) | 402 × 874 | `d4a2e539-989a-4e2b-afed-834b429d1845` |
| [iPhone / Batch request · 1 of 3 · Choose a plan](iphone/03-iphone/iphone-batch-request-1-of-3-choose-a-plan.png) | 402 × 874 | `6bc72a9b-7621-4864-a39f-31c9e802d3f9` |
| [iPhone / Batch request · 1 of 3 · Plan selected](iphone/03-iphone/iphone-batch-request-1-of-3-plan-selected.png) | 402 × 874 | `7793f2a6-0e3c-45a1-a88a-b8c4d21a3e5c` |
| [iPhone / Batch request · 2 of 3 · Choose checks](iphone/03-iphone/iphone-batch-request-2-of-3-choose-checks.png) | 402 × 874 | `a857a485-e704-409c-a86f-b6147cdad30a` |
| [iPhone / Batch request · 2 of 3 · Balance selected](iphone/03-iphone/iphone-batch-request-2-of-3-balance-selected.png) | 402 × 874 | `d5c467bb-3452-4628-a2b8-b49e5b853bb6` |
| [iPhone / Batch request · 2 of 3 · Refunds selected](iphone/03-iphone/iphone-batch-request-2-of-3-refunds-selected.png) | 402 × 874 | `35d71c2c-70a3-4871-a676-6fe3ac2a7e4c` |
| [iPhone / Batch request · 2 of 3 · Two checks selected](iphone/03-iphone/iphone-batch-request-2-of-3-two-checks-selected.png) | 402 × 874 | `161de6fd-ed24-4024-a8b6-a4f9664b7ad8` |
| [iPhone / Batch request · 1 of 3 · Return with balance check](iphone/03-iphone/iphone-batch-request-1-of-3-return-with-balance-check.png) | 402 × 874 | `fe35ae41-5413-4ede-af68-940fc9be0095` |
| [iPhone / Batch request · 1 of 3 · Return with refund check](iphone/03-iphone/iphone-batch-request-1-of-3-return-with-refund-check.png) | 402 × 874 | `87a3a982-0c61-44be-aadb-5bd5b7d8315e` |
| [iPhone / Batch request · 1 of 3 · Return with both checks](iphone/03-iphone/iphone-batch-request-1-of-3-return-with-both-checks.png) | 402 × 874 | `cc2b89f1-631c-44a0-ad89-6d3aeed4d6f6` |
| [iPhone / Batch request · 3 of 3 · Rollback after balance check](iphone/03-iphone/iphone-batch-request-3-of-3-rollback-after-balance-check.png) | 402 × 874 | `c2892614-1598-4540-ab33-8acb5c286ddf` |
| [iPhone / Batch request · 3 of 3 · Written answer with balance check](iphone/03-iphone/iphone-batch-request-3-of-3-written-answer-with-balance-check.png) | 402 × 874 | `20a961df-20c3-4f54-a45b-a2b5c854bedf` |
| [iPhone / Batch request · 2 of 3 · Review balance check](iphone/03-iphone/iphone-batch-request-2-of-3-review-balance-check.png) | 402 × 874 | `74087a1c-d36b-462a-af47-b075fac00c34` |
| [iPhone / Batch request · 1 of 3 · Review plan with balance check](iphone/03-iphone/iphone-batch-request-1-of-3-review-plan-with-balance-check.png) | 402 × 874 | `f10bb999-d7e1-4d58-a5fa-cc5b8ea09a27` |
| [iPhone / Batch request · 3 of 3 · Rollback after refund check](iphone/03-iphone/iphone-batch-request-3-of-3-rollback-after-refund-check.png) | 402 × 874 | `93bd0bd3-7054-4045-af62-4b07a2b1b2a0` |
| [iPhone / Batch request · 3 of 3 · Written answer with refund check](iphone/03-iphone/iphone-batch-request-3-of-3-written-answer-with-refund-check.png) | 402 × 874 | `e4c1915d-0711-4509-ae30-27bd7eb6f3cb` |
| [iPhone / Batch request · 2 of 3 · Review refund check](iphone/03-iphone/iphone-batch-request-2-of-3-review-refund-check.png) | 402 × 874 | `37690537-9da6-43f2-ab01-071325b576bb` |
| [iPhone / Batch request · 1 of 3 · Review plan with refund check](iphone/03-iphone/iphone-batch-request-1-of-3-review-plan-with-refund-check.png) | 402 × 874 | `b4aa9776-b48a-4d26-a38b-9cb7b1f1a41c` |
| [iPhone / Batch request · 3 of 3 · Rollback after both checks](iphone/03-iphone/iphone-batch-request-3-of-3-rollback-after-both-checks.png) | 402 × 874 | `a48a5d5e-b90b-493e-a461-3231ec829afa` |
| [iPhone / Batch request · 3 of 3 · Written answer with both checks](iphone/03-iphone/iphone-batch-request-3-of-3-written-answer-with-both-checks.png) | 402 × 874 | `3ddce8c5-2cf0-4efb-a550-737c8384debc` |
| [iPhone / Batch request · 2 of 3 · Review both checks](iphone/03-iphone/iphone-batch-request-2-of-3-review-both-checks.png) | 402 × 874 | `42634845-b281-4449-a883-4ee367657b13` |
| [iPhone / Batch request · 1 of 3 · Review plan with both checks](iphone/03-iphone/iphone-batch-request-1-of-3-review-plan-with-both-checks.png) | 402 × 874 | `0554bf2f-3973-4f92-acdc-314030beb647` |

<a id="ipad-workspace"></a>

## Campus · iPad Workspace

### 00 · Campus / Live session

| Artboard | PNG Size | Artboard ID |
| --- | ---: | --- |
| [Session / Read · 00:02](ipad-workspace/00-campus-live-session/session-read-00-02.png) | 1194 × 834 | `dc29e7f2-ad1d-48be-8295-7944dc56f502` |
| [Session / Write · 00:06](ipad-workspace/00-campus-live-session/session-write-00-06.png) | 1194 × 834 | `80be3c55-9047-45be-a0e6-7016d1407390` |
| [Session / Review · 00:10](ipad-workspace/00-campus-live-session/session-review-00-10.png) | 1194 × 834 | `16ae39be-f2d8-4590-968c-35d4cdc53f5d` |
| [Session / Completed · 00:14](ipad-workspace/00-campus-live-session/session-completed-00-14.png) | 1194 × 834 | `afb549c1-063b-4b39-9ff0-b5dc573117a9` |
| [Session / Completed · 00:14 · Auto choose On](ipad-workspace/00-campus-live-session/session-completed-00-14-auto-choose-on.png) | 1194 × 834 | `1cfbc6db-023f-4e7d-ad2b-43e3c62baccc` |
| [Session / Read · 00:02 · Auto choose On](ipad-workspace/00-campus-live-session/session-read-00-02-auto-choose-on.png) | 1194 × 834 | `5b54f17d-f38e-44ae-aa03-dd88c444916a` |
| [Session / Review · 00:10 · Auto choose On](ipad-workspace/00-campus-live-session/session-review-00-10-auto-choose-on.png) | 1194 × 834 | `589a19f2-f199-4d5e-a3a7-7d4dbc987ac6` |
| [Session / Write · 00:06 · Auto choose On](ipad-workspace/00-campus-live-session/session-write-00-06-auto-choose-on.png) | 1194 × 834 | `ec3bd270-950f-4aec-a10e-acc1db465313` |

### 02 · Components

| Artboard | PNG size | Artboard ID |
| --- | ---: | --- |
| [Composer / iPad / Campus Night] (ipad-workspace/02-components/composer-ipad-campus-night.png) | 716 × 73 | `7ee33305-7426-4a49-aeb4-ab4ab837ba04` |
| [Queued messages / iPad / Campus Night] (ipad-workspace/02-components/queued-messages-ipad-campus-night.png) | 716 × 48 | `df078554-fab1-4671-a6b4-f00cc11a1074` |
| [Turn summary / iPad / Campus Night] (ipad-workspace/02-components/turn-summary-ipad-campus-night.png) | 206 × 92 | `f70bbfdf-d10e-4f89-a23c-7f03e108b968` |
| [Markdown output / iPad / Campus Night] (ipad-workspace/02-components/markdown-output-ipad-campus-night.png) | 689 × 71 | `c759105e-dbc4-48fd-ad75-275c61e1bb54` |
| [Session toolbar / iPad / Campus Night] (ipad-workspace/02-components/session-toolbar-ipad-campus-night.png) | 756 × 62 | `c79feaf0-cbed-4e9f-a9e2-2a6ac2be46ad` |
| [Composer / iPad / Campus](ipad-workspace/02-components/composer-ipad-campus.png) | 716 × 73 | `c9b59abe-986e-4f09-a0d2-2e13d6e3a2fb` |
| [Queued messages / iPad / Campus](ipad-workspace/02-components/queued-messages-ipad-campus.png) | 716 × 70 | `0c26c595-dc59-428e-a66c-c71271bdb812` |
| [Turn summary / iPad / Campus](ipad-workspace/02-components/turn-summary-ipad-campus.png) | 206 × 92 | `13ce935b-3a1f-49a0-af91-7830a0a6263a` |
| [Human request / iPad / Campus](ipad-workspace/02-components/human-request-ipad-campus.png) | 714 × 76 | `59fc7ae2-3374-4ec4-aad2-656e34f7dfb6` |
| [Markdown output / iPad / Campus](ipad-workspace/02-components/markdown-output-ipad-campus.png) | 689 × 71 | `b885f1bd-2f5f-4d0e-ac6d-f03d1dd6dde4` |
| [Session toolbar / iPad / Campus](ipad-workspace/02-components/session-toolbar-ipad-campus.png) | 756 × 62 | `eb05065c-047b-4452-aac2-b0fd184b2f03` |

### 04 · iPad

| Artboard | PNG Size | Artboard ID |
| --- | ---: | --- |
| [Running session / Campus Night](ipad-workspace/04-ipad/running-session-campus-night.png) | 1194 × 834 | `6f1c0318-8034-42f6-aba6-2efcf1dfaba8` |
| [Running session / Campus · Liquid glass](ipad-workspace/04-ipad/running-session-campus-liquid-glass.png) | 1194 × 834 | `e734f802-85fc-807d-8008-fe650c1b9bb0` |
| [Waiting for review / Campus](ipad-workspace/04-ipad/waiting-for-review-campus.png) | 1194 × 834 | `af107ddd-7a60-4de0-af9d-45c1f2fb48a1` |
| [Open session](ipad-workspace/04-ipad/open-session.png) | 1194 × 834 | `4243d098-d092-4a9b-aa08-b85371ec9e01` |
| [File Viewer / Session files](ipad-workspace/04-ipad/file-viewer-session-files.png) | 1194 × 834 | `6c4632f1-330b-4bbc-a514-d54433181052` |
| [File Viewer / payment-refactor.md / preview](ipad-workspace/04-ipad/file-viewer-payment-refactor-md-preview.png) | 1194 × 834 | `15f40fef-60df-40da-ac12-9e03b11f84e9` |
| [File Viewer / payment-refactor.md / source](ipad-workspace/04-ipad/file-viewer-payment-refactor-md-source.png) | 1194 × 834 | `1bb4cfff-7970-4111-a134-b31e96acc3b3` |
| [File Viewer / core.py / diff](ipad-workspace/04-ipad/file-viewer-core-py-diff.png) | 1194 × 834 | `ac1bbb07-e93f-490f-a72c-0cd173b80d5f` |
| [File download](ipad-workspace/04-ipad/file-download.png) | 1194 × 834 | `2ec6c350-b8b3-4161-a912-e7edd0321490` |
| [Focused session / collapsed sidebars](ipad-workspace/04-ipad/focused-session-collapsed-sidebars.png) | 1194 × 834 | `90117d6b-6a6e-4f9b-a6d4-d794194d3497` |
| [Human response](ipad-workspace/04-ipad/human-response.png) | 1194 × 834 | `c99340bf-0e5c-46ae-a756-093b277435c2` |
| [Split View / compact iPad](ipad-workspace/04-ipad/split-view-compact-ipad.png) | 600 × 834 | `655de89b-d8bc-4e5b-a280-2b0febfd80da` |
| [First connection](ipad-workspace/04-ipad/first-connection.png) | 1194 × 834 | `2ed310e8-ba95-4699-a763-4f31b70200d8` |
| [Session reconnecting](ipad-workspace/04-ipad/session-reconnecting.png) | 1194 × 834 | `ad995712-46d4-443d-a8d4-9da9e648a494` |
| [New session / Working directory](ipad-workspace/04-ipad/new-session-working-directory.png) | 1194 × 834 | `6284963c-fb97-4616-a4f6-a30c0ed5bf1d` |
| [Open session / Search results](ipad-workspace/04-ipad/open-session-search-results.png) | 1194 × 834 | `f5ae074a-f8cd-4948-a812-e487312a8a71` |
| [Open session / No results](ipad-workspace/04-ipad/open-session-no-results.png) | 1194 × 834 | `ef674850-fb53-4fbc-a5ba-3360ee286c81` |
| [New session / First turn](ipad-workspace/04-ipad/new-session-first-turn.png) | 1194 × 834 | `105fdbd0-07a3-4e0b-a0e3-586b3a0222d6` |
| [File Viewer / core.py / source](ipad-workspace/04-ipad/file-viewer-core-py-source.png) | 1194 × 834 | `fcd93015-00d1-430f-a84d-884d8f56d1c9` |
| [File Viewer / rollback.md / preview](ipad-workspace/04-ipad/file-viewer-rollback-md-preview.png) | 1194 × 834 | `914ff038-9df5-4ab9-a282-6636e14015f1` |
| [File Viewer / runbook.md / preview](ipad-workspace/04-ipad/file-viewer-runbook-md-preview.png) | 1194 × 834 | `8076a5d9-3487-4097-a918-033c82f43581` |
| [Artifact preview / Plan](ipad-workspace/04-ipad/artifact-preview-plan.png) | 1194 × 834 | `2ef40cfc-68a2-4f22-a7fa-15c6887a1aaf` |
| [Artifact preview / Pending verdict](ipad-workspace/04-ipad/artifact-preview-pending-verdict.png) | 1194 × 834 | `7aa4cf8d-5283-40b5-a2cb-f76a904358f8` |
| [Turn / Artifacts](ipad-workspace/04-ipad/turn-artifacts.png) | 1194 × 834 | `8c096ebb-7385-4701-abb1-ab102379f031` |
| [iPad / Human request · Type a message](ipad-workspace/04-ipad/ipad-human-request-type-a-message.png) | 1194 × 834 | `0787f094-21ca-4ead-a635-6cdbc0105c41` |
| [iPad / Answer request · Edit context](ipad-workspace/04-ipad/ipad-answer-request-edit-context.png) | 1194 × 834 | `1971d8e9-2daa-4e5c-a68a-6938ec77e92d` |
| [iPad / Answer request · MySQL](ipad-workspace/04-ipad/ipad-answer-request-mysql.png) | 1194 × 834 | `de1792d4-6609-45cf-a3c7-d0da2260fba0` |
| [iPad / Answer request · Edit context · MySQL](ipad-workspace/04-ipad/ipad-answer-request-edit-context-mysql.png) | 1194 × 834 | `e49a9578-7632-40cb-a787-d73237937e5a` |
| [iPad / Verdict · Waiting](ipad-workspace/04-ipad/ipad-verdict-waiting.png) | 1194 × 834 | `2d557d31-b72b-4744-ad9a-c56b0acc0028` |
| [iPad / Verdict · Type a message](ipad-workspace/04-ipad/ipad-verdict-type-a-message.png) | 1194 × 834 | `cdac2edd-47b7-4a86-a7b2-16c98a8f9b2f` |
| [iPad / Human request · Waiting · MySQL](ipad-workspace/04-ipad/ipad-human-request-waiting-mysql.png) | 1194 × 834 | `939b3c52-4474-462d-a3bf-6737fbb78995` |
| [iPad / Human request · Type a message · MySQL](ipad-workspace/04-ipad/ipad-human-request-type-a-message-mysql.png) | 1194 × 834 | `b649185d-5cb3-4e02-a2d4-d54cf2e7e6ac` |
| [Split View / compact iPad · Auto choose On](ipad-workspace/04-ipad/split-view-compact-ipad-auto-choose-on.png) | 600 × 834 | `ae377429-d755-48d0-ab3b-084924d9d7a5` |
| [iPad / Answer · Question · Choice 1](ipad-workspace/04-ipad/ipad-answer-question-choice-1.png) | 1194 × 834 | `e9480967-c853-4a4c-a006-9f810f6ba91d` |
| [iPad / Answer · Question · Choice 3](ipad-workspace/04-ipad/ipad-answer-question-choice-3.png) | 1194 × 834 | `1d5e8bc0-4929-4422-a644-3467cc0ad9a0` |
| [iPad / Answer · Question · Choice 4](ipad-workspace/04-ipad/ipad-answer-question-choice-4.png) | 1194 × 834 | `08ac71f3-bb92-4b98-a06b-9a16af85cb5c` |
| [iPad / Answer · Question · Choice 5](ipad-workspace/04-ipad/ipad-answer-question-choice-5.png) | 1194 × 834 | `ca16a949-20fe-47c1-af51-07f0f03455da` |
| [iPad / Answer · Additional context · Choice 1](ipad-workspace/04-ipad/ipad-answer-additional-context-choice-1.png) | 1194 × 834 | `a43730c2-2b81-4432-a222-ea6a1f638561` |
| [iPad / Answer · Additional context · Choice 3](ipad-workspace/04-ipad/ipad-answer-additional-context-choice-3.png) | 1194 × 834 | `11703c06-85f9-409a-afbc-52508aebf7c2` |
| [iPad / Answer · Additional context · Choice 4](ipad-workspace/04-ipad/ipad-answer-additional-context-choice-4.png) | 1194 × 834 | `50496b08-d1f1-4d59-a2fa-c931432cbf6a` |
| [iPad / Answer · Additional context · Choice 5](ipad-workspace/04-ipad/ipad-answer-additional-context-choice-5.png) | 1194 × 834 | `f3bf7fd0-e988-4a13-a282-f444c7d6fced` |
| [iPad 600 pt / Answer · Question · No selection](ipad-workspace/04-ipad/ipad-600-pt-answer-question-no-selection.png) | 600 × 834 | `bb17778a-2562-45da-a6f3-267ef055b68f` |
| [iPad 600 pt / Answer · Question · Choice 1](ipad-workspace/04-ipad/ipad-600-pt-answer-question-choice-1.png) | 600 × 834 | `d2cd57ff-e265-4a18-ab4b-b691ca5a821d` |
| [iPad 600 pt / Answer · Question · Choice 2](ipad-workspace/04-ipad/ipad-600-pt-answer-question-choice-2.png) | 600 × 834 | `9fe43f03-ace0-4767-ac0b-96a978db8f06` |
| [iPad 600 pt / Answer · Question · Choice 3](ipad-workspace/04-ipad/ipad-600-pt-answer-question-choice-3.png) | 600 × 834 | `a4b8e71c-29a5-4fc6-a8cf-6dd67babf1b6` |
| [iPad 600 pt / Answer · Question · Choice 4](ipad-workspace/04-ipad/ipad-600-pt-answer-question-choice-4.png) | 600 × 834 | `1baf067a-8703-46d5-a4b3-d905d1c9db16` |
| [iPad 600 pt / Answer · Question · Choice 5](ipad-workspace/04-ipad/ipad-600-pt-answer-question-choice-5.png) | 600 × 834 | `161d52cb-98cb-49bf-a7a3-f5f00342f1ea` |
| [iPad 600 pt / Answer · Additional context · No selection](ipad-workspace/04-ipad/ipad-600-pt-answer-additional-context-no-selection.png) | 600 × 834 | `a4e3e6e9-0adb-4b81-a84c-c8e861ecf81d` |
| [iPad 600 pt / Answer · Additional context · Choice 1](ipad-workspace/04-ipad/ipad-600-pt-answer-additional-context-choice-1.png) | 600 × 834 | `a14871a5-052d-48ef-a6bb-925c3859bfc7` |
| [iPad 600 pt / Answer · Additional context · Choice 2](ipad-workspace/04-ipad/ipad-600-pt-answer-additional-context-choice-2.png) | 600 × 834 | `3e4d7f47-fad1-4bd0-a312-18f85cea0bd8` |
| [iPad 600 pt / Answer · Additional context · Choice 3](ipad-workspace/04-ipad/ipad-600-pt-answer-additional-context-choice-3.png) | 600 × 834 | `89b51aec-2d83-40fb-acae-8a4ef90c8f82` |
| [iPad 600 pt / Answer · Additional context · Choice 4](ipad-workspace/04-ipad/ipad-600-pt-answer-additional-context-choice-4.png) | 600 × 834 | `905dd10e-2bcd-4085-af6c-5c937d8ce8e7` |
| [iPad 600 pt / Answer · Additional context · Choice 5](ipad-workspace/04-ipad/ipad-600-pt-answer-additional-context-choice-5.png) | 600 × 834 | `c27a3d03-e054-45ae-a5ca-6d41829759ec` |
| [iPad 600 pt / Response sent](ipad-workspace/04-ipad/ipad-600-pt-response-sent.png) | 600 × 834 | `758dcd84-aeda-48d5-ab7e-40cb82e99bec` |
| [iPad 600 pt / Batch request · Waiting](ipad-workspace/04-ipad/ipad-600-pt-batch-request-waiting.png) | 600 × 834 | `207f7f3e-ccf2-403c-a0b2-7e591fbb8c4a` |
| [iPad 600 pt / Batch request · 1 of 3 · Choose a plan](ipad-workspace/04-ipad/ipad-600-pt-batch-request-1-of-3-choose-a-plan.png) | 600 × 834 | `13e547ae-7b90-4309-a052-e503721ab216` |
| [iPad 600 pt / Batch request · 1 of 3 · Plan selected](ipad-workspace/04-ipad/ipad-600-pt-batch-request-1-of-3-plan-selected.png) | 600 × 834 | `3301f480-39f1-4a38-aa78-b7f0aac5312d` |
| [iPad 600 pt / Batch request · 2 of 3 · Choose checks](ipad-workspace/04-ipad/ipad-600-pt-batch-request-2-of-3-choose-checks.png) | 600 × 834 | `1e5e583e-27fc-4145-a005-6391b0c6789c` |
| [iPad 600 pt / Batch request · 2 of 3 · Balance selected](ipad-workspace/04-ipad/ipad-600-pt-batch-request-2-of-3-balance-selected.png) | 600 × 834 | `94ee82ed-8886-4d90-a01b-ae255636c3c8` |
| [iPad 600 pt / Batch request · 2 of 3 · Refunds selected](ipad-workspace/04-ipad/ipad-600-pt-batch-request-2-of-3-refunds-selected.png) | 600 × 834 | `69336d57-0a32-437a-a4a9-0bb7998a2b9e` |
| [iPad 600 pt / Batch request · 2 of 3 · Two checks selected](ipad-workspace/04-ipad/ipad-600-pt-batch-request-2-of-3-two-checks-selected.png) | 600 × 834 | `3c3a14f0-526f-4b9a-a6a5-a5efdf39ec7e` |
| [iPad 600 pt / Batch request · 1 of 3 · Return with balance check](ipad-workspace/04-ipad/ipad-600-pt-batch-request-1-of-3-return-with-balance-check.png) | 600 × 834 | `37666bb9-6ae7-404a-a262-0e02f539d462` |
| [iPad 600 pt / Batch request · 1 of 3 · Return with refund check](ipad-workspace/04-ipad/ipad-600-pt-batch-request-1-of-3-return-with-refund-check.png) | 600 × 834 | `645c8402-c540-426d-a58f-b70ddb3cbb20` |
| [iPad 600 pt / Batch request · 1 of 3 · Return with both checks](ipad-workspace/04-ipad/ipad-600-pt-batch-request-1-of-3-return-with-both-checks.png) | 600 × 834 | `6150fc0f-b2bb-46a5-ac05-45726b278c75` |
| [iPad 600 pt / Batch request · 3 of 3 · Rollback after balance check](ipad-workspace/04-ipad/ipad-600-pt-batch-request-3-of-3-rollback-after-balance-check.png) | 600 × 834 | `96f8ab4a-f4c7-4516-a15b-e26c7c85bc5e` |
| [iPad 600 pt / Batch request · 3 of 3 · Written answer with balance check](ipad-workspace/04-ipad/ipad-600-pt-batch-request-3-of-3-written-answer-with-balance-check.png) | 600 × 834 | `9fc00a2a-77a5-4d2a-afdc-b4a8eb2cb86e` |
| [iPad 600 pt / Batch request · 2 of 3 · Review balance check](ipad-workspace/04-ipad/ipad-600-pt-batch-request-2-of-3-review-balance-check.png) | 600 × 834 | `3080fa4d-831d-4fa8-a5c5-5eb09a763380` |
| [iPad 600 pt / Batch request · 1 of 3 · Review plan with balance check](ipad-workspace/04-ipad/ipad-600-pt-batch-request-1-of-3-review-plan-with-balance-check.png) | 600 × 834 | `7c42d998-e25f-470b-a999-043be2d3ae27` |
| [iPad 600 pt / Batch request · 3 of 3 · Rollback after refund check](ipad-workspace/04-ipad/ipad-600-pt-batch-request-3-of-3-rollback-after-refund-check.png) | 600 × 834 | `e13dc73a-5ba0-4145-a028-e414294a8791` |
| [iPad 600 pt / Batch request · 3 of 3 · Written answer with refund check](ipad-workspace/04-ipad/ipad-600-pt-batch-request-3-of-3-written-answer-with-refund-check.png) | 600 × 834 | `f77c4433-c0ae-41c7-a2ff-4b4d88e269fd` |
| [iPad 600 pt / Batch request · 2 of 3 · Review refund check](ipad-workspace/04-ipad/ipad-600-pt-batch-request-2-of-3-review-refund-check.png) | 600 × 834 | `a0b72cf0-1064-4bd5-a9cd-d56cf38141c2` |
| [iPad 600 pt / Batch request · 1 of 3 · Review plan with refund check](ipad-workspace/04-ipad/ipad-600-pt-batch-request-1-of-3-review-plan-with-refund-check.png) | 600 × 834 | `7364277a-5614-4b68-a900-447f48308eaf` |
| [iPad 600 pt / Batch request · 3 of 3 · Rollback after both checks](ipad-workspace/04-ipad/ipad-600-pt-batch-request-3-of-3-rollback-after-both-checks.png) | 600 × 834 | `55683335-05e8-4dfd-a3b2-5af642dbc224` |
| [iPad 600 pt / Batch request · 3 of 3 · Written answer with both checks](ipad-workspace/04-ipad/ipad-600-pt-batch-request-3-of-3-written-answer-with-both-checks.png) | 600 × 834 | `982a7ce4-354d-4937-a1f8-31be72162ed3` |
| [iPad 600 pt / Batch request · 2 of 3 · Review both checks](ipad-workspace/04-ipad/ipad-600-pt-batch-request-2-of-3-review-both-checks.png) | 600 × 834 | `82cb0762-860f-40f5-afef-6032b37d2d0c` |
| [iPad 600 pt / Batch request · 1 of 3 · Review plan with both checks](ipad-workspace/04-ipad/ipad-600-pt-batch-request-1-of-3-review-plan-with-both-checks.png) | 600 × 834 | `c02f6359-be23-415e-a470-01da3297f232` |
| [iPad / Batch request · Waiting](ipad-workspace/04-ipad/ipad-batch-request-waiting.png) | 1194 × 834 | `caa9308b-d83f-4f80-af6b-cba734dbb6ee` |
| [iPad / Batch request · 1 of 3 · Choose a plan](ipad-workspace/04-ipad/ipad-batch-request-1-of-3-choose-a-plan.png) | 1194 × 834 | `af3ec85c-4660-4f43-ac4e-bcab3d20e30a` |
| [iPad / Batch request · 1 of 3 · Plan selected](ipad-workspace/04-ipad/ipad-batch-request-1-of-3-plan-selected.png) | 1194 × 834 | `9eb0ebef-2821-4d69-a6b7-e6f102dc8908` |
| [iPad / Batch request · 2 of 3 · Choose checks](ipad-workspace/04-ipad/ipad-batch-request-2-of-3-choose-checks.png) | 1194 × 834 | `48f4ba85-c3cb-4c4b-a38b-ed74963c728b` |
| [iPad / Batch request · 2 of 3 · Balance selected](ipad-workspace/04-ipad/ipad-batch-request-2-of-3-balance-selected.png) | 1194 × 834 | `d3a6436e-9098-4dd0-a926-fa8483c6b31f` |
| [iPad / Batch request · 2 of 3 · Refunds selected](ipad-workspace/04-ipad/ipad-batch-request-2-of-3-refunds-selected.png) | 1194 × 834 | `6443fc09-4ef6-463f-a16f-17451cb4aafc` |
| [iPad / Batch request · 2 of 3 · Two checks selected](ipad-workspace/04-ipad/ipad-batch-request-2-of-3-two-checks-selected.png) | 1194 × 834 | `da40bd56-d040-4eab-a28f-a0e760f423fe` |
| [iPad / Batch request · 1 of 3 · Return with balance check](ipad-workspace/04-ipad/ipad-batch-request-1-of-3-return-with-balance-check.png) | 1194 × 834 | `42616f99-8432-4cab-a43b-075d2840033e` |
| [iPad / Batch request · 1 of 3 · Return with refund check](ipad-workspace/04-ipad/ipad-batch-request-1-of-3-return-with-refund-check.png) | 1194 × 834 | `2ad14cfb-b943-4730-a99f-b2d5d4669d86` |
| [iPad / Batch request · 1 of 3 · Return with both checks](ipad-workspace/04-ipad/ipad-batch-request-1-of-3-return-with-both-checks.png) | 1194 × 834 | `417167e0-17c9-4aa6-a800-401b72bc1a5e` |
| [iPad / Batch request · 3 of 3 · Rollback after balance check](ipad-workspace/04-ipad/ipad-batch-request-3-of-3-rollback-after-balance-check.png) | 1194 × 834 | `e75e647e-cd12-45cb-aa7b-60aa6b5797ed` |
| [iPad / Batch request · 3 of 3 · Written answer with balance check](ipad-workspace/04-ipad/ipad-batch-request-3-of-3-written-answer-with-balance-check.png) | 1194 × 834 | `858ed4d7-10e3-4033-ac98-be38a9f7f9c8` |
| [iPad / Batch request · 2 of 3 · Review balance check](ipad-workspace/04-ipad/ipad-batch-request-2-of-3-review-balance-check.png) | 1194 × 834 | `fa3feb2a-6eca-4862-a1b5-82a28f64c53e` |
| [iPad / Batch request · 1 of 3 · Review plan with balance check](ipad-workspace/04-ipad/ipad-batch-request-1-of-3-review-plan-with-balance-check.png) | 1194 × 834 | `0241a149-c806-4654-a7de-d46b4d0ecc67` |
| [iPad / Batch request · 3 of 3 · Rollback after refund check](ipad-workspace/04-ipad/ipad-batch-request-3-of-3-rollback-after-refund-check.png) | 1194 × 834 | `49a287a1-5584-4764-aa55-75ec8eaba6bf` |
| [iPad / Batch request · 3 of 3 · Written answer with refund check](ipad-workspace/04-ipad/ipad-batch-request-3-of-3-written-answer-with-refund-check.png) | 1194 × 834 | `e995ee6d-0c3c-4476-ac78-6ebe03ca9723` |
| [iPad / Batch request · 2 of 3 · Review refund check](ipad-workspace/04-ipad/ipad-batch-request-2-of-3-review-refund-check.png) | 1194 × 834 | `7405f8d3-bbea-470a-a7f9-350bf2314496` |
| [iPad / Batch request · 1 of 3 · Review plan with refund check](ipad-workspace/04-ipad/ipad-batch-request-1-of-3-review-plan-with-refund-check.png) | 1194 × 834 | `7f9ba40d-cfd1-4d80-ab20-8310164efdb9` |
| [iPad / Batch request · 3 of 3 · Rollback after both checks](ipad-workspace/04-ipad/ipad-batch-request-3-of-3-rollback-after-both-checks.png) | 1194 × 834 | `4d9eb12d-ae05-42ef-a944-2ad829d78609` |
| [iPad / Batch request · 3 of 3 · Written answer with both checks](ipad-workspace/04-ipad/ipad-batch-request-3-of-3-written-answer-with-both-checks.png) | 1194 × 834 | `a5b32d56-6916-40ba-a50e-1144940a3fd4` |
| [iPad / Batch request · 2 of 3 · Review both checks](ipad-workspace/04-ipad/ipad-batch-request-2-of-3-review-both-checks.png) | 1194 × 834 | `82b3680f-5c7a-4748-a486-e052a803bf27` |
| [iPad / Batch request · 1 of 3 · Review plan with both checks](ipad-workspace/04-ipad/ipad-batch-request-1-of-3-review-plan-with-both-checks.png) | 1194 × 834 | `7ab23b75-11a2-4acf-a361-a37a8f15f400` |

<a id="ipad-input-terminal"></a>

## Campus · iPad Input & Terminal

### 02 · Components

| Artboard | PNG size | Artboard ID |
| --- | ---: | --- |
| [Composer / iPad / Campus Night] (ipad-input-terminal/02-components/composer-ipad-campus-night.png) | 716 × 73 | `7ee33305-7426-4a49-aeb4-ab4ab837ba04` |
| [Queued messages / iPad / Campus Night] (ipad-input-terminal/02-components/queued-messages-ipad-campus-night.png) | 716 × 48 | `df078554-fab1-4671-a6b4-f00cc11a1074` |
| [Turn summary / iPad / Campus Night] (ipad-input-terminal/02-components/turn-summary-ipad-campus-night.png) | 206 × 92 | `f70bbfdf-d10e-4f89-a23c-7f03e108b968` |
| [Markdown output / iPad / Campus Night] (ipad-input-terminal/02-components/markdown-output-ipad-campus-night.png) | 689 × 71 | `c759105e-dbc4-48fd-ad75-275c61e1bb54` |
| [Session toolbar / iPad / Campus Night] (ipad-input-terminal/02-components/session-toolbar-ipad-campus-night.png) | 756 × 62 | `c79feaf0-cbed-4e9f-a9e2-2a6ac2be46ad` |
| [Composer / iPad / Campus](ipad-input-terminal/02-components/composer-ipad-campus.png) | 716 × 73 | `c9b59abe-986e-4f09-a0d2-2e13d6e3a2fb` |
| [Queued messages / iPad / Campus](ipad-input-terminal/02-components/queued-messages-ipad-campus.png) | 716 × 70 | `0c26c595-dc59-428e-a66c-c71271bdb812` |
| [Turn summary / iPad / Campus](ipad-input-terminal/02-components/turn-summary-ipad-campus.png) | 206 × 92 | `13ce935b-3a1f-49a0-af91-7830a0a6263a` |
| [Human request / iPad / Campus](ipad-input-terminal/02-components/human-request-ipad-campus.png) | 714 × 76 | `59fc7ae2-3374-4ec4-aad2-656e34f7dfb6` |
| [Markdown output / iPad / Campus](ipad-input-terminal/02-components/markdown-output-ipad-campus.png) | 689 × 71 | `b885f1bd-2f5f-4d0e-ac6d-f03d1dd6dde4` |
| [Session toolbar / iPad / Campus](ipad-input-terminal/02-components/session-toolbar-ipad-campus.png) | 756 × 62 | `eb05065c-047b-4452-aac2-b0fd184b2f03` |

### 04 · iPad

| Artboard | PNG size | Artboard ID |
| --- | ---: | --- |
| [Server terminal / ANSI output] (ipad-input-terminal/04-ipad/server-terminal-ansi-output.png) | 1194 × 834 | `df543dc3-a678-42b6-a2be-e9c79e68631e` |
| [Queue / Expanded] (ipad-input-terminal/04-ipad/queue-expanded.png) | 1194 × 834 | `37defdc6-a0ac-4783-acce-ab8bc9e33f91` |
| [Queue / Edit in composer] (ipad-input-terminal/04-ipad/queue-edit-in-composer.png) | 1194 × 834 | `839eaf7f-9cfe-417d-aeb9-38088dc1b5e4` |
| [Composer / Three attachments] (ipad-input-terminal/04-ipad/composer-three-attachments.png) | 1194 × 834 | `975585d8-ff9c-46de-aadc-786976052a39` |
| [Composer / Attachment list] (ipad-input-terminal/04-ipad/composer-attachment-list.png) | 1194 × 834 | `1c0c4323-6e5b-4cde-a17f-7318c6f9b827` |
| [Message / Three attachments](ipad-input-terminal/04-ipad/message-three-attachments.png) | 1194 × 834 | `f44784a9-2d92-4677-aeef-29327d432750` |
| [Message / Attachment list](ipad-input-terminal/04-ipad/message-attachment-list.png) | 1194 × 834 | `f2ce054c-2d2a-4e60-aeb2-e20314eed59a` |
| [Composer / Two attachments](ipad-input-terminal/04-ipad/composer-two-attachments.png) | 1194 × 834 | `65417eb5-b1c3-4ac9-a304-583f252cc7c9` |
| [Choose files](ipad-input-terminal/04-ipad/choose-files.png) | 1194 × 834 | `673ab372-4284-487f-adb9-bafa18f7c832` |
| [Message preview / migration-check.png](ipad-input-terminal/04-ipad/message-preview-migration-check-png.png) | 1194 × 834 | `9d840fe8-11b3-4284-a2c2-440b2c118b8a` |
| [Message preview / spec.txt](ipad-input-terminal/04-ipad/message-preview-spec-txt.png) | 1194 × 834 | `547cd1d4-0988-4486-a951-11c1c2c3a719` |
| [Message preview / ledger.bin](ipad-input-terminal/04-ipad/message-preview-ledger-bin.png) | 1194 × 834 | `019b0276-9d4d-438a-aae6-8f27f6bc4b56` |
| [Skills / Type slash](ipad-input-terminal/04-ipad/skills-type-slash.png) | 1194 × 834 | `0c322078-14b5-4fb1-a51c-21203936ed13` |
| [Skills / Filter](ipad-input-terminal/04-ipad/skills-filter.png) | 1194 × 834 | `6f3be741-b7ee-4f61-accf-d449a3c3ae7d` |
| [Skills / No matches](ipad-input-terminal/04-ipad/skills-no-matches.png) | 1194 × 834 | `0fd3af2a-420d-45c9-a31d-62f43c04aab9` |
| [Skills / Inserted token](ipad-input-terminal/04-ipad/skills-inserted-token.png) | 1194 × 834 | `8943bc0d-58b9-4b11-a39c-ed152956d24f` |
| [Skills / Project skill selected](ipad-input-terminal/04-ipad/skills-project-skill-selected.png) | 1194 × 834 | `620aa567-2993-4547-a12a-546a1a7b3a96` |
| [Queue / Collapsed](ipad-input-terminal/04-ipad/queue-collapsed.png) | 1194 × 834 | `035144c5-5a29-44e1-a9ea-a5a3b46cfda3` |
| [Queue / Dispatching](ipad-input-terminal/04-ipad/queue-dispatching.png) | 1194 × 834 | `3270febe-f386-4424-a6fd-8a1ee40e8f0c` |
| [Queue / Run now](ipad-input-terminal/04-ipad/queue-run-now.png) | 1194 × 834 | `868e5a5f-55c8-4ea9-a8a3-19e0cb0b87c3` |
| [Queue / Withdrawn](ipad-input-terminal/04-ipad/queue-withdrawn.png) | 1194 × 834 | `7fd6430e-9c2b-4a92-a240-cb0a7e4d9ff7` |
| [Queue / Empty](ipad-input-terminal/04-ipad/queue-empty.png) | 1194 × 834 | `5e67f0bb-0ae1-4276-a0c5-509ae212efa2` |
| [Queue / Retry](ipad-input-terminal/04-ipad/queue-retry.png) | 1194 × 834 | `c1a6a0e7-6fc4-4b15-a716-cbc79c94d8b3` |
| [Server terminal / Second PTY](ipad-input-terminal/04-ipad/server-terminal-second-pty.png) | 1194 × 834 | `fe050c00-1721-4960-aa86-6441e376ec6d` |
| [Server terminal / Exited](ipad-input-terminal/04-ipad/server-terminal-exited.png) | 1194 × 834 | `68d7e5d1-20cb-420a-a0a8-138ba5c3c53c` |
| [Server terminal / Campus](ipad-input-terminal/04-ipad/server-terminal-campus.png) | 1194 × 834 | `2b62c6d7-dcf1-4197-a44c-7afa4f699edd` |

<a id="ipad-settings"></a>

## Campus · iPad Settings

### 05 · iPad settings

| Artboard | PNG size | Artboard ID |
| --- | ---: | --- |
| [Appearance] (ipad-settings/05-ipad-settings/appearance.png) | 1194 × 834 | `ccc2ecb5-a2ce-4bc0-a754-1c5226db1872` |
| [Custom skin] (ipad-settings/05-ipad-settings/custom-skin.png) | 1194 × 834 | `30014f2e-cc24-4490-a1f3-5368ea1eecd0` |
| [Servers] (ipad-settings/05-ipad-settings/servers.png) | 1194 × 834 | `d39016be-de10-4647-a31e-ffa1ad2c13b0` |
| [Server connection] (ipad-settings/05-ipad-settings/server-connection.png) | 1194 × 834 | `78eece87-1f8e-48a5-a505-226ba71572ef` |
| [Remove server] (ipad-settings/05-ipad-settings/remove-server.png) | 1194 × 834 | `09c4c19b-72c2-4b1f-ad00-254dee8796a9` |
| [Templates] (ipad-settings/05-ipad-settings/templates.png) | 1194 × 834 | `e536b6d6-d094-4a2c-aef1-c6cd420df74a` |
| [dev-pipeline] (ipad-settings/05-ipad-settings/dev-pipeline.png) | 1194 × 834 | `a4e05326-ec60-4478-aec6-20180c66613b` |
| [New template](ipad-settings/05-ipad-settings/new-template.png) | 1194 × 834 | `9521a1b1-f179-4658-a2d8-482168ab3885` |
| [dev-pipeline](ipad-settings/05-ipad-settings/dev-pipeline-e4ebfdee-7556-4c22-a35e-ff9cb76ccfc9.png) | 1194 × 834 | `e4ebfdee-7556-4c22-a35e-ff9cb76ccfc9` |
| [dev-pipeline](ipad-settings/05-ipad-settings/dev-pipeline-8ca80cc8-4c58-4508-ac56-b1bf8d9b1d07.png) | 1194 × 834 | `8ca80cc8-4c58-4508-ac56-b1bf8d9b1d07` |
| [dev-pipeline](ipad-settings/05-ipad-settings/dev-pipeline-0d39f4ce-0eda-4146-a5b5-a2e2f8e3abdc.png) | 1194 × 834 | `0d39f4ce-0eda-4146-a5b5-a2e2f8e3abdc` |
| [dev-pipeline](ipad-settings/05-ipad-settings/dev-pipeline-64d50e42-3dc6-4792-a39d-0f0790613cf5.png) | 1194 × 834 | `64d50e42-3dc6-4792-a39d-0f0790613cf5` |
| [dev-pipeline](ipad-settings/05-ipad-settings/dev-pipeline-e831027e-799a-4206-aa4c-40041af1fc6d.png) | 1194 × 834 | `e831027e-799a-4206-aa4c-40041af1fc6d` |
| [dev-pipeline](ipad-settings/05-ipad-settings/dev-pipeline-207a9771-4451-434b-a339-5309503cdccf.png) | 1194 × 834 | `207a9771-4451-434b-a339-5309503cdccf` |
| [Delete template](ipad-settings/05-ipad-settings/delete-template.png) | 1194 × 834 | `7cb317c1-f60a-4ed7-a0e9-120e8829656a` |
| [Providers](ipad-settings/05-ipad-settings/providers.png) | 1194 × 834 | `f2031dd7-736b-4284-ae30-7a71755dbcb8` |
| [Extensions](ipad-settings/05-ipad-settings/extensions.png) | 1194 × 834 | `ec6e5bad-da60-4a7b-a1ec-8f637cf690dd` |
| [Sync extensions](ipad-settings/05-ipad-settings/sync-extensions.png) | 1194 × 834 | `52d8a28e-88f3-4b6d-a3ed-ab4217ca6a9c` |
| [AGENTS.md](ipad-settings/05-ipad-settings/agents-md.png) | 1194 × 834 | `f56e2475-4c4e-4264-a0d6-343d4da6cc90` |
| [MCP servers](ipad-settings/05-ipad-settings/mcp-servers.png) | 1194 × 834 | `f4863926-2b3f-4afa-a4a7-431789b2c7f9` |
| [MCP server](ipad-settings/05-ipad-settings/mcp-server.png) | 1194 × 834 | `f6f91d53-c88d-415e-a667-1636cec938e8` |
| [MCP server](ipad-settings/05-ipad-settings/mcp-server-45615a23-10db-4e57-ac69-fc00fc8a8ee6.png) | 1194 × 834 | `45615a23-10db-4e57-ac69-fc00fc8a8ee6` |
| [Skills](ipad-settings/05-ipad-settings/skills.png) | 1194 × 834 | `6e205423-c71a-4634-a68a-ec47e4bd05da` |
| [Edit skill](ipad-settings/05-ipad-settings/edit-skill.png) | 1194 × 834 | `a1f36877-72fc-4d30-a60a-ba6d90aad347` |
| [Storage](ipad-settings/05-ipad-settings/storage.png) | 1194 × 834 | `3e9edca6-6cb8-4c55-a709-548ad0e9038e` |
| [Clear local data](ipad-settings/05-ipad-settings/clear-local-data.png) | 1194 × 834 | `7baefb0e-882a-4614-a45f-39d110073859` |
| [Statistics](ipad-settings/05-ipad-settings/statistics.png) | 1194 × 834 | `bd3aca0e-201b-4eb9-a61b-45bbb60cbb6f` |
| [Statistics](ipad-settings/05-ipad-settings/statistics-eb3cbdc7-00ba-4339-a1c9-611b16eb8199.png) | 1194 × 834 | `eb3cbdc7-00ba-4339-a1c9-611b16eb8199` |
| [About](ipad-settings/05-ipad-settings/about.png) | 1194 × 834 | `223f897b-7d3b-476c-a153-83fc6f2814f4` |

<a id="message-options"></a>

## Campus · Message Options

### 00 · Design guide

| Artboard | PNG Size | Artboard ID |
| --- | ---: | --- |
| [Execution options / Shared component comparison](message-options/00-design-guide/execution-options-shared-component-comparison.png) | 1120 × 770 | `3003401f-4792-45a2-a7ea-d1f0b851b129` |
### 02 · Components

| Artboard | PNG Size | Artboard ID |
| --- | ---: | --- |
| [Execution options / Selector field](message-options/02-components/execution-options-selector-field.png) | 473 × 53 | `74e27228-f44d-48b8-ac44-b4983ab3c026` |
| [Execution options / Choice menu](message-options/02-components/execution-options-choice-menu.png) | 278 × 126 | `83b636f2-5c7b-4e10-ac9d-1ae464aefc3c` |
| [Execution options / Auto choose](message-options/02-components/execution-options-auto-choose.png) | 372 × 42 | `78b96813-4f8d-4853-a0b1-6e408f2ed1a2` |
### 03 · iPhone

| Artboard | PNG Size | Artboard ID |
| --- | ---: | --- |
| [New session](message-options/03-iphone/new-session.png) | 402 × 874 | `60570356-355f-4355-adb7-99c4831393bd` |
| [Message options](message-options/03-iphone/message-options.png) | 402 × 874 | `8732b358-1b2f-4b1d-abf3-7bd6739693ca` |
| [New session / claude](message-options/03-iphone/new-session-claude.png) | 402 × 874 | `d1c536a3-89dd-463a-aa3c-4c59745e4baa` |
| [New session / Provider menu](message-options/03-iphone/new-session-provider-menu.png) | 402 × 874 | `138dc128-7091-4496-a1ca-94af160b9f0d` |
| [Message options / claude](message-options/03-iphone/message-options-claude.png) | 402 × 874 | `7e695ce5-9cfc-42d4-a32b-62ada042febb` |
| [Message options / ready](message-options/03-iphone/message-options-ready.png) | 402 × 874 | `be972d49-9679-48af-a498-d76fb355adce` |
| [Message options / Template menu](message-options/03-iphone/message-options-template-menu.png) | 402 × 874 | `536e3828-55b2-4b62-a712-184c5376b2b5` |
| [Message options / Provider menu](message-options/03-iphone/message-options-provider-menu.png) | 402 × 874 | `c8eb9f88-cd41-4cc0-a0f5-02907f4198cf` |
| [New session / Template menu](message-options/03-iphone/new-session-template-menu.png) | 402 × 874 | `67d11fa4-51f0-4cd7-ac70-722a5ba58aa3` |
| [New session / Agent menu](message-options/03-iphone/new-session-agent-menu.png) | 402 × 874 | `a8ca58c8-9e40-4d7b-adf7-d2879345ccde` |
| [New session / Thought menu](message-options/03-iphone/new-session-thought-menu.png) | 402 × 874 | `37bdcb96-0ed4-4a73-ac45-0183c88d3672` |
| [New session / Model menu](message-options/03-iphone/new-session-model-menu.png) | 402 × 874 | `fd5be66a-cf4d-4b64-a73e-b6ef7c78741b` |
| [Message options / Agent menu](message-options/03-iphone/message-options-agent-menu.png) | 402 × 874 | `92641764-248c-4043-ae9f-142100b6967d` |
| [Message options / Thought menu](message-options/03-iphone/message-options-thought-menu.png) | 402 × 874 | `bef8bf42-9739-4072-a7ed-1e726e31546a` |
| [Message options / Model menu](message-options/03-iphone/message-options-model-menu.png) | 402 × 874 | `16d9f209-d180-4381-a03b-1dec561dfe96` |
| [New session / ready](message-options/03-iphone/new-session-ready.png) | 402 × 874 | `9f56bd90-4d3d-486f-a45b-26689dc4a674` |
| [New session / template](message-options/03-iphone/new-session-template.png) | 402 × 874 | `12df714f-0d0e-47d3-a859-34981ed0e098` |
| [Message options / template](message-options/03-iphone/message-options-template.png) | 402 × 874 | `c7695a43-3f46-4ab5-aa81-227f7c1bebe7` |
| [New session / empty](message-options/03-iphone/new-session-empty.png) | 402 × 874 | `c2978180-f3c9-45ea-ad2b-708b54f129d7` |
| [New session / agent set](message-options/03-iphone/new-session-agent-set.png) | 402 × 874 | `93dbdb93-4157-4b04-abbf-9f6d18d4ef5e` |
| [New session / build](message-options/03-iphone/new-session-build.png) | 402 × 874 | `3216a6cc-0dce-4a4e-a1dd-47832967d8f4` |
| [New session / thought set](message-options/03-iphone/new-session-thought-set.png) | 402 × 874 | `dcec273b-107d-4b80-a983-2c555ca8ec27` |
| [New session / medium](message-options/03-iphone/new-session-medium.png) | 402 × 874 | `a8eff289-0237-4aa2-a206-7673fff30080` |
| [New session / xhigh](message-options/03-iphone/new-session-xhigh.png) | 402 × 874 | `6ed886d3-f534-495f-a6b0-43779f937f06` |
| [New session / model2](message-options/03-iphone/new-session-model2.png) | 402 × 874 | `56571d35-87ac-4c56-a7b5-48a9c5117e77` |
| [New session / template off](message-options/03-iphone/new-session-template-off.png) | 402 × 874 | `7ec3304f-b19e-49e2-a6d0-4b6e178976ad` |
| [Message options / empty](message-options/03-iphone/message-options-empty.png) | 402 × 874 | `edf928fb-ea02-4c4c-ad2f-da56a3a3eab4` |
| [Message options / agent set](message-options/03-iphone/message-options-agent-set.png) | 402 × 874 | `65d7bd43-55b8-4e21-a3e2-0722c4c98433` |
| [Message options / build](message-options/03-iphone/message-options-build.png) | 402 × 874 | `422eaf36-0505-407a-a2de-462b4d7df622` |
| [Message options / thought set](message-options/03-iphone/message-options-thought-set.png) | 402 × 874 | `052d16e7-bb17-45ce-a3df-607d8544b228` |
| [Message options / medium](message-options/03-iphone/message-options-medium.png) | 402 × 874 | `baf27f35-3fc6-4356-a96c-72e66fa18184` |
| [Message options / xhigh](message-options/03-iphone/message-options-xhigh.png) | 402 × 874 | `6afd77fc-3ee2-4f4a-a7ed-b4f18935da37` |
| [Message options / model2](message-options/03-iphone/message-options-model2.png) | 402 × 874 | `2519581b-c2b3-4ecc-ac4a-bf16e9e02ca2` |
| [Message options / template off](message-options/03-iphone/message-options-template-off.png) | 402 × 874 | `9c2dcd2f-72fb-4345-a40c-4e459a62b0fa` |

### 04 · iPad

| Artboard | PNG size | Artboard ID |
| --- | ---: | --- |
| [New session] (message-options/04-ipad/new-session.png) | 1194 × 834 | `e958e211-4f8d-4811-a7b0-167384aeec93` |
| [Message options] (message-options/04-ipad/message-options.png) | 1194 × 834 | `62f1e546-00e7-4b17-a29c-a5f015db588b` |
| [New session / claude] (message-options/04-ipad/new-session-claude.png) | 1194 × 834 | `14e64e35-25ff-41ba-aa95-3cbb978943ba` |
| [New session / Provider menu] (message-options/04-ipad/new-session-provider-menu.png) | 1194 × 834 | `7861dcfe-4ab1-4128-ab8a-1c8bf95ba0d0` |
| [Message options / claude] (message-options/04-ipad/message-options-claude.png) | 1194 × 834 | `2c4a17bb-a301-4c60-a4d8-d01ce119bd5e` |
| [Message options / Template menu] (message-options/04-ipad/message-options-template-menu.png) | 1194 × 834 | `ab6b1c01-1ba5-4ce6-aa65-460cc808649c` |
| [Message options / Provider menu](message-options/04-ipad/message-options-provider-menu.png) | 1194 × 834 | `1a6cbcaa-3671-4627-ac39-098bbb2c5055` |
| [New session / Template menu](message-options/04-ipad/new-session-template-menu.png) | 1194 × 834 | `480c5a2d-560b-4597-a9af-0f2bfde9445f` |
| [New session / Agent menu](message-options/04-ipad/new-session-agent-menu.png) | 1194 × 834 | `945e877b-4263-4c1c-adc5-69e062735b74` |
| [New session / Thought menu](message-options/04-ipad/new-session-thought-menu.png) | 1194 × 834 | `6584556d-26a7-4d23-a93f-e839ff0c4dac` |
| [New session / Model menu](message-options/04-ipad/new-session-model-menu.png) | 1194 × 834 | `35137d10-9254-460d-a664-89db58b8b6db` |
| [Message options / Agent menu](message-options/04-ipad/message-options-agent-menu.png) | 1194 × 834 | `5d1c47b2-f418-4a93-a532-d2ebf56ee7c9` |
| [Message options / Thought menu](message-options/04-ipad/message-options-thought-menu.png) | 1194 × 834 | `72948c96-b1ba-42e0-ad3f-0e1fec894d08` |
| [Message options / Model menu](message-options/04-ipad/message-options-model-menu.png) | 1194 × 834 | `77c81694-9ab1-412e-af8e-4937b1d94eea` |
| [New session / ready](message-options/04-ipad/new-session-ready.png) | 1194 × 834 | `8895449e-83ad-4198-a2ee-d0c49d2924ce` |
| [Message options / ready](message-options/04-ipad/message-options-ready.png) | 1194 × 834 | `5ad8a15e-bb79-4fbe-a5ad-09c7b8184c00` |
| [New session / template](message-options/04-ipad/new-session-template.png) | 1194 × 834 | `6b68645e-249e-41c6-a270-af06608f018c` |
| [Message options / template](message-options/04-ipad/message-options-template.png) | 1194 × 834 | `89058770-b903-4c77-a21b-26b3184aadf1` |
| [New session / empty](message-options/04-ipad/new-session-empty.png) | 1194 × 834 | `dac345a5-3f9d-4a8b-a107-2ea27b5f0852` |
| [New session / agent set](message-options/04-ipad/new-session-agent-set.png) | 1194 × 834 | `06f3f0d5-40b4-4e2c-a9b3-1fcca7d6a9d9` |
| [New session / build](message-options/04-ipad/new-session-build.png) | 1194 × 834 | `3019fc72-2eae-4413-aeb6-eefbd6995df7` |
| [New session / thought set](message-options/04-ipad/new-session-thought-set.png) | 1194 × 834 | `74c6bdec-adcb-45eb-a2b0-779e72ec9d5c` |
| [New session / medium](message-options/04-ipad/new-session-medium.png) | 1194 × 834 | `e2c6c080-1c93-4604-a408-cb69d2788902` |
| [New session / xhigh](message-options/04-ipad/new-session-xhigh.png) | 1194 × 834 | `81f9e80c-bb6e-43e6-ae4c-86ed4cb21af6` |
| [New session / model2](message-options/04-ipad/new-session-model2.png) | 1194 × 834 | `65bb63b7-43e2-4b96-adbb-33c698598219` |
| [New session / template off](message-options/04-ipad/new-session-template-off.png) | 1194 × 834 | `c7da6abf-eeb0-44f9-a0ef-b77d1dbad7a2` |
| [Message options / empty](message-options/04-ipad/message-options-empty.png) | 1194 × 834 | `fc63c3d2-7e9c-4541-a3e3-2826094601cd` |
| [Message options / agent set](message-options/04-ipad/message-options-agent-set.png) | 1194 × 834 | `d5309e01-5d27-45ac-aaa8-5047191ad104` |
| [Message options / build](message-options/04-ipad/message-options-build.png) | 1194 × 834 | `146ded7f-3269-4acc-a0af-0c463cf090f0` |
| [Message options / thought set](message-options/04-ipad/message-options-thought-set.png) | 1194 × 834 | `6ca2999d-a37f-4990-ac09-cdb4f321b99c` |
| [Message options / medium](message-options/04-ipad/message-options-medium.png) | 1194 × 834 | `71a1827f-a925-4482-a314-fbab552da7d4` |
| [Message options / xhigh](message-options/04-ipad/message-options-xhigh.png) | 1194 × 834 | `f63eb498-6173-4f3b-a099-8f3bd7a1cc7f` |
| [Message options / model2](message-options/04-ipad/message-options-model2.png) | 1194 × 834 | `7bb63e2b-c9b4-487b-af61-2aae785400ee` |
| [Message options / template off](message-options/04-ipad/message-options-template-off.png) | 1194 × 834 | `4dd2dbb6-84c3-444c-ab07-970508141bd2` |

### Keyboard · New session

| Artboard | PNG Size | Artboard ID |
| --- | ---: | --- |
| [iPhone / New session · first message](message-options/keyboard-new-session/iphone-new-session-first-message.png) | 402 × 874 | `e3dbcee7-78ea-4b22-af9f-335b1bd1dff7` |
| [iPad / New session · first message](message-options/keyboard-new-session/ipad-new-session-first-message.png) | 1194 × 834 | `17759cad-5e87-4d2e-a3dd-7bc928830395` |
| [iPhone / New session · upper fields](message-options/keyboard-new-session/iphone-new-session-upper-fields.png) | 402 × 874 | `9aa6f8e0-770a-4ffb-a400-6f26a0dcc07b` |
| [iPad / New session · model in view](message-options/keyboard-new-session/ipad-new-session-model-in-view.png) | 1194 × 834 | `efc09eca-080d-4f19-aa03-97ea84b69122` |
<a id="in-app-browser"></a>

## Campus · In-App Browser

### 01 · Web links and floating pages

| Artboard | PNG size | Artboard ID |
| --- | ---: | --- |
| [Web links / In-app web pages] (in-app-browser/01-web-links-and-floating-pages/web-links.png) | 1420 × 866 | `b4e070f9-cad7-47df-afb4-55dfb521a758` |
| [Web links / Floats and Web Lists] (in-app-browser/01-web-links-and-floating-pages/web-links-fc179460-31ef-4b11-a7ac-05d71673d933.png) | 1420 × 891 | `fc179460-31ef-4b11-a7ac-05d71673d933` |
| [Web links / Login and Recovery] (in-app-browser/01-web-links-and-floating-pages/web-links-4960beb9-0241-4996-ac92-338bc8717afd.png) | 1280 × 882 | `4960beb9-0241-4996-ac92-338bc8717afd` |
| [Web links / Windows, Focus, and Keyboard] (in-app-browser/01-web-links-and-floating-pages/web-links-11b07f8f-1e59-42cc-a8cd-2afff8380144.png) | 1420 × 903 | `11b07f8f-1e59-42cc-a8cd-2afff8380144` |
### 02 · iPhone

| Artboard | PNG size | Artboard ID |
| --- | ---: | --- |
| [iPhone / Message links] (in-app-browser/02-iphone/iphone-message-links.png) | 402 × 874 | `8f71171d-c327-408c-a3a2-1ae108f2c37a` |
| [iPhone / Minimized runbook] (in-app-browser/02-iphone/iphone-minimized-runbook.png) | 402 × 874 | `8f36e1b0-e658-4a60-a5ec-ee26ba5fb568` |
| [iPhone / Minimized at rollback procedure] (in-app-browser/02-iphone/iphone-minimized-at-rollback-procedure.png) | 402 × 874 | `265e4a7f-2dee-44d4-a589-a69661edc378` |
| [iPhone / Minimized pipeline] (in-app-browser/02-iphone/iphone-minimized-pipeline.png) | 402 × 874 | `906f6d6f-caae-43c7-a380-0d4eb0f89479` |
| [iPhone / Minimized sign-in] (in-app-browser/02-iphone/iphone-minimized-sign-in.png) | 402 × 874 | `a207601c-fb50-479f-ad54-fe0f3b1bacac` |
| [iPhone / Floating page above keyboard](in-app-browser/02-iphone/iphone-floating-page-above-keyboard.png) | 402 × 874 | `13f6507f-b6b4-4806-a968-db6188cb201d` |
| [iPhone / First visit · website sign-in](in-app-browser/02-iphone/iphone-first-visit-website-sign-in.png) | 402 × 874 | `95cab8dd-ccd5-4cba-ac34-ac74163bb12a` |
| [iPhone / Pipeline with sign-in page open](in-app-browser/02-iphone/iphone-pipeline-with-sign-in-page-open.png) | 402 × 874 | `f56344f3-dda6-49f6-aba0-558fa0fce174` |
| [iPhone / Sign-in with pipeline open](in-app-browser/02-iphone/iphone-sign-in-with-pipeline-open.png) | 402 × 874 | `8aaebd14-c036-4e4f-a045-55474590689a` |
| [iPhone / Two pages · sign-in pending](in-app-browser/02-iphone/iphone-two-pages-sign-in-pending.png) | 402 × 874 | `38650024-efd1-4494-a24c-df8b923c11d9` |
| [iPhone / Choose page · sign-in pending](in-app-browser/02-iphone/iphone-choose-page-sign-in-pending.png) | 402 × 874 | `3222a361-10cf-4d56-aabb-ba3fcc8b190e` |
| [iPhone / Payment storage](in-app-browser/02-iphone/iphone-payment-storage.png) | 402 × 874 | `65f806b3-e72c-4e83-a220-f30868664310` |
| [iPhone / Rollback procedure · review note](in-app-browser/02-iphone/iphone-rollback-procedure-review-note.png) | 402 × 874 | `4b8cea9e-1b04-4f94-aabe-5d42579d0184` |
| [iPhone / Payment storage · Forward available](in-app-browser/02-iphone/iphone-payment-storage-forward-available.png) | 402 × 874 | `6f8e57da-bb5e-4ef0-aac6-e5f9acd17bee` |
| [iPhone / Pipeline · single page](in-app-browser/02-iphone/iphone-pipeline-single-page.png) | 402 × 874 | `f83543d6-2740-4112-ae44-b4617047a7dd` |
| [iPhone / Payment storage · 2 pages](in-app-browser/02-iphone/iphone-payment-storage-2-pages.png) | 402 × 874 | `8c0eaf3d-6d55-48fc-af90-1a1b6bc26c95` |
| [iPhone / Pipeline with Payment storage](in-app-browser/02-iphone/iphone-pipeline-with-payment-storage.png) | 402 × 874 | `f127edc4-285f-411d-ac40-b0cb01b68756` |
| [iPhone / Two minimized pages · Payment storage](in-app-browser/02-iphone/iphone-two-minimized-pages-payment-storage.png) | 402 × 874 | `33f58032-c7ba-4bc5-a68a-c91eb1f1546a` |
| [iPhone / Web pages · Payment storage / stack](in-app-browser/02-iphone/iphone-web-pages-payment-storage-stack.png) | 402 × 874 | `927b822d-1034-45c6-acf0-38cb3febdb66` |
| [iPhone / Web pages · Payment storage / doc](in-app-browser/02-iphone/iphone-web-pages-payment-storage-doc.png) | 402 × 874 | `e355fd2a-aa69-4554-ab69-da5c58295eae` |
| [iPhone / Web pages · Payment storage / ci](in-app-browser/02-iphone/iphone-web-pages-payment-storage-ci.png) | 402 × 874 | `61e53fe5-b019-4d03-af40-0bc5f2c6b308` |
| [iPhone / Rollback procedure · 2 pages](in-app-browser/02-iphone/iphone-rollback-procedure-2-pages.png) | 402 × 874 | `22c32c61-f754-4634-a5a8-2776ca7c6877` |
| [iPhone / Pipeline with Rollback procedure](in-app-browser/02-iphone/iphone-pipeline-with-rollback-procedure.png) | 402 × 874 | `6e64f501-9617-481d-ae48-e54337e2bbeb` |
| [iPhone / Two minimized pages · Rollback procedure](in-app-browser/02-iphone/iphone-two-minimized-pages-rollback-procedure.png) | 402 × 874 | `138487cc-6518-4a9a-ac6e-ebd1004d2494` |
| [iPhone / Web pages · Rollback procedure / stack](in-app-browser/02-iphone/iphone-web-pages-rollback-procedure-stack.png) | 402 × 874 | `7c25f68e-f2b8-4293-a343-98dd1e6d12f3` |
| [iPhone / Web pages · Rollback procedure / doc](in-app-browser/02-iphone/iphone-web-pages-rollback-procedure-doc.png) | 402 × 874 | `9496c8aa-c256-43de-a881-48c31cd3e0ee` |
| [iPhone / Web pages · Rollback procedure / ci](in-app-browser/02-iphone/iphone-web-pages-rollback-procedure-ci.png) | 402 × 874 | `271eecaf-f732-403b-a547-d9b7df3caac5` |
| [iPhone / Floating page · leading edge](in-app-browser/02-iphone/iphone-floating-page-leading-edge.png) | 402 × 874 | `726d50cc-5935-4fae-a9da-9d8a841b9df5` |
| [iPhone / Floating page actions](in-app-browser/02-iphone/iphone-floating-page-actions.png) | 402 × 874 | `99995131-02c2-4e24-ab30-284505c65160` |
| [iPhone / Floating page · Sessions](in-app-browser/02-iphone/iphone-floating-page-sessions.png) | 402 × 874 | `f924b818-3aab-4855-a5fc-e982e5254a73` |
| [iPhone / Sessions · page closed](in-app-browser/02-iphone/iphone-sessions-page-closed.png) | 402 × 874 | `aa622502-3a6a-476f-a6f3-7714f1887fec` |
| [iPhone / Runbook opened from Sessions](in-app-browser/02-iphone/iphone-runbook-opened-from-sessions.png) | 402 × 874 | `4da90424-e5cd-480b-a390-565ebbdf470c` |
| [iPhone / Floating page · Campus](in-app-browser/02-iphone/iphone-floating-page-campus.png) | 402 × 874 | `7ace9a97-26ce-41dd-a77e-e4ef8eab7418` |
| [iPhone / Runbook from Campus session](in-app-browser/02-iphone/iphone-runbook-from-campus-session.png) | 402 × 874 | `de6a5415-645c-41d7-a634-a9013b48ff3a` |
| [iPhone / Campus session · page closed](in-app-browser/02-iphone/iphone-campus-session-page-closed.png) | 402 × 874 | `ee1986e5-997d-4f7e-a144-69698f97d49c` |
| [iPhone / Web page unavailable](in-app-browser/02-iphone/iphone-web-page-unavailable.png) | 402 × 874 | `20285bee-9013-4512-a6d9-30564dd6177f` |
| [iPhone / Minimized page · offline](in-app-browser/02-iphone/iphone-minimized-page-offline.png) | 402 × 874 | `b90360fd-16c5-4f7b-a6de-a2306f8c437d` |
| [iPhone / Website input and keyboard](in-app-browser/02-iphone/iphone-website-input-and-keyboard.png) | 402 × 874 | `7900285a-ced1-4b09-a164-4a763b9514d2` |

### 03 · iPad

| Artboard | PNG size | Artboard ID |
| --- | ---: | --- |
| [iPad / Message links] (in-app-browser/03-ipad/ipad-message-links.png) | 1194 × 834 | `d9b77c44-7d0e-48d2-af07-39d33f5ceb71` |
| [iPad / Minimized runbook] (in-app-browser/03-ipad/ipad-minimized-runbook.png) | 1194 × 834 | `84d27634-6824-452a-a7f4-10c30c21c265` |
| [iPad / Minimized at rollback procedure] (in-app-browser/03-ipad/ipad-minimized-at-rollback-procedure.png) | 1194 × 834 | `3fdc0687-d553-497a-a99f-99fbba16c1ec` |
| [iPad / Minimized pipeline] (in-app-browser/03-ipad/ipad-minimized-pipeline.png) | 1194 × 834 | `ed1ea076-c5ed-45c2-a5a1-fac3a0b2beab` |
| [iPad / Minimized sign-in] (in-app-browser/03-ipad/ipad-minimized-sign-in.png) | 1194 × 834 | `ff6dc91e-5e35-4dc9-a888-a998275de43c` |
| [iPad / Floating page above keyboard](in-app-browser/03-ipad/ipad-floating-page-above-keyboard.png) | 1194 × 834 | `7b624f7b-15fb-4fa3-a203-bc11bbdc89e8` |
| [iPad / First visit · website sign-in](in-app-browser/03-ipad/ipad-first-visit-website-sign-in.png) | 1194 × 834 | `00f19835-9d5f-4bcb-a903-049b0c002f59` |
| [iPad / Pipeline with sign-in page open](in-app-browser/03-ipad/ipad-pipeline-with-sign-in-page-open.png) | 1194 × 834 | `e6b4fdb8-e9ca-49bb-a887-5b40fe0c98e4` |
| [iPad / Sign-in with pipeline open](in-app-browser/03-ipad/ipad-sign-in-with-pipeline-open.png) | 1194 × 834 | `a90632db-8bf4-46af-abd9-c522926df2c9` |
| [iPad / Two pages · sign-in pending](in-app-browser/03-ipad/ipad-two-pages-sign-in-pending.png) | 1194 × 834 | `811c2f4b-0921-4b39-a191-57da25e69624` |
| [iPad / Choose page · sign-in pending](in-app-browser/03-ipad/ipad-choose-page-sign-in-pending.png) | 1194 × 834 | `aa823075-6751-4036-ad4e-c7e453b2a751` |
| [iPad / Payment storage](in-app-browser/03-ipad/ipad-payment-storage.png) | 1194 × 834 | `44feaa95-0cad-44c2-a3e6-95c19d95f7e3` |
| [iPad / Rollback procedure · review note](in-app-browser/03-ipad/ipad-rollback-procedure-review-note.png) | 1194 × 834 | `14b261b4-e8ee-41cf-a040-f818f2baad7f` |
| [iPad / Payment storage · Forward available](in-app-browser/03-ipad/ipad-payment-storage-forward-available.png) | 1194 × 834 | `644405f2-1590-4839-a64e-ec7db9d52293` |
| [iPad / Pipeline · single page](in-app-browser/03-ipad/ipad-pipeline-single-page.png) | 1194 × 834 | `284d16f2-63ab-4524-ab43-3c3a5e4ca8e0` |
| [iPad / Payment storage · 2 pages](in-app-browser/03-ipad/ipad-payment-storage-2-pages.png) | 1194 × 834 | `c8de75fe-0b08-47ef-a792-24d3a1bc2581` |
| [iPad / Pipeline with Payment storage](in-app-browser/03-ipad/ipad-pipeline-with-payment-storage.png) | 1194 × 834 | `6767ca6d-d780-4424-a154-b16cf9e91877` |
| [iPad / Two minimized pages · Payment storage](in-app-browser/03-ipad/ipad-two-minimized-pages-payment-storage.png) | 1194 × 834 | `4bf4637f-9fe6-4c37-a0b2-bd3f4cfff0c6` |
| [iPad / Web pages · Payment storage / stack](in-app-browser/03-ipad/ipad-web-pages-payment-storage-stack.png) | 1194 × 834 | `cf512dc1-b94f-4fe3-a480-9f00b82ec317` |
| [iPad / Web pages · Payment storage / doc](in-app-browser/03-ipad/ipad-web-pages-payment-storage-doc.png) | 1194 × 834 | `8e9721c7-914b-4215-accf-0966818e5401` |
| [iPad / Web pages · Payment storage / ci](in-app-browser/03-ipad/ipad-web-pages-payment-storage-ci.png) | 1194 × 834 | `1f253f75-9253-4ee1-ae4a-e3c5a771d329` |
| [iPad / Rollback procedure · 2 pages](in-app-browser/03-ipad/ipad-rollback-procedure-2-pages.png) | 1194 × 834 | `6bf30263-4fd9-43a7-a6cb-4233e18c371f` |
| [iPad / Pipeline with Rollback procedure](in-app-browser/03-ipad/ipad-pipeline-with-rollback-procedure.png) | 1194 × 834 | `51cf4df9-0660-4bbd-a8ae-c4fa7a98b733` |
| [iPad / Two minimized pages · Rollback procedure](in-app-browser/03-ipad/ipad-two-minimized-pages-rollback-procedure.png) | 1194 × 834 | `a758b2c7-37c6-4c5e-a82a-ece01761015d` |
| [iPad / Web pages · Rollback procedure / stack](in-app-browser/03-ipad/ipad-web-pages-rollback-procedure-stack.png) | 1194 × 834 | `3aba5e5d-31e8-47e0-a9f5-41e0fb049b30` |
| [iPad / Web pages · Rollback procedure / doc](in-app-browser/03-ipad/ipad-web-pages-rollback-procedure-doc.png) | 1194 × 834 | `c0824a1a-f648-44a6-a517-ef9f95f2ccc3` |
| [iPad / Web pages · Rollback procedure / ci](in-app-browser/03-ipad/ipad-web-pages-rollback-procedure-ci.png) | 1194 × 834 | `ea3f73bd-d231-446c-a182-d66c2baa00dc` |
| [iPad / Floating page · leading edge](in-app-browser/03-ipad/ipad-floating-page-leading-edge.png) | 1194 × 834 | `a897f8cc-092d-4131-a1ae-ce9834801ffc` |
| [iPad / Floating page actions](in-app-browser/03-ipad/ipad-floating-page-actions.png) | 1194 × 834 | `d7d70186-a641-4bbb-a85f-3ae57eacd461` |
| [iPad / Floating page · Sessions](in-app-browser/03-ipad/ipad-floating-page-sessions.png) | 1194 × 834 | `4a12982c-c030-405e-a4e0-181a98f4ac0c` |
| [iPad / Sessions · page closed](in-app-browser/03-ipad/ipad-sessions-page-closed.png) | 1194 × 834 | `f63980ab-1514-4245-a4df-17e282b54185` |
| [iPad / Runbook opened from Sessions](in-app-browser/03-ipad/ipad-runbook-opened-from-sessions.png) | 1194 × 834 | `791ace31-eda6-480d-a233-a237d63a6ba7` |
| [iPad / Floating page · Campus](in-app-browser/03-ipad/ipad-floating-page-campus.png) | 1194 × 834 | `69a9661b-6b0d-4a57-a601-297bf96cdce1` |
| [iPad / Runbook from Campus session](in-app-browser/03-ipad/ipad-runbook-from-campus-session.png) | 1194 × 834 | `3a75d879-19ae-4b77-aab3-42c48e5ea28b` |
| [iPad / Campus session · page closed](in-app-browser/03-ipad/ipad-campus-session-page-closed.png) | 1194 × 834 | `8f0e8202-6bb2-46e5-a9c1-344355121174` |
| [iPad / Web page unavailable](in-app-browser/03-ipad/ipad-web-page-unavailable.png) | 1194 × 834 | `7298968e-80c1-46ac-aefa-d296adff8c70` |
| [iPad / Minimized page · offline](in-app-browser/03-ipad/ipad-minimized-page-offline.png) | 1194 × 834 | `71dfb607-98a2-4bb2-a8ec-8d5777cd3ac9` |
| [iPad / Expanded page / top](in-app-browser/03-ipad/ipad-expanded-page-top.png) | 1194 × 834 | `a941e4d3-b50f-41ca-a866-b960c139d1c7` |
| [iPad / Expanded page / read](in-app-browser/03-ipad/ipad-expanded-page-read.png) | 1194 × 834 | `e002511c-f469-445f-a0e2-42672b1d8830` |
| [iPad / Expanded page / ci](in-app-browser/03-ipad/ipad-expanded-page-ci.png) | 1194 × 834 | `ff2c5cd7-4825-4b33-a318-038ff011b330` |
| [iPad / Expanded page / pair-top](in-app-browser/03-ipad/ipad-expanded-page-pair-top.png) | 1194 × 834 | `7f5cd663-c6dc-4c33-a518-8682394d441e` |
| [iPad / Expanded page / pair-read](in-app-browser/03-ipad/ipad-expanded-page-pair-read.png) | 1194 × 834 | `20a8955b-6cd5-4af4-a8b1-10243828a43e` |
| [iPad / Expanded page / ci-top](in-app-browser/03-ipad/ipad-expanded-page-ci-top.png) | 1194 × 834 | `9085a2a7-2235-49e6-a86d-64139aa31b1d` |
| [iPad / Expanded page / ci-read](in-app-browser/03-ipad/ipad-expanded-page-ci-read.png) | 1194 × 834 | `43681975-489c-4f90-a896-014f86f9bd40` |
| [iPad / Compact window / source](in-app-browser/03-ipad/ipad-compact-window-source.png) | 600 × 834 | `60efbc08-e7c9-489a-ad26-04014e97928a` |
| [iPad / Compact window / read](in-app-browser/03-ipad/ipad-compact-window-read.png) | 600 × 834 | `c13c51cf-2264-4d49-a109-bf2b8637cf0e` |
| [iPad / Compact window / min](in-app-browser/03-ipad/ipad-compact-window-min.png) | 600 × 834 | `44e64d4a-60e3-46d1-a2fe-30d3d55fcaca` |
| [iPad / Compact window / pipeline](in-app-browser/03-ipad/ipad-compact-window-pipeline.png) | 600 × 834 | `212fc92c-9a4e-4fbd-a107-ec496b7846cd` |
| [iPad / Compact window / minimized pipeline](in-app-browser/03-ipad/ipad-compact-window-minimized-pipeline.png) | 600 × 834 | `53242624-dc4d-464a-a29d-b49e3743acbd` |
| [iPad / Website input and keyboard](in-app-browser/03-ipad/ipad-website-input-and-keyboard.png) | 1194 × 834 | `24e7783a-0d4d-4a33-a903-ddf37487c90c` |

### 04 · Browser components

| Artboard | PNG Size | Artboard ID |
| --- | ---: | --- |
| [Browser / Campus Night / Floating pages · single](in-app-browser/04-browser-components/browser-campus-night-floating-pages-single.png) | 54 × 54 | `ee35b0ed-69f0-43d0-a1f9-dd2141186e3c` |
| [Browser / Campus Night / Floating pages · multiple](in-app-browser/04-browser-components/browser-campus-night-floating-pages-multiple.png) | 54 × 54 | `fcac958c-bf5f-418f-af48-aac3c83be360` |
| [Browser / Campus / Floating pages · single](in-app-browser/04-browser-components/browser-campus-floating-pages-single.png) | 54 × 54 | `af577e5b-1045-4f2f-a268-a20eec72d0a0` |
| [Browser / Campus / Floating pages · multiple](in-app-browser/04-browser-components/browser-campus-floating-pages-multiple.png) | 54 × 54 | `29d37ded-a3d0-4204-ae79-8669e2ae373e` |
| [Browser / Toolbar / Close page](in-app-browser/04-browser-components/browser-toolbar-close-page.png) | 44 × 44 | `9c4b9c19-075b-43aa-acd8-f00ca86a81d8` |
| [Browser / Toolbar / Minimize page](in-app-browser/04-browser-components/browser-toolbar-minimize-page.png) | 91 × 44 | `12c92669-340c-4f41-af76-e7bc2d5c91b3` |
| [Browser / Site mark / Fieldnotes](in-app-browser/04-browser-components/browser-site-mark-fieldnotes.png) | 25 × 25 | `c68bfd75-b40f-4013-a496-745db2f76d77` |
| [Browser / Site mark / Builds](in-app-browser/04-browser-components/browser-site-mark-builds.png) | 25 × 25 | `b4ab4015-14b3-49eb-a1a8-c30c90306bb7` |

<a id="design-system"></a>

## Campus · Design System

### 00 · Design guide

| Artboard | PNG Size | Artboard ID |
| --- | ---: | --- |
| [Start here / Native iPhone & iPad](design-system/00-design-guide/start-here-native-iphone-ipad.png) | 1100 × 742 | `30a1d9da-c5fa-4e38-a137-8cca10729d9d` |
| [Color / Campus Night and Campus](design-system/00-design-guide/color-campus-night-and-campus.png) | 1100 × 742 | `e3e97b58-bb18-48a2-a974-77c4e61a91e4` |
| [Type / Sizes, spacing and touch](design-system/00-design-guide/type-sizes-spacing-and-touch.png) | 1100 × 742 | `71002b74-b205-40f1-ab77-b91881897e65` |
| [Messages / Event hierarchy](design-system/00-design-guide/messages-event-hierarchy.png) | 1100 × 742 | `b6493369-e12a-423a-a28a-4601726282f6` |
| [Input / Queue and human requests](design-system/00-design-guide/input-queue-and-human-requests.png) | 1100 × 742 | `e19e3fbb-92f3-4e4d-ac9d-4d7d045b1655` |
| [Layout / iPhone, iPad and Split View](design-system/00-design-guide/layout-iphone-ipad-and-split-view.png) | 1100 × 742 | `1fe199d1-c237-47b0-ae7f-3ee37be99f41` |
| [Handoff / Design verification](design-system/00-design-guide/handoff-design-verification.png) | 1100 × 742 | `244fd298-61aa-44da-a3cc-638a80fa2b90` |
| [Interaction index / iPhone and iPad](design-system/00-design-guide/interaction-index-iphone-and-ipad.png) | 1120 × 807 | `eb907d49-655c-4354-afd1-0ecf48f45046` |
| [Terminal / XTERM palette](design-system/00-design-guide/terminal-xterm-palette.png) | 1120 × 775 | `df00061b-fedb-4cd2-a370-bb908b05c730` |
| [Interaction / Attachments, artifacts and queue](design-system/00-design-guide/interaction-attachments-artifacts-and-queue.png) | 1120 × 775 | `279b0505-8b4d-449c-a054-993ee4601829` |
| [Motion / Session and inspector](design-system/00-design-guide/motion-session-and-inspector.png) | 1060 × 740 | `ce923f08-38ad-4963-a130-b62312617e1c` |
| [Alignment / Columns, baselines and spacing](design-system/00-design-guide/alignment-columns-baselines-and-spacing.png) | 1104 × 780 | `90b6b39b-5b5a-46e1-a548-62ea9608e5cf` |

### 01 · Brand & icons

| Artboard | PNG size | Artboard ID |
| --- | ---: | --- |
| [App icon / Campus Night] (design-system/01-brand-icons/app-icon-campus-night.png) | 1024 × 1024 | `a7bff140-1eba-4b72-a28e-3a9917d21f82` |
| [Logo mark / Campus Night] (design-system/01-brand-icons/logo-mark-campus-night.png) | 256 × 256 | `4d191976-ecbf-4464-a729-0233e9476eaa` |
| [Horizontal logo / Campus Night] (design-system/01-brand-icons/horizontal-logo-campus-night.png) | 450 × 104 | `1f73b743-c629-4150-a8af-d8ebb4ce13c4` |
| [App icon / Campus] (design-system/01-brand-icons/app-icon-campus.png) | 1024 × 1024 | `3578e0ee-4388-4e9d-a868-e3f057a015d4` |
| [Logo mark / Campus] (design-system/01-brand-icons/logo-mark-campus.png) | 256 × 256 | `17fdfb99-5e1f-4431-a4b7-7eda7820e703` |
| [Horizontal logo / Campus] (design-system/01-brand-icons/horizontal-logo-campus.png) | 450 × 104 | `84c633f6-aaef-40d2-ad4d-224e7c010129` |
| [Identity / optical sizes and symbols](design-system/01-brand-icons/identity-optical-sizes-and-symbols.png) | 1060 × 720 | `4e3332e0-8930-465b-a9a5-e49fb23f942d` |

### 02 · Components

| Artboard | PNG size | Artboard ID |
| --- | ---: | --- |
| [Composer / iPhone / Campus Night] (design-system/02-components/composer-iphone-campus-night.png) | 382 × 78 | `9adac8f5-1fa2-407a-a4af-fd4c5eb8e599` |
| [Subagent group / iPhone / Campus Night] (design-system/02-components/subagent-group-iphone-campus-night.png) | 370 × 210 | `2926a834-da5a-488f-af53-ee3298c3b29b` |
| [User input / iPhone / Campus Night] (design-system/02-components/user-input-iphone-campus-night.png) | 370 × 58 | `38627c1a-c3ae-4d15-a448-13fc5a8a7d2c` |
| [Session title / iPhone / Campus Night] (design-system/02-components/session-title-iphone-campus-night.png) | 402 × 56 | `2513f1bf-46e8-438a-a9aa-e8617227a874` |
| [Composer / iPhone / Campus] (design-system/02-components/composer-iphone-campus.png) | 382 × 78 | `97117811-2f69-4685-a165-89a411acc22c` |
| [Subagent group / iPhone / Campus](design-system/02-components/subagent-group-iphone-campus.png) | 370 × 210 | `bd1dd6ef-8128-471f-a26a-7ab0062b3e68` |
| [User input / iPhone / Campus](design-system/02-components/user-input-iphone-campus.png) | 370 × 58 | `e4cc6ccd-c307-4b41-a919-989dead6dba5` |
| [Session title / iPhone / Campus](design-system/02-components/session-title-iphone-campus.png) | 402 × 56 | `7ff5ba57-a0fe-44ff-a9d7-0f4adbec08fa` |
| [Composer / iPad / Campus Night](design-system/02-components/composer-ipad-campus-night.png) | 716 × 73 | `7ee33305-7426-4a49-aeb4-ab4ab837ba04` |
| [Queued messages / iPad / Campus Night](design-system/02-components/queued-messages-ipad-campus-night.png) | 716 × 49 | `df078554-fab1-4671-a6b4-f00cc11a1074` |
| [Turn summary / iPad / Campus Night](design-system/02-components/turn-summary-ipad-campus-night.png) | 206 × 92 | `f70bbfdf-d10e-4f89-a23c-7f03e108b968` |
| [Markdown output / iPad / Campus Night](design-system/02-components/markdown-output-ipad-campus-night.png) | 689 × 71 | `c759105e-dbc4-48fd-ad75-275c61e1bb54` |
| [Session toolbar / iPad / Campus Night](design-system/02-components/session-toolbar-ipad-campus-night.png) | 756 × 62 | `c79feaf0-cbed-4e9f-a9e2-2a6ac2be46ad` |
| [Composer / iPad / Campus](design-system/02-components/composer-ipad-campus.png) | 716 × 73 | `c9b59abe-986e-4f09-a0d2-2e13d6e3a2fb` |
| [Queued messages / iPad / Campus](design-system/02-components/queued-messages-ipad-campus.png) | 716 × 71 | `0c26c595-dc59-428e-a66c-c71271bdb812` |
| [Turn summary / iPad / Campus](design-system/02-components/turn-summary-ipad-campus.png) | 206 × 92 | `13ce935b-3a1f-49a0-af91-7830a0a6263a` |
| [Human request / iPad / Campus](design-system/02-components/human-request-ipad-campus.png) | 714 × 76 | `59fc7ae2-3374-4ec4-aad2-656e34f7dfb6` |
| [Markdown output / iPad / Campus](design-system/02-components/markdown-output-ipad-campus.png) | 689 × 71 | `b885f1bd-2f5f-4d0e-ac6d-f03d1dd6dde4` |
| [Session toolbar / iPad / Campus](design-system/02-components/session-toolbar-ipad-campus.png) | 756 × 62 | `eb05065c-047b-4452-aac2-b0fd184b2f03` |
| [Identity / Conductor mark / Campus Night](design-system/02-components/identity-conductor-mark-campus-night.png) | 40 × 41 | `4c99373d-421d-4276-ab1f-dd427051e7bd` |
| [Control / Primary button / Campus Night](design-system/02-components/control-primary-button-campus-night.png) | 132 × 45 | `31206774-ec79-4de2-a451-a8c077a36b2d` |
| [Control / Text field / Campus Night](design-system/02-components/control-text-field-campus-night.png) | 303 × 53 | `f234f224-694c-4f98-a9f3-353cf7a58203` |
| [Status / Waiting / Campus Night](design-system/02-components/status-waiting-campus-night.png) | 97 × 30 | `b5182d5a-00d0-4fdf-a149-ba32c88a6921` |
| [Identity / Conductor mark / Campus](design-system/02-components/identity-conductor-mark-campus.png) | 40 × 40 | `d48bdf78-f6e6-41e8-aec3-2abff1d08181` |
| [Control / Primary button / Campus](design-system/02-components/control-primary-button-campus.png) | 132 × 45 | `444c5ff3-0c1a-4220-ae51-c293cc72d848` |
| [Control / Text field / Campus](design-system/02-components/control-text-field-campus.png) | 303 × 53 | `4da117c7-d49d-4673-a7c4-8d167dc630b6` |
| [Status / Waiting / Campus](design-system/02-components/status-waiting-campus.png) | 97 × 30 | `653e5045-946a-48f5-a651-10799e62a3de` |
| [Components / Campus Night](design-system/02-components/components-campus-night.png) | 1090 × 741 | `ea17a2cc-5606-4fa5-a603-837bf60eadfe` |
| [Components / Campus](design-system/02-components/components-campus.png) | 1090 × 741 | `55de34f4-7c00-4ed3-a157-4926e4e78376` |
| [States / Replies, attachments and files](design-system/02-components/states-replies-attachments-and-files.png) | 1100 × 743 | `461a3bfd-0936-4e14-a194-4a1c993ee7c5` |
| [Symbols / Native controls](design-system/02-components/symbols-native-controls.png) | 1090 × 741 | `1d77e78c-be8d-4e9e-a7b7-5927d9324c10` |

### 06 · Keyboard & focus

| Artboard | PNG Size | Artboard ID |
| --- | ---: | --- |
| [Keyboard / Layout and Scroll](design-system/06-keyboard-focus/keyboard.png) | 1280 × 836 | `9768a311-55c8-41a0-a3cd-04082faca0ce` |
| [iPhone / Keyboard Dismissed](design-system/06-keyboard-focus/iphone.png) | 402 × 874 | `ec047a99-ad2e-4a59-aea0-03889a162a90` |
| [iPad / Keyboard Dismissed](design-system/06-keyboard-focus/ipad.png) | 1194 × 834 | `0409bf38-4bbb-4273-a236-1ec77b416669` |
| [iPhone / Docked Keyboard](design-system/06-keyboard-focus/iphone-57e8bb4c-2beb-43f9-a49f-cff4be477629.png) | 402 × 874 | `57e8bb4c-2beb-43f9-a49f-cff4be477629` |
| [iPad / Docked Keyboard](design-system/06-keyboard-focus/ipad-f10abea5-cea8-422f-a103-20a07222e9a1.png) | 1194 × 834 | `f10abea5-cea8-422f-a103-20a07222e9a1` |
| [iPhone / Multi-line Draft](design-system/06-keyboard-focus/iphone-9c2c8782-0de2-49dd-a205-07fe21c8257a.png) | 402 × 874 | `9c2c8782-0de2-49dd-a205-07fe21c8257a` |
| [iPhone / Read Earlier Records](design-system/06-keyboard-focus/iphone-8d262e44-8b52-4bb6-a24f-8343a1888e70.png) | 402 × 874 | `8d262e44-8b52-4bb6-a24f-8343a1888e70` |
| [iPhone / Slash Input](design-system/06-keyboard-focus/iphone-a708b601-59db-4be9-a14a-e4a235164677.png) | 402 × 874 | `a708b601-59db-4be9-a14a-e4a235164677` |
| [iPhone / Inserted Slash Command](design-system/06-keyboard-focus/iphone-a6cc4f26-d4f7-47f2-a8aa-b8ebdfc46def.png) | 402 × 874 | `a6cc4f26-d4f7-47f2-a8aa-b8ebdfc46def` |
| [iPhone / Open Session · Search](design-system/06-keyboard-focus/iphone-open-session-search.png) | 402 × 874 | `b6bc00e5-2a57-44e3-a113-442596bbbffa` |
| [iPhone / Answer Request · Context](design-system/06-keyboard-focus/iphone-answer-request-context.png) | 402 × 874 | `3dc5bac0-abbb-41ce-afe1-3454f2a73703` |
| [iPhone / Terminal · shell input](design-system/06-keyboard-focus/iphone-terminal-shell-input.png) | 402 × 874 | `54fb99f4-c44b-48d9-af35-e97eeae66789` |
| [iPad / Multi-line Draft](design-system/06-keyboard-focus/ipad-4da5edb4-bf84-4598-aac4-e7726b322030.png) | 1194 × 834 | `4da5edb4-bf84-4598-aac4-e7726b322030` |
| [iPad / Floating Keyboard](design-system/06-keyboard-focus/ipad-d9d10ef7-22c7-422b-aa44-5d98c7da35a9.png) | 1194 × 834 | `d9d10ef7-22c7-422b-aa44-5d98c7da35a9` |
| [iPad / Move Floating Keyboard to Input Area](design-system/06-keyboard-focus/ipad-ebcc9bb2-efea-4391-a9da-09094dacd2d1.png) | 1194 × 834 | `ebcc9bb2-efea-4391-a9da-09094dacd2d1` |
| [iPad / External Keyboard](design-system/06-keyboard-focus/ipad-6eb7f3fe-6bc7-4811-ae4b-d84f079ac0df.png) | 1194 × 834 | `6eb7f3fe-6bc7-4811-ae4b-d84f079ac0df` |
| [iPad / Slash input] (design-system/06-keyboard-focus/ipad-b64ddc16-8f29-4c30-a4eb-3330ff02de25.png) | 1194 × 834 | `b64ddc16-8f29-4c30-a4eb-3330ff02de25` |
| [iPad / Inserted Slash Command] (design-system/06-keyboard-focus/ipad-efcd7fe6-e54e-472b-a85d-36ea008c6baf.png) | 1194 × 834 | `efcd7fe6-e54e-472b-a85d-36ea008c6baf` |
| [iPad / Open session · search] (design-system/06-keyboard-focus/ipad-open-session-search.png) | 1194 × 834 | `b46cf41d-009a-47b8-aaba-392ae0a0e107` |
| [iPad / Answer request · context] (design-system/06-keyboard-focus/ipad-answer-request-context.png) | 1194 × 834 | `b5e9a207-db8d-4d2c-a418-7a03464d0772` |
| [iPad / Terminal · shell input] (design-system/06-keyboard-focus/ipad-terminal-shell-input.png) | 1194 × 834 | `c29e8c28-1ac5-4e02-af6a-3277168f9045` |
| [iPad / 600 pt window · docked](design-system/06-keyboard-focus/ipad-600-pt-window-docked.png) | 600 × 834 | `eaee257c-c846-44b0-a1ee-3deb4e0d6ebe` |
| [iPhone / Landscape · limited height](design-system/06-keyboard-focus/iphone-landscape-limited-height.png) | 874 × 402 | `3e7bfd7f-5eeb-44fe-a4bc-87c949682872` |
| [iPad / Server settings · password](design-system/06-keyboard-focus/ipad-server-settings-password.png) | 1194 × 834 | `9504e62c-7c70-4c7f-a42b-7f4986a0637c` |
| [Keyboard / iPhone · before and after](design-system/06-keyboard-focus/keyboard-iphone-before-and-after.png) | 1280 × 886 | `0fd54933-3662-49d7-a361-b0e09aae9e5c` |
| [Keyboard / iPad · before and after](design-system/06-keyboard-focus/keyboard-ipad-before-and-after.png) | 1450 × 903 | `875d87f8-12f9-47b5-a9db-75e002940c28` |
| [Keyboard / Forms and actions](design-system/06-keyboard-focus/keyboard-forms-and-actions.png) | 1410 × 904 | `83cd016f-a3dd-4f27-afa3-74c9e37f261a` |
| [Keyboard / Floating, hardware and narrow windows](design-system/06-keyboard-focus/keyboard-floating-hardware-and-narrow-windows.png) | 1400 × 927 | `22915cc4-f6b0-4a9d-a4b8-0b8c3bca0514` |
| [iPhone / Hide Keyboard · Multi-line Draft](design-system/06-keyboard-focus/iphone-515a4c70-f90d-40a4-a343-0695319195ce.png) | 402 × 874 | `515a4c70-f90d-40a4-a343-0695319195ce` |
| [iPhone / Hide Keyboard · Incomplete Slash Command](design-system/06-keyboard-focus/iphone-b16cbf77-1561-4d79-a2da-5db7dcaa454f.png) | 402 × 874 | `b16cbf77-1561-4d79-a2da-5db7dcaa454f` |
| [iPhone / Hide Keyboard · Inserted Command](design-system/06-keyboard-focus/iphone-4787523e-1cb0-4505-ab90-63b2d6d036a1.png) | 402 × 874 | `4787523e-1cb0-4505-ab90-63b2d6d036a1` |
| [iPhone / Fold Keyboard · Historical Reading Location] (design-system/06-keyboard-focus/iphone-dda89b91-1dd8-480e-a7ee-58a19e33f621.png) | 402 × 874 | `dda89b91-1dd8-480e-a7ee-58a19e33f621` |
| [iPad / Fold Keyboard · Multi-line Draft] (design-system/06-keyboard-focus/ipad-da8ed3b3-80aa-483a-af4d-38be4cc6238f.png) | 1194 × 834 | `da8ed3b3-80aa-483a-af4d-38be4cc6238f` |
| [iPad / Collapse keyboard · Incomplete slash commands] (design-system/06-keyboard-focus/ipad-427d6eff-40e6-4aa2-aec5-b6821d073131.png) | 1194 × 834 | `427d6eff-40e6-4aa2-aec5-b6821d073131` |
| [iPad / Collapse keyboard · Inserted commands] (design-system/06-keyboard-focus/ipad-b1197139-73a3-4471-ade8-f89a149cbf8f.png) | 1194 × 834 | `b1197139-73a3-4471-ade8-f89a149cbf8f` |
| [Pending requests / Top layout and keyboard] (design-system/06-keyboard-focus/pending-requests-top-layout-and-keyboard.png) | 1320 × 884 | `b0cc4d2e-95ac-431e-aff9-a8af6abb3eff` |
