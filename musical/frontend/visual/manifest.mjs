
// Visual comparison targets. Page captures use a 1440×900 viewport at 2x;
// component captures derive their logical size from the approved PNG. The
// numeric budgets, deviation limits, geometry tolerances, and inspection bands
// are established calibration values and remain unchanged by text cleanup.

export const PAGE_VIEWPORT = { width: 1440, height: 900 };

export const TARGETS = [
  {
    name: "S3",
    kind: "page",
    hash: "/settings/appearance",
    fixture: "appearance",
    benchmark: "designs/web/screens/S3-settings.png",
    budget: 0.01,
    deviation: 0.113,
    bboxTolerance: 240,
  },
  {
    name: "S3.4",
    kind: "page",
    hash: "/settings/providers",
    fixture: "providers",
    benchmark: "designs/web/screens/S3.4-settings-providers.png",
    budget: 0.01,
    deviation: 0.015,
    bboxTolerance: 24,
  },
  {
    name: "S3.5",
    kind: "page",
    hash: "/settings/storage",
    fixture: "storage",
    benchmark: "designs/web/screens/S3.5-settings-storage.png",
    budget: 0.01,
    deviation: 0.015,
    bboxTolerance: 23,
  },
  {
    name: "S3.7",
    kind: "page",
    hash: "/settings/statistics",
    fixture: "storage",
    benchmark: "designs/web/screens/S3.7-settings-statistics.png",
    budget: 0.01,
    deviation: 0.05,
    bboxTolerance: 8,
  },
  {
    name: "S3.6",
    kind: "page",
    hash: "/settings/about",
    fixture: "about",
    benchmark: "designs/web/screens/S3.6-settings-about.png",
    budget: 0.01,
    bboxTolerance: 6,
  },
  {
    name: "S3.8",
    kind: "page",
    hash: "/settings/extensions",
    fixture: "extensions",
    benchmark: "designs/web/screens/S3.8-settings-extensions.png",
    budget: 0.01,
    deviation: 0.035,
    bboxTolerance: 190,
  },
  // ---------- S3.9 Debug (work item #271: temporary Web UI static directory) ----------
  // S3.9 / S3.9.1 stay in the matrix at the standard 1% page budget with
  // no deviation lines: the boards still differ from the implementation in
  // three non-font ways (SUBMITTING SAVE fill uses board colors that are
  // not registered variables; SAVE FAILED placeholder text vs the real API
  // error the design doc mandates; breadcrumb icon pending a human
  // decision), and deviation lists may only contain confirmed
  // font-rendering noise. These two targets therefore fail visual
  // comparison until the Penpot boards are redrawn and re-exported — the
  // check runs and the failure is recorded. The targets must not be
  // removed to make the suite pass (new pages are always checked), and
  // non-font differences must not be frozen into deviation lines.
  // Measured reference values (1.107% / 3.366%) and the unblock sequence:
  // visual/calibration/s39-debug/README.md.
  {
    name: "S3.9",
    kind: "page",
    hash: "/settings/debug",
    fixture: "s3-9",
    benchmark: "designs/web/screens/S3.9-settings-debug.png",
    // Pass line: diff ratio <= 1% (page rule). Known to exceed it until the
    // board is redrawn — see the section comment above.
    budget: 0.01,
  },
  {
    // S3.9.1 four states (SAVED / CANDIDATES / SUBMITTING / SAVE FAILED)
    // render through the DEV anatomy shell.
    name: "S3.9.1",
    kind: "page",
    hash: "/_dev/page/s3-9",
    fixture: "s3-9-1",
    benchmark: "designs/web/screens/S3.9.1-debug-states.png",
    // Pass line: diff ratio <= 1% (page rule). Known to exceed it until the
    // board is redrawn — see the section comment above.
    budget: 0.01,
  },
  {
    name: "S1",
    kind: "page",
    hash: "/",
    fixture: "s1",
    benchmark: "designs/web/screens/S1-open-session-new.png",
    budget: 0.01,
    deviation: 0.027,
    bboxTolerance: 60,
  },
  {
    name: "S1.1",
    kind: "page",
    hash: "/",
    fixture: "s1-1",
    benchmark: "designs/web/screens/S1.1-open-session-history.png",
    budget: 0.01,
    deviation: 0.044,
    bboxTolerance: 60,
  },
  {
    name: "S1.2",
    kind: "page",
    hash: "/",
    fixture: "s1-2",
    benchmark: "designs/web/screens/S1.2-open-session-workdir.png",
    budget: 0.01,
    deviation: 0.028,
    bboxTolerance: 60,
  },
  {
    name: "S3.1",
    kind: "page",
    hash: "/settings/servers",
    fixture: "s3-1",
    benchmark: "designs/web/screens/S3.1-settings-servers.png",
    budget: 0.01,
    deviation: 0.028,
    bboxTolerance: 6,
  },
  {
    name: "S3.1.1",
    kind: "page",
    hash: "/settings/servers",
    fixture: "s3-1-1",
    benchmark: "designs/web/screens/S3.1.1-settings-server-add.png",
    budget: 0.01,
    deviation: 0.035,
    bboxTolerance: 10,
  },
  {
    name: "S3.1.2",
    kind: "page",
    hash: "/settings/servers",
    fixture: "s3-1-2",
    benchmark: "designs/web/screens/S3.1.2-settings-server-edit.png",
    budget: 0.01,
    deviation: 0.031,
    bboxTolerance: 13,
  },
  {
    name: "C-Skin_Preview",
    kind: "component",
    hash: "/_dev/component/skin-preview",
    benchmark: "designs/web/components/C-Skin_Preview.png",
    budget: 0.0947,
  },
  {
    name: "C-Logo_Conductor",
    kind: "component",
    hash: "/_dev/component/logo-conductor",
    benchmark: "designs/web/components/C-Logo_Conductor.png",
    budget: 0.0104,
  },
  {
    name: "C-Field_Row",
    kind: "component",
    hash: "/_dev/component/field-row",
    benchmark: "designs/web/components/C-Field_Row.png",
    budget: 0.06,
    bboxTolerance: 4,
  },
  {
    name: "C-Logo_Mark_17",
    kind: "component",
    hash: "/_dev/component/logo-mark-17",
    benchmark: "designs/web/components/C-Logo_Mark_17.png",
    budget: 0.03,
    deviation: 0.077,
    bboxTolerance: 7,
  },
  {
    name: "S2.4",
    kind: "page",
    hash: "/",
    fixture: "s2-4",
    benchmark: "designs/web/screens/S2.4-console-draft.png",
    budget: 0.01,
    deviation: 0.032,
  },
  {
    name: "C-Session_Item",
    kind: "component",
    hash: "/_dev/component/session-item",
    benchmark: "designs/web/components/C-Session_Item.png",
    budget: 0.1235,
    deviation: 0.140,
  },
  {
    name: "C-Logo_Mark_40",
    kind: "component",
    hash: "/_dev/component/logo-mark-40",
    benchmark: "designs/web/components/C-Logo_Mark_40.png",
    budget: 0.0222,
    deviation: 0.081,
  },
  {
    name: "S2",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2",
    benchmark: "designs/web/screens/S2-console-waiting-human.png",
    budget: 0.01,
    deviation: 0.094,
  },
  {
    name: "S2.1",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-1",
    benchmark: "designs/web/screens/S2.1-console-running.png",
    budget: 0.01,
    deviation: 0.09,
  },
  {
    name: "S2.2",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-2",
    benchmark: "designs/web/screens/S2.2-console-completed.png",
    budget: 0.01,
    deviation: 0.063,
    bboxTolerance: 6,
  },
  {
    name: "S2.3",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-3",
    benchmark: "designs/web/screens/S2.3-console-failed.png",
    budget: 0.01,
    deviation: 0.095,
    bboxTolerance: 6,
  },
  {
    name: "S2.5",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-5",
    benchmark: "designs/web/screens/S2.5-console-collapsed.png",
    bands: [
      [160, 185, 300, 1100], // Collapsed TURN #1 row.
    ],
    budget: 0.01,
    deviation: 0.046,
    bboxTolerance: 6,
  },
  {
    name: "C-Msg_User",
    kind: "component",
    hash: "/_dev/component/msg-user",
    benchmark: "designs/web/components/C-Msg_User.png",
    budget: 0.0267,
    bands: [
      [0, 24, 0, 40], // Prompt anchor; avoid noisy full-line glyph metrics.
      [24, 49, 0, 220], // Attachment chip.
    ],
  },
  {
    name: "C-Thinking_Row",
    kind: "component",
    hash: "/_dev/component/thinking-row",
    benchmark: "designs/web/components/C-Thinking_Row.png",
    budget: 0.0601,
    bboxTolerance: 18,
    deviation: 0.084,
    bands: [],
  },
  {
    name: "C-ToolCall_Row",
    kind: "component",
    hash: "/_dev/component/toolcall-row",
    benchmark: "designs/web/components/C-ToolCall_Row.png",
    budget: 0.0385,
    deviation: 0.044,
    bands: [
      [2, 25, 0, 130], // Left anchor for the Read state.
      [2, 25, 300, 400], // Right anchor for the duration and chevron.
    ],
  },
  {
    name: "C-Artifact_Row",
    kind: "component",
    hash: "/_dev/component/artifact-row",
    benchmark: "designs/web/components/C-Artifact_Row.png",
    budget: 0.0561,
    deviation: 0.071,
    bboxTolerance: 4,
    bands: [
      [2, 24, 0, 50], // Artifact icon anchor; text width is intentionally unlocked.
    ],
  },
  {
    name: "C-Human_Banner",
    kind: "component",
    hash: "/_dev/component/human-banner",
    benchmark: "designs/web/components/C-Human_Banner.png",
    budget: 0.0385,
    deviation: 0.06,
  },
  {
    name: "C-Human_Banner-Declared_Verdict",
    kind: "component",
    hash: "/_dev/component/human-banner-verdict",
    benchmark: "designs/web/components/C-Human_Banner-Declared_Verdict.png",
    budget: 0.073,
  },
  {
    name: "C-Human_Banner-Declared_Input",
    kind: "component",
    hash: "/_dev/component/human-banner-declared",
    benchmark: "designs/web/components/C-Human_Banner-Declared_Input.png",
    budget: 0.077,
  },
  {
    name: "C-Composer-Human_Takeover",
    kind: "component",
    hash: "/_dev/component/composer-takeover",
    fixture: "s2-takeover",
    benchmark: "designs/web/components/C-Composer-Human_Takeover.png",
    budget: 0.117,
  },
  {
    name: "C-Queue_Row",
    kind: "component",
    hash: "/_dev/component/queue-row",
    benchmark: "designs/web/components/C-Queue_Row.png",
    budget: 0.0346,
  },
  {
    name: "S2.6",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-6",
    benchmark: "designs/web/screens/S2.6-console-file-viewer.png",
    budget: 0.01,
    deviation: 0.048,
    bboxTolerance: 40,
  },
  {
    name: "S2.7",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-7",
    benchmark: "designs/web/screens/S2.7-console-terminal.png",
    budget: 0.01,
    deviation: 0.083,
    bboxTolerance: 6,
  },
  {
    name: "S2.8",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-8",
    benchmark: "designs/web/screens/S2.8-console-markdown-preview.png",
    budget: 0.01,
    deviation: 0.051,
    bboxTolerance: 40,
  },
  {
    name: "S3.2",
    kind: "page",
    hash: "/settings/templates",
    fixture: "s3-2",
    benchmark: "designs/web/screens/S3.2-settings-templates.png",
    budget: 0.01,
    deviation: 0.017,
    bboxTolerance: 7,
  },
  {
    name: "S3.3",
    kind: "page",
    hash: "/settings/templates/dev-pipeline?server=srv_local",
    fixture: "s3-3",
    benchmark: "designs/web/screens/S3.3-template-editor.png",
    budget: 0.01,
    deviation: 0.047,
    bboxTolerance: 7,
  },
  {
    name: "S3.3.1",
    kind: "page",
    hash: "/_dev/page/s3-3-1",
    fixture: "s3-3-1",
    viewport: { width: 1428, height: 947 },
    benchmark: "designs/web/screens/S3.3.1-step-inspector-agent.png",
    budget: 0.01,
    deviation: 0.089,
    bboxTolerance: 380,
  },
  {
    name: "S3.3.2",
    kind: "page",
    hash: "/_dev/page/s3-3-2",
    fixture: "s3-3-2",
    viewport: { width: 1080, height: 760 },
    benchmark: "designs/web/screens/S3.3.2-step-inspector-human.png",
    budget: 0.01,
    deviation: 0.085,
    bboxTolerance: 64,
  },
  {
    name: "S3.3.3",
    kind: "page",
    hash: "/_dev/page/s3-3-3",
    fixture: "s3-3-3",
    viewport: { width: 384, height: 741 },
    benchmark: "designs/web/screens/S3.3.3-list-editor-states.png",
    budget: 0.01,
    deviation: 0.128,
    bboxTolerance: 31,
  },
  {
    name: "S3.3.13",
    kind: "page",
    hash: "/_dev/page/additional-inputs",
    viewport: { width: 1440, height: 900 },
    benchmark: "designs/web/screens/S3.3.13-additional-inputs-editor.png",
    budget: 0.01,
    // Issue #270 calibration: 3.144% after matching the empty and populated
    // Add input colors. The default 2px bounding-box check also passes.
    deviation: 0.0345,
  },
  {
    name: "C-Step_Node",
    kind: "component",
    hash: "/_dev/component/step-node",
    benchmark: "designs/web/components/C-Step_Node.png",
    budget: 0.1297,
    deviation: 0.210,
  },
  {
    name: "C-List_Editor",
    kind: "component",
    hash: "/_dev/component/list-editor",
    benchmark: "designs/web/components/C-List_Editor.png",
    budget: 0.0711,
  },
  {
    name: "C-Additional_Input_Item",
    kind: "component",
    hash: "/_dev/component/additional-input-item",
    benchmark: "designs/web/components/C-Additional_Input_Item.png",
    // Issue #270 component calibration: 3.414% with exact item and field
    // bounds. The 4.41% limit stays within the allowed 1pp margin.
    budget: 0.0441,
  },
  // Retained mobile Web regression snapshots. The obsolete source images and
  // their crop script were removed; these checked-in 390 x 740 snapshots are
  // not design sources and must not be regenerated from designs/mobile.
  {
    name: "M2.14",
    kind: "page",
    hash: "/m/home",
    fixture: "m-home",
    viewport: { width: 390, height: 740 },
    benchmark: "musical/frontend/visual/mobile-benchmarks/M2.14-session-list.png",
    budget: 0.01,
    // Historical calibration from 2026-11-05 measured 15.36%; the 15.9%
    // allowance includes 0.5 percentage points. Known differences are text
    // sizing, the running status color, and a 73 px bottom-bound difference.
    // Keep this case for regression checks only; new UI work needs a current
    // approved design instead of changing this allowance.
    deviation: 0.159,
    bboxTolerance: 80,
  },
  {
    name: "M3.4",
    kind: "page",
    hash: "/m/settings/templates/dev-pipeline",
    fixture: "s3-3",
    viewport: { width: 390, height: 740 },
    benchmark: "musical/frontend/visual/mobile-benchmarks/M3.4-template-editor.png",
    budget: 0.01,
    // Historical calibration from 2026-11-05 measured 5.695%; the 6.2%
    // allowance includes 0.5 percentage points. The mobile flow uses ordered
    // cards rather than the former free-position canvas. Keep this case for
    // regression checks only; new UI work needs a current approved design.
    deviation: 0.062,
    bboxTolerance: 80,
  },
  { name: "S3.3.5", kind: "page", hash: "/_dev/page/sub-template", query: "tab=basic", viewport: { width: 296, height: 620 }, benchmark: "designs/web/screens/S3.3.5-sub-template-basic.png", budget: 0.01 },
  { name: "S3.3.6", kind: "page", hash: "/_dev/page/sub-template", query: "tab=io", viewport: { width: 296, height: 890 }, benchmark: "designs/web/screens/S3.3.6-sub-template-io.png", budget: 0.01 },
  { name: "S3.3.7", kind: "page", hash: "/_dev/page/sub-template", query: "tab=advanced", viewport: { width: 296, height: 620 }, benchmark: "designs/web/screens/S3.3.7-sub-template-advanced.png", budget: 0.01 },
  { name: "S3.3.10", kind: "page", hash: "/_dev/page/sub-template", query: "tab=transition", viewport: { width: 296, height: 620 }, benchmark: "designs/web/screens/S3.3.10-transition-conversation.png", budget: 0.01 },
  { name: "S3.3.8", kind: "page", hash: "/_dev/page/sub-template", query: "tab=template", viewport: { width: 296, height: 520 }, benchmark: "designs/web/screens/S3.3.8-sub-template-inputs.png", budget: 0.01 },
];

export const SELF_SKINS = ["terminal", "phantom", "paper", "ember", "orchid", "glacier", "dusk", "slate"];
