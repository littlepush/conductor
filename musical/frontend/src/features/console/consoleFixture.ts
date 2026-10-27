// S2 执行台各组件共用的 fixture 数据形态（?fixture=s2-4 激活，像素对比的确定性状态）。
// 结构遵循 U3/U4 先例：health 供顶栏版本号与在线徽章 / 侧栏分组状态；
// sessionsByServer 供侧栏列表；metadata 供输入区四下拉；templates 供 TEMPLATE 下拉与会话头 chip；
// draft 供空白草稿态；inspector 供右栏 TURN 面板（设计稿 S2.4 的示例数值）。

import type { MetadataEnvelope, SessionItem, Template } from "../../lib/api/types";
import type { FixtureHealth } from "../settings/hooks";
import type { Draft } from "../../stores/draft";

/** 右栏 TURN 面板的定稿示例值（S2.4：DRAFT 态字段 + tokens 条）。 */
export interface InspectorFixtureData {
  /** 状态芯片文字（如 "DRAFT"）与圆点色 */
  status: { label: string; tone: "ok" | "warn" | "err" | "dim" };
  turnId: string;
  template: string;
  started: string;
  duration: string;
  /** tokens 条（无数据时整体隐藏该区块） */
  usage: { input: number; output: number } | null;
}

export interface ConsoleFixture {
  health: Record<string, FixtureHealth>;
  sessionsByServer: Record<string, SessionItem[]>;
  metadata: MetadataEnvelope;
  templates: Template[];
  draft: Draft | null;
  inspector: InspectorFixtureData | null;
  /** 草稿态会话头的模板 chip 展示值（S2.4 定稿：chip "dev-pipeline v3" 与
   *  TEMPLATE 下拉 "none (single agent)" 并存；设计稿未说明两者关系，按图复刻） */
  draftTemplateChip: string | null;
  /** 输入框占位提示（设计稿："Type the first message… ⤶ send creates the session"） */
  composerPlaceholder: string | null;
}
