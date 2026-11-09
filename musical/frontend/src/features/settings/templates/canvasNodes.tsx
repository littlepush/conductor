import { memo, useCallback, useRef } from "react";
import { BaseEdge, getBezierPath, getSmoothStepPath, getStraightPath, Handle, MarkerType, Position, useReactFlow, type Edge, type EdgeProps, type Node, type NodeProps } from "@xyflow/react";

import type { CanvasDraft, CanvasEdgeSpec, CanvasPoint } from "./canvasModel";
import { deriveEdgeSpec, edgeKey, STEP_NODE_HEIGHT, STEP_NODE_WIDTH } from "./canvasModel";

import type { StepDraft, TemplateDraft, ToSpec, TransitionDraft } from "./model";
import { END_NODE_ID, FAILED_NODE_ID, transitionEdgeLabel } from "./model";
import { StepNode } from "./StepNode";
import styles from "./canvasNodes.module.css";

// 画布节点包装：React Flow 侧的连接点（Handle）与连线构建。
// StepNode 组件本体不感知 React Flow（组件截图与预览直接渲染本体），
// 这里用包装组件把左右连接点挂上；终态节点（END / FAILED）只有入口连接点，
// 显式存在（画布 nodes 键决定显示与否），可选中、可删除。
// 连线查表渲染：连接点与走向偏移全部来自画布记录（canvasModel），渲染期
// 不再做方位推导（记录缺失时兜底推导一次，形态与旧版一致）；线体可直接
// 拖拽调整走向偏移、双击复位。

export interface StepNodeData extends Record<string, unknown> {
  step: StepDraft;
  entry: boolean;
}

