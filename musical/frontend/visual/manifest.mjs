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
    // 走查批 G18（2026-11-01）：STORAGE 拆页后只剩浏览器半区，S3.5 与 S3.7 基准
    // 均按批 G 定稿图重导出，偏差线随 P4 基线重定一并重新冻结。
    deviation: 0.027,
  },
  {
    // 走查批 G18：服务器侧统计自 STORAGE 拆出，独立 STATISTICS 页（S3.7 定稿图）
    name: "S3.7",
    kind: "page",
    hash: "/settings/statistics",
    fixture: "storage",
    benchmark: "designs/web/screens/S3.7-设置-Statistics.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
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
    // 走查批 G（2026-10-31，G10 删页脚接口说明文）：页脚说明文删除，弹窗卡片
    // 底缘上移 ~51 物理 px——基准 PNG 重导出时带上了该说明文（文字检索 designs/
    // 无此文案，以 PNG 为准），包围盒底边容差临时放宽到 60，模态内部几何由
    // 检查带锁定；S1 系基准待 P1 设计改稿重导出后恢复 3px 容差并重定。
    // 实测 1.186%，在 1.5% 冻结偏差线内。证据见 visual/calibration/batch-g/README.md。
    deviation: 0.015,
    bboxTolerance: 60,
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
    // 走查批 G（2026-10-31，G11 删页脚接口说明文）：同 S1，包围盒底边容差临时
    // 放宽到 60（基准 PNG 带说明文、实现已删），检查带锁定模态内部几何；
    // 实测 1.055%，在 1.3% 冻结偏差线内。证据见 visual/calibration/batch-g/README.md。
    deviation: 0.013,
    bboxTolerance: 60,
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
    // 走查批 G（2026-10-31，G10 删页脚接口说明文，s1-2 为空白页签同带该文）：
    // 同 S1，包围盒底边容差临时放宽到 60；实测 1.213%，在 1.5% 冻结偏差线内。
    // 证据见 visual/calibration/batch-g/README.md。
    deviation: 0.015,
    bboxTolerance: 60,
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
    // 走查批 D（2026-10-29，Issue #27 删标题说明文 + #29 filter chip 改版，
    // 基准重导出）：filter 改为 chip 按钮 + 展开下拉浮层（fixture 静态展开态），
    // 实测 1.919%，沿用 2.4% 通过。证据见 visual/calibration/batch-d/README.md。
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
    // 走查批 D（2026-10-29，Issue #27/#29，基准重导出）：标题说明文删除 +
    // filter chip 改版（画板右侧被 ADD 面板覆盖，视觉无变化），实测 1.748%，沿用 2.1%。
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
    // 偏差清单（已确认 2026-10-28，U4；U9 基准重导出后复测更新）：U4 实测
    // 1.908%（单行态基准）；S3.1.2 PNG 已于 U9 从 conductor-web.pen 重导出补
    // WS 行（设计债闭环），两行基准下复测实测 1.874%，偏差线维持 2.2% 不变。
    // 走查批 D（2026-10-29，Issue #27/#29，基准重导出）：同 S3.1.1，
    // 实测 1.817%，沿用 2.2%。证据见 visual/calibration/batch-d/README.md。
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
      [60, 76, 1150, 1440], // TURN/FILES 页签（行高 48，标签 62..75）
      // 字段行 y 按 U10 改版后定稿图几何落位（S2.4 基准像素扫描：页签行底 98、
      // 芯片 110..133、字段行 pitch 21 → 141/162/183/204、tokens 条 225 起）：
      // turn_id 的值「(assigned on send)」词间间隙 >16 物理 px 会拆成多
      // cluster，该行只锁标签列；template 值是单簇，标签/值分列各锁一条。
      // turn_id 标签带收窄到 x1150..1190：渲染端「turn_id」在 id 词间有 ~18 物理
      // px 间隙会拆成两簇（基准图一簇），带锁标签起始段，列锚与 y 仍在断言内。
      [141, 153, 1150, 1190], // turn_id 标签（起始段；值列起点 ≥1300，在带外）
      // template 标签带收窄到 x1150..1200：U10 重导出后设计稿字形度量与
      // Chromium 的宽度差在本行标签尾部表现 ~13px（已知噪声形态，证据见
      // calibration/u10/），列锚锁起始段，尾部宽度差不进带。
      [162, 174, 1150, 1200], // template 标签（起始段）
      // template 值带豁免（U10 登记，依据检查带纪律 U6 成文两条）：「dev-pipeline v3」
      // 比例字体字形度量差使渲染端为连续单簇、基准图在 v3 词间断开，重心漂移
      // ~7 逻辑 px ≥ cluster 容差，保留必冻噪声进断言；该行 y 由 template 标签带锁定、
      // 值列右缘由 started / duration 带（「–」右对齐 1425）锁定，豁免不丢几何锚。
      // 证据：calibration/u10/（逐行墨段实测）。
      [183, 195, 1150, 1440], // started（标签 + –）
      [204, 216, 1150, 1440], // duration（标签 + –）
      [233, 246, 1155, 1225], // tokens in 标签（轨道起点 2470 物理，在带外）
      [233, 246, 1390, 1440], // tokens in 值（12.4k）
      [251, 264, 1155, 1225], // tokens out 标签
      [251, 264, 1390, 1440], // tokens out 值（3.1k）
    ],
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
  // 组件 bands（逻辑 px）：按各定稿图几何声明——左内容起点锚（字形度量噪声不锁整行）。
  // 页面偏差线（2026-10-28 U6 定标）：S2 系列为全矩阵文字密度最高的页面，剩余差异
  // 经逐带 diff 密度分析确认为设计工具字形度量与 Chromium 的系统性偏差（同 S2.4
  // 已确认噪声形态，文字量约 2.2 倍 → 差异占比同比放大）；几何由包围盒 + 检查带锁定。
  {
    name: "S2",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2",
    benchmark: "designs/web/screens/S2-任务执行台-基准-waiting_human.png",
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
    deviation: 0.067,
  },
  {
    name: "S2.1",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-1",
    benchmark: "designs/web/screens/S2.1-任务执行台-running流式.png",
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
    deviation: 0.084,
  },
  {
    name: "S2.2",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-2",
    benchmark: "designs/web/screens/S2.2-任务执行台-completed.png",
    budget: 0.01,
    // 偏差清单（U10 复测定标 2026-10-28，设计改版后基准重导出）：实测 4.775%，
    // 冻结偏差线 5.1%（U6 实测 4.929% 随改版下降）。证据见 visual/calibration/u10/README.md；
    // 上调须走新的偏差清单，不得直接改数值。
    deviation: 0.051,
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
    benchmark: "designs/web/screens/S2.3-任务执行台-failed.png",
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
    deviation: 0.069,
    // 同 S2.2（四边实测归因相同）：基准右缘锚 = 顶栏徽章 2845，实际 = tab » 2849。
    bboxTolerance: 6,
  },
  {
    name: "S2.5",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-5",
    benchmark: "designs/web/screens/S2.5-任务执行台-折叠态.png",
    bands: [
      [160, 185, 300, 1100], // TURN #1 折叠行
    ],
    budget: 0.01,
    // 偏差清单（U10 复测定标 2026-10-28，设计改版后基准重导出）：实测 3.662%，
    // 冻结偏差线 3.9%（U6 实测 3.951% 随改版下降）。证据见 visual/calibration/u10/README.md；
    // 上调须走新的偏差清单，不得直接改数值。
    deviation: 0.039,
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
    bands: [
      [2, 23, 0, 58], // THINK（起点锚，单位 cluster）
    ],
  },
  {
    name: "C-ToolCall_Row",
    kind: "component",
    hash: "/_dev/component/toolcall-row",
    benchmark: "designs/web/components/C-ToolCall_Row.png",
    // U6 首次进矩阵定标：实测噪声地板 2.854%。通过线 = 地板 + 1pp 余量。证据同上。
    budget: 0.0385,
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
    bands: [
      [6, 32, 0, 420], // 头部左簇（🖐 HUMAN REQUEST · question · step）
    ],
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
    benchmark: "designs/web/screens/S2.6-任务执行台-File_Viewer.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（U10 复测定标 2026-10-28，设计改版后基准重导出）：实测 3.586%，
    // 冻结偏差线 3.9%（U7 实测 3.694% 随改版下降）。证据见 visual/calibration/u10/README.md；
    // 上调须走新的偏差清单，不得直接改数值。
    // 走查批 D（2026-10-29，Issue #17 页签居中，基准重导出）：实测 3.665%，沿用 3.9%。
    // 证据见 visual/calibration/batch-d/README.md。
    // 走查批 E（2026-10-29，Issue #35，纯实现）：实测 3.643%，线内沿用 3.9%。
    deviation: 0.039,
    // 包围盒容差 8（基准图画板锚点偏差，2026-10-28 四边实测见 calibration/u7/README §四）：
    // 左缘锚 = 顶栏 Logo 墨缘，S2.6/S2.8 画板比 S2 系其余画板偏左 8px、偏上 7px
    // （S2 基准左缘锚 = 侧栏边线 0、顶缘 36；同一实现值无法同时落在 ±3px 内）。
    bboxTolerance: 8,
  },
  {
    name: "S2.7",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-7",
    benchmark: "designs/web/screens/S2.7-任务执行台-Terminal_dock.png",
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
    deviation: 0.059,
    // 包围盒容差 6（仅右边，归因同 S2.2/S2.6 纪律）：基准终端头 Close 图标墨缘 2850，
    // 实现侧 TerminalDock Close 墨缘 2844（基准随 u11d 重导出右移，实现未改），互差 6。
    bboxTolerance: 6,
  },
  {
    name: "S2.8",
    kind: "page",
    hash: "/session/cs_dev_pipeline?server=srv_local",
    fixture: "s2-8",
    benchmark: "designs/web/screens/S2.8-任务执行台-File_Viewer-Markdown预览.png",
    budget: 0.01,
    // 偏差清单（U10 复测定标 2026-10-28，设计改版后基准重导出）：实测 3.831%，
    // 冻结偏差线 4.1%（U7 实测 3.939% 随改版下降）。证据见 visual/calibration/u10/README.md；
    // 上调须走新的偏差清单，不得直接改数值。
    // 走查批 D（2026-10-29，Issue #17 页签居中，基准重导出）：实测 3.909%，沿用 4.1%。
    // 证据见 visual/calibration/batch-d/README.md。
    // 走查批 E（2026-10-29，Issue #35，纯实现）：实测 3.888%，线内沿用 4.1%。
    deviation: 0.041,
    // 同 S2.6（画板锚点左 8px / 上 7px，四边实测见 calibration/u7/README §四）
    bboxTolerance: 8,
  },
  // ---------- U8：模板列表 + 编排画布（五个页面态 + 两个组件） ----------
  // S3.3.1/2/3 是解剖规范图（非标页面视口），走 DEV 定标壳（#/_dev/page/s3-3-x，
  // 同 U1 S3.6 静态壳先例），视口 = 基准图物理像素 ÷ 2。
  {
    name: "S3.2",
    kind: "page",
    hash: "/settings/templates",
    fixture: "s3-2",
    benchmark: "designs/web/screens/S3.2-设置-模板列表.png",
    // 检查带（逐值实测配对）：标题行簇 849.6/849.8；行 2 值簇 699.8/699.8；
    // 行 1 右缘图标簇 1327.9/1356.3/1411.0 vs 1333.2/1359.2/1411.7（≤5.5 物理 px）
    bands: [
      [124, 136, 300, 1400],
      [190, 208, 300, 1100],
      [342, 358, 1300, 1440],
    ],
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U8）：实测 1.239%，冻结偏差线 1.5%。
    // 依据与证据见 visual/calibration/u8/README.md；上调须走新的偏差清单，不得直接改数值。
    deviation: 0.015,
  },
  {
    name: "S3.3",
    kind: "page",
    hash: "/settings/templates/dev-pipeline?server=srv_local",
    fixture: "s3-3",
    benchmark: "designs/web/screens/S3.3-设置-编排画布-模板编辑器.png",
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U8）：实测 3.791%（回边弧整改后复测，初测
    // 3.744%），冻结偏差线 4.0%。
    // 依据与证据见 visual/calibration/u8/README.md；上调须走新的偏差清单，不得直接改数值。
    deviation: 0.04,
  },
  {
    name: "S3.3.1",
    kind: "page",
    hash: "/_dev/page/s3-3-1",
    fixture: "s3-3-1",
    viewport: { width: 1428, height: 975 },
    benchmark: "designs/web/screens/S3.3.1-Step_Inspector解剖-agent步骤.png",
    // 检查带（逐值实测配对：label 列簇 387.8 两侧一致；col3 规则行簇
    // 1275.9/1275.4）：列 x 锚 + 字段行 y 锚；列内纵向密度为解剖图字段行距的
    // 逐行微调差异，由包围盒容差覆盖
    bands: [
      [120, 132, 60, 716],
      [245, 262, 1100, 1410],
    ],
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U8）：实测 9.303%，冻结偏差线 9.6%。
    // 依据与证据见 visual/calibration/u8/README.md；上调须走新的偏差清单，不得直接改数值。
    deviation: 0.096,
    // 底边容差 66（物理 px，已确认 2026-10-28）：解剖图为规范示意排版，列内字段行距
    // 为设计工具逐行手调值，实现按统一表单密度（gap 7~8）排布，累计行距差 ~32 逻辑 px
    // （设计决策：统一密度，列锚检查带已锁列内几何，四边其余锚一致——已列入
    // README 设计债 U9 确认清单）。
    bboxTolerance: 66,
  },
  {
    name: "S3.3.2",
    kind: "page",
    hash: "/_dev/page/s3-3-2",
    fixture: "s3-3-2",
    viewport: { width: 1080, height: 497 },
    benchmark: "designs/web/screens/S3.3.2-Step_Inspector解剖-human步骤.png",
    bands: [
      [120, 132, 60, 716],
      [438, 470, 379, 700],
    ],
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U8）：实测 8.168%，冻结偏差线 8.5%。
    // 依据与证据见 visual/calibration/u8/README.md；上调须走新的偏差清单，不得直接改数值。
    deviation: 0.085,
    // 同 S3.3.1（已确认 2026-10-28）：规范图列内行距逐行手调，实现统一密度排布的累计差 ~30 逻辑 px
    bboxTolerance: 64,
  },
  {
    name: "S3.3.3",
    kind: "page",
    hash: "/_dev/page/s3-3-3",
    fixture: "s3-3-3",
    viewport: { width: 384, height: 765 },
    benchmark: "designs/web/screens/S3.3.3-List_Editor控件状态.png",
    // 检查带（逐值实测配对，五行区前四区首行簇差 ≤4.2 物理 px；REORDER 区
    // 浮起行为实现侧投影/底色口径差异，行位置由包围盒约束）：行几何逐值锚定
    bands: [
      [126, 152, 30, 354],
      [262, 288, 30, 354],
      [409, 435, 30, 354],
      [545, 571, 30, 354],
    ],
    // 通过线：差异占比 ≤ 1%（方案 §4.7-4）
    budget: 0.01,
    // 偏差清单（已确认 2026-10-28，U8）：实测 10.231%，冻结偏差线 10.5%。
    // 依据与证据见 visual/calibration/u8/README.md；上调须走新的偏差清单，不得直接改数值。
    deviation: 0.105,
    // 底边容差 22（物理 px，已确认 2026-10-28）：REORDER 区实现侧行距 30 vs 定稿 29
    // 的累计差 + 注记行数折行差（同解剖图行距案，已列入 README 设计债 U9 确认清单）
    bboxTolerance: 22,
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
];

// 自身基线回归（visual:self）：三套皮肤各自一张基线，存
// musical/frontend/visual/baselines/<skin>/<目标名>.png（入库，跨 MR 存活）。
export const SELF_SKINS = ["terminal", "phantom", "paper"];
