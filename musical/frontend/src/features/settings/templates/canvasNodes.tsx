import { memo, useCallback, useRef, useState } from "react";
import { BaseEdge, Handle, MarkerType, Position, useInternalNode, useReactFlow, type Edge, type EdgeProps, type Node, type NodeProps } from "@xyflow/react";

import type { CanvasDraft, CanvasEdgeSpec } from "./canvasModel";
import { deriveEdgeSpec, edgeKey, STEP_NODE_HEIGHT, STEP_NODE_WIDTH } from "./canvasModel";
import {
  buildRoute,
  clampOffset,
  outwardNormal,
  roundedPath,
  segmentIsHorizontal,
  segmentMidpoint,
  type Pt,
  type RouteSegment,
  type Vec,
} from "./edgeGeometry";

import type { StepDraft, TemplateDraft, ToSpec, TransitionDraft } from "./model";
import { END_NODE_ID, FAILED_NODE_ID, transitionEdgeLabel } from "./model";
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
  /** 连接点抓取信息（每条连到该节点的边端）+ 抓取回调（编辑器注入）。 */
  connectionPoints?: Array<{ side: "left" | "right" | "top" | "bottom"; edgeId: string; which: "source" | "target"; handleId: string }>;
  onConnectionPointGrab?: (nodeId: string, side: "left" | "right" | "top" | "bottom") => void;
}

const STEP_DEFAULT_POSITION = { x: 56, y: 56 };
const FAILED_DEFAULT_POSITION = { x: 56, y: 172 };


/** 边框连接点（节点边上中间区域的小圆点）：hover 节点时显示；按下抓取
 *  连在此处的线端（优先级在编辑器侧：选中线 > 最后连上的线），拖动换边。 */
function ConnectionPointDots({ nodeId, points, onGrab }: { nodeId: string; points: NonNullable<StepNodeData["connectionPoints"]>; onGrab?: (nodeId: string, side: "left" | "right" | "top" | "bottom") => void }) {
  if (points.length === 0) return null;
  const sides = ["left", "right", "top", "bottom"] as const;
  return (
    <>
      {sides.map((side) => {
        const point = points.find((p) => p.side === side);
        if (!point) return null;
        return (
          <div
            key={side}
            className={styles.connectionPoint}
            data-side={side}
            onPointerDown={(event) => {
              if (event.button !== 0) return;
              event.stopPropagation(); // 不冒泡给节点拖拽 / 画布平移
              onGrab?.(nodeId, side);
            }}
          />
        );
      })}
    </>
  );
}

function StepNodeWrapBase({ id, data, selected }: NodeProps<Node<StepNodeData>>) {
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
      {/* 连接点（2026-11-09 折线五段模型改版）：四边中心、悬浮在边框外 14px
         （CSS 覆盖 RF 定位，中心在边框外 14px），hover / 选中节点时浮现。
         步骤节点：出口连接点（out-*）是可见的拖线入口；入口连接点（in-*）隐藏、
         只做落点吸附（React Flow 按 connectionRadius 就近吸附，不参与指针命中，
         边框区域的点击留给选线 / 选节点，Issue #100）。连线锚点不取连接点
         DOM 测量位（在悬浮间隙），由 TemplateEdge 按节点矩形直接计算。 */}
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
      <Handle id="out-left" type="source" position={Position.Left} className={`${styles.handle} ${styles.handleFloatLeft}`} />
      <Handle id="out-right" type="source" position={Position.Right} className={`${styles.handle} ${styles.handleFloatRight}`} />
      <Handle id="out-top" type="source" position={Position.Top} className={`${styles.handle} ${styles.handleFloatTop}`} />
      <Handle id="out-bottom" type="source" position={Position.Bottom} className={`${styles.handle} ${styles.handleFloatBottom}`} />
      <ConnectionPointDots nodeId={id} points={data.connectionPoints ?? []} onGrab={data.onConnectionPointGrab} />
    </div>
  );
}

