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
];

// 自身基线回归（visual:self）：三套皮肤各自一张基线，存
// musical/frontend/visual/baselines/<skin>/<目标名>.png（入库，跨 MR 存活）。
export const SELF_SKINS = ["terminal", "phantom", "paper"];
