import { memo, useCallback } from "react";
import { BaseEdge, Handle, MarkerType, Position, useConnection, useInternalNode, useReactFlow, type Edge, type EdgeProps, type Node, type NodeProps } from "@xyflow/react";

import type { CanvasDraft, CanvasEdgeSpec } from "./canvasModel";
import {
  deriveEdgeSpec,
  edgeKey,
  handleSide,
  STEP_NODE_HEIGHT,
  STEP_NODE_WIDTH,
  TERMINAL_SIZES,
} from "./canvasModel";
import {
  buildRoute,
  buildWaypointRoute,
  expandWaypointLeg,
  outwardNormal,
  pointToSegmentDistance,
  roundedPath,
  segmentIsHorizontal,
  segmentMidpoint,
  type Pt,
  type RouteSegment,
  type Vec,
} from "./edgeGeometry";

import type { BranchDraft, StepDraft, TemplateDraft } from "./model";
import { branchEdgeLabel, DETECTOR_LOOP_ENTRY, END_NODE_ID } from "./model";
import { StepNode } from "./StepNode";
import styles from "./canvasNodes.module.css";

// 画布节点包装：React Flow 侧的连接点（Handle）与连线构建。
// StepNode 组件本体不感知 React Flow（组件截图与预览直接渲染本体），
// 这里用包装组件把四边连接点挂上；终态节点（END / FAILED）只有入口连接点，
// 显式存在（画布 nodes 键决定显示与否），可选中、可删除。
// 连线 = 折线五段模型（设计：Wiki《模板画布连线形态与交互设计：折线五段模型》）：
// 连接点对与主干偏移查表渲染（画布记录），路线几何在 edgeGeometry 现算；
// 悬浮 / 选中连线时出现拖拽手柄，拖拽只在本组件本地状态里算路径、松手一次
// 写回画布记录（逐帧写受控数组是 Issue #98 闪烁的根因）。

export interface StepNodeData extends Record<string, unknown> {
  step: StepDraft;
  entry: boolean;
  /** 端点拖拽进行中且本节点为锚点：候选连接点常显（Issue #119 问题 1）。 */
  endpointDragActive?: boolean;
  /** 端点拖拽中按释放判定（就近边）预演的落点边：该侧连接点高亮（Issue #142）。 */
  endpointDragPendingSide?: "left" | "right" | "top" | "bottom" | null;
  /** 节点拖动进行中：四边连接点全显、意图点隐藏（Issue #145 状态 4）。 */
  nodeDragActive?: boolean;
  /** 选中连线的两端：本节点承载的端（source = 实心 / target = 空心，Issue #145 状态 3）。 */
  lineEndSourceSide?: "left" | "right" | "top" | "bottom" | null;
  lineEndTargetSide?: "left" | "right" | "top" | "bottom" | null;
  /** 连接点抓取信息（每条连到该节点的边端）+ 抓取回调（编辑器注入）。 */
  connectionPoints?: Array<{ side: "left" | "right" | "top" | "bottom"; edgeId: string; which: "source" | "target"; handleId: string }>;
  onConnectionPointGrab?: (nodeId: string, side: "left" | "right" | "top" | "bottom") => void;
}

const STEP_DEFAULT_POSITION = { x: 56, y: 56 };


/** 边框连接点（节点四边中点的小圆点，Issue #145 状态机）：
 *  - 选中连线时只亮这根线的两端（起点实心 data-line-end="source" / 终点空心
 *    data-line-end="target"）；
 *  - 节点拖动中四边全显（有线的边 data-attached 实色加亮）；
 *  - 端点换边拖拽中四边全显 + pendingSide 落点预览（Issue #142）；
 *  - hover 节点不显示边框点（那是意图点的场合）。
 *  按下抓取连在此处的线端（选中线 > 最后连上的线）；没有线端的边按下无操作。 */
function ConnectionPointDots({ nodeId, points, pendingSide, lineEndSourceSide, lineEndTargetSide, onGrab }: {
  nodeId: string;
  points: NonNullable<StepNodeData["connectionPoints"]>;
  pendingSide?: "left" | "right" | "top" | "bottom" | null;
  lineEndSourceSide?: "left" | "right" | "top" | "bottom" | null;
  lineEndTargetSide?: "left" | "right" | "top" | "bottom" | null;
  onGrab?: (nodeId: string, side: "left" | "right" | "top" | "bottom") => void;
}) {
  const attached = new Set(points.map((point) => point.side));
  const sides = ["left", "right", "top", "bottom"] as const;
  return (
    <>
      {sides.map((side) => (
        <div
          key={side}
          className={styles.connectionPoint}
          data-side={side}
          data-attached={attached.has(side) ? "true" : undefined}
          data-pending={side === pendingSide ? "true" : undefined}
          data-line-end={side === lineEndSourceSide ? "source" : side === lineEndTargetSide ? "target" : undefined}
          onPointerDown={(event) => {
            if (event.button !== 0) return;
            event.stopPropagation(); // 不冒泡给节点拖拽 / 画布平移
            if (!attached.has(side)) return; // 该边没有线端可抓
            onGrab?.(nodeId, side);
          }}
        />
      ))}
    </>
  );
}

