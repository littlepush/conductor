// S2 执行台各组件共用的 fixture 数据形态（?fixture=s2-4 激活，像素对比的确定性状态）。
// 结构遵循 U3/U4/U5 先例：health 供顶栏版本号与在线徽章 / 侧栏分组状态；
// sessionsByServer 供侧栏列表；metadata 供输入区四下拉；templates 供 TEMPLATE 下拉与会话头 chip；
// draft 供空白草稿态；inspector 供右栏 TURN 面板（设计稿 S2.4 的示例数值）；
// timeline 供 U6 时间线（五个页面态的确定性数据，含冻结时钟）。

import type { MetadataEnvelope, QueueItem, SessionItem, Template, FsListResponse, FsContentResponse } from "../../lib/api/types";
import type { FixtureHealth } from "../settings/hooks";
import type { Draft } from "../../stores/draft";
import type { TurnTimeline } from "./timeline/model";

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
   *  TEMPLATE 下拉 "none" 并存；设计稿未说明两者关系，按图复刻。注：TEMPLATE
   *  下拉的 none 选项只显示 "none"、模板选项不带版本——用户决策，
   *  chip 是否也去版本不在本期范围） */
  draftTemplateChip: string | null;
  /** 输入框占位提示（设计稿："Type the first message… ⤶ send creates the session"） */
  composerPlaceholder: string | null;
  /** U6 时间线：会话页的确定性数据（?fixture=s2 / s2-1 / … 激活） */
  timeline: TimelineFixtureData | null;
  /** U7 文件查看抽屉：确定性态（?fixture=s2-6 / s2-8 激活） */
  fileViewer: FileViewerFixtureData | null;
  /** U7 终端面板：确定性静态输出（?fixture=s2-7 激活；真实终端是 WS 通道，
   *  无法对假服务器建连，fixture 态渲染静态文本替代 xterm canvas） */
  terminal: TerminalFixtureData | null;
  /** 复制轻提示静态复刻（?fixture=s2-2 激活：设计稿 S2.2 右下角 "✓ copied"） */
  toast: string | null;
}

/** 文件查看抽屉 fixture：树 + 文件内容响应（fs 接口响应形态原样，
 *  设计稿 meta 行「212 lines · 4.1 kB」与正文长度无关，可独立指定）。 */
export interface FileViewerFixtureData {
  /** 初始打开的文件（相对根目录） */
  path: string;
  /** 会话 workdir（树根名与 chip 展示） */
  workdir: string;
  /** 抽屉头 chip 文案（设计稿 "devbox · ~/Projects/conductor"） */
  chip: string;
  /** 目录树：相对路径 → 列目录响应（"" = 根） */
  tree: Record<string, FsListResponse>;
  /** 文件内容：相对路径 → 读内容响应 */
  contents: Record<string, FsContentResponse>;
  /** 图片文件：相对路径 → dataURL（2026-11-06 图片预览走查用；fixture 态
   *  不发请求，图片预览直接以此渲染 <img>，真实态走 fs/raw 端点取字节） */
  blobs?: Record<string, string>;
}

/** 终端静态输出行的一段（按定稿图配色：prompt 绿 / 路径蓝 / git 状态红）。 */
export interface TerminalSegment {
  text: string;
  tone: "accent" | "info" | "err" | "primary" | "secondary" | "dim";
}

export interface TerminalFixtureData {
  /** 页签文案（设计稿 "zsh · devbox"；真实态拿不到服务端 shell 名，见 README 留档） */
  label: string;
  /** SERVER chip 值（设计稿 "devbox"） */
  serverChip: string;
  /** 静态输出行（逐段着色）；最后一行后带光标块 */
  lines: TerminalSegment[][];
}

/** 时间线 fixture：一组 turn 的完整时间线 + 队列 + 冻结时钟 + UI 默认值。 */
export interface TimelineFixtureData {
  /** 该 fixture 对应的会话路由 id（#/session/<sessionId>?server=srv_local） */
  sessionId: string;
  turns: TurnTimeline[];
  queue: QueueItem[];
  /** 冻结时钟（ISO 字符串）；running / waiting 的 elapsed 由它推导，保证截图确定性 */
  now: string | null;
  /** UI 默认值（卡折叠 / 工具行展开 / 菜单开 / 页签 / 产物行图标） */
  hints?: Partial<import("./timeline/store").UiHints>;
}
