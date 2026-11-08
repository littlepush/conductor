import { BaseEdge, getBezierPath, getSmoothStepPath, getStraightPath, Handle, MarkerType, Position, type Edge, type EdgeProps, type Node, type NodeProps } from "@xyflow/react";

import type { EdgeHandleMemory } from "../../../lib/storage/templateLayout";

import type { StepDraft, TemplateDraft, ToSpec, TransitionDraft } from "./model";
import { END_NODE_ID, FAILED_NODE_ID, transitionEdgeLabel } from "./model";
import { StepNode } from "./StepNode";
import styles from "./canvasNodes.module.css";

// 画布节点包装：React Flow 侧的连接点（Handle）与连线构建。
// StepNode 组件本体不感知 React Flow（组件截图与预览直接渲染本体），
// 这里用包装组件把左右连接点挂上；终态伪节点（END / FAILED）只有入口连接点。
// xyflow 的选中态（selected）透传给 StepNode，让组件本体的 .selected
// 高亮样式生效（走查批 G15 接线；样式口径以 StepNode.module.css 为准）。

export interface StepNodeData extends Record<string, unknown> {
  step: StepDraft;
  entry: boolean;
}

function StepNodeWrap({ data, selected }: NodeProps<Node<StepNodeData>>) {
  const { step, entry } = data;
  const target =
    step.type === "human"
      ? "type: human"
      : `${step.provider ?? "—"}${step.agent ? ` · ${step.agent}` : ""}`;
  // 徽章行（S3.3 定稿图口径）：首个 enum 条目（路由信号）+ 其余产出；两者都没有时退化为 in: 输入徽章
  const enumEntry = step.outputs.find((entry) => entry.format !== "origin" && entry.format.type === "enum");
  const contract = enumEntry ? enumEntry.name : null;
  const artifact = step.outputs.length > 0 ? `${step.outputs.length} output${step.outputs.length > 1 ? "s" : ""}` : null;
  const inputs = contract === null && artifact === null ? step.extraInputs : [];
  return (
    <div className={styles.wrap}>
      {/* 连接点统一（2026-11-07 改版定稿）：所有节点统一为四边中心连接点，7px 圆点、
         鼠标靠近才显示。步骤节点每条边中心 = 入口 + 出口同位叠放（视觉上仍是
         一个圆点），可从任意一边拖出新连线、任意一边接入；自动布线走边中心的
         out-right / out-top / out-bottom 与 in-left / in-top / in-bottom。 */}
      <Handle id="in-left" type="target" position={Position.Left} className={styles.handle} />
      <Handle id="in-top" type="target" position={Position.Top} className={styles.handle} />
      <Handle id="in-right" type="target" position={Position.Right} className={styles.handle} />
      <Handle id="in-bottom" type="target" position={Position.Bottom} className={styles.handle} />
      <StepNode
        name={step.id}
        stepType={step.type}
        entry={entry}
        target={target}
        contract={contract}
        inputs={inputs}
        artifact={artifact}
        selected={selected}
      />
      <Handle id="out-left" type="source" position={Position.Left} className={`${styles.handle} ${styles.handleTop}`} />
      <Handle id="out-right" type="source" position={Position.Right} className={`${styles.handle} ${styles.handleTop}`} />
      <Handle id="out-top" type="source" position={Position.Top} className={`${styles.handle} ${styles.handleTop}`} />
      <Handle id="out-bottom" type="source" position={Position.Bottom} className={`${styles.handle} ${styles.handleTop}`} />
    </div>
  );
}

export interface TerminalNodeData extends Record<string, unknown> {
  kind: "end" | "failed";
}

/** 终态伪节点：✓ END（成功收尾，to null）/ ✕ FAILED（失败终止，to failed）。
 *  走查批 G16：胶囊形（大圆角）按 4/4 规则取四边中心、全部为入口（只进不出）。 */
function TerminalNode({ data }: NodeProps<Node<TerminalNodeData>>) {
  return (
    <div className={styles.wrap}>
      <Handle id="in-left" type="target" position={Position.Left} className={styles.handle} />
      <Handle id="in-top" type="target" position={Position.Top} className={styles.handle} />
      <Handle id="in-bottom" type="target" position={Position.Bottom} className={styles.handle} />
      <Handle id="in-right" type="target" position={Position.Right} className={styles.handle} />
      <div className={`${styles.terminal} ${data.kind === "end" ? styles.end : styles.failed}`}>
        <span className={styles.terminalGlyph}>{data.kind === "end" ? "✓" : "✕"}</span>
        {data.kind === "end" ? "END" : "FAILED"}
      </div>
    </div>
  );
}