function StepNodeWrapBase({ data, selected }: NodeProps<Node<StepNodeData>>) {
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
    <div className={styles.wrap} data-selected={selected || undefined}>
      {/* 连接点统一（2026-11-07 改版定稿）：所有节点统一为四边中心连接点，7px 圆点、
         鼠标靠近才显示。步骤节点每条边中心 = 入口 + 出口同位叠放（视觉上仍是
         一个圆点），可从任意一边拖出新连线、任意一边接入。
         data-selected：选中节点时连接点同步显示（Issue #101）。 */}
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

/** 引用稳定化（拖动一帧只重渲染被拖节点）：data 不变时跳过重渲染。 */
export const StepNodeWrap = memo(StepNodeWrapBase);

export interface TerminalNodeData extends Record<string, unknown> {
  kind: "end" | "failed";
}

/** 终态节点：✓ END（成功收尾，to null）/ ✕ FAILED（失败终止，to failed）。
 *  胶囊形（大圆角）按 4/4 规则取四边中心、全部为入口（只进不出）。 */
function TerminalNodeBase({ data, selected }: NodeProps<Node<TerminalNodeData>>) {
  return (
    <div className={styles.wrap} data-selected={selected || undefined}>
      <Handle id="in-left" type="target" position={Position.Left} className={styles.handle} />
      <Handle id="in-top" type="target" position={Position.Top} className={styles.handle} />
      <Handle id="in-bottom" type="target" position={Position.Bottom} className={styles.handle} />
      <Handle id="in-right" type="target" position={Position.Right} className={styles.handle} />
      <div className={`${styles.terminal} ${data.kind === "end" ? styles.end : styles.failed} ${selected ? styles.terminalSelected : ""}`}>
        <span className={styles.terminalGlyph}>{data.kind === "end" ? "✓" : "✕"}</span>
        {data.kind === "end" ? "END" : "FAILED"}
      </div>
    </div>
  );
}

export const TerminalNode = memo(TerminalNodeBase);

export const CANVAS_NODE_TYPES = {
  step: StepNodeWrap,
  terminal: TerminalNode,
};

// ---------- 连线：偏移 → 弧线参数换算 ----------

/** 走向偏移换算成贝塞尔曲率：曲率 × 距离 ≈ 2 × 偏移（弧顶位移与偏移等量）。 */
export function offsetToCurvature(offset: number, distance: number): number {
  const safeDistance = Math.max(distance, 1);
  const curvature = (2 * offset) / safeDistance;
  return Math.max(-0.5, Math.min(0.5, curvature));
}

/** 偏移的鼓出方向（连线垂线）映射成 getBezierPath 的方位参数：
 *  取垂线的主轴方向作为两端的位向，正负由曲率符号表达。 */
function bulgePosition(nx: number, ny: number): Position {
  if (Math.abs(nx) >= Math.abs(ny)) return nx >= 0 ? Position.Right : Position.Left;
  return ny >= 0 ? Position.Bottom : Position.Top;
}

/** 自定义边 data：路径形态 + 标签坐标 + 线体拖拽回调（编辑器注入）。 */
interface TemplateEdgeData extends Record<string, unknown> {
  labelX?: number;
  labelY?: number;
  smooth?: boolean;
  /** 走向偏移换算出的贝塞尔曲率（偏移非零 / 垂直双向分离时存在）。 */
  bezierCurvature?: number;
  /** 偏移弧线的两端位向覆盖（沿垂线鼓出；缺省用连接点自身的位向）。 */
  bezierPositions?: [Position, Position];
  /** 线体拖拽：delta = 指针位移在连线垂线方向上的分量（画布坐标像素）。 */
  onOffsetDrag?: (edgeId: string, delta: number) => void;
  /** 双击复位走向偏移。 */
  onOffsetReset?: (edgeId: string) => void;
}

const CURSOR_GRAB = { cursor: "grab" } as const;

function TemplateEdgeBase({
  id,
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
  const reactFlow = useReactFlow();
  const dragRef = useRef<{ startX: number; startY: number } | null>(null);
  const edgeData = data ?? {};
  const [path, labelX, labelY] =
    edgeData.bezierCurvature !== undefined
      ? getBezierPath({
          sourceX,
          sourceY,
          targetX,
          targetY,
          sourcePosition: edgeData.bezierPositions?.[0] ?? sourcePosition,
          targetPosition: edgeData.bezierPositions?.[1] ?? targetPosition,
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
  // 线体拖拽：按住连线沿垂线方向移动 → 实时上报偏移增量（画布坐标像素），
  // 拖拽期间指针事件不外溢（不影响画布平移）。双击复位偏移。
  const onPointerDown = useCallback(
    (event: React.PointerEvent) => {
      const onOffsetDrag = edgeData.onOffsetDrag;
      if (!onOffsetDrag || event.button !== 0) return;
      event.stopPropagation();
      event.preventDefault();
      const zoom = reactFlow.getViewport().zoom || 1;
      dragRef.current = { startX: event.clientX, startY: event.clientY };
      const dxLine = targetX - sourceX;
      const dyLine = targetY - sourceY;
      const length = Math.hypot(dxLine, dyLine) || 1;
      const nx = -dyLine / length;
      const ny = dxLine / length;
      const move = (moveEvent: PointerEvent) => {
        const start = dragRef.current;
        if (!start) return;
        const dx = (moveEvent.clientX - start.startX) / zoom;
        const dy = (moveEvent.clientY - start.startY) / zoom;
        onOffsetDrag(id, dx * nx + dy * ny);
      };
      const up = () => {
        dragRef.current = null;
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
    },
    [edgeData.onOffsetDrag, id, reactFlow, sourceX, sourceY, targetX, targetY],
  );
  return (
    <>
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
      {/* 线体拖拽命中区：透明宽路径叠在可见路径上（不挡 RF 自身的点选交互） */}
      <path
        d={path}
        fill="none"
        stroke="transparent"
        strokeWidth={16}
        style={CURSOR_GRAB}
        onPointerDown={onPointerDown}
        onDoubleClick={() => edgeData.onOffsetReset?.(id)}
      />
    </>
  );
}

export const TemplateEdge = memo(TemplateEdgeBase);

export const CANVAS_EDGE_TYPES = {
  template: TemplateEdge,
};

/** 终态节点的显式尺寸（MiniMap 按 node.width/height 画块）。 */
const TERMINAL_SIZES: Record<string, { width: number; height: number }> = {
  [END_NODE_ID]: { width: 110, height: 36 },
  [FAILED_NODE_ID]: { width: 120, height: 36 },
};

interface NodeSize {
  width: number;
  height: number;
}

/** 连线锚点：按连接点 id 与节点位置算出端点画布坐标（连接点在四边中心）。 */
function anchorOf(point: CanvasPoint, handle: string, size: NodeSize): CanvasPoint {
  if (handle.endsWith("right")) return { x: point.x + size.width, y: point.y + size.height / 2 };
  if (handle.endsWith("left")) return { x: point.x, y: point.y + size.height / 2 };
  if (handle.endsWith("bottom")) return { x: point.x + size.width / 2, y: point.y + size.height };
  return { x: point.x + size.width / 2, y: point.y };
}

const STEP_NODE_SIZE: NodeSize = { width: STEP_NODE_WIDTH, height: STEP_NODE_HEIGHT };

const STEP_DEFAULT_POSITION = { x: 56, y: 56 };
const FAILED_DEFAULT_POSITION = { x: 56, y: 172 };

/**
 * 构建 React Flow 节点（查表渲染）：位置全部来自画布记录；选中态显式受控
 * （权威 = 编辑器的 selectedStep 状态，渲染时写入节点 selected 字段，React Flow
 * 内部标志不再漂移——点空白画布选中残留的治理）。终态节点显式存在：画布
 * nodes 键决定显示与否（ADD STEP 添加 / Delete 删除），可选中、可删除。
 * previous = 上一帧结果：位置、选中与步骤内容都没变的节点复用同一对象引用，
 * React Flow 的 store 同步（edgeLookup / nodeLookup 按 id 重建）对未变节点
 * 不产生新引用，未受影响的组件整帧跳过重渲染（拖拽全屏重绘治理）。
 */
export function buildCanvasNodes(
  draft: TemplateDraft,
  canvas: CanvasDraft,
  selectedStep: string | null = null,
  selectedTerminal: string | null = null,
  previous: Node[] = [],
): Node[] {
  const prevById = new Map(previous.map((node) => [node.id, node]));
  const sameStepNode = (next: Node, prev: Node | undefined): Node => {
    if (!prev) return next;
    const nextData = next.data as StepNodeData;
    const prevData = prev.data as StepNodeData;
    return prev.selected === next.selected &&
      prev.position.x === next.position.x &&
      prev.position.y === next.position.y &&
      prevData.step === nextData.step &&
      prevData.entry === nextData.entry
      ? prev
      : next;
  };
  const sameTerminalNode = (next: Node, prev: Node | undefined): Node => {
    if (!prev) return next;
    return prev.selected === next.selected && prev.position.x === next.position.x && prev.position.y === next.position.y
      ? prev
      : next;
  };
  const nodes: Node[] = draft.steps.map((step) =>
    sameStepNode(
      {
        id: step.id,
        type: "step",
        position: canvas.nodes[step.id] ?? STEP_DEFAULT_POSITION,
        width: STEP_NODE_WIDTH,
        height: STEP_NODE_HEIGHT,
        selected: step.id === selectedStep,
        data: { step, entry: step.id === draft.entry },
      },
      prevById.get(step.id),
    ),
  );
  if (END_NODE_ID in canvas.nodes) {
    nodes.push(
      sameTerminalNode(
        {
          id: END_NODE_ID,
          type: "terminal",
          position: canvas.nodes[END_NODE_ID] ?? STEP_DEFAULT_POSITION,
          width: TERMINAL_SIZES[END_NODE_ID].width,
          height: TERMINAL_SIZES[END_NODE_ID].height,
          selected: selectedTerminal === END_NODE_ID,
          data: { kind: "end" },
          deletable: true,
          selectable: true,
        },
        prevById.get(END_NODE_ID),
      ),
    );
  }
  if (FAILED_NODE_ID in canvas.nodes) {
    nodes.push(
      sameTerminalNode(
        {
          id: FAILED_NODE_ID,
          type: "terminal",
          position: canvas.nodes[FAILED_NODE_ID] ?? FAILED_DEFAULT_POSITION,
          width: TERMINAL_SIZES[FAILED_NODE_ID].width,
          height: TERMINAL_SIZES[FAILED_NODE_ID].height,
          selected: selectedTerminal === FAILED_NODE_ID,
          data: { kind: "failed" },
          deletable: true,
          selectable: true,
        },
        prevById.get(FAILED_NODE_ID),
      ),
    );
  }
  return nodes;
}

/** 连线颜色（SVG 属性不吃 CSS 变量，取计算后的皮肤值，皮肤切换重建）。 */
export interface CanvasEdgeColors {
  edge: string;
  accent: string;
}

/** 画布配色整体（画布底 / 网格线 / 小地图等，编辑器 useCanvasColors 使用）。 */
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

/** 线体拖拽回调（编辑器注入连线 data，用编辑器自己的状态更新通道）。 */
export interface EdgeInteraction {
  onOffsetDrag?: (edgeId: string, delta: number) => void;
  onOffsetReset?: (edgeId: string) => void;
  /** 选中连线集合（选中态显式受控，权威在编辑器状态）。 */
  selectedEdgeId?: string | null;
}

/**
 * 构建 React Flow 连线（查表渲染）：一条转移按目标拆边（多目标 = 多条边共用
 * 转移 id）。连接点与走向偏移全部来自画布记录（键 = 「源->目标#平行序号」）；
 * 记录缺失时按方位兜底推导（编辑器在加载 / 拖拽落点 / 保存时固化，渲染期
 * 尽量不触发）。偏移非零的连线渲染为贝塞尔弧线（弧顶沿垂线方向位移 = 偏移量）；
 * 偏移为零时保持旧版形态——水平对向连接点走直线、其余走 smoothstep 肘形、
 * 垂直双向转移用曲率相反的两条弧线分离（Issue #85）。终态节点不在画布上时
 * 其连线不渲染。
 * previous = 上一帧结果：端点位置、连接点、偏移与选中态都没变的连线复用同一
 * 对象引用（React Flow store 按 id 重建 lookup 后引用不变，未受影响的连线
 * 组件整帧跳过重渲染——拖拽全屏重绘治理）。
 */
export function buildCanvasEdges(
  draft: TemplateDraft,
  canvas: CanvasDraft,
  colors: CanvasEdgeColors,
  interaction?: EdgeInteraction,
  previous: Edge[] = [],
): Edge[] {
  const edges: Edge[] = [];
  const prevEdgeById = new Map(previous.map((edge) => [edge.id, edge]));
  const sameEdge = (next: Edge, prev: Edge | undefined): Edge => {
    if (!prev) return next;
    const prevData = prev.data as TemplateEdgeData | undefined;
    const nextData = next.data as TemplateEdgeData;
    return (
      prev.source === next.source &&
      prev.target === next.target &&
      prev.sourceHandle === next.sourceHandle &&
      prev.targetHandle === next.targetHandle &&
      prev.selected === next.selected &&
      prev.label === next.label &&
      prevData !== undefined &&
      prevData.labelX === nextData.labelX &&
      prevData.labelY === nextData.labelY &&
      prevData.smooth === nextData.smooth &&
      prevData.bezierCurvature === nextData.bezierCurvature &&
      prevData.bezierPositions?.[0] === nextData.bezierPositions?.[0] &&
      prevData.bezierPositions?.[1] === nextData.bezierPositions?.[1] &&
      prevData.onOffsetDrag === nextData.onOffsetDrag &&
      prevData.onOffsetReset === nextData.onOffsetReset
    )
      ? prev
      : next;
  };
  const targetsOf = (to: ToSpec): string[] => {
    if (to.kind === "end") return [END_NODE_ID];
    if (to.kind === "failed") return [FAILED_NODE_ID];
    return to.ids;
  };
  const pairs: Array<{ transition: TransitionDraft; target: string }> = [];
  for (const transition of draft.transitions) {
    for (const target of targetsOf(transition.to)) pairs.push({ transition, target });
  }
  const pairCount = new Map<string, number>();
  const pairIndex = new Map<string, number>();
  const pairKey = (source: string, target: string) => `${source}->${target}`;
  for (const pair of pairs) pairCount.set(pairKey(pair.transition.from, pair.target), (pairCount.get(pairKey(pair.transition.from, pair.target)) ?? 0) + 1);
  const directedPairs = new Set(pairs.map((pair) => pairKey(pair.transition.from, pair.target)));
  const isTerminal = (id: string) => id === END_NODE_ID || id === FAILED_NODE_ID;
  for (const pair of pairs) {
    const { transition, target } = pair;
    // 节点不在画布上（终态节点被显式删除、转移规则保留）：连线不渲染
    if (!Object.prototype.hasOwnProperty.call(canvas.nodes, transition.from)) continue;
    if (!Object.prototype.hasOwnProperty.call(canvas.nodes, target)) continue;
    const key = pairKey(transition.from, target);
    const total = pairCount.get(key) ?? 1;
    const index = pairIndex.get(key) ?? 0;
    pairIndex.set(key, index + 1);
    const specKey = edgeKey(transition.from, target, index);
    const spec: CanvasEdgeSpec = canvas.edges[specKey] ?? deriveEdgeSpec(canvas.nodes, transition.from, target, directedPairs.has(pairKey(target, transition.from)));
    const from = canvas.nodes[transition.from] ?? { x: 0, y: 0 };
    const to = canvas.nodes[target] ?? { x: 0, y: 0 };
    const fromAnchor = anchorOf(from, spec.sourceHandle, isTerminal(transition.from) ? TERMINAL_SIZES[transition.from] : STEP_NODE_SIZE);
    const toAnchor = anchorOf(to, spec.targetHandle, isTerminal(target) ? TERMINAL_SIZES[target] : STEP_NODE_SIZE);
    const dx = toAnchor.x - fromAnchor.x;
    const dy = toAnchor.y - fromAnchor.y;
    const distance = Math.hypot(dx, dy);
    // 路径形态：偏移非零 → 弧线（弧顶沿垂线位移 = 偏移）；零偏移保持旧版形态
    let smooth = false;
    let bezierCurvature: number | undefined;
    let bezierPositions: [Position, Position] | undefined;
    if (spec.offset !== 0) {
      const nx = distance > 0 ? -dy / distance : 0;
      const ny = distance > 0 ? dx / distance : 1;
      bezierCurvature = offsetToCurvature(spec.offset, distance);
      const position = bulgePosition(nx, ny);
      bezierPositions = [position, position];
    } else if ((dy > 40 || dy < -40) && directedPairs.has(pairKey(target, transition.from))) {
      // 垂直双向转移：两条 smoothstep 会完全重叠成一条双头线（Issue #85），
      // 用曲率相反的两条弧线各鼓一侧（无偏移记录时的旧版形态）
      bezierCurvature = from.y < to.y ? 0.35 : -0.35;
    } else {
      const horizontalPair =
        (spec.sourceHandle === "out-right" && spec.targetHandle === "in-left") ||
        (spec.sourceHandle === "out-left" && spec.targetHandle === "in-right");
      smooth = !horizontalPair;
    }
    // 标签位置：平行边沿连线按 (index+1)/(total+1) 分布；单边在中点偏 42%
    const fraction = total === 1 ? 0.42 : (index + 1) / (total + 1);
    const labelX = fromAnchor.x + (toAnchor.x - fromAnchor.x) * fraction;
    const labelY = fromAnchor.y + (toAnchor.y - fromAnchor.y) * fraction;
    const id = edgeId(transition, target);
    const next: Edge = {
      id,
      source: transition.from,
      target,
      type: "template",
      sourceHandle: spec.sourceHandle,
      targetHandle: spec.targetHandle,
      reconnectable: true,
      selected: interaction?.selectedEdgeId === id,
      data: {
        labelX,
        labelY,
        smooth,
        bezierCurvature,
        bezierPositions,
        onOffsetDrag: interaction?.onOffsetDrag,
        onOffsetReset: interaction?.onOffsetReset,
      },
      label: transitionEdgeLabel(transition),
      style: { stroke: colors.edge, strokeWidth: 1 },
      labelStyle: { fill: "var(--text-secondary)", fontSize: 9, fontFamily: "var(--font-mono)" },
      labelBgStyle: { fill: "var(--bg-base)", fillOpacity: 0.9 },
      labelBgPadding: [5, 3] as [number, number],
      labelBgBorderRadius: 3,
      markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color: colors.edge },
    };
    edges.push(sameEdge(next, prevEdgeById.get(id)));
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

/** 由转移与目标算画布连线键（编辑器写入连线形态记录时用）。 */
export function specKeyForTransition(draft: TemplateDraft, transitionId: string, target: string): string | null {
  const transition = draft.transitions.find((item) => item.id === transitionId);
  if (!transition) return null;
  const targetsOf = (to: ToSpec): string[] => {
    if (to.kind === "end") return [END_NODE_ID];
    if (to.kind === "failed") return [FAILED_NODE_ID];
    return to.ids;
  };
  let ordinal = 0;
  for (const item of draft.transitions) {
    if (item === transition) break;
    if (targetsOf(item.to).includes(target) && item.from === transition.from) ordinal += 1;
  }
  return edgeKey(transition.from, target, ordinal);
}