function StepNodeWrapBase({ id, data, selected }: NodeProps<Node<StepNodeData>>) {
  const { step, entry } = data;
  const isDetector = step.type === "loop_count_detector";
  const target =
    step.type === "human"
      ? "type: human"
      : isDetector
        ? "type: loop_count_detector"
        : `${step.provider ?? "—"}${step.agent ? ` · ${step.agent}` : ""}`;
  // 徽章行（S3.3 定稿图口径）：首个 enum 条目（路由信号）+ 其余产出；两者都没有时退化为 in: 输入徽章。
  // detector（v4 #151）：判断输出是机制内置的布尔条目 loop，徽章固定渲染 loop
  const enumEntry = isDetector ? undefined : step.outputs.find((entry) => entry.format.type === "enum");
  const contract = isDetector ? DETECTOR_LOOP_ENTRY : enumEntry ? enumEntry.name : null;
  const artifact =
    !isDetector && step.outputs.length > 0
      ? `${step.outputs.length} output${step.outputs.length > 1 ? "s" : ""}`
      : null;
  const inputs = contract === null && artifact === null ? step.extraInputs : [];
  // 拉新线的落点预览（Issue #142）：React Flow 在线端进入 connectionRadius
  // 后把 toHandle 指到目标 handle，与实际吸附判定天然同源
  const connectionPendingSide = useConnection((connection) =>
    connection.inProgress && connection.toHandle?.nodeId === id ? handleSide(connection.toHandle.id ?? "") : null,
  );
  // 拉新线拖拽进行中（Issue #145 修订）：只有 from 节点的意图点展示（半透明），
  // 目标及其余节点的意图点隐藏——拖线时目标节点只显示边框连接点（含落点预览），
  // 避免暗示「在目标上再拉新线」
  const connectionDragFromOther = useConnection((connection) =>
    connection.inProgress && connection.fromHandle?.nodeId !== id,
  );
  const connectionDragFromSelf = useConnection((connection) =>
    connection.inProgress && connection.fromHandle?.nodeId === id,
  );
  const pendingSide = data.endpointDragPendingSide ?? connectionPendingSide ?? null;
  return (
    <div className={`${styles.wrap} ${data.endpointDragActive ? styles.endpointDragging : ""} ${data.nodeDragActive ? styles.nodeDragging : ""} ${connectionDragFromOther ? styles.intentHidden : ""} ${connectionDragFromSelf ? styles.dragSource : ""}`} data-selected={selected || undefined}>
      {/* 连接点（2026-11-09 折线五段模型改版）：四边中心、悬浮在边框外 14px
         （CSS 覆盖 RF 定位，中心在边框外 14px），hover / 选中节点时浮现。
         步骤节点：出口连接点（out-*）是可见的拖线入口；入口连接点（in-*）隐藏、
         只做落点吸附（React Flow 按 connectionRadius 就近吸附，不参与指针命中，
         边框区域的点击留给选线 / 选节点，Issue #100）。连线锚点不取连接点
         DOM 测量位（在悬浮间隙），由 TemplateEdge 按节点矩形直接计算。
         出口 Handle 内嵌箭头图标：意图点悬停态放大并显示拉线方向（Issue #145）。 */}
      <Handle id="in-left" type="target" position={Position.Left} className={`${styles.handle} ${styles.handleSnap} ${styles.handleFloatLeft}`} />
      <Handle id="in-top" type="target" position={Position.Top} className={`${styles.handle} ${styles.handleSnap} ${styles.handleFloatTop}`} />
      <Handle id="in-right" type="target" position={Position.Right} className={`${styles.handle} ${styles.handleSnap} ${styles.handleFloatRight}`} />
      <Handle id="in-bottom" type="target" position={Position.Bottom} className={`${styles.handle} ${styles.handleSnap} ${styles.handleFloatBottom}`} />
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
      <Handle id="out-left" type="source" position={Position.Left} className={`${styles.handle} ${styles.handleFloatLeft}`}>
        <span className={styles.handleArrow} data-side="left" aria-hidden="true">←</span>
      </Handle>
      <Handle id="out-right" type="source" position={Position.Right} className={`${styles.handle} ${styles.handleFloatRight}`}>
        <span className={styles.handleArrow} data-side="right" aria-hidden="true">→</span>
      </Handle>
      <Handle id="out-top" type="source" position={Position.Top} className={`${styles.handle} ${styles.handleFloatTop}`}>
        <span className={styles.handleArrow} data-side="top" aria-hidden="true">↑</span>
      </Handle>
      <Handle id="out-bottom" type="source" position={Position.Bottom} className={`${styles.handle} ${styles.handleFloatBottom}`}>
        <span className={styles.handleArrow} data-side="bottom" aria-hidden="true">↓</span>
      </Handle>
      <ConnectionPointDots
        nodeId={id}
        points={data.connectionPoints ?? []}
        pendingSide={pendingSide}
        lineEndSourceSide={data.lineEndSourceSide}
        lineEndTargetSide={data.lineEndTargetSide}
        onGrab={data.onConnectionPointGrab}
      />
    </div>
  );
}

/** 引用稳定化（拖动一帧只重渲染被拖节点）：data 不变时跳过重渲染。 */
export const StepNodeWrap = memo(StepNodeWrapBase);

export interface TerminalNodeData extends Record<string, unknown> {
  kind: "end" | "failed";
  /** 端点拖拽进行中且本节点为锚点：候选连接点常显（Issue #119 问题 1）。 */
  endpointDragActive?: boolean;
  /** 端点拖拽中按释放判定（就近边）预演的落点边：该侧连接点高亮（Issue #142）。 */
  endpointDragPendingSide?: "left" | "right" | "top" | "bottom" | null;
  /** 节点拖动进行中：四边连接点全显、意图点隐藏（Issue #145 状态 4）。 */
  nodeDragActive?: boolean;
  /** 选中连线的两端：本节点承载的端（Issue #145 状态 3）。 */
  lineEndSourceSide?: "left" | "right" | "top" | "bottom" | null;
  lineEndTargetSide?: "left" | "right" | "top" | "bottom" | null;
  connectionPoints?: Array<{ side: "left" | "right" | "top" | "bottom"; edgeId: string; which: "source" | "target"; handleId: string }>;
  onConnectionPointGrab?: (nodeId: string, side: "left" | "right" | "top" | "bottom") => void;
}

/** 终态节点：✓ END（成功收尾，to null）/ ✕ FAILED（失败终止，to failed）。
 *  胶囊形（大圆角）四边中心全部为入口（只进不出）。入口连接点悬浮在边框外
 *  （与步骤节点的拖线入口同一视觉），落线就近吸附。 */
