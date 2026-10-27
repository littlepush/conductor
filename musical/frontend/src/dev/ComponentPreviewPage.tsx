import { useEffect } from "react";
import { useParams } from "react-router";

import { FieldRow } from "../components/FieldRow";
import { SkinPreview } from "../components/SkinPreview";
import { LogoConductor } from "../components/logo/LogoConductor";
import { LogoMark17 } from "../components/logo/LogoMark17";
import { LogoMark40 } from "../components/logo/LogoMark40";
import { SessionItem } from "../features/console/SessionItem";
import { applyFixtureMode } from "../lib/fixture";

// #/_dev/component/<名>：组件预览路由（仅 DEV 构建注册）。
// 每个组件按定稿尺寸挂在 [data-visual] 容器里，像素对比工程按容器截图
// （容器尺寸 = 定稿图 PNG 物理像素 ÷ 2，见方案 §4.7-4）。

interface ComponentSpec {
  width: number;
  height: number;
  /** 容器底色（组件定稿图的呈现底；缺省 bg-base） */
  background?: string;
  render: () => React.ReactNode;
}

const COMPONENTS: Record<string, ComponentSpec> = {
  "field-row": { width: 232, height: 46, render: () => <FieldRow label="LABEL" value="value" /> },
  /* Logo 颜色取 accent 随皮肤变化（components.md），预览容器显式给色 */
  "logo-mark-17": {
    width: 17,
    height: 17,
    render: () => (
      <div style={{ color: "var(--accent)" }}>
        <LogoMark17 />
      </div>
    ),
  },
  "logo-mark-40": {
    width: 40,
    height: 40,
    render: () => (
      <div style={{ color: "var(--accent)" }}>
        <LogoMark40 />
      </div>
    ),
  },
  "logo-conductor": {
    width: 400,
    height: 400,
    render: () => (
      <div style={{ color: "var(--accent)" }}>
        <LogoConductor />
      </div>
    ),
  },
  /* 皮肤缩略预览（components.md：200 × 132）；terminal 配色对设计稿基准图 */
  "skin-preview": {
    width: 200,
    height: 132,
    render: () => <SkinPreview skin="terminal" />,
  },
  /* 会话条目（components.md：236 × 54；基准图 C-Session_Item.png 474×110 @2x，
     容器按 PNG 物理像素 ÷ 2 = 237 × 55）；复刻定稿图：bg-elevated 底 + accent
     描边框 + 绿色圆点 + opencode 行（framed 呈现） */
  "session-item": {
    width: 237,
    height: 55,
    background: "var(--bg-elevated)",
    render: () => (
      <SessionItem
        dot="ok"
        title="把安装步骤整理成表格"
        provider="opencode"
        workdir="~/Projects/conductor"
        updatedAt={new Date(Date.now() - 2 * 60_000).toISOString()}
        framed
      />
    ),
  },
};

export function ComponentPreviewPage() {
  const { name } = useParams();
  useEffect(() => applyFixtureMode(), []);

  const spec = name ? COMPONENTS[name] : undefined;
  if (!spec) {
    return (
      <div style={{ padding: 24, color: "var(--text-dim)", fontFamily: "var(--font-mono)", fontSize: 11 }}>
        unknown component: {name ?? "(empty)"} · 可选：{Object.keys(COMPONENTS).join(", ")}
      </div>
    );
  }

  return (
    <div
      data-visual
      style={{
        width: spec.width,
        height: spec.height,
        background: spec.background ?? "var(--bg-base)",
        overflow: "hidden",
      }}
    >
      {spec.render()}
    </div>
  );
}