export const CANVAS_NODE_TYPES = {
  step: StepNodeWrap,
  terminal: TerminalNode,
};

/** 自定义边：直线或平滑肘形（smoothstep）；标签坐标走 data（内建边标签固定
 * 在连线中点，平行边标签会重叠——buildCanvasEdges 按平行边序号沿连线分布）。 */
interface TemplateEdgeData extends Record<string, unknown> {
  labelX?: number;
  labelY?: number;
  smooth?: boolean;
  /** 双向垂直转移的贝塞尔曲率（正负号决定向哪侧鼓出，双向边符号相反）。 */
  bezierCurvature?: number;
}

export function TemplateEdge({
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  label,
  labelStyle,
  labelShowBg,
  labelBgStyle,
  labelBgPadding,
  labelBgBorderRadius,
  markerEnd,
  style,
  data,
}: EdgeProps<Edge<TemplateEdgeData>>) {
  const edgeData = data ?? {};
  const [path, labelX, labelY] =
    edgeData.bezierCurvature !== undefined
      ? getBezierPath({
          sourceX,
          sourceY,
          targetX,
          targetY,
          sourcePosition,
          targetPosition,
          curvature: edgeData.bezierCurvature,
        })
      : edgeData.smooth
        ? getSmoothStepPath({
            sourceX,
            sourceY,
            targetX,
            targetY,
            sourcePosition,
            targetPosition,
            borderRadius: 8,
            offset: 24,
          })
        : getStraightPath({ sourceX, sourceY, targetX, targetY });
  return (
    <BaseEdge
      path={path}
      labelX={edgeData.labelX ?? labelX}
      labelY={edgeData.labelY ?? labelY}
      label={label}
      labelStyle={labelStyle}
      labelShowBg={labelShowBg}
      labelBgStyle={labelBgStyle}
      labelBgPadding={labelBgPadding}
      labelBgBorderRadius={labelBgBorderRadius}
      markerEnd={markerEnd}
      style={style}
      interactionWidth={16}
    />
  );
}

export const CANVAS_EDGE_TYPES = {
  template: TemplateEdge,
};

/** 步骤节点与终态伪节点的显式尺寸（MiniMap 按 node.width/height 画块，
 * 不给就要等 DOM 测量回流；取值 = 组件定稿尺寸 / 定稿图逐值扫描）。 */
const STEP_NODE_WIDTH = 190;
const STEP_NODE_HEIGHT = 78;
const TERMINAL_SIZES: Record<string, { width: number; height: number }> = {
  [END_NODE_ID]: { width: 110, height: 36 },
  [FAILED_NODE_ID]: { width: 120, height: 36 },
};

/** 构建 React Flow 节点：步骤节点 + 有转移指向的终态伪节点。 */
export function buildCanvasNodes(
  draft: TemplateDraft,
  positions: Record<string, { x: number; y: number }>,
): Node[] {
  const nodes: Node[] = draft.steps.map((step) => ({
    id: step.id,
    type: "step",
    position: positions[step.id] ?? { x: 56, y: 56 },
    width: STEP_NODE_WIDTH,
    height: STEP_NODE_HEIGHT,
    data: { step, entry: step.id === draft.entry },
  }));
  const hasEnd = draft.transitions.some((transition) => transition.to.kind === "end");
  const hasFailed = draft.transitions.some((transition) => transition.to.kind === "failed");
  if (hasEnd) {
    nodes.push({
      id: END_NODE_ID,
      type: "terminal",
      position: positions[END_NODE_ID] ?? { x: 56, y: 56 },
      width: TERMINAL_SIZES[END_NODE_ID].width,
      height: TERMINAL_SIZES[END_NODE_ID].height,
      data: { kind: "end" },
      deletable: false,
      selectable: false,
    });
  }
  if (hasFailed) {
    nodes.push({
      id: FAILED_NODE_ID,
      type: "terminal",
      position: positions[FAILED_NODE_ID] ?? { x: 56, y: 172 },
      width: TERMINAL_SIZES[FAILED_NODE_ID].width,
      height: TERMINAL_SIZES[FAILED_NODE_ID].height,
      data: { kind: "failed" },
      deletable: false,
      selectable: false,
    });
  }
  return nodes;
}

/** 连线颜色（SVG 属性不吃 CSS 变量，取计算后的皮肤值，皮肤切换重建）。 */
export interface CanvasEdgeColors {
  edge: string;
  accent: string;
}