function TerminalNodeBase({ id, data, selected }: NodeProps<Node<TerminalNodeData>>) {
  const connectionPendingSide = useConnection((connection) =>
    connection.inProgress && connection.toHandle?.nodeId === id ? handleSide(connection.toHandle.id ?? "") : null,
  );
  // 终态节点没有出向意图点，但 in-* 隐藏吸附点的视觉出口（半透明圆）与
  // 步骤节点同口径；拖线进行中同样不显示
  const connectionDragFromOther = useConnection((connection) =>
    connection.inProgress && connection.fromHandle?.nodeId !== id,
  );
  const pendingSide = data.endpointDragPendingSide ?? connectionPendingSide ?? null;
  return (
    <div className={`${styles.wrap} ${data.endpointDragActive ? styles.endpointDragging : ""} ${data.nodeDragActive ? styles.nodeDragging : ""} ${connectionDragFromOther ? styles.intentHidden : ""}`} data-selected={selected || undefined}>
      <ConnectionPointDots
        nodeId={id}
        points={data.connectionPoints ?? []}
        pendingSide={pendingSide}
        lineEndSourceSide={data.lineEndSourceSide}
        lineEndTargetSide={data.lineEndTargetSide}
        onGrab={data.onConnectionPointGrab}
      />
      <Handle id="in-left" type="target" position={Position.Left} className={`${styles.handle} ${styles.handleFloatLeft}`} />
      <Handle id="in-top" type="target" position={Position.Top} className={`${styles.handle} ${styles.handleFloatTop}`} />
      <Handle id="in-bottom" type="target" position={Position.Bottom} className={`${styles.handle} ${styles.handleFloatBottom}`} />
      <Handle id="in-right" type="target" position={Position.Right} className={`${styles.handle} ${styles.handleFloatRight}`} />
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

// ---------- 连线：折线五段模型 ----------

/** 拖拽手柄（蓝色小圆条）的尺寸：横段横放、竖段竖放。 */
const GRIP_LENGTH = 14;
const GRIP_THICKNESS = 4;
/** 端点手柄半径（抓取后拖动换边）。 */
const GRIP_ENDPOINT_RADIUS = 6;

/** 自定义边 data：主干偏移 / 段级折点 + 拖拽 / 复位回调（编辑器注入）。 */
interface TemplateEdgeData extends Record<string, unknown> {
  /** 主干偏移 t（默认 0 = 默认最佳路线）。waypoints 存在时忽略。 */
  offset: number;
  /** 段级自定义折点（画布记录 waypoints，Issue #116）：存在时按折点渲染，
   *  offset 忽略；缺失 = canonical 路线（锚点 + offset 五段模型）。 */
  waypoints?: Pt[] | null;
  /** 连线任一端点节点正在被拖动（Issue #145 状态 4）：线端圆保持显示。 */
  anchorDragActive?: boolean;
  /** 拖拽预览（编辑器级状态映射到本边）：拖拽中的实时偏移 / 折点 / 端点位置。
   *  放在编辑器级的原因：连线选中会触发抬升重挂，组件内状态会被清零
   *  （拖拽中断、路线回退——Issue #109 后续反馈），编辑器级状态重挂安全。 */
  dragPreview?: {
    offset?: number;
    waypoints?: Pt[] | null;
    endpoint?: { which: "source" | "target"; handleId: string; pos: Pt; normal: Vec; pendingSide?: "left" | "right" | "top" | "bottom" | null };
  } | null;
  /** 线体按下（canonical 路线）：主干 offset 拖拽生命周期（窗口指针监听 +
   *  松手提交）。直线拉出 Z 形仍走这条 v2 通道。 */
  onTrunkDragStart?: (edgeId: string, startClient: Pt, perp: Vec, startOffset: number) => void;
  /** 段级拖拽按下（waypoint 路线，Issue #116）：corners = 当前折点数组，
   *  pair = 被拖段两端折点下标，normal = 该段位移法向（1:1 平移轴），
   *  snapTargets = 磁吸基准（法向上的坐标，吸附合并用）。 */
  onSegmentDragStart?: (edgeId: string, corners: Pt[], pair: [number, number], normal: Vec, startClient: Pt, snapTargets: number[]) => void;
  /** 端点手柄按下：编辑器接管端点拖拽生命周期。 */
  onEndpointDragStart?: (edgeId: string, which: "source" | "target", startClient: Pt) => void;
  /** 双击复位归零（回默认最佳路线；清段级折点）。 */
  onOffsetReset?: (edgeId: string) => void;
  /** 端点换边提交：拖动端点手柄松手时调用（which = 被拖的端）。 */
  onEndpointChange?: (edgeId: string, which: "source" | "target", handleId: string) => void;
}

/** 拖拽光标：与主干偏移的实际位移轴一致。主干轴水平 → 偏移沿垂直方向
 *  （ns-resize ↕）；主干轴竖直 → 偏移沿水平方向（ew-resize ↔）；无主干
 *  可移（L 形）不提示可拖。光标如实表达拖拽效果（Issue #113 飞书参照）。 */
export function dragCursorFor(trunkAxis: Vec, draggable: boolean): string {
  if (!draggable) return "default";
  return Math.abs(trunkAxis.x) >= Math.abs(trunkAxis.y) ? "ns-resize" : "ew-resize";
}

/** 手柄落点（Issue #177）：默认挂段中点；标签固定渲染在最长段中点，手柄所在
 *  段恰是标签段时两个元素同点重叠（手柄被标签盖住 / 叠在文字上）——该段的
 *  手柄改挂段 30% 处避让，沿段向偏出标签覆盖范围；段很短时仍可能挨着标签，
 *  视觉可接受。 */
function gripAnchor(segment: RouteSegment, labelPoint: Pt): Pt {
  const mid = segmentMidpoint(segment);
  if (Math.abs(mid.x - labelPoint.x) < 1 && Math.abs(mid.y - labelPoint.y) < 1) {
    return { x: segment.a.x + (segment.b.x - segment.a.x) * 0.3, y: segment.a.y + (segment.b.y - segment.a.y) * 0.3 };
  }
  return mid;
}

/** 节点边框上的锚点：按 React Flow 实测的节点矩形 + 连接点所在边直接计算。
 *  不用连接点的 DOM 测量位——悬浮连接点的实测位置在边框外（EDGE_ANCHOR_FLOAT_PX），
 *  直接采用会把线端画进悬浮间隙；节点矩形不受连接点样式影响，拖拽期间实时更新。 */
function borderAnchor(
  node: ReturnType<typeof useInternalNode> | null,
  side: "left" | "right" | "top" | "bottom",
): Pt {
  const x = node?.internals.positionAbsolute.x ?? 0;
  const y = node?.internals.positionAbsolute.y ?? 0;
  const w = node?.measured.width ?? STEP_NODE_WIDTH;
  const h = node?.measured.height ?? STEP_NODE_HEIGHT;
  if (side === "left") return { x, y: y + h / 2 };
  if (side === "right") return { x: x + w, y: y + h / 2 };
  if (side === "top") return { x: x + w / 2, y };
  return { x: x + w / 2, y: y + h };
}


/** 节点四边连接点的抓取信息：每条连到该节点的边端（side → 边 id / 端归属 /
 *  当前 handleId）。供连接点组件按下时按优先级抓取（选中线 > 最后连上的线）。 */
function buildConnectionPoints(
  draft: TemplateDraft,
  canvas: CanvasDraft,
  nodeId: string,
  interaction?: ConnectionPointInteraction,
): Array<{ side: "left" | "right" | "top" | "bottom"; edgeId: string; which: "source" | "target"; handleId: string }> {
  const points: Array<{ side: "left" | "right" | "top" | "bottom"; edgeId: string; which: "source" | "target"; handleId: string }> = [];
  const pairs: Array<{ branch: BranchDraft; from: string; target: string }> = [];
  const targetsOf = (branch: BranchDraft): string[] => {
    if (branch.to.kind === "end") return [END_NODE_ID];
    return branch.to.ids;
  };
  for (const step of draft.steps) {
    for (const branch of step.routing) {
      for (const target of targetsOf(branch)) pairs.push({ branch, from: step.id, target });
    }
  }
  const pairCount = new Map<string, number>();
  const pairIndex = new Map<string, number>();
  const pairKey = (source: string, target: string) => `${source}->${target}`;
  for (const pair of pairs) pairCount.set(pairKey(pair.from, pair.target), (pairCount.get(pairKey(pair.from, pair.target)) ?? 0) + 1);
  for (const pair of pairs) {
    if (!Object.prototype.hasOwnProperty.call(canvas.nodes, pair.from)) continue;
    if (!Object.prototype.hasOwnProperty.call(canvas.nodes, pair.target)) continue;
    const index = pairIndex.get(pairKey(pair.from, pair.target)) ?? 0;
    pairIndex.set(pairKey(pair.from, pair.target), index + 1);
    const specKey = edgeKey(pair.from, pair.target, index);
    const spec = canvas.edges[specKey];
    if (!spec) continue;
    if (pair.from === nodeId) {
      const side = handleSide(spec.sourceHandle);
      points.push({ side, edgeId: edgeId(pair.branch, pair.target), which: "source", handleId: spec.sourceHandle });
    }
    if (pair.target === nodeId) {
      const side = handleSide(spec.targetHandle);
      points.push({ side, edgeId: edgeId(pair.branch, pair.target), which: "target", handleId: spec.targetHandle });
    }
  }
  void interaction;
  return points;
}

/** 连接点让行判定半径（Issues #150 / #155）：指针与节点锚点（四边中点）或
 *  端点圆的距离小于该值时，线体命中路径放行 pointerdown——不启动线体拖拽。
 *  10px 覆盖意图点悬浮位（边框外 14px）与端点圆（r=6）的可见区域。 */
const CONNECTION_YIELD_RADIUS = 10;

function TemplateEdgeBase({
  id,
  source,
  target,
  sourceHandleId,
  targetHandleId,
  label,
  labelStyle,
  labelShowBg,
  labelBgStyle,
  labelBgPadding,
  labelBgBorderRadius,
  markerEnd,
  style,
  selected,
  data,
}: EdgeProps<Edge<TemplateEdgeData>>) {
  const sourceNode = useInternalNode(source);
  const targetNode = useInternalNode(target);
  const reactFlow = useReactFlow();
  const edgeData = (data ?? {}) as TemplateEdgeData;
  const { onOffsetReset, onTrunkDragStart, onSegmentDragStart, onEndpointDragStart } = edgeData;
  // 拖拽预览（编辑器级状态映射到本边）：选中抬升重挂时状态不丢（Issue #109 后续）。
  const preview = data?.dragPreview ?? null;
  const effSourceHandle = preview?.endpoint?.which === "source" ? preview.endpoint.handleId : (sourceHandleId ?? "");
  const effTargetHandle = preview?.endpoint?.which === "target" ? preview.endpoint.handleId : (targetHandleId ?? "");
  const sourceNormal = preview?.endpoint?.which === "source" ? preview.endpoint.normal : outwardNormal(effSourceHandle);
  const targetNormal = preview?.endpoint?.which === "target" ? preview.endpoint.normal : outwardNormal(effTargetHandle);
  const sourceAnchor: Pt = preview?.endpoint?.which === "source" ? preview.endpoint.pos : borderAnchor(sourceNode, handleSide(effSourceHandle));
  const targetAnchor: Pt = preview?.endpoint?.which === "target" ? preview.endpoint.pos : borderAnchor(targetNode, handleSide(effTargetHandle));
  // 段级折点（Issue #116）：记录 waypoints 或拖拽预览存在时按折点渲染（offset
  // 忽略）；缺失 = canonical 路线（锚点 + offset 五段模型，v2 语义）。
  const corners: Pt[] | null = preview?.waypoints ?? (Array.isArray(edgeData.waypoints) ? edgeData.waypoints : null);
  const offset = preview?.offset ?? edgeData.offset ?? 0;
  // 连接点让行判定（Issues #150 / #155）：指针是否落在任一锚节点四边中点或
  // 本线两端点圆的判定圆内（屏幕坐标，zoom 折算）
  const pointerNearConnectionPoint = useCallback(
    (clientX: number, clientY: number) => {
      const zoom = reactFlow.getViewport().zoom || 1;
      const radius = CONNECTION_YIELD_RADIUS;
      const near = (vx: number, vy: number) => {
        const rect = document.querySelector(".react-flow")?.getBoundingClientRect();
        if (!rect) return false;
        const sx = rect.left + vx * zoom;
        const sy = rect.top + vy * zoom;
        return Math.hypot(clientX - sx, clientY - sy) <= radius;
      };
      for (const node of [sourceNode, targetNode]) {
        if (!node?.internals.positionAbsolute) continue;
        const x = node.internals.positionAbsolute.x;
        const y = node.internals.positionAbsolute.y;
        const w = node.measured.width ?? STEP_NODE_WIDTH;
        const h = node.measured.height ?? STEP_NODE_HEIGHT;
        const mids = [
          { x: x, y: y + h / 2 },
          { x: x + w, y: y + h / 2 },
          { x: x + w / 2, y: y },
          { x: x + w / 2, y: y + h },
        ];
        if (mids.some((mid) => near(mid.x, mid.y))) return true;
      }
      return near(sourceAnchor.x, sourceAnchor.y) || near(targetAnchor.x, targetAnchor.y);
    },
    [reactFlow, sourceNode, targetNode, sourceAnchor, targetAnchor],
  );
  // 端点节点被拖动中（Issue #145 状态 4）：连线端点圆保持显示，形态跟随
  const anchorDragActive = edgeData.anchorDragActive ?? false;
  const route = corners !== null
    ? buildWaypointRoute(sourceAnchor, targetAnchor, corners)
    : buildRoute({ source: sourceAnchor, sourceNormal, target: targetAnchor, targetNormal, offset });
  const path = roundedPath(route.points);

  // 段级手柄 / 线体按下（waypoint 路线）：把折点对平移生命周期交给编辑器——
  // 沿被抓段法向 1:1 平移两端折点，磁吸基准 = 两端锚点 + 相邻折点（吸附合并，
  // Issue #116）。光标按被抓段朝向显示（横段 ↕ / 竖段 ↔，飞书参照口径）。
  // cornersOverride（Issue #177）：端腿按下时先插点再拖拽，编辑器的工作集是
  // 插点后的折点数组，不能读组件里的存量 corners。
  const beginCornerPairDrag = useCallback(
    (event: React.PointerEvent, pair: [number, number], cornersOverride?: Pt[]) => {
      if (event.button !== 0 || !corners) return;
      event.stopPropagation();
      const list = cornersOverride ?? corners;
      const a = list[pair[0]];
      const b = list[pair[1]];
      const horizontal = Math.abs(b.x - a.x) >= Math.abs(b.y - a.y);
      const normal: Vec = horizontal ? { x: 0, y: 1 } : { x: 1, y: 0 };
      const project = (point: Pt) => point.x * normal.x + point.y * normal.y;
      const snapTargets: number[] = [project(sourceAnchor), project(targetAnchor)];
      if (pair[0] > 0) snapTargets.push(project(list[pair[0] - 1]));
      if (pair[1] < list.length - 1) snapTargets.push(project(list[pair[1] + 1]));
      onSegmentDragStart?.(id, list, pair, normal, { x: event.clientX, y: event.clientY }, snapTargets);
    },
    [corners, id, onSegmentDragStart, sourceAnchor, targetAnchor],
  );

  // 端腿按下（Issue #177）：端腿贴着锚点法线，不能整体平移（会破坏正交与
  // 连通），语义与 canonical 的「按下展开段级」同口径——在端腿上按指针位置
  // 插入折点，端腿变成新的可拖折点对，拖动 = 折弯。
  const beginLegDrag = useCallback(
    (event: React.PointerEvent, side: "source" | "target") => {
      if (event.button !== 0 || !corners) return;
      const flowPoint = reactFlow.screenToFlowPosition({ x: event.clientX, y: event.clientY });
      const expanded =
        side === "source"
          ? expandWaypointLeg(corners, side, flowPoint, sourceAnchor, targetAnchor)
          : expandWaypointLeg(corners, side, flowPoint, targetAnchor, sourceAnchor);
      beginCornerPairDrag(event, expanded.pair, expanded.corners);
    },
    [beginCornerPairDrag, corners, reactFlow, sourceAnchor, targetAnchor],
  );

  // canonical 按下（Issue #116 段级口径）：非直线（中间折点 ≥ 4 可展开）按下
  // 即把当前形状展开为段级折点——拖哪段动哪段（用户口径：一段独立沿自己的
  // 法线平移，其余段不动）；直线（折点不足）保持 offset 拖拽（拉出 Z 形，v2
  // 语义，!305 已修的连续映射）。gripIndex = 手柄所在可拖段序号；线体命中时
  // 按指针最近段解析。
  const beginCanonicalDrag = useCallback(
    (event: React.PointerEvent, gripIndex?: number) => {
      if (event.button !== 0) return;
      event.stopPropagation();
      if (route.points.length < 4) {
        const perp: Vec = { x: -route.trunkAxis.y, y: route.trunkAxis.x };
        onTrunkDragStart?.(id, { x: event.clientX, y: event.clientY }, perp, offset);
        return;
      }
      const interior = route.points.slice(1, -1);
      let index = gripIndex ?? -1;
      if (index < 0) {
        const flowPoint = reactFlow.screenToFlowPosition({ x: event.clientX, y: event.clientY });
        let bestDistance = Number.POSITIVE_INFINITY;
        route.dragSegments.forEach((segment, segmentIndex) => {
          const distance = pointToSegmentDistance(flowPoint, segment);
          if (distance < bestDistance) {
            bestDistance = distance;
            index = segmentIndex;
          }
        });
      }
      if (index < 0 || index >= route.dragSegments.length) return;
      const segment = route.dragSegments[index];
      const horizontal = segmentIsHorizontal(segment);
      const normal: Vec = horizontal ? { x: 0, y: 1 } : { x: 1, y: 0 };
      const project = (point: Pt) => point.x * normal.x + point.y * normal.y;
      const pair: [number, number] = [index, index + 1];
      const snapTargets: number[] = [project(sourceAnchor), project(targetAnchor)];
      if (pair[0] > 0) snapTargets.push(project(interior[pair[0] - 1]));
      if (pair[1] < interior.length - 1) snapTargets.push(project(interior[pair[1] + 1]));
      onSegmentDragStart?.(id, interior, pair, normal, { x: event.clientX, y: event.clientY }, snapTargets);
    },
    [id, offset, onSegmentDragStart, onTrunkDragStart, reactFlow, route, sourceAnchor, targetAnchor],
  );

  // 线体命中：waypoint 路线 = 平移指针最近的候选段（折点对可拖段 + 两端端腿，
  // Issue #177：此前候选只有折点对段，按下端腿会错误地拖动最近的中段）；按下
  // 端腿 = 插点转段级拖拽。折点对与端腿都为空（折点全部共线的退化路线）时，
  // 按线体同样插点展开，让退化路线恢复可塑性。canonical 路线走上面的段级
  // 展开 / offset 拖拽分派。
  const beginDrag = useCallback(
    (event: React.PointerEvent) => {
      if (event.button !== 0) return;
      event.stopPropagation();
      if (corners !== null) {
        const flowPoint = reactFlow.screenToFlowPosition({ x: event.clientX, y: event.clientY });
        let bestDistance = Number.POSITIVE_INFINITY;
        let bestPair: [number, number] | null = null;
        let bestLegSide: "source" | "target" | null = null;
        route.dragSegments.forEach((segment, index) => {
          const distance = pointToSegmentDistance(flowPoint, segment);
          if (distance < bestDistance) {
            bestDistance = distance;
            bestPair = route.cornerPairs?.[index] ?? null;
            bestLegSide = null;
          }
        });
        (route.legs ?? []).forEach((leg) => {
          const distance = pointToSegmentDistance(flowPoint, leg.segment);
          if (distance < bestDistance) {
            bestDistance = distance;
            bestPair = null;
            bestLegSide = leg.side;
          }
        });
        if (bestPair) {
          beginCornerPairDrag(event, bestPair);
        } else if (bestLegSide) {
          beginLegDrag(event, bestLegSide);
        } else {
          beginLegDrag(event, "target");
        }
        return;
      }
      beginCanonicalDrag(event);
    },
    [beginCanonicalDrag, beginCornerPairDrag, beginLegDrag, corners, reactFlow, route],
  );

  // 端点手柄按下：把端点拖拽生命周期交给编辑器（同上，重挂安全）。
  const beginEndpointDrag = useCallback(
    (event: React.PointerEvent, which: "source" | "target") => {
      if (event.button !== 0) return;
      event.stopPropagation();
      onEndpointDragStart?.(id, which, { x: event.clientX, y: event.clientY });
    },
    [id, onEndpointDragStart],
  );

  const resetOffset = useCallback(() => {
    onOffsetReset?.(id);
  }, [id, onOffsetReset]);



  // 拖拽手柄：选中连线后出现（交互口径：先选中，后拖拽；选中线抬升到节点
  // 层之上，手柄必然可点）。hover 态不再显示——未选中的连线层低于节点层，
  // 手柄会被节点 / 徽章遮挡，点不中的问题源于此。
  // 手柄光标按「被抓段」的朝向显示位移轴（横段 ↕ / 竖段 ↔）：waypoint 路线
  // 每段独立平移（Issue #116 段级语义），端腿同款手柄、按下插点转段级
  // （Issue #177）；canonical 非直线手柄按下即转段级，直线单手柄走 offset
  // 拖拽（轴与线垂直，公式一致）。手柄与标签同段时挂 30% 处避让（gripAnchor）。
  // 段级手柄只在选中时出现；线端圆点在选中或端点节点被拖动时出现
  // （Issue #145 状态 4：拖动节点时连线端点圆保持显示，形态跟随）
  const showGrips = selected;
  const showEndpointDots = selected || anchorDragActive;
  const gripCursor = (segment: RouteSegment) => (segmentIsHorizontal(segment) ? "ns-resize" : "ew-resize");
  return (
    <>
      <BaseEdge
        path={path}
        labelX={route.labelPoint.x}
        labelY={route.labelPoint.y}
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
      {/* 线体命中区：透明宽路径叠在可见路径上（拖拽主干 / 双击复位 / hover 显手柄）。
          pointerdown 前置放行（Issues #150 / #155）：抬升的选中线 16px 命中带会盖住
          节点意图点 / 端点圆——指针落在任一锚节点连接点判定圆（YIELD_RADIUS）内时
          不启动线体拖拽，事件透传给下层意图点 / 端点圆 */}
      <path
        d={path}
        fill="none"
        stroke="transparent"
        strokeWidth={16}
        style={{ cursor: corners !== null ? "grab" : dragCursorFor(route.trunkAxis, route.dragSegments.length > 0) }}
        onPointerDown={(event) => {
          if (pointerNearConnectionPoint(event.clientX, event.clientY)) {
            return; // 放行：让意图点 / 端点圆 / 边框连接点接收后续 pointerdown
          }
          beginDrag(event);
        }}
        onDoubleClick={resetOffset}
      >
        {/* 双击 = 回默认最佳路线（唯一显式入口，Issue #119 问题 2）：hover 提示 */}
        <title>双击恢复默认路线</title>
      </path>
      {showGrips && (
        <>
          {corners !== null
            ? [
                ...route.dragSegments.map((segment: RouteSegment, index: number) => {
                  const pair = route.cornerPairs?.[index];
                  if (!pair) return null;
                  const mid = gripAnchor(segment, route.labelPoint);
                  const horizontal = segmentIsHorizontal(segment);
                  const width = horizontal ? GRIP_LENGTH : GRIP_THICKNESS;
                  const height = horizontal ? GRIP_THICKNESS : GRIP_LENGTH;
                  return (
                    <rect
                      key={`c${index}`}
                      className={styles.edgeGrip}
                      style={{ cursor: horizontal ? "ns-resize" : "ew-resize" }}
                      x={mid.x - width / 2}
                      y={mid.y - height / 2}
                      width={width}
                      height={height}
                      rx={GRIP_THICKNESS / 2}
                      onPointerDown={(e) => beginCornerPairDrag(e, pair)}
                      onDoubleClick={resetOffset}
                    />
                  );
                }),
                // 端腿手柄（Issue #177）：端腿与折点对段同为可交互段——同款手柄，
                // 按下 = 在按下位置插点转段级拖拽（折弯语义，见 beginLegDrag）
                ...(route.legs ?? []).map((leg) => {
                  const mid = gripAnchor(leg.segment, route.labelPoint);
                  const horizontal = segmentIsHorizontal(leg.segment);
                  const width = horizontal ? GRIP_LENGTH : GRIP_THICKNESS;
                  const height = horizontal ? GRIP_THICKNESS : GRIP_LENGTH;
                  return (
                    <rect
                      key={`leg-${leg.side}`}
                      className={styles.edgeGrip}
                      style={{ cursor: horizontal ? "ns-resize" : "ew-resize" }}
                      x={mid.x - width / 2}
                      y={mid.y - height / 2}
                      width={width}
                      height={height}
                      rx={GRIP_THICKNESS / 2}
                      onPointerDown={(e) => beginLegDrag(e, leg.side)}
                      onDoubleClick={resetOffset}
                    />
                  );
                }),
              ]
            : route.dragSegments.map((segment: RouteSegment, index: number) => {
                const mid = gripAnchor(segment, route.labelPoint);
                const horizontal = segmentIsHorizontal(segment);
                const width = horizontal ? GRIP_LENGTH : GRIP_THICKNESS;
                const height = horizontal ? GRIP_THICKNESS : GRIP_LENGTH;
                return (
                  <rect
                    key={index}
                    className={styles.edgeGrip}
                    style={{ cursor: gripCursor(segment) }}
                    x={mid.x - width / 2}
                    y={mid.y - height / 2}
                    width={width}
                    height={height}
                    rx={GRIP_THICKNESS / 2}
                    onPointerDown={(e) => beginCanonicalDrag(e, index)}
                    onDoubleClick={resetOffset}
                  />
                );
              })}
        </>
      )}
      {/* 端点圆：选中连线或端点节点拖动中显示（Issue #145 状态 4——拖动节点时
          连线端点圆保持显示）；抓取后拖动 = 换到锚点节点的其他边连接点 */}
      {showEndpointDots && (
        <>
          <circle className={styles.edgeGripEndpoint} cx={sourceAnchor.x} cy={sourceAnchor.y} r={GRIP_ENDPOINT_RADIUS} onPointerDown={(e) => beginEndpointDrag(e, "source")} />
          <circle className={styles.edgeGripEndpoint} cx={targetAnchor.x} cy={targetAnchor.y} r={GRIP_ENDPOINT_RADIUS} onPointerDown={(e) => beginEndpointDrag(e, "target")} />
        </>
      )}
    </>
  );
}

export const TemplateEdge = memo(TemplateEdgeBase);

export const CANVAS_EDGE_TYPES = {
  template: TemplateEdge,
};

// 终态节点显式尺寸（TERMINAL_SIZES）在 canvasModel：锚点计算（borderAnchor /
// alignWaypointEndCorners）与编辑器对齐吸附都要用，和 STEP_NODE_* 放在一起。
// MiniMap 按 node.width/height 画块，盒宽 = 药丸自然宽度后小地图块同步收缩。

/** 画布配色（SVG 属性不吃 CSS 变量，取计算后的皮肤值，皮肤切换重建）。 */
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
  /** 选中线 id 集合（#143 段落级选中：多目标段 = 全部线高亮）。 */
  selectedEdgeIds?: Set<string>;
  /** 拖拽提交（松手一次性写回画布记录）。 */
  onOffsetCommit?: (edgeId: string, offset: number) => void;
  /** 双击复位归零。 */
  onOffsetReset?: (edgeId: string) => void;
  /** 端点换边提交（松手一次性写回画布记录的连接点 id）。 */
  onEndpointChange?: (edgeId: string, which: "source" | "target", handleId: string) => void;
  /** 线体 / 线段手柄按下：编辑器接管拖拽生命周期（重挂安全的预览通道）。 */
  onTrunkDragStart?: (edgeId: string, startClient: Pt, perp: Vec, startOffset: number) => void;
  /** 段级拖拽按下（Issue #116）：折点对沿段法向 1:1 平移 + 磁吸合并。 */
  onSegmentDragStart?: (edgeId: string, corners: Pt[], pair: [number, number], normal: Vec, startClient: Pt, snapTargets: number[]) => void;
  /** 端点手柄按下：编辑器接管端点拖拽生命周期。 */
  onEndpointDragStart?: (edgeId: string, which: "source" | "target", startClient: Pt) => void;
  /** 拖拽预览：线端 / 主干偏移 / 段级折点跟随指针（流坐标）。 */
  edgeDragPreview?: { edgeId: string; offset?: number; waypoints?: Pt[]; endpoint?: { which: "source" | "target"; handleId: string; pos: Pt; normal: Vec } } | null;
  /** 选中连线集合（选中态显式受控，权威在编辑器状态）。 */
  selectedEdgeId?: string | null;
  /** 正在被拖动的节点 id：该节点相连的连线端点圆保持显示（Issue #145 状态 4）。 */
  draggingNodeId?: string | null;
}

/**
 * 构建 React Flow 节点（查表渲染）：位置全部来自画布记录；选中态显式受控
 * （权威 = 编辑器的 selectedStep 状态，渲染时写入节点 selected 字段，React Flow
 * 内部标志不再漂移——点空白画布选中残留的治理）。终态节点显式存在：画布
 * nodes 键决定显示与否（ADD STEP 添加 / Delete 删除），可选中、可删除。
 * previous = 上一帧结果：位置、选中与步骤内容都没变的节点复用同一对象引用，
 * React Flow 的 store 同步（edgeLookup / nodeLookup 按 id 重建）对未变节点
 * 不产生新引用，未受影响的组件整帧跳过重渲染（拖拽全屏重绘治理，Issue #95）。
 */
/** 连接点抓取回调（编辑器注入节点数据）：按下边框连接点时定位被拖的线端。 */
export interface ConnectionPointInteraction {
  /** 端点拖拽预览：线端跟随指针（流坐标）+ 候选边 + 预演落点边（Issue #142）。 */
  edgeDragPreview: { edgeId: string; endpoint?: { which: "source" | "target"; handleId: string; pos: Pt; normal: Vec; pendingSide?: "left" | "right" | "top" | "bottom" | null } } | null;
  /** 端点拖拽进行中的锚点节点 id：该节点候选连接点常显（Issue #119 问题 1）。 */
  endpointDragAnchorNodeId?: string | null;
  /** 正在被拖动的节点 id：四边连接点全显、意图点隐藏（Issue #145 状态 4）。 */
  draggingNodeId?: string | null;
  /** 选中连线的两端（Issue #145 状态 3）：只有这两端显示边框连接点。 */
  lineEnds?: {
    fromNodeId: string;
    fromSide: "left" | "right" | "top" | "bottom";
    toNodeId: string;
    toSide: "left" | "right" | "top" | "bottom";
  } | null;
  /** 按下连接点：按优先级抓取线端（选中线 > 最后连上的线）。 */
  onConnectionPointGrab: (nodeId: string, side: "left" | "right" | "top" | "bottom") => void;
}

export function buildCanvasNodes(
  draft: TemplateDraft,
  canvas: CanvasDraft,
  selectedStep: string | null = null,
  selectedTerminal: string | null = null,
  previous: Node[] = [],
  interaction?: ConnectionPointInteraction,
): Node[] {
  const prevById = new Map(previous.map((node) => [node.id, node]));
  // 端点拖拽中按释放判定预演的落点边（Issue #142）：只对锚点节点生效
  const pendingSideOf = (nodeId: string): "left" | "right" | "top" | "bottom" | null =>
    interaction?.endpointDragAnchorNodeId === nodeId ? interaction?.edgeDragPreview?.endpoint?.pendingSide ?? null : null;
  // 选中连线的两端（Issue #145 状态 3）：节点承载哪一端的哪条边
  const lineEndSideOf = (nodeId: string, which: "source" | "target"): "left" | "right" | "top" | "bottom" | null => {
    const ends = interaction?.lineEnds;
    if (!ends) return null;
    if (which === "source" && ends.fromNodeId === nodeId) return ends.fromSide;
    if (which === "target" && ends.toNodeId === nodeId) return ends.toSide;
    return null;
  };
  const sameStepNode = (next: Node, prev: Node | undefined): Node => {
    if (!prev) return next;
    const nextData = next.data as StepNodeData;
    const prevData = prev.data as StepNodeData;
    return prev.selected === next.selected &&
      prev.position.x === next.position.x &&
      prev.position.y === next.position.y &&
      prevData.step === nextData.step &&
      prevData.entry === nextData.entry &&
      prevData.endpointDragActive === nextData.endpointDragActive &&
      prevData.endpointDragPendingSide === nextData.endpointDragPendingSide &&
      prevData.nodeDragActive === nextData.nodeDragActive &&
      prevData.lineEndSourceSide === nextData.lineEndSourceSide &&
      prevData.lineEndTargetSide === nextData.lineEndTargetSide
      ? prev
      : next;
  };
  const sameTerminalNode = (next: Node, prev: Node | undefined): Node => {
    if (!prev) return next;
    const nextData = next.data as TerminalNodeData;
    const prevData = prev.data as TerminalNodeData;
    return prev.selected === next.selected &&
      prev.position.x === next.position.x &&
      prev.position.y === next.position.y &&
      prevData.endpointDragActive === nextData.endpointDragActive &&
      prevData.endpointDragPendingSide === nextData.endpointDragPendingSide &&
      prevData.nodeDragActive === nextData.nodeDragActive &&
      prevData.lineEndSourceSide === nextData.lineEndSourceSide &&
      prevData.lineEndTargetSide === nextData.lineEndTargetSide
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
        // 携带实测尺寸（恒定常量，与 DOM 一致）：React Flow 同步节点时凭它保留
        // 既有连接点测量（parseHandles），不重测就不出现连线卸载空帧（Issue #98）
        measured: { width: STEP_NODE_WIDTH, height: STEP_NODE_HEIGHT },
        selected: step.id === selectedStep,
        data: {
          step,
          entry: step.id === draft.entry,
          endpointDragActive: interaction?.endpointDragAnchorNodeId === step.id,
          endpointDragPendingSide: pendingSideOf(step.id),
          nodeDragActive: interaction?.draggingNodeId === step.id,
          lineEndSourceSide: lineEndSideOf(step.id, "source"),
          lineEndTargetSide: lineEndSideOf(step.id, "target"),
          connectionPoints: buildConnectionPoints(draft, canvas, step.id),
          onConnectionPointGrab: interaction?.onConnectionPointGrab,
        },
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
          measured: { width: TERMINAL_SIZES[END_NODE_ID].width, height: TERMINAL_SIZES[END_NODE_ID].height },
          selected: selectedTerminal === END_NODE_ID,
          data: {
            kind: "end",
            endpointDragActive: interaction?.endpointDragAnchorNodeId === END_NODE_ID,
            endpointDragPendingSide: pendingSideOf(END_NODE_ID),
            nodeDragActive: interaction?.draggingNodeId === END_NODE_ID,
            lineEndSourceSide: lineEndSideOf(END_NODE_ID, "source"),
            lineEndTargetSide: lineEndSideOf(END_NODE_ID, "target"),
            connectionPoints: buildConnectionPoints(draft, canvas, END_NODE_ID),
            onConnectionPointGrab: interaction?.onConnectionPointGrab,
          },
          deletable: true,
          selectable: true,
        },
        prevById.get(END_NODE_ID),
      ),
    );
  }
  return nodes;
}

