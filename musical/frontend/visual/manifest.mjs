// 像素对比目标清单（方案 §4.7-4）。
// 每个目标：名字、类别（page 整页 / component 组件）、dev 路由（hash 部分）、基准图。
// 页面统一视口 1440×900 @2x；组件容器尺寸 = 基准图 PNG 物理像素 ÷ 2（运行时读取）。
// U3 起页面目标指向真实路由（fixture 态激活确定性数据）；S3.6 的 U1 定标静态壳
//（#/_dev/page/s3-6）保留作 U1 归档证据，正式对比走真实 About 页。

export const PAGE_VIEWPORT = { width: 1440, height: 900 };

export const TARGETS = [
  {
    name: "S3",
    kind: "page",
    hash: "/settings/appearance",
    fixture: "appearance",
    benchmark: "designs/web/screens/S3-设置中心.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U3）：实测 1.320%，冻结偏差线 1.5%（实测 + 0.2pp 余量）。
    // 依据与证据见 visual/calibration/u3/README.md；上调须走新的偏差清单，不得直接改数值。
    deviation: 0.015,
  },
  {
    name: "S3.4",
    kind: "page",
    hash: "/settings/providers",
    fixture: "providers",
    benchmark: "designs/web/screens/S3.4-设置-Providers.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
  },
  {
    name: "S3.5",
    kind: "page",
    hash: "/settings/storage",
    fixture: "storage",
    benchmark: "designs/web/screens/S3.5-设置-Storage.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U3）：实测 2.485%，冻结偏差线 2.7%（实测 + 约 0.3pp 余量）。
    // 依据与证据见 visual/calibration/u3/README.md；上调须走新的偏差清单，不得直接改数值。
    deviation: 0.027,
  },
  {
    name: "S3.6",
    kind: "page",
    hash: "/settings/about",
    fixture: "about",
    benchmark: "designs/web/screens/S3.6-设置-About.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
  },
  // ---------- U4：S1 打开会话 + S3.1 服务器管理 ----------
  {
    name: "S1",
    kind: "page",
    hash: "/",
    fixture: "s1",
    benchmark: "designs/web/screens/S1-打开会话-新建空白.png",
    // 检查带（逻辑 y 区间）：锁弹窗内部几何（chips / 输入 / 最近行 / 主按钮），
    // 带内 cluster 重心比对见 run.mjs bandDrift——补包围盒「内部重分布看不见」的盲区
    bands: [[262, 296], [318, 360], [385, 495], [515, 562]],
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U4）：实测 1.155%，冻结偏差线 1.5%。
    // 依据与证据见 visual/calibration/u4/README.md；上调须走新的偏差清单，不得直接改数值。
    deviation: 0.015,
  },
  {
    name: "S1.1",
    kind: "page",
    hash: "/",
    fixture: "s1-1",
    benchmark: "designs/web/screens/S1.1-打开会话-打开历史.png",
    bands: [[250, 282], [288, 326], [330, 446], [495, 540]],
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U4）：实测 1.021%，冻结偏差线 1.3%。证据同上。
    deviation: 0.013,
  },
  {
    name: "S1.2",
    kind: "page",
    hash: "/",
    fixture: "s1-2",
    benchmark: "designs/web/screens/S1.2-打开会话-workdir补全态.png",
    bands: [[262, 296], [318, 360], [385, 460], [515, 562]],
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U4）：实测 1.182%，冻结偏差线 1.5%。证据同上。
    deviation: 0.015,
  },
  {
    name: "S3.1",
    kind: "page",
    hash: "/settings/servers",
    fixture: "s3-1",
    benchmark: "designs/web/screens/S3.1-设置-服务器管理.png",
    // 检查带：三张卡的指标行 + 在途 turn 行区——列位锚点（PNG 扫描 570.5/677/745.5/
    // 820.5/900.5 与右簇）由带内 cluster 重心比对锁定（2026-10-28 审阅整改后登记）。
    // 离线卡（带 3）右缘的 "offline · last seen" 双色文本在基准 PNG 里恰被抗锯齿
    // 阈值分成两个 cluster、实现侧为一个（墨量分布逐像素一致，见 calibration/u4），
    // 该带只锁指标区 x<1100；右簇由带 1 覆盖。
    bands: [
      [118, 165],
      [197, 250],
      [276, 329, 0, 1100],
      // turn 行带只锁行缘 + chip（x<325）：标题含 CJK 字符，设计稿与实现的
      // CJK 字宽度量不同（142 vs 154.5px），cluster 重心差属字体度量噪声；
      // 标题水平位置由 chip 锚点间接锁定（设计 chip→标题间距 10px）
      [383, 402, 0, 325],
      [420, 441, 0, 325],
      [458, 479, 0, 325],
    ],
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U4）：列位按 PNG 实测整改后复测 2.089%，
    // 冻结偏差线 2.4%。证据（PNG 扫描锚点 + 检查带断言 + 整改前后对比）见
    // visual/calibration/u4/README.md；上调须走新的偏差清单，不得直接改数值。
    deviation: 0.024,
  },
  {
    name: "S3.1.1",
    kind: "page",
    hash: "/settings/servers",
    fixture: "s3-1-1",
    benchmark: "designs/web/screens/S3.1.1-设置-服务器-ADD展开态.png",
    bands: [
      [110, 155, 1100, 1440],
      [225, 272, 1100, 1440],
      [330, 372, 1100, 1440],
      [425, 472, 1100, 1440],
    ],
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U4）：实测 1.805%，冻结偏差线 2.1%。证据同上。
    deviation: 0.021,
  },
  {
    name: "S3.1.2",
    kind: "page",
    hash: "/settings/servers",
    fixture: "s3-1-2",
    benchmark: "designs/web/screens/S3.1.2-设置-服务器-EDIT态.png",
    bands: [
      [110, 155, 1100, 1440],
      [225, 272, 1100, 1440],
      [330, 372, 1100, 1440],
      [425, 472, 1100, 1440],
    ],
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U4）：实测 1.908%，冻结偏差线 2.2%。证据同上。
    deviation: 0.022,
  },
  {
    name: "C-Skin_Preview",
    kind: "component",
    hash: "/_dev/component/skin-preview",
    benchmark: "designs/web/components/C-Skin_Preview.png",
    // U3 首次进矩阵定标：实测噪声地板 8.47%（像素级对位后剩余差异集中在
    // 图形边缘抗锯齿与亮色段边界的亚像素覆盖度；几何包围盒核对一致、
    // 结构断言通过）。通过线 = 地板 + 1pp 余量，证据见 visual/calibration/u3/
    budget: 0.0947,
  },
  {
    name: "C-Logo_Conductor",
    kind: "component",
    hash: "/_dev/component/logo-conductor",
    benchmark: "designs/web/components/C-Logo_Conductor.png",
    // U3 首次进矩阵定标：实测噪声地板 0.037%。通过线 = 地板 + 1pp 余量，
    // 证据见 visual/calibration/u3/
    budget: 0.0104,
  },
  {
    name: "C-Field_Row",
    kind: "component",
    hash: "/_dev/component/field-row",
    benchmark: "designs/web/components/C-Field_Row.png",
    // U1 定标实测渲染器抗锯齿噪声地板 ≈ 5.1%（musical/README「视觉对比」一节），冻结
    budget: 0.06,
  },
  {
    name: "C-Logo_Mark_17",
    kind: "component",
    hash: "/_dev/component/logo-mark-17",
    benchmark: "designs/web/components/C-Logo_Mark_17.png",
    // U1 定标实测渲染器抗锯齿噪声地板 ≈ 2.7%（musical/README「视觉对比」一节），冻结
    budget: 0.03,
  },
  // ---------- U5：S2 任务执行台骨架 ----------
  {
    name: "S2.4",
    kind: "page",
    hash: "/",
    fixture: "s2-4",
    benchmark: "designs/web/screens/S2.4-任务执行台-空白draft.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 检查带（逻辑 y 区间，x 可选；2026-10-28 审阅整改后登记）：
    // 会话头 chip 链逐 chip 声明（整条链一个宽带时基准图带内众数背景会把链并成
    // 单 cluster，数量断言失效——窄到单 chip 后两侧都是行底色，cluster 成立）+
    // 右栏页签 + 右栏字段逐行窄带。右栏字段行距属「同 x 剖面多行聚成一簇」的
    // 纵向重分布，横向 cluster 比对天然不可见（bandDrift 限制，见 run.mjs 注释），
    // 逐行窄带兜底（U5 审阅整改要求）：行错位会表现为该行 cluster 重心漂移或缺失。
    bands: [
      [63, 91, 437, 502], // 会话头 local chip（439.5..500）
      [63, 91, 507, 676], // workdir chip（509.5..671）
      [63, 91, 678, 814], // template chip（681..809.5）
      [58, 74, 1150, 1440], // TURN/FILES 页签
      // 字段行：turn_id 的值「(assigned on send)」词间间隙 >16 物理 px 会拆成多
      // cluster，该行只锁标签列；template 值是单簇，标签/值分列各锁一条。
      [148, 160, 1150, 1260], // turn_id 标签（值列起点 ≥1300，在带外）
      [169, 180, 1150, 1300], // template 标签
      [169, 180, 1300, 1440], // template 值（dev-pipeline v3）
      [190, 201, 1150, 1440], // started（标签 + –）
      [211, 222, 1150, 1440], // duration（标签 + –）
      [240, 250, 1155, 1225], // tokens in 标签（轨道起点 2470 物理，在带外）
      [240, 250, 1390, 1440], // tokens in 值（12.4k）
      [258, 269, 1155, 1225], // tokens out 标签
      [258, 269, 1390, 1440], // tokens out 值（3.1k）
    ],
    // 偏差清单（已确认 2026-10-28，U5）：整改后实测 2.439%，冻结偏差线 2.7%。
    // 依据与证据见 visual/calibration/u5/README.md（几何按 PNG 扫描逐值对位 +
    // 检查带断言全过；剩余差异为 CJK 标题字形度量与小号文字抗锯齿，
    // 同 U4 S3.1 已确认噪声形态）。
    deviation: 0.027,
  },
  {
    name: "C-Session_Item",
    kind: "component",
    hash: "/_dev/component/session-item",
    benchmark: "designs/web/components/C-Session_Item.png",
    // U5 首次进矩阵定标：实测噪声地板 11.348%（小画布上 13px 标题 + 9.5px mono 的
    // 抗锯齿占比被 237×55 小分母放大，与 C-Field_Row 5.1% / C-Skin_Preview 8.5% 同形态）。
    // 通过线 = 地板 + 1pp 余量。证据见 visual/calibration/u5/
    budget: 0.1235,
  },
  {
    name: "C-Logo_Mark_40",
    kind: "component",
    hash: "/_dev/component/logo-mark-40",
    benchmark: "designs/web/components/C-Logo_Mark_40.png",
    // U5 首次进矩阵定标：实测噪声地板 1.219%（Logo 图形边缘抗锯齿）。
    // 通过线 = 地板 + 1pp 余量。证据见 visual/calibration/u5/
    budget: 0.0222,
  },
  // ---------- U6：S2 消息时间线（五个页面态 + 六个消息区组件） ----------
  // 组件 bands（逻辑 px）：按各定稿图几何声明——左内容簇 + 右侧动作/注记簇，
  // 锁「内部重分布」类几何错误（U4/U5 定线纪律）。
  {
    name: "S2",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2",
    benchmark: "designs/web/screens/S2-任务执行台-基准-waiting_human.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）；bands 在首轮实测后登记
    budget: 0.01,
  },
  {
    name: "S2.1",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-1",
    benchmark: "designs/web/screens/S2.1-任务执行台-running流式.png",
    budget: 0.01,
  },
  {
    name: "S2.2",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-2",
    benchmark: "designs/web/screens/S2.2-任务执行台-completed.png",
    budget: 0.01,
  },
  {
    name: "S2.3",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-3",
    benchmark: "designs/web/screens/S2.3-任务执行台-failed.png",
    budget: 0.01,
  },
  {
    name: "S2.5",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-5",
    benchmark: "designs/web/screens/S2.5-任务执行台-折叠态.png",
    budget: 0.01,
  },
  {
    name: "C-Msg_User",
    kind: "component",
    hash: "/_dev/component/msg-user",
    benchmark: "designs/web/components/C-Msg_User.png",
    // 通过线 ≤1pp 起评（文字行抗锯齿占比低）；定标后按地板冻结
    budget: 0.01,
    bands: [
      [0, 24, 0, 760], // 正文行
      [24, 49, 0, 220], // 附件 chip
    ],
  },
  {
    name: "C-Thinking_Row",
    kind: "component",
    hash: "/_dev/component/thinking-row",
    benchmark: "designs/web/components/C-Thinking_Row.png",
    budget: 0.01,
    bands: [
      [2, 23, 0, 170], // THINKING · 4.1s
      [2, 23, 190, 400], // collapsed · click to expand ›
    ],
  },
  {
    name: "C-ToolCall_Row",
    kind: "component",
    hash: "/_dev/component/toolcall-row",
    benchmark: "designs/web/components/C-ToolCall_Row.png",
    budget: 0.01,
    bands: [
      [2, 25, 0, 220], // ✓ Read src/main.py
      [2, 25, 300, 400], // 0.4s ›
    ],
  },
  {
    name: "C-Artifact_Row",
    kind: "component",
    hash: "/_dev/component/artifact-row",
    benchmark: "designs/web/components/C-Artifact_Row.png",
    budget: 0.01,
    bands: [
      [2, 24, 0, 260], // ARTIFACT plan · overwrite
      [2, 24, 350, 400], // 👁
    ],
  },
  {
    name: "C-Human_Banner",
    kind: "component",
    hash: "/_dev/component/human-banner",
    benchmark: "designs/web/components/C-Human_Banner.png",
    budget: 0.01,
    bands: [
      [6, 32, 0, 420], // 头部左簇（🖐 HUMAN REQUEST · question · step）
      [6, 32, 460, 761], // 头部右簇（request_id 注记）
      [88, 130, 0, 280], // 选项按钮行
    ],
  },
  {
    name: "C-Queue_Row",
    kind: "component",
    hash: "/_dev/component/queue-row",
    benchmark: "designs/web/components/C-Queue_Row.png",
    budget: 0.01,
    bands: [
      [2, 26, 0, 320], // ⠿ q1 排队任务内容预览
      [2, 26, 560, 700], // 三动作簇
    ],
  },
];

// 自身基线回归（visual:self）：三套皮肤各自一张基线，存
// musical/frontend/visual/baselines/<skin>/<目标名>.png（入库，跨 MR 存活）。
export const SELF_SKINS = ["terminal", "phantom", "paper"];