/** 画布底色 / 网格线 / 小地图配色（S3.3 定稿图逐值扫描：画布底 = bg-inset，
 * 网格线 = border-subtle ×55% 混入 bg-inset 的 #11170F，间距 88；
 * 小地图块 = border-strong，视口框 = accent）。 */
export interface CanvasColors extends CanvasEdgeColors {
  panel: string;
  base: string;
  canvasBg: string;
  grid: string;
}

function hexToRgb(hex: string): [number, number, number] {
  const value = hex.replace("#", "");
  return [parseInt(value.slice(0, 2), 16), parseInt(value.slice(2, 4), 16), parseInt(value.slice(4, 6), 16)];
}

/** 两色按权重混合（网格线色 = 画布底向 border-subtle 45% 处，定稿图实测 #11170F）。 */
export function mix(a: string, b: string, ratio: number): string {
  const ca = hexToRgb(a);
  const cb = hexToRgb(b);
  const blended = ca.map((channel, index) => Math.round(channel * (1 - ratio) + cb[index] * ratio));
  return `rgb(${blended[0]}, ${blended[1]}, ${blended[2]})`;
}

function targetsOf(to: ToSpec): string[] {
  if (to.kind === "end") return [END_NODE_ID];
  if (to.kind === "failed") return [FAILED_NODE_ID];
  return to.ids;
}

/**
 * 构建 React Flow 连线：一条转移按目标拆边（多目标 = 多条边共用转移 id）。
 * 连接点优先取用户拖线时实际使用的记忆（handles，Issue #85），没有记忆时按
 * 节点相对方位推导（S3.3 定稿图口径）：
 * - 正右：右缘 → 左缘，直线；
 * - 正左（回边）：左缘 → 右缘，直线；
 * - 目标在下方：下缘 → 上缘，smoothstep 肘形；
 * - 目标在上方：上缘 → 下缘，smoothstep 肘形。
 * 垂直对齐的双向转移（A→B 与 B→A 同时存在）：两条 smoothstep 会落在同一对
 * 锚点上完全重叠成一条双头线（Issue #85）——改为曲率相反的两条贝塞尔弧线，
 * 各自向一侧鼓出，流向可辨。
 * 同一对节点间的多条平行边，标签沿连线错位分布（否则中点重叠）。
 */