/**
 * 构建 React Flow 连线（查表渲染）：一条转移按目标拆边（多目标 = 多条边共用
 * 转移 id）。连接点对与主干偏移全部来自画布记录（键 = 「源->目标#平行序号」），
 * offset 缺省 0 = 默认最佳路线；路线几何（五段结构 / 共线合并 / 圆角）由
 * TemplateEdge 按 React Flow 实时锚点现算——节点拖动时连线跟随不重挂
 * （Issue #98）。终点节点不在画布上时其连线不渲染。
 * previous = 上一帧结果：连接点、偏移与选中态都没变的连线复用同一对象引用。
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
    const same =
      prev.source === next.source &&
      prev.target === next.target &&
      prev.sourceHandle === next.sourceHandle &&
      prev.targetHandle === next.targetHandle &&
      prev.selected === next.selected &&
      prev.label === next.label &&
      prev.style?.stroke === next.style?.stroke &&
      // markerEnd 每次构建都是新对象，按颜色比较（皮肤切换换色时才换引用）
      (prev.markerEnd as { color?: string })?.color === (next.markerEnd as { color?: string })?.color &&
      prevData !== undefined &&
      prevData.offset === nextData.offset &&
      // 端点节点拖动态变化必须换边对象（线端圆随拖动显示/隐藏，Issue #145）
      prevData.anchorDragActive === nextData.anchorDragActive &&
      // 拖拽预览按引用比较：被拖边每帧换新对象，预览帧才能进重渲染（拖动
      // 实时重绘的前提，Issue #111）；未被拖的边两帧都是 null，引用保持稳定
      prevData.dragPreview === nextData.dragPreview &&
      // 拖拽启动回调参与比较：回调引用变化必须落到连线 data，否则组件拿到
      // 旧回调（同类「中间断一环」问题就出在漏比较上，Issue #111）
      prevData.onOffsetCommit === nextData.onOffsetCommit &&
      prevData.onOffsetReset === nextData.onOffsetReset &&
      prevData.onEndpointChange === nextData.onEndpointChange &&
      prevData.onTrunkDragStart === nextData.onTrunkDragStart &&
      prevData.onSegmentDragStart === nextData.onSegmentDragStart &&
      prevData.onEndpointDragStart === nextData.onEndpointDragStart &&
      // 段级折点按引用比较（画布记录对象复用时引用稳定；拖拽预览走上面的
      // dragPreview 通道，Issue #116）
      prevData.waypoints === nextData.waypoints;
    return same ? prev : next;
  };
  const targetsOf = (branch: BranchDraft): string[] => {
    if (branch.to.kind === "end") return [END_NODE_ID];
    return branch.to.ids;
  };
  const pairs: Array<{ branch: BranchDraft; from: string; target: string }> = [];
  for (const step of draft.steps) {
    for (const branch of step.routing) {
      for (const target of targetsOf(branch)) pairs.push({ branch, from: step.id, target });
    }
  }
  const pairIndex = new Map<string, number>();
  const pairKey = (source: string, target: string) => `${source}->${target}`;
  for (const pair of pairs) {
    const { branch, from, target } = pair;
    // 节点不在画布上（终态节点被显式删除、分支保留）：连线不渲染
    if (!Object.prototype.hasOwnProperty.call(canvas.nodes, from)) continue;
    if (!Object.prototype.hasOwnProperty.call(canvas.nodes, target)) continue;
    const key = pairKey(from, target);
    const index = pairIndex.get(key) ?? 0;
    pairIndex.set(key, index + 1);
    const specKey = edgeKey(from, target, index);
    const id = edgeId(branch, target);
    const spec: CanvasEdgeSpec = canvas.edges[specKey] ?? deriveEdgeSpec(canvas.nodes, from, target);
    const next: Edge = {
      id,
      source: from,
      target,
      type: "template",
      sourceHandle: spec.sourceHandle,
      targetHandle: spec.targetHandle,
      selected: interaction?.selectedEdgeIds?.has(id) ?? false,
      data: {
        offset: spec.offset,
        waypoints: spec.waypoints ?? null,
        anchorDragActive: interaction?.draggingNodeId === from || interaction?.draggingNodeId === target,
        dragPreview: interaction?.edgeDragPreview?.edgeId === id
          ? interaction.edgeDragPreview
          : null,
        onOffsetCommit: interaction?.onOffsetCommit,
        onOffsetReset: interaction?.onOffsetReset,
        onEndpointChange: interaction?.onEndpointChange,
        // 拖拽启动回调（线体 / 线段手柄 / 端点手柄按下的统一入口）：组件从
        // data 解构这些回调（TemplateEdgeBase），漏写即按下静默无效——
        // Issue #111 的回归根因（a9a1c836 重构漏接）
        onTrunkDragStart: interaction?.onTrunkDragStart,
        onSegmentDragStart: interaction?.onSegmentDragStart,
        onEndpointDragStart: interaction?.onEndpointDragStart,
      },
      label: branchEdgeLabel(branch),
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

/** 边 id：分支本地 id + 目标（同一条多目标分支拆出的边各自可删）。 */
export function edgeId(branch: BranchDraft, target: string): string {
  return `${branch.id}::${target}`;
}

/** 从边 id 反解分支 id 与目标（删除单边时用）。 */
export function parseEdgeId(id: string): { branchId: string; target: string } | null {
  const sep = id.indexOf("::");
  if (sep < 0) return null;
  return { branchId: id.slice(0, sep), target: id.slice(sep + 2) };
}

/** 由分支与目标算画布连线键（编辑器写入连线形态记录时用）。 */
export function specKeyForBranch(draft: TemplateDraft, branchId: string, target: string): string | null {
  let found: { from: string } | null = null;
  const targetsOf = (branch: BranchDraft): string[] => {
    if (branch.to.kind === "end") return [END_NODE_ID];
    return branch.to.ids;
  };
  outer: for (const step of draft.steps) {
    for (const branch of step.routing) {
      if (branch.id === branchId) {
        found = { from: step.id };
        break outer;
      }
    }
  }
  if (!found) return null;
  let ordinal = 0;
  for (const step of draft.steps) {
    if (step.id !== found.from) continue;
    for (const branch of step.routing) {
      if (branch.id === branchId) return edgeKey(found.from, target, ordinal);
      if (targetsOf(branch).includes(target)) ordinal += 1;
    }
  }
  return null;
}
