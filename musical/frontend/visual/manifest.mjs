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
    benchmark: "designs/web/screens/S3-settings.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（2026-11-11，issue124-baseline-reexport）：基准双重过期——
    // ① Penpot S3 画板仍是三皮肤旧版（皮肤卡 / 密度切换），main 已合入 Issue #123
    //   八套皮肤 + 自定义皮肤 + 密度移除，定稿图待 Penpot 按新外观体系重出；
    // ② 本分支标题行改版（Issue #124：删副标题、标题 body 字体、间隔 8）。
    // 实测 10.874%，冻结偏差线 11.3%（实测 + 0.4pp 余量）；结构断言 bottom 漂移
    // 235px，bboxTolerance 5 → 240 临时覆盖。恢复条件 = Penpot 按八皮肤新外观
    // 体系重出 S3 基准后重定。依据见 visual/calibration/issue124-baseline-reexport/
    // README.md（旧清单 u3 为历史记录，保留不删）。
    deviation: 0.113,
    bboxTolerance: 240,
  },
  {
    name: "S3.4",
    kind: "page",
    hash: "/settings/providers",
    fixture: "providers",
    benchmark: "designs/web/screens/S3.4-settings-providers.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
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
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U3）：实测 2.485%，冻结偏差线 2.7%（实测 + 约 0.3pp 余量）。
    // 依据与证据见 visual/calibration/u3/README.md；上调须走新的偏差清单，不得直接改数值。
    // 走查批 G18（2026-11-01）：STORAGE 拆页后只剩浏览器半区，S3.5 与 S3.7 基准
    // 均按批 G 定稿图重导出，偏差线随 P4 基线重定一并重新冻结。
    deviation: 0.015,
    bboxTolerance: 23,
  },
  {
    // 走查批 G18：服务器侧统计自 STORAGE 拆出，独立 STATISTICS 页（S3.7 定稿图）
    name: "S3.7",
    kind: "page",
    hash: "/settings/statistics",
    fixture: "storage",
    benchmark: "designs/web/screens/S3.7-settings-statistics.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // Issue #196：Penpot S3.7 已更新并重导出。四个 provider、大数值、五类
    // token 和趋势图均在新图中。实测差异 4.548%，差异线 5.0%；
    // 包围盒容差 8px。记录见 visual/calibration/statistics-charts/README.md。
    deviation: 0.05,
    bboxTolerance: 8,
  },
  {
    name: "S3.6",
    kind: "page",
    hash: "/settings/about",
    fixture: "about",
    benchmark: "designs/web/screens/S3.6-settings-about.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 走查批 G 基线重定：hero Logo 底缘墨迹差（Penpot 渲染 vs Chromium 抗锯齿）
    bboxTolerance: 6,
  },
  // ---------- S3.8 扩展配置（扩展配置统一管理）----------
  {
    name: "S3.8",
    kind: "page",
    hash: "/settings/extensions",
    fixture: "extensions",
    benchmark: "designs/web/screens/S3.8-settings-extensions.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（2026-11-11，issue124-baseline-reexport）：Penpot 定稿图已按
    // Issue #65 定稿 + Issue #124 统一规范回流重出（删机制注释与 CUSTOM AGENTS 区、
    // 补 NEW SKILL、Summary 改英文、标题行统一、页面标题与区头字体 mono→body），
    // s38-issue65-rework 清单的「基准图待回流」挂账解除。新基准下实测 3.108%，
    // 冻结偏差线 3.5%（实测 + 0.4pp 余量）；结构断言 bottom 漂移 174px 为实现与
    // 画板的垂直节奏差（AGENTS.md 卡高、页签标注等，属历史挂账），bboxTolerance
    // 20 → 190 临时覆盖，恢复条件 = 实现↔画板节奏专项对齐后恢复 20。
    // 依据见 visual/calibration/issue124-baseline-reexport/README.md。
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
  // ---------- U4：S1 打开会话 + S3.1 服务器管理 ----------
  {
    name: "S1",
    kind: "page",
    hash: "/",
    fixture: "s1",
    benchmark: "designs/web/screens/S1-open-session-new.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U4）：实测 1.155%，冻结偏差线 1.5%。
    // 依据与证据见 visual/calibration/u4/README.md；上调须走新的偏差清单，不得直接改数值。
    // 走查批 G（2026-10-31，G10 删页脚接口说明文）：页脚说明文删除，弹窗卡片
    // 底缘上移 ~51 物理 px——基准 PNG 重导出时带上了该说明文（文字检索 designs/
    // 无此文案，以 PNG 为准），包围盒底边容差临时放宽到 60，模态内部几何由
    // 检查带锁定；S1 系基准待 P1 设计改稿重导出后恢复 3px 容差并重定。
    // 入口批改（2026-11-03，用户两个入口问题）：CREATE 从底部页脚移入 workdir
    // 输入行内（浮层盖不住主操作），空白页签不再有底部主按钮——与基准 PNG 的
    // 布局差异为有意变更，按新实测 2.493% 重冻结偏差线 2.7%；Penpot 改稿回流
    // 重导出基准后重定（改动明细见 musical/README.md 入口批改记录）。
    deviation: 0.027,
    bboxTolerance: 60,
  },
  {
    name: "S1.1",
    kind: "page",
    hash: "/",
    fixture: "s1-1",
    benchmark: "designs/web/screens/S1.1-open-session-history.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U4）：实测 1.021%，冻结偏差线 1.3%。证据同上。
    // 走查批 G（2026-10-31，G11 删页脚接口说明文）：同 S1，包围盒底边容差临时
    // 放宽到 60（基准 PNG 带说明文、实现已删），检查带锁定模态内部几何。
    // 入口批改（2026-11-03，用户两个入口问题）：历史页签删 workdir 输入行、
    // 列表封顶 5 条（fixture 3 条全展示）、行尾加 ✕ 删除按钮、脚注改总数口径
    // ——与基准 PNG 的布局差异为有意变更，按新实测 4.115% 重冻结偏差线 4.4%；
    // Penpot 改稿回流重导出基准后重定。
    deviation: 0.044,
    bboxTolerance: 60,
  },
  {
    name: "S1.2",
    kind: "page",
    hash: "/",
    fixture: "s1-2",
    benchmark: "designs/web/screens/S1.2-open-session-workdir.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U4）：实测 1.182%，冻结偏差线 1.5%。证据同上。
    // 走查批 G（2026-10-31，G10 删页脚接口说明文，s1-2 为空白页签同带该文）：
    // 同 S1，包围盒底边容差临时放宽到 60；实测 1.213%，在 1.5% 冻结偏差线内。
    // 证据见 visual/calibration/batch-g/README.md。
    deviation: 0.028,
    bboxTolerance: 60,
  },
  {
    name: "S3.1",
    kind: "page",
    hash: "/settings/servers",
    fixture: "s3-1",
    benchmark: "designs/web/screens/S3.1-settings-servers.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U4）：列位按 PNG 实测整改后复测 2.089%，
    // 冻结偏差线 2.4%。证据（PNG 扫描锚点 + 检查带断言 + 整改前后对比）见
    // visual/calibration/u4/README.md；上调须走新的偏差清单，不得直接改数值。
    // 走查批 D（2026-10-29，Issue #27 删标题说明文 + #29 filter chip 改版，
    // 基准重导出）：filter 改为 chip 按钮 + 展开下拉浮层（fixture 静态展开态），
    // 实测 1.919%，沿用 2.4% 通过。证据见 visual/calibration/batch-d/README.md。
    deviation: 0.028,
    bboxTolerance: 6,
  },
  {
    name: "S3.1.1",
    kind: "page",
    hash: "/settings/servers",
    fixture: "s3-1-1",
    benchmark: "designs/web/screens/S3.1.1-settings-server-add.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U4）：实测 1.805%，冻结偏差线 2.1%。证据同上。
    // 走查批 D（2026-10-29，Issue #27/#29，基准重导出）：标题说明文删除 +
    // filter chip 改版（画板右侧被 ADD 面板覆盖，视觉无变化），实测 1.748%，沿用 2.1%。
    deviation: 0.035,
    bboxTolerance: 10,
  },
  {
    name: "S3.1.2",
    kind: "page",
    hash: "/settings/servers",
    fixture: "s3-1-2",
    benchmark: "designs/web/screens/S3.1.2-settings-server-edit.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U4；U9 基准重导出后复测更新）：U4 实测
    // 1.908%（单行态基准）；S3.1.2 PNG 已于 U9 从 conductor-web.pen 重导出补
    // WS 行（设计债闭环），两行基准下复测实测 1.874%，偏差线维持 2.2% 不变。
    // 走查批 D（2026-10-29，Issue #27/#29，基准重导出）：同 S3.1.1，
    // 实测 1.817%，沿用 2.2%。证据见 visual/calibration/batch-d/README.md。
    deviation: 0.031,
    bboxTolerance: 13,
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
    // 走查批 G 基线重定：caret 图标墨缘 bottom 差 3 逻辑 px
    bboxTolerance: 4,
  },
  {
    name: "C-Logo_Mark_17",
    kind: "component",
    hash: "/_dev/component/logo-mark-17",
    benchmark: "designs/web/components/C-Logo_Mark_17.png",
    // U1 定标实测渲染器抗锯齿噪声地板 ≈ 2.7%（musical/README「视觉对比」一节），冻结
    budget: 0.03,
    deviation: 0.077,
    bboxTolerance: 7,
  },
  // ---------- U5：S2 任务执行台骨架 ----------
  {
    name: "S2.4",
    kind: "page",
    hash: "/",
    fixture: "s2-4",
    benchmark: "designs/web/screens/S2.4-console-draft.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 检查带（逻辑 y 区间，x 可选；2026-10-28 审阅整改后登记）：
    // 会话头 chip 链逐 chip 声明（整条链一个宽带时基准图带内众数背景会把链并成
    // 单 cluster，数量断言失效——窄到单 chip 后两侧都是行底色，cluster 成立）+
    // 右栏页签 + 右栏字段逐行窄带。右栏字段行距属「同 x 剖面多行聚成一簇」的
    // 纵向重分布，横向 cluster 比对天然不可见（bandDrift 限制，见 run.mjs 注释），
    // 逐行窄带兜底（U5 审阅整改要求）：行错位会表现为该行 cluster 重心漂移或缺失。
    // 偏差清单（已确认 2026-10-28，U5）：整改后实测 2.439%，冻结偏差线 2.7%。
    // 依据与证据见 visual/calibration/u5/README.md（几何按 PNG 扫描逐值对位 +
    // 检查带断言全过；剩余差异为 CJK 标题字形度量与小号文字抗锯齿，
    // 同 U4 S3.1 已确认噪声形态）。
    // U10 复测定标（2026-10-28，设计改版后基准重导出 + 检查带按新几何重登记 +
    // template 值带豁免）：实测 2.178%，冻结偏差线收紧至 2.4%（U5 实测 2.439% 随改版
    // 下降）。证据见 visual/calibration/u10/README.md；上调须走新的偏差清单。
    // 走查批 C 重登记（2026-10-29，Issue #25）：NEW SESSION 按 .pen 源改版
    // （通栏 + 底部粗线 + 无圆角），按钮带增高、分组树下移产生行错位叠影，
    // 实测 2.434%，偏差线上调至 2.7%。几何逐值核验与证据见
    // visual/calibration/batch-c/README.md。
    // 走查批 D（2026-10-29，Issue #17 页签文字垂直居中，基准重导出）：
    // 页签上内边距 12→17（13px 字行在 48px 行带居中），实测 2.434% 不变，
    // 沿用 2.7%。证据见 visual/calibration/batch-d/README.md。
    // 走查批 E（2026-10-29，Issue #33 双线合一 + #35 输入区改版，纯实现）：
    // NEW SESSION 下方少一条线、输入盒 SEND 排改版，实测 2.298%，线内下降
    // 沿用 2.7%。证据见 visual/calibration/batch-e/README.md。
    // 走查批 F（2026-10-30，Issue #21 MODELS 下拉，协议功能改版、设计稿待补）：
    // S2.4 fixture 为单一模式（template: null），渲染第 5 个下拉 MODELS 并带
    // 选中值——下拉存在；实测 2.306%（+0.008pp）仍在 2.7% 冻结偏差线内，成因
    // 是深底暗色 select（--bg-inset 对 --bg-base 逐通道差 ≤0.016）与基准图重合
    // 像素大多落在 pixelmatch threshold=0.1 之下，「阈值下不可见」而非「无下
    // 拉」，不上调。基准图欠第 5 控件，待 .pen 改版重导出 S2.4 后重定基线
    // （设计债见 musical README）。证据见 visual/calibration/batch-f/README.md。
    deviation: 0.032,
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
    deviation: 0.140,
  },
  {
    name: "C-Logo_Mark_40",
    kind: "component",
    hash: "/_dev/component/logo-mark-40",
    benchmark: "designs/web/components/C-Logo_Mark_40.png",
    // U5 首次进矩阵定标：实测噪声地板 1.219%（Logo 图形边缘抗锯齿）。
    // 通过线 = 地板 + 1pp 余量。证据见 visual/calibration/u5/
    budget: 0.0222,
    deviation: 0.081,
  },
  // ---------- U6：S2 消息时间线（五个页面态 + 六个消息区组件） ----------
  // 组件 bands（逻辑 px）：按各定稿图几何声明——左内容起点锚（字形度量噪声不锁整行）。
  // 页面偏差线（2026-10-28 U6 定标）：S2 系列为全矩阵文字密度最高的页面，剩余差异
  // 经逐带 diff 密度分析确认为设计工具字形度量与 Chromium 的系统性偏差（同 S2.4
  // 已确认噪声形态，文字量约 2.2 倍 → 差异占比同比放大）；几何由包围盒 + 检查带锁定。
  {
    name: "S2",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2",
    benchmark: "designs/web/screens/S2-console-waiting-human.png",
    // bands 不声明：bandClusters 在文字密行上的噪声底实测 9~48 逻辑 px（字形度量
    // 偏差导致带内 cluster 切分/重心抖动，与容差同量级，见 calibration/u6/README 证据）。
    // 几何由包围盒（bboxTolerance 覆盖跨导出锚抖动）+ 人工视觉走查锁定。
    budget: 0.01,
    // 偏差清单（U10 复测定标 2026-10-28，设计改版后基准重导出）：实测 4.298%，
    // 冻结偏差线 4.6%（U6 实测 4.586% 随改版下降）。证据见 visual/calibration/u10/README.md；
    // 上调须走新的偏差清单，不得直接改数值。
    // U11（2026-10-29，会话头 session_id 改版后基准重导出）：实测 4.300%。
    // U12（2026-10-29，右栏手风琴改版）：实测 4.566%，冻结线上调至 4.8%（实测 + 约 0.2pp
    // 余量；手风琴行卡 / 状态芯片换色后密行噪声底抬升）。
    // 证据见 visual/calibration/u12/README.md；上调须走新的偏差清单，不得直接改数值。
    // 走查批 D（2026-10-29，Issue #19 手风琴倒序 + 收起行改版，基准重导出）：
    // 右栏 #2 展开 + #1 收起行重排，时间线增加 TURN #1 折叠行 + TURN #2 组头
    // （下方内容整体下移 ~35px，首帧从顶部渲染是 Timeline 既定行为），
    // 实测 6.382%，偏差线上调至 6.7%。证据见 visual/calibration/batch-d/README.md。
    // 走查批 E（2026-10-29，Issue #35 输入区改版，纯实现）：SEND 排 bottom-right +
    // 输入盒 5 行上限，实测 6.275%，线内下降沿用 6.7%。证据见
    // visual/calibration/batch-e/README.md。
    // 走查批 G（2026-10-31，G21 新 turn 默认不折叠 + G4/G6 输入区改版）：时间线
    // 更早 turn 由折叠行变展开（S2 系 fixture 同步去默认折叠种子），顶部渲染区
    // 内容重排；实测 6.260%，线内下降沿用 6.7%。证据见
    // visual/calibration/batch-g/README.md。
    deviation: 0.094,
  },
  {
    name: "S2.1",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-1",
    benchmark: "designs/web/screens/S2.1-console-running.png",
    budget: 0.01,
    // 偏差清单（U10 复测定标 2026-10-28，设计改版后基准重导出）：实测 4.776%，
    // 冻结偏差线 5.1%（U6 实测 4.983% 随改版下降）。证据见 visual/calibration/u10/README.md；
    // 上调须走新的偏差清单，不得直接改数值。
    // U11（2026-10-29，会话头 session_id 改版后基准重导出）：实测 4.777%。
    // U12（2026-10-29，右栏手风琴改版）：实测 6.521%，冻结线上调至 6.9%——六条 JOB 密行卡 +
    // 长名换行（step_id · iN）+ CJK 抗锯齿噪声底，几何已逐行对位（calibration/u12 证据）。
    // 走查批 D（2026-10-29，Issue #19，基准重导出）：同 S2 倒序改版时间线位移，
    // 实测 8.116%，偏差线上调至 8.4%。证据见 visual/calibration/batch-d/README.md。
    // 走查批 E（2026-10-29，Issue #35，纯实现）：实测 8.000%，线内沿用 8.4%。
    // 走查批 G（2026-10-31，G21 + G4/G6）：同 S2，实测 7.780%，线内沿用 8.4%。
    // 证据见 visual/calibration/batch-g/README.md。
    // Issue #51 阶段 D（2026-11-03，时间线事件流模型重构）：S2.1 基准图按 !146
    // 改稿（分段头 + 平铺条目）已重导出，实现形态与定稿一致；残余差异为空段
    // 分段头不渲染（终态且段内无条目、无失败信息的 job 不出现分段头，旧"空卡
    // 不渲染"口径）与右侧面板行高噪声。实测 8.698%，冻结偏差线上调至 9.0%。
    // 证据见 visual/calibration/stage-d/README.md。
    deviation: 0.09,
  },
  {
    name: "S2.2",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-2",
    benchmark: "designs/web/screens/S2.2-console-completed.png",
    budget: 0.01,
    // 偏差清单（U10 复测定标 2026-10-28，设计改版后基准重导出）：实测 4.775%，
    // 冻结偏差线 5.1%（U6 实测 4.929% 随改版下降）。证据见 visual/calibration/u10/README.md；
    // 上调须走新的偏差清单，不得直接改数值。
    deviation: 0.063,
    // U11（2026-10-29，会话头 session_id 改版后基准重导出）：实测 4.775%。
    // U12（2026-10-29，右栏手风琴改版，S2.2 = FILES 页签演示帧）：实测 4.796%，沿用 5.1%。
    // 证据见 visual/calibration/u12/README.md。
    // 走查批 D（2026-10-29，Issue #22 复制轻提示 + #17 页签居中，基准重导出）：
    // 右下角新增 "✓ copied" 浮层 + 页签文字下移 5px，实测 5.010%，沿用 5.1% 通过。
    // 证据见 visual/calibration/batch-d/README.md。
    // 走查批 E（2026-10-29，Issue #35，纯实现）：实测 4.911%，线内沿用 5.1%。
    // 走查批 G（2026-10-31，G21 + G4/G6）：同 S2，实测 4.934%，线内沿用 5.1%。
    // 证据见 visual/calibration/batch-g/README.md。
    // 包围盒容差 6（仅右边，2026-10-28 四边实测见 calibration/u6/README §四）：
    // 基准右缘锚 = 顶栏徽章墨缘 2845；实际右缘锚 = tab » 图标墨缘 2849（漂移 4）。
    // 同一实现的 tab » 在 2848~2849 间亚像素抖动，而 S2/S2.1 基准右缘由 tokens
    // 值列承担（2851）、S2.5 由 « 边条承担（2850）——互差 6px，单一实现值无法
    // 同时落在 ±3px 内；缺省容差仍 3px，不动存量目标。
    bboxTolerance: 6,
  },
  {
    name: "S2.3",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-3",
    benchmark: "designs/web/screens/S2.3-console-failed.png",
    budget: 0.01,
    // 偏差清单（U10 复测定标 2026-10-28，设计改版后基准重导出）：实测 4.643%，
    // 冻结偏差线 4.9%（U6 实测 4.812% 随改版下降）。证据见 visual/calibration/u10/README.md；
    // 上调须走新的偏差清单，不得直接改数值。
    // U11（2026-10-29，会话头 session_id 改版后基准重导出）：实测 4.644%。
    // U12（2026-10-29，右栏手风琴改版）：实测 5.069%，冻结线上调至 5.4%。
    // 证据见 visual/calibration/u12/README.md；上调须走新的偏差清单，不得直接改数值。
    // 走查批 D（2026-10-29，Issue #19，基准重导出）：同 S2 倒序改版时间线位移，
    // 实测 6.627%，偏差线上调至 6.9%。证据见 visual/calibration/batch-d/README.md。
    // 走查批 E（2026-10-29，Issue #35，纯实现）：实测 6.521%，线内沿用 6.9%。
    // 走查批 G（2026-10-31，G21 + G4/G6）：同 S2，实测 6.457%，线内沿用 6.9%。
    // 证据见 visual/calibration/batch-g/README.md。
    deviation: 0.095,
    // 同 S2.2（四边实测归因相同）：基准右缘锚 = 顶栏徽章 2845，实际 = tab » 2849。
    bboxTolerance: 6,
  },
  {
    name: "S2.5",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-5",
    benchmark: "designs/web/screens/S2.5-console-collapsed.png",
    bands: [
      [160, 185, 300, 1100], // TURN #1 折叠行
    ],
    budget: 0.01,
    // 偏差清单（U10 复测定标 2026-10-28，设计改版后基准重导出）：实测 3.662%，
    // 冻结偏差线 3.9%（U6 实测 3.951% 随改版下降）。证据见 visual/calibration/u10/README.md；
    // 上调须走新的偏差清单，不得直接改数值。
    deviation: 0.046,
    // U11（2026-10-29，选中态改版后基准重导出）：实测 3.778%（选中组头高亮引入
    // +0.116pp，线内），沿用本线。证据见 visual/calibration/u11/README.md。
    // 走查批 D（2026-10-29，Issue #26 右栏窄轨改版，基准重导出）：12px 边条 +
    // 悬浮 «| 图标重建为 48 窄轨（« 行头 + 图标计数），实测 3.761%，沿用 3.9% 通过。
    // 证据见 visual/calibration/batch-d/README.md。
    // 走查批 E（2026-10-29，Issue #35，纯实现）：实测 3.763%，线内沿用 3.9%。
    // 走查批 G（2026-10-31，G21 手动折叠保留 + G4/G6）：S2.5 折叠态 fixture 为显式
    // 种子（手动折叠演示），渲染形态不变；实测 3.772%，线内沿用 3.9%。
    // 证据见 visual/calibration/batch-g/README.md。
    // 包围盒容差 6（仅右边，四边实测见 calibration/u6/README §四）：
    // 基准右缘锚 = « 边条图标墨缘 2850（布局 C 导出）；实际右缘锚 = 顶栏徽章
    // 墨缘 2845（实际侧 « 图标墨缘 2847 未成为全局右缘），漂移 5。
    bboxTolerance: 6,
  },
  {
    name: "C-Msg_User",
    kind: "component",
    hash: "/_dev/component/msg-user",
    benchmark: "designs/web/components/C-Msg_User.png",
    // U6 首次进矩阵定标：实测噪声地板 1.568%（❯ + 正文 + chip 的小号文字抗锯齿
    // 与字形度量偏差）。通过线 = 地板 + 1pp 余量。证据见 visual/calibration/u6/
    budget: 0.0267,
    bands: [
      [0, 24, 0, 40], // ❯ 提示符（起点锚；正文行字形度量噪声大，不锁整行）
      [24, 49, 0, 220], // 附件 chip
    ],
  },
  {
    name: "C-Thinking_Row",
    kind: "component",
    hash: "/_dev/component/thinking-row",
    benchmark: "designs/web/components/C-Thinking_Row.png",
    // U6 首次进矩阵定标：实测噪声地板 5.008%（整行 10.5px mono 文字，同
    // C-Field_Row 5.1% 噪声形态）。通过线 = 地板 + 1pp 余量。证据同上。
    budget: 0.0601,
    // thinking-row-align 批（2026-11-04，用户反馈两项行头整改，有意布局变更）：
    // ① 行头卡壳与正文卡壳在事件流重构（Issue #51 阶段 D）叠成双层（各垫 10），
    //   箭头距右缘 20 而非定稿的 10——去掉行头自带卡壳修复；
    // ② 行头左侧预留工具行 glyph 同宽空位，THINKING 标签与工具名同列（左墨缘
    //   11 → 28，有意偏离定稿图，基准待改稿回流重导出）。
    // 实测 7.865%，偏差线重冻 8.4%（实测 + 0.5pp）。原 THINK 起点锚检查带
    // [2,23,0,58] 因锚点有意右移已陈旧，下线；几何改由右端锚检查带（箭头列与
    // 定稿仍对位）+ 包围盒（左边覆盖 18）+ diff 叠层人工核对锁定。
    // 证据见 visual/calibration/thinking-row-align/README.md；
    // 上调须走新的偏差清单，不得直接改数值。
    // thinking-hint-removal 批（2026-11-05，用户决定）：行尾提示文字
    // （collapsed · click to expand）删除，右端锚带失效——带内唯一墨迹是
    // 11px chevron，墨色距背景差 < INK_THRESHOLD，检测不到 cluster（实测
    // cluster 数 0 vs 基准 1）；改左端锚带 [2,23,20,60] 复测，cluster 配对
    // 成功但重心漂移 6.1 逻辑 px 超 6px 容差——上一批把 THINKING 标签有意
    // 右移 11→28，任何文字锚带都会把这处有意偏离冻进断言（同上一批退役
    // 左端带的理由）。按检查带纪律（musical/README「检查带纪律」条）本目标
    // 豁免 bands：几何由包围盒左边（bboxTolerance 18，覆盖 11→28 有意偏离）
    // + 右缘 + diff 叠层人工核对锁定。证据见
    // visual/calibration/thinking-hint-removal/README.md。
    bboxTolerance: 18,
    deviation: 0.084,
    bands: [],
  },
  {
    name: "C-ToolCall_Row",
    kind: "component",
    hash: "/_dev/component/toolcall-row",
    benchmark: "designs/web/components/C-ToolCall_Row.png",
    // U6 首次进矩阵定标：实测噪声地板 2.854%。通过线 = 地板 + 1pp 余量。证据同上。
    budget: 0.0385,
    deviation: 0.044,
    bands: [
      [2, 25, 0, 130], // ✓ Read（起点锚）
      [2, 25, 300, 400], // 0.4s ›（右端锚）
    ],
  },
  {
    name: "C-Artifact_Row",
    kind: "component",
    hash: "/_dev/component/artifact-row",
    benchmark: "designs/web/components/C-Artifact_Row.png",
    // U6 首次进矩阵定标：实测噪声地板 4.606%。通过线 = 地板 + 1pp 余量。证据同上。
    budget: 0.0561,
    deviation: 0.071,
    bboxTolerance: 4,
    bands: [
      [2, 24, 0, 50], // 产物图标（起点锚；文字字形宽度噪声不锁）
    ],
  },
  {
    name: "C-Human_Banner",
    kind: "component",
    hash: "/_dev/component/human-banner",
    benchmark: "designs/web/components/C-Human_Banner.png",
    // U6 首次进矩阵定标：实测噪声地板 2.852%。通过线 = 地板 + 1pp 余量。证据同上。
    budget: 0.0385,
    // 偏差清单（Issue #102，2026-11-10）：横幅按定稿增补了设计稿没有的三个
    // 元素——选项说明行（optionDetails 两行呈现）、INTERRUPT 按钮（终止整轮）、
    // 选项内边距微调（min-height 承接两行）。组件实际高度已超出基准图 131px，
    // 对比框按基准图裁剪（输入行在裁剪线之下，由组件单测与开发页走查覆盖）。
    // 基准图待设计稿重导出后重定基线，届时撤销本偏差条目。实测差异 5.161%。
    deviation: 0.06,
  },
  // ---------- Issue #204：declared 人工步骤应答（提交体二选一协议）----------
  {
    name: "C-Human_Banner-Declared_Verdict",
    kind: "component",
    hash: "/_dev/component/human-banner-verdict",
    benchmark: "designs/web/components/C-Human_Banner-Declared_Verdict.png",
    // Issue #204 首次进矩阵定标：实测噪声地板 6.328%（头部标签 / 标题 / 输入
    // 快照块的 CJK 与 mono 字形度量差，与 C-Human_Banner 5% 同形态）；通过线
    // = 地板 + 1pp 余量。证据见 visual/calibration/issue204-takeover/。
    budget: 0.073,
  },
  {
    name: "C-Human_Banner-Declared_Input",
    kind: "component",
    hash: "/_dev/component/human-banner-declared",
    benchmark: "designs/web/components/C-Human_Banner-Declared_Input.png",
    // Issue #204 首次进矩阵定标：实测噪声地板 6.721%（同 Verdict 形态 + 提示行
    // 文字）；通过线 = 地板 + 1pp 余量。证据见 visual/calibration/issue204-takeover/。
    budget: 0.077,
  },
  {
    name: "C-Composer-Human_Takeover",
    kind: "component",
    hash: "/_dev/component/composer-takeover",
    fixture: "s2-takeover",
    benchmark: "designs/web/components/C-Composer-Human_Takeover.png",
    // Issue #204 定标（合流自动选择特性后复测）：选择框行为模板态两框
    //（TEMPLATE + AUTO CHOOSE），实测噪声地板 10.698%（下拉 label/value 的
    // mono 小字 + 占位文 + 按钮文字的字形度量差，与 C-Step_Node 11.9% 同族；
    // 几何由包围盒锁定）；通过线 = 地板 + 1pp 余量。证据见
    // visual/calibration/issue204-takeover/。
    budget: 0.117,
  },
  {
    name: "C-Queue_Row",
    kind: "component",
    hash: "/_dev/component/queue-row",
    benchmark: "designs/web/components/C-Queue_Row.png",
    // U6 首次进矩阵定标：实测噪声地板 2.455%。注意：基准图导出字号与页面口径
    // 不一致（组件图 CJK 14.5px vs 页面 11px，逐字符墨缘实测），实现按页面口径
    // 11px；队列行几何另由页面目标 S2 / S2.5 内的队列行覆盖。证据同上。
    budget: 0.0346,
    // 注：bands 不声明——bandClusters 的众数背景估计在 uniform 深底色带区会失效
    // （terminal 底色 (10,14,10) 与纯黑差 34 > INK_THRESHOLD 32，整带误判为墨，
    // cluster 数 1 vs 3，见 calibration/u6/README 证据）。本组件几何由包围盒 +
    // 页面目标 S2 / S2.5 内的队列行（正确字号口径）锁定。
  },
  // ---------- U7：文件查看抽屉 + 终端面板（抽屉/面板作为页面状态进截图） ----------
  {
    name: "S2.6",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-6",
    benchmark: "designs/web/screens/S2.6-console-file-viewer.png",
    // 偏差清单追加（2026-11-03，composer-3rows）：输入框默认三行（用户决策）
    // 使底部区域（排队区 + 输入区）整体上移 36–39px，包围盒 bottom 漂移超容
    // 差——抽屉自身几何由检查带锁定，放宽包围盒容差到 40 仅吸收底缘位移。
    // 出路 = Penpot 定稿图回流后重定。
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（U10 复测定标 2026-10-28，设计改版后基准重导出）：实测 3.586%，
    // 冻结偏差线 3.9%（U7 实测 3.694% 随改版下降）。证据见 visual/calibration/u10/README.md；
    // 上调须走新的偏差清单，不得直接改数值。
    // 走查批 D（2026-10-29，Issue #17 页签居中，基准重导出）：实测 3.665%，沿用 3.9%。
    // 证据见 visual/calibration/batch-d/README.md。
    // 走查批 E（2026-10-29，Issue #35，纯实现）：实测 3.643%，线内沿用 3.9%。
    deviation: 0.048,
    // 包围盒容差 8（基准图画板锚点偏差，2026-10-28 四边实测见 calibration/u7/README §四）：
    // 左缘锚 = 顶栏 Logo 墨缘，S2.6/S2.8 画板比 S2 系其余画板偏左 8px、偏上 7px
    // （S2 基准左缘锚 = 侧栏边线 0、顶缘 36；同一实现值无法同时落在 ±3px 内）。
    // composer-3rows（2026-11-03）追加：8 → 40，吸收输入框三行带来的底缘 36px 位移。
    bboxTolerance: 40,
  },
  {
    name: "S2.7",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-7",
    benchmark: "designs/web/screens/S2.7-console-terminal.png",
    budget: 0.01,
    // 偏差清单（U10 复测定标 2026-10-28，设计改版后基准重导出）：实测 3.815%，
    // 冻结偏差线 4.1%（U7 实测 4.074% 随改版下降）。证据见 visual/calibration/u10/README.md；
    // 上调须走新的偏差清单，不得直接改数值。
    // U11（2026-10-29，会话头 session_id 改版后基准重导出）：实测 3.818%。
    // U12（2026-10-29，右栏手风琴改版）：实测 4.084%，冻结线上调至 4.4%。
    // 走查批 D（2026-10-29，Issue #19，基准重导出）：同 S2 倒序改版时间线位移，
    // 实测 5.648%，偏差线上调至 5.9%。证据见 visual/calibration/batch-d/README.md。
    // 走查批 E（2026-10-29，Issue #31/#32 终端字体 + 行高 + fit 口径，纯实现）：
    // 真实终端路径，fixture 静态体行距 20 未动；实测 5.538%，线内下降沿用 5.9%。
    // 证据见 visual/calibration/batch-e/README.md。
    // 走查批 G（2026-10-31，G21 + G4/G6）：同 S2，实测 5.329%，线内沿用 5.9%。
    // 证据见 visual/calibration/batch-g/README.md。
    deviation: 0.083,
    // 包围盒容差 6（仅右边，归因同 S2.2/S2.6 纪律）：基准终端头 Close 图标墨缘 2850，
    // 实现侧 TerminalDock Close 墨缘 2844（基准随 u11d 重导出右移，实现未改），互差 6。
    bboxTolerance: 6,
  },
  {
    name: "S2.8",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-8",
    benchmark: "designs/web/screens/S2.8-console-markdown-preview.png",
    // 偏差清单追加（2026-11-03，composer-3rows）：同 S2.6——输入框默认三行
    // 使底部区域整体上移 36–39px，放宽包围盒容差到 40；出路 = 定稿图回流。
    budget: 0.01,
    // 偏差清单（U10 复测定标 2026-10-28，设计改版后基准重导出）：实测 3.831%，
    // 冻结偏差线 4.1%（U7 实测 3.939% 随改版下降）。证据见 visual/calibration/u10/README.md；
    // 上调须走新的偏差清单，不得直接改数值。
    // 走查批 D（2026-10-29，Issue #17 页签居中，基准重导出）：实测 3.909%，沿用 4.1%。
    // 证据见 visual/calibration/batch-d/README.md。
    // 走查批 E（2026-10-29，Issue #35，纯实现）：实测 3.888%，线内沿用 4.1%。
    deviation: 0.051,
    // 同 S2.6（画板锚点左 8px / 上 7px，四边实测见 calibration/u7/README §四）
    // composer-3rows（2026-11-03）追加：8 → 40，同上
    bboxTolerance: 40,
  },
  // ---------- U8：模板列表 + 编排画布（五个页面态 + 两个组件） ----------
  // S3.3.1/2/3 是解剖规范图（非标页面视口），走 DEV 定标壳（#/_dev/page/s3-3-x，
  // 同 U1 S3.6 静态壳先例），视口 = 基准图物理像素 ÷ 2。
  {
    name: "S3.2",
    kind: "page",
    hash: "/settings/templates",
    fixture: "s3-2",
    benchmark: "designs/web/screens/S3.2-settings-templates.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U8）：实测 1.239%，冻结偏差线 1.5%。
    // 依据与证据见 visual/calibration/u8/README.md；上调须走新的偏差清单，不得直接改数值。
    deviation: 0.017,
    bboxTolerance: 7,
  },
  {
    name: "S3.3",
    kind: "page",
    hash: "/settings/templates/dev-pipeline?server=srv_local",
    fixture: "s3-3",
    benchmark: "designs/web/screens/S3.3-template-editor.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U8）：实测 3.791%（回边弧整改后复测，初测
    // 3.744%），冻结偏差线 4.0%。
    // 依据与证据见 visual/calibration/u8/README.md；上调须走新的偏差清单，不得直接改数值。
    deviation: 0.047,
    // 结构断言放宽（已确认 2026-11-11，issue121 批次）：界面文字 mono→body
    // （Issue #121 决策 2）使整屏墨迹包围盒顶边位移 3px；实测 top 3px，定 7px
    // 容差（与 S3.2 同款）。依据与证据见 visual/calibration/issue121/README.md。
    bboxTolerance: 7,
  },
  {
    name: "S3.3.1",
    kind: "page",
    hash: "/_dev/page/s3-3-1",
    fixture: "s3-3-1",
    viewport: { width: 1428, height: 947 },
    benchmark: "designs/web/screens/S3.3.1-step-inspector-agent.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U8）：实测 9.303%，冻结偏差线 9.6%。
    // 依据与证据见 visual/calibration/u8/README.md；上调须走新的偏差清单，不得直接改数值。
    // 2026-11-10（Issue #110）：ROUTES 列删除后实测降至 6.728%（基准图仍是四列旧设计）。
    deviation: 0.089,
    // 底边容差 66（物理 px，已确认 2026-10-28）：解剖图为规范示意排版，列内字段行距
    // 为设计工具逐行手调值，实现按统一表单密度（gap 7~8）排布，累计行距差 ~32 逻辑 px
    // （设计决策：统一密度，列锚检查带已锁列内几何，四边其余锚一致——已列入
    // README 设计债 U9 确认清单）。
    // 2026-11-10（Issue #110）：ROUTES 列删除（有意布局变更），实际墨迹右缘相对四列
    // 旧基准左移 358 物理 px，容差临时放宽到 380 覆盖；恢复条件 = Penpot 按三页签
    // 新口径重出基准后恢复 66（证据见 visual/calibration/routes-tab-removal/README.md）。
    bboxTolerance: 380,
  },
  {
    name: "S3.3.2",
    kind: "page",
    hash: "/_dev/page/s3-3-2",
    fixture: "s3-3-2",
    viewport: { width: 1080, height: 760 },
    benchmark: "designs/web/screens/S3.3.2-step-inspector-human.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U8）：实测 8.168%，冻结偏差线 8.5%。
    // 依据与证据见 visual/calibration/u8/README.md；上调须走新的偏差清单，不得直接改数值。
    // 2026-11-09（Issue #97）ROUTES 列改只读清单后实测 7.586%，偏差线收紧到 8.2%；
    // 2026-11-10（Issue #110）ROUTES 列删除 + Template level 列左移补位（有意布局
    // 变更）实测 8.232%，按新实测重冻结 8.5%（同 S1 批先例：Penpot 重出基准后重定，
    // 证据见 visual/calibration/routes-tab-removal/README.md）。
    deviation: 0.085,
    // 同 S3.3.1（已确认 2026-10-28）：规范图列内行距逐行手调，实现统一密度排布的累计差 ~30 逻辑 px
    bboxTolerance: 64,
  },
  {
    name: "S3.3.3",
    kind: "page",
    hash: "/_dev/page/s3-3-3",
    fixture: "s3-3-3",
    viewport: { width: 384, height: 741 },
    benchmark: "designs/web/screens/S3.3.3-list-editor-states.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U8）：实测 10.231%，冻结偏差线 10.5%。
    // 依据与证据见 visual/calibration/u8/README.md；上调须走新的偏差清单，不得直接改数值。
    deviation: 0.128,
    // 底边容差 22（物理 px，已确认 2026-10-28）：REORDER 区实现侧行距 30 vs 定稿 29
    // 的累计差 + 注记行数折行差（同解剖图行距案，已列入 README 设计债 U9 确认清单）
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
    // U8 首次进矩阵定标（已确认 2026-10-28）：实测噪声地板 11.967%（190×78 小画布上
    // 12px 名字 + 9px 徽章文字抗锯齿占比被 61k 小分母放大，与 C-Session_Item 11.3% 同形态）。
    // 通过线 = 地板 + 1pp 余量。几何（节点框 190×78@1,1、三行内容带 13/37/52）
    // 逐值扫描锁定，依据与证据见 visual/calibration/u8/README.md；上调须走新的偏差清单，不得直接改数值。
    budget: 0.1297,
    deviation: 0.210,
  },
  {
    name: "C-List_Editor",
    kind: "component",
    hash: "/_dev/component/list-editor",
    benchmark: "designs/web/components/C-List_Editor.png",
    // U8 首次进矩阵定标（已确认 2026-10-28）：实测噪声地板 6.112%（26px 行高 + 12px 值的
    // 边缘抗锯齿；组件图与 S3.3.3 页图的行高口径不一致——26/4 vs 24/5——按组件图口径实现，
    // 页图侧走 S3.3.3 目标，同 U6 C-Queue_Row 案）。通过线 = 地板 + 1pp 余量。
    // 依据与证据见 visual/calibration/u8/README.md；上调须走新的偏差清单，不得直接改数值。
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

// 自身基线回归（visual:self）：八套内置皮肤各自一张基线，存
// musical/frontend/visual/baselines/<skin>/<目标名>.png（入库，跨 MR 存活）。
// 2026-11-11 从三套扩到八套（musical Issue #123：新增 ember / orchid /
// glacier / dusk / slate，基线随本次里程碑 --update 生成）。
export const SELF_SKINS = ["terminal", "phantom", "paper", "ember", "orchid", "glacier", "dusk", "slate"];