export function buildCanvasEdges(
  draft: TemplateDraft,
  colors: CanvasEdgeColors,
  positions: Record<string, { x: number; y: number }>,
  handles: EdgeHandleMemory = {},
): Edge[] {
  const edges: Edge[] = [];
  const pairCount = new Map<string, number>();
  const pairIndex = new Map<string, number>();
  const pairKey = (source: string, target: string) => `${source}->${target}`;
  for (const transition of draft.transitions) {
    for (const target of targetsOf(transition.to)) {
      const key = pairKey(transition.from, target);
      pairCount.set(key, (pairCount.get(key) ?? 0) + 1);
    }
  }
  const pointOf = (id: string) => positions[id] ?? { x: 0, y: 0 };
  const isTerminal = (id: string) => id === END_NODE_ID || id === FAILED_NODE_ID;
  // 有向转移对集合：判断双向转移（A→B 与 B→A 同时存在）用
  const directedPairs = new Set<string>();
  for (const transition of draft.transitions) {
    for (const target of targetsOf(transition.to)) {
      directedPairs.add(pairKey(transition.from, target));
    }
  }
  for (const transition of draft.transitions) {
    for (const target of targetsOf(transition.to)) {
      const key = pairKey(transition.from, target);
      const total = pairCount.get(key) ?? 1;
      const index = pairIndex.get(key) ?? 0;
      pairIndex.set(key, index + 1);
      const from = pointOf(transition.from);
      const to = pointOf(target);
      const dx = to.x - from.x;
      const dy = to.y - from.y;
      const terminalTo = isTerminal(target);
      const toHeight = terminalTo ? 18 : 39;

      // 拖线时实际使用的连接点优先（Issue #85）；没有记忆再按方位推导
      const stored = handles[pairKey(transition.from, target)];
      let sourceHandle = stored?.sourceHandle ?? "out-right";
      let targetHandle = stored?.targetHandle ?? "in-left";
      let smooth = false;
      let bezierCurvature: number | undefined;
      let fromAnchor = { x: from.x + STEP_NODE_WIDTH, y: from.y + 39 };
      let toAnchor = { x: to.x, y: to.y + toHeight };
      if (stored) {
        // 记忆连接点：水平对向（右→左 / 左→右）走直线，其余组合用 smoothstep
        // 容错任意拖拽组合（右上→左下这类斜向连接肘形最稳）
        const horizontalPair =
          (stored.sourceHandle === "out-right" && stored.targetHandle === "in-left") ||
          (stored.sourceHandle === "out-left" && stored.targetHandle === "in-right");
        smooth = !horizontalPair;
        const sideX = (id: string, handle: string) =>
          positions[id] ? positions[id].x + (handle.endsWith("right") ? STEP_NODE_WIDTH : 0) : 0;
        const sideY = (id: string, handle: string) =>
          positions[id] ? positions[id].y + (handle.endsWith("bottom") ? STEP_NODE_HEIGHT : 0) : 0;
        fromAnchor = { x: sideX(transition.from, stored.sourceHandle), y: sideY(transition.from, stored.sourceHandle) };
        toAnchor = { x: sideX(target, stored.targetHandle), y: sideY(target, stored.targetHandle) };
      } else if ((dy > 40 || dy < -40) && directedPairs.has(pairKey(target, transition.from))) {
        // 垂直对齐的双向转移：两条 smoothstep 会落在同一对锚点上完全重叠成
        // 一条双头线（Issue #85），改成曲率相反的贝塞尔弧线各鼓一侧；上下
        // 两条边符号相反，无论哪条向哪边鼓，两条必然分开
        smooth = false;
        bezierCurvature = from.y < to.y ? 0.35 : -0.35;
      } else if (dy > 40) {
        // 目标在下方：下缘 → 上缘肘形
        sourceHandle = "out-bottom";
        targetHandle = "in-top";
        smooth = true;
        fromAnchor = { x: from.x + 95, y: from.y + (isTerminal(transition.from) ? 36 : STEP_NODE_HEIGHT) };
        toAnchor = { x: to.x + (terminalTo ? TERMINAL_SIZES[target].width / 2 : 95), y: to.y };
      } else if (dy < -40) {
        sourceHandle = "out-top";
        targetHandle = "in-bottom";
        smooth = true;
        fromAnchor = { x: from.x + 95, y: from.y };
        toAnchor = { x: to.x + 95, y: to.y + STEP_NODE_HEIGHT };
      } else if (dx < 0) {
        // 回边：上缘 → 上缘肘形，弧线从节点上方绕过（S3.3 定稿图口径），
        // 与正向边（右缘 → 左缘直线）天然分开不重叠
        sourceHandle = "out-top";
        targetHandle = "in-top";
        smooth = true;
        fromAnchor = { x: from.x + 95, y: from.y };
        toAnchor = { x: to.x + 95, y: to.y };
      }
      // 标签位置：平行边沿连线按 (index+1)/(total+1) 分布；单边在中点偏 42%
      const fraction = total === 1 ? 0.42 : (index + 1) / (total + 1);
      const labelX = fromAnchor.x + (toAnchor.x - fromAnchor.x) * fraction;
      const labelY = fromAnchor.y + (toAnchor.y - fromAnchor.y) * fraction;
      const isBezier = bezierCurvature !== undefined;
      edges.push({
        id: edgeId(transition, target),
        source: transition.from,
        target,
        type: "template",
        sourceHandle,
        targetHandle,
        data: isBezier
          ? { smooth: false, bezierCurvature }
          : { labelX, labelY, smooth, bezierCurvature },
        label: transitionEdgeLabel(transition),
        style: { stroke: colors.edge, strokeWidth: 1 },
        labelStyle: { fill: "var(--text-secondary)", fontSize: 9, fontFamily: "var(--font-mono)" },
        labelBgStyle: { fill: "var(--bg-base)", fillOpacity: 0.9 },
        labelBgPadding: [5, 3] as [number, number],
        labelBgBorderRadius: 3,
        markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color: colors.edge },
      });
    }
  }
  return edges;
}

/** 边 id：转移本地 id + 目标（同一条多目标转移拆出的边各自可删）。 */
export function edgeId(transition: TransitionDraft, target: string): string {
  return `${transition.id}::${target}`;
}

/** 从边 id 反解转移 id 与目标（删除单边时用）。 */
export function parseEdgeId(id: string): { transitionId: string; target: string } | null {
  const sep = id.indexOf("::");
  if (sep < 0) return null;
  return { transitionId: id.slice(0, sep), target: id.slice(sep + 2) };
}