/** 引用稳定化（拖动一帧只重渲染被拖节点）：data 不变时跳过重渲染。 */
export const StepNodeWrap = memo(StepNodeWrapBase);

export interface TerminalNodeData extends Record<string, unknown> {
  kind: "end" | "failed";
  connectionPoints?: Array<{ side: "left" | "right" | "top" | "bottom"; edgeId: string; which: "source" | "target"; handleId: string }>;
  onConnectionPointGrab?: (nodeId: string, side: "left" | "right" | "top" | "bottom") => void;
}

/** 终态节点：✓ END（成功收尾，to null）/ ✕ FAILED（失败终止，to failed）。
 *  胶囊形（大圆角）四边中心全部为入口（只进不出）。入口连接点悬浮在边框外
 *  （与步骤节点的拖线入口同一视觉），落线就近吸附。 */
function TerminalNodeBase({ id, data, selected }: NodeProps<Node<TerminalNodeData>>) {
  return (
    <div className={styles.wrap} data-selected={selected || undefined}>
      <ConnectionPointDots nodeId={id} points={data.connectionPoints ?? []} onGrab={data.onConnectionPointGrab} />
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

/** 自定义边 data：主干偏移 + 拖拽 / 复位回调（编辑器注入）。 */
interface TemplateEdgeData extends Record<string, unknown> {
  /** 主干偏移 t（默认 0 = 默认最佳路线）。 */
  offset: number;
  /** 拖拽提交：松手一次性写回画布记录（拖拽过程只走本组件本地状态）。 */
  onOffsetCommit?: (edgeId: string, offset: number) => void;
  /** 双击复位归零（回默认最佳路线）。 */
  onOffsetReset?: (edgeId: string) => void;
  /** 端点换边提交：拖动端点手柄松手时调用（which = 被拖的端）。 */
  onEndpointChange?: (edgeId: string, which: "source" | "target", handleId: string) => void;
}

const CURSOR_GRAB = { cursor: "grab" } as const;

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

/** 连接点 id → 所在边。 */
function sideOf(handleId: string): "left" | "right" | "top" | "bottom" {
  if (handleId.endsWith("left")) return "left";
  if (handleId.endsWith("right")) return "right";
  if (handleId.endsWith("top")) return "top";
  return "bottom";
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
  const pairs: Array<{ transition: TransitionDraft; target: string }> = [];
  const targetsOf = (to: ToSpec): string[] => {
    if (to.kind === "end") return [END_NODE_ID];
    if (to.kind === "failed") return [FAILED_NODE_ID];
    return to.ids;
  };
  for (const transition of draft.transitions) {
    for (const target of targetsOf(transition.to)) pairs.push({ transition, target });
  }
  const pairCount = new Map<string, number>();
  const pairIndex = new Map<string, number>();
  const pairKey = (source: string, target: string) => `${source}->${target}`;
  for (const pair of pairs) pairCount.set(pairKey(pair.transition.from, pair.target), (pairCount.get(pairKey(pair.transition.from, pair.target)) ?? 0) + 1);
  for (const pair of pairs) {
    if (!Object.prototype.hasOwnProperty.call(canvas.nodes, pair.transition.from)) continue;
    if (!Object.prototype.hasOwnProperty.call(canvas.nodes, pair.target)) continue;
    const index = pairIndex.get(pairKey(pair.transition.from, pair.target)) ?? 0;
    pairIndex.set(pairKey(pair.transition.from, pair.target), index + 1);
    const specKey = edgeKey(pair.transition.from, pair.target, index);
    const spec = canvas.edges[specKey];
    if (!spec) continue;
    if (pair.transition.from === nodeId) {
      const side = sideOf(spec.sourceHandle);
      points.push({ side, edgeId: edgeId(pair.transition, pair.target), which: "source", handleId: spec.sourceHandle });
    }
    if (pair.target === nodeId) {
      const side = sideOf(spec.targetHandle);
      points.push({ side, edgeId: edgeId(pair.transition, pair.target), which: "target", handleId: spec.targetHandle });
    }
  }
  void interaction;
  return points;
}

/** 连接点 id → 所在边（已有 sideOf 的别名语义）。 */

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
  const reactFlow = useReactFlow();
  const sourceNode = useInternalNode(source);
  const targetNode = useInternalNode(target);
  /** 拖拽中的本地偏移（不写父级状态；松手经 onOffsetCommit 一次性提交）。 */
  const [dragOffset, setDragOffset] = useState<number | null>(null);
  const dragOffsetRef = useRef<number | null>(null);
  /** 端点拖拽中的本地覆盖（handleId）：松手经 onEndpointChange 一次性提交。 */
  const [endpointOverride, setEndpointOverride] = useState<{ which: "source" | "target"; handleId: string } | null>(null);
  const endpointRef = useRef<{ x: number; y: number; which: "source" | "target"; startHandleId: string } | null>(null);
  const endpointOverrideRef = useRef<{ which: "source" | "target"; handleId: string } | null>(null);
  const dragRef = useRef<{ x: number; y: number; startOffset: number; perp: Vec } | null>(null);
  const edgeData = (data ?? {}) as TemplateEdgeData;
  const { onOffsetCommit, onOffsetReset, onEndpointChange } = edgeData;
  const effSourceHandle = endpointOverride?.which === "source" ? endpointOverride.handleId : (sourceHandleId ?? "");
  const effTargetHandle = endpointOverride?.which === "target" ? endpointOverride.handleId : (targetHandleId ?? "");
  const sourceNormal = outwardNormal(effSourceHandle);
  const targetNormal = outwardNormal(effTargetHandle);
  const sourceAnchor: Pt = borderAnchor(sourceNode, sideOf(effSourceHandle));
  const targetAnchor: Pt = borderAnchor(targetNode, sideOf(effTargetHandle));
  const offset = dragOffset ?? edgeData.offset ?? 0;
  const route = buildRoute({ source: sourceAnchor, sourceNormal, target: targetAnchor, targetNormal, offset });
  const path = roundedPath(route.points);

  // 端点拖拽：按住端点手柄，指针位移的主轴方向决定候选边（实时预览路线）；
  // 松手经 onEndpointChange 一次性写回画布记录（拖拽过程只走本地状态）。
  const beginEndpointDrag = useCallback(
    (event: React.PointerEvent, which: "source" | "target") => {
      if (event.button !== 0) return;
      event.stopPropagation();
      const zoom = reactFlow.getViewport().zoom || 1;
      const startHandleId = which === "source" ? effSourceHandle : effTargetHandle;
      endpointRef.current = { x: event.clientX, y: event.clientY, which, startHandleId };
      const move = (moveEvent: PointerEvent) => {
        const start = endpointRef.current;
        if (!start) return;
        const px = (moveEvent.clientX - start.x) / zoom;
        const py = (moveEvent.clientY - start.y) / zoom;
        // 候选边 = 指针相对拖拽起点的位移主轴方向（DOM 坐标系 y 向下）；
        // handleId 用真实连接点命名：源端 out-*、目标端 in-*
        const side = Math.abs(px) >= Math.abs(py) ? (px >= 0 ? "right" : "left") : (py >= 0 ? "bottom" : "top");
        const handleId = `${which === "source" ? "out" : "in"}-${side}`;
        endpointOverrideRef.current = { which, handleId };
        setEndpointOverride({ which, handleId });
      };
      const up = () => {
        const final = endpointOverrideRef.current;
        endpointRef.current = null;
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
        // 本地覆盖保留（与已提交值一致，避免闪回旧值）；下次拖拽覆盖
        if (final) onEndpointChange?.(id, final.which, final.handleId);
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
    },
    [effSourceHandle, effTargetHandle, id, onEndpointChange, reactFlow],
  );

  // 线体 / 手柄拖拽：任意可拖段上的位移都投影到主干法线轴，实时改本地偏移
  // （路径本组件现算，父级不重渲染）；松手经 onOffsetCommit 一次写回画布记录。
  const beginDrag = useCallback(
    (event: React.PointerEvent) => {
      if (event.button !== 0) return;
      event.stopPropagation(); // 不冒泡给 React Flow 的连线点击 / 平移逻辑
      // 注意不要 preventDefault：它会抑制 pointerdown 之后的兼容鼠标事件序列，
      // click / dblclick 不再合成，双击复位就失效了
      const zoom = reactFlow.getViewport().zoom || 1;
      const perp: Vec = { x: -route.trunkAxis.y, y: route.trunkAxis.x };
      dragRef.current = { x: event.clientX, y: event.clientY, startOffset: offset, perp };
      const move = (moveEvent: PointerEvent) => {
        const start = dragRef.current;
        if (!start) return;
        const dx = (moveEvent.clientX - start.x) / zoom;
        const dy = (moveEvent.clientY - start.y) / zoom;
        const next = clampOffset(start.startOffset + dx * start.perp.x + dy * start.perp.y);
        dragOffsetRef.current = next;
        setDragOffset(next);
      };
      const up = () => {
        const committed = dragOffsetRef.current;
        dragRef.current = null;
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
        if (committed !== null) onOffsetCommit?.(id, committed);
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
    },
    [id, offset, onOffsetCommit, reactFlow, route.trunkAxis],
  );

  const resetOffset = useCallback(() => {
    dragOffsetRef.current = null;
    setDragOffset(null);
    onOffsetReset?.(id);
  }, [id, onOffsetReset]);

  // 拖拽手柄：选中连线后出现（交互口径：先选中，后拖拽；选中线抬升到节点
  // 层之上，手柄必然可点）。hover 态不再显示——未选中的连线层低于节点层，
  // 手柄会被节点 / 徽章遮挡，点不中的问题源于此。
  const showGrips = selected;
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
      {/* 线体命中区：透明宽路径叠在可见路径上（拖拽主干 / 双击复位 / hover 显手柄） */}
      <path
        d={path}
        fill="none"
        stroke="transparent"
        strokeWidth={16}
        style={CURSOR_GRAB}
        onPointerDown={beginDrag}
        onDoubleClick={resetOffset}
      />
      {showGrips && (
        <>
          {route.dragSegments.map((segment: RouteSegment, index: number) => {
            const mid = segmentMidpoint(segment);
            const horizontal = segmentIsHorizontal(segment);
            const width = horizontal ? GRIP_LENGTH : GRIP_THICKNESS;
            const height = horizontal ? GRIP_THICKNESS : GRIP_LENGTH;
            return (
              <rect
                key={index}
                className={styles.edgeGrip}
                x={mid.x - width / 2}
                y={mid.y - height / 2}
                width={width}
                height={height}
                rx={GRIP_THICKNESS / 2}
                onPointerDown={beginDrag}
                onDoubleClick={resetOffset}
              />
            );
          })}
          {/* 端点手柄：抓取后拖动 = 换到锚点节点的其他边连接点 */}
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

/** 终态节点的显式尺寸（MiniMap 按 node.width/height 画块）。 */
const TERMINAL_SIZES: Record<string, { width: number; height: number }> = {
  [END_NODE_ID]: { width: 110, height: 36 },
  [FAILED_NODE_ID]: { width: 120, height: 36 },
};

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
  /** 拖拽提交（松手一次性写回画布记录）。 */
  onOffsetCommit?: (edgeId: string, offset: number) => void;
  /** 双击复位归零。 */
  onOffsetReset?: (edgeId: string) => void;
  /** 端点换边提交（松手一次性写回画布记录的连接点 id）。 */
  onEndpointChange?: (edgeId: string, which: "source" | "target", handleId: string) => void;
  /** 端点拖拽预览：被拖边端用候选 handleId 覆盖渲染（仅影响本帧）。 */
  endpointOverride?: EndpointOverride | null;
  /** 选中连线集合（选中态显式受控，权威在编辑器状态）。 */
  selectedEdgeId?: string | null;
}

/** 端点拖拽预览（编辑器级状态）：被拖边端用候选 handleId 覆盖渲染。 */
export interface EndpointOverride {
  edgeId: string;
  which: "source" | "target";
  handleId: string;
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
  /** 拖拽中的端点（该边端用候选 handleId 实时渲染）。 */
  draggingEndpoint: { edgeId: string; which: "source" | "target"; handleId: string } | null;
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
        // 携带实测尺寸（恒定常量，与 DOM 一致）：React Flow 同步节点时凭它保留
        // 既有连接点测量（parseHandles），不重测就不出现连线卸载空帧（Issue #98）
        measured: { width: STEP_NODE_WIDTH, height: STEP_NODE_HEIGHT },
        selected: step.id === selectedStep,
        data: { step, entry: step.id === draft.entry, connectionPoints: buildConnectionPoints(draft, canvas, step.id), onConnectionPointGrab: interaction?.onConnectionPointGrab },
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
          data: { kind: "end", connectionPoints: buildConnectionPoints(draft, canvas, END_NODE_ID), onConnectionPointGrab: interaction?.onConnectionPointGrab },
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
          measured: { width: TERMINAL_SIZES[FAILED_NODE_ID].width, height: TERMINAL_SIZES[FAILED_NODE_ID].height },
          selected: selectedTerminal === FAILED_NODE_ID,
  data: { kind: "failed", connectionPoints: buildConnectionPoints(draft, canvas, FAILED_NODE_ID), onConnectionPointGrab: interaction?.onConnectionPointGrab },
          deletable: true,
          selectable: true,
        },
        prevById.get(FAILED_NODE_ID),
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
  endpointOverride?: { edgeId: string; which: "source" | "target"; handleId: string } | null,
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
      prevData.onOffsetCommit === nextData.onOffsetCommit &&
      prevData.onOffsetReset === nextData.onOffsetReset &&
      prevData.onEndpointChange === nextData.onEndpointChange;
    return same ? prev : next;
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
  const pairIndex = new Map<string, number>();
  const pairKey = (source: string, target: string) => `${source}->${target}`;
  for (const pair of pairs) {
    const { transition, target } = pair;
    // 节点不在画布上（终态节点被显式删除、转移规则保留）：连线不渲染
    if (!Object.prototype.hasOwnProperty.call(canvas.nodes, transition.from)) continue;
    if (!Object.prototype.hasOwnProperty.call(canvas.nodes, target)) continue;
    const key = pairKey(transition.from, target);
    const index = pairIndex.get(key) ?? 0;
    pairIndex.set(key, index + 1);
    const specKey = edgeKey(transition.from, target, index);
    const id = edgeId(transition, target);
    const override = endpointOverride?.edgeId === id ? endpointOverride : null;
    const specRaw: CanvasEdgeSpec = canvas.edges[specKey] ?? deriveEdgeSpec(canvas.nodes, transition.from, target);
    // 端点拖拽预览：被拖的边端用候选 handleId 覆盖（仅影响本帧渲染）
    const spec: CanvasEdgeSpec = override
      ? { ...specRaw, [override.which === "source" ? "sourceHandle" : "targetHandle"]: override.handleId }
      : specRaw;
    const next: Edge = {
      id,
      source: transition.from,
      target,
      type: "template",
      sourceHandle: spec.sourceHandle,
      targetHandle: spec.targetHandle,
      selected: interaction?.selectedEdgeId === id,
      data: {
        offset: spec.offset,
        onOffsetCommit: interaction?.onOffsetCommit,
        onOffsetReset: interaction?.onOffsetReset,
        onEndpointChange: interaction?.onEndpointChange,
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
