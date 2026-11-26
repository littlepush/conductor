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
  CORNER_RADIUS,
  outwardNormal,
  roundedPath,
  segmentIsHorizontal,
  segmentMidpoint,
  type Pt,
  type RouteSegment,
  type Vec,
} from "./edgeGeometry";
import { collapsedSegmentIndices, nearestSegment, prepareSegmentDrag, segmentsOf, visiblePoints, type SegmentDrag } from "./pointRoute";

import type { BranchDraft, StepDraft, TemplateDraft } from "./model";
import { branchEdgeLabel, AUTO_REPLY_ENTRY, DETECTOR_LOOP_ENTRY, END_NODE_ID, stepTargetLine } from "./model";
import { StepNode } from "./StepNode";
import styles from "./canvasNodes.module.css";










export interface StepNodeData extends Record<string, unknown> {
  step: StepDraft;
  entry: boolean;
  invalid?: boolean;

  endpointDragActive?: boolean;

  endpointDragPendingSide?: "left" | "right" | "top" | "bottom" | null;

  nodeDragActive?: boolean;

  lineEndSourceSide?: "left" | "right" | "top" | "bottom" | null;
  lineEndTargetSide?: "left" | "right" | "top" | "bottom" | null;

  connectionPoints?: Array<{ side: "left" | "right" | "top" | "bottom"; edgeId: string; which: "source" | "target"; handleId: string }>;
  onConnectionPointGrab?: (nodeId: string, side: "left" | "right" | "top" | "bottom") => void;
}

const STEP_DEFAULT_POSITION = { x: 56, y: 56 };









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
            event.stopPropagation();
            if (!attached.has(side)) return;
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
  const isForEach = step.type === "for_each";
  const isAutoReply = step.type === "auto_reply";


  const target = stepTargetLine(step);
  // Badge row (S3.3 final-art convention): first enum entry (routing signal) + remaining
  // outputs; when neither exists, fall back to the in: input badge.
  // detector (v4 #151): the verdict output is the built-in boolean entry loop, badge fixed to loop;
  // auto_reply (Issue #276): badge fixed to the built-in boolean entry auto_reply
  const enumEntry = isDetector || isForEach || isAutoReply ? undefined : step.outputs.find((entry) => entry.format.type === "enum");
  const contract = isDetector ? DETECTOR_LOOP_ENTRY : isForEach ? "has_item" : isAutoReply ? AUTO_REPLY_ENTRY : enumEntry ? enumEntry.name : null;
  const artifact =
    !isDetector && !isForEach && !isAutoReply && step.outputs.length > 0
      ? `${step.outputs.length} output${step.outputs.length > 1 ? "s" : ""}`
      : null;
  const inputs = contract === null && artifact === null ? step.extraInputs : [];


  const connectionPendingSide = useConnection((connection) =>
    connection.inProgress && connection.toHandle?.nodeId === id ? handleSide(connection.toHandle.id ?? "") : null,
  );



  const connectionDragFromOther = useConnection((connection) =>
    connection.inProgress && connection.fromHandle?.nodeId !== id,
  );
  const connectionDragFromSelf = useConnection((connection) =>
    connection.inProgress && connection.fromHandle?.nodeId === id,
  );
  const pendingSide = data.endpointDragPendingSide ?? connectionPendingSide ?? null;
  return (
    <div className={`${styles.wrap} ${data.endpointDragActive ? styles.endpointDragging : ""} ${data.nodeDragActive ? styles.nodeDragging : ""} ${connectionDragFromOther ? styles.intentHidden : ""} ${connectionDragFromSelf ? styles.dragSource : ""}`} data-selected={selected || undefined}>
      {





}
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
        invalid={data.invalid}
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


export const StepNodeWrap = memo(StepNodeWrapBase);

export interface TerminalNodeData extends Record<string, unknown> {
  kind: "end" | "failed";

  endpointDragActive?: boolean;

  endpointDragPendingSide?: "left" | "right" | "top" | "bottom" | null;

  nodeDragActive?: boolean;

  lineEndSourceSide?: "left" | "right" | "top" | "bottom" | null;
  lineEndTargetSide?: "left" | "right" | "top" | "bottom" | null;
  connectionPoints?: Array<{ side: "left" | "right" | "top" | "bottom"; edgeId: string; which: "source" | "target"; handleId: string }>;
  onConnectionPointGrab?: (nodeId: string, side: "left" | "right" | "top" | "bottom") => void;
}




function TerminalNodeBase({ id, data, selected }: NodeProps<Node<TerminalNodeData>>) {
  const connectionPendingSide = useConnection((connection) =>
    connection.inProgress && connection.toHandle?.nodeId === id ? handleSide(connection.toHandle.id ?? "") : null,
  );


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




const GRIP_LENGTH = 14;
const GRIP_THICKNESS = 4;

const GRIP_ENDPOINT_RADIUS = 6;


interface TemplateEdgeData extends Record<string, unknown> {

  offset: number;

  waypoints?: Pt[] | null;

  anchorDragActive?: boolean;

  dragPreview?: {
    points?: Pt[];
    activeSegmentIndex?: number;
    activeHandlePoint?: Pt;
    gripIndices?: number[];
    endpoint?: { which: "source" | "target"; handleId: string; pos: Pt; normal: Vec; pendingSide?: "left" | "right" | "top" | "bottom" | null };
  } | null;
  onPointDragStart?: (edgeId: string, drag: SegmentDrag, startClient: Pt, gripIndices: number[]) => void;

  onEndpointDragStart?: (edgeId: string, which: "source" | "target", startClient: Pt, points: Pt[]) => void;

  onOffsetReset?: (edgeId: string) => void;
}




export function dragCursorFor(trunkAxis: Vec, draggable: boolean): string {
  if (!draggable) return "default";
  return Math.abs(trunkAxis.x) >= Math.abs(trunkAxis.y) ? "ns-resize" : "ew-resize";
}





function gripAnchor(segment: RouteSegment, labelPoint: Pt): Pt {
  const mid = segmentMidpoint(segment);
  if (Math.abs(mid.x - labelPoint.x) < 1 && Math.abs(mid.y - labelPoint.y) < 1) {
    return { x: segment.a.x + (segment.b.x - segment.a.x) * 0.3, y: segment.a.y + (segment.b.y - segment.a.y) * 0.3 };
  }
  return mid;
}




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
  const { onOffsetReset, onEndpointDragStart } = edgeData;

  const preview = data?.dragPreview ?? null;
  const effSourceHandle = preview?.endpoint?.which === "source" ? preview.endpoint.handleId : (sourceHandleId ?? "");
  const effTargetHandle = preview?.endpoint?.which === "target" ? preview.endpoint.handleId : (targetHandleId ?? "");
  const sourceNormal = preview?.endpoint?.which === "source" ? preview.endpoint.normal : outwardNormal(effSourceHandle);
  const targetNormal = preview?.endpoint?.which === "target" ? preview.endpoint.normal : outwardNormal(effTargetHandle);
  const sourceAnchor: Pt = preview?.endpoint?.which === "source" ? preview.endpoint.pos : borderAnchor(sourceNode, handleSide(effSourceHandle));
  const targetAnchor: Pt = preview?.endpoint?.which === "target" ? preview.endpoint.pos : borderAnchor(targetNode, handleSide(effTargetHandle));
  const corners: Pt[] | null = Array.isArray(edgeData.waypoints) ? edgeData.waypoints : null;
  const offset = edgeData.offset ?? 0;


  const pointerNearConnectionPoint = useCallback(
    (clientX: number, clientY: number) => {
      const radius = CONNECTION_YIELD_RADIUS;
      const near = (vx: number, vy: number) => {
        const screen = reactFlow.flowToScreenPosition({ x: vx, y: vy });
        return Math.hypot(clientX - screen.x, clientY - screen.y) <= radius;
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

  const anchorDragActive = edgeData.anchorDragActive ?? false;
  const fullPoints = preview?.points ?? (corners !== null
    ? [sourceAnchor, ...corners, targetAnchor]
    : buildRoute({ source: sourceAnchor, sourceNormal, target: targetAnchor, targetNormal, offset }).points);
  const drawnPoints = visiblePoints(fullPoints);
  const route = buildWaypointRoute(drawnPoints[0], drawnPoints[drawnPoints.length - 1], drawnPoints.slice(1, -1));
  const path = roundedPath(route.points);
  const gripSegments = segmentsOf(fullPoints);
  const baseGripIndices = gripSegments.flatMap((segment, index) =>
    Math.hypot(segment.b.x - segment.a.x, segment.b.y - segment.a.y) >= GRIP_LENGTH + CORNER_RADIUS * 2 ? [index] : [],
  );
  if (baseGripIndices.length === 0 && gripSegments.length > 0) {
    let longest = 0;
    gripSegments.forEach((segment, index) => {
      const length = Math.hypot(segment.b.x - segment.a.x, segment.b.y - segment.a.y);
      const best = gripSegments[longest];
      if (length > Math.hypot(best.b.x - best.a.x, best.b.y - best.a.y)) longest = index;
    });
    baseGripIndices.push(longest);
  }
  const gripIndices = new Set(preview?.gripIndices ?? baseGripIndices);
  if (preview?.activeSegmentIndex !== undefined) gripIndices.add(preview.activeSegmentIndex);
  const collapsedGrips = preview?.points ? collapsedSegmentIndices(fullPoints) : new Set<number>();


  const beginPointDrag = (event: React.PointerEvent, gripIndex?: number) => {
    if (event.button !== 0) return;
    event.stopPropagation();
    const pointer = reactFlow.screenToFlowPosition({ x: event.clientX, y: event.clientY });
    const segmentIndex = gripIndex ?? nearestSegment(fullPoints, pointer);
    const drag = prepareSegmentDrag(fullPoints, segmentIndex, pointer);
    if (!drag) return;
    if (gripIndex !== undefined) {
      const anchor = gripAnchor(gripSegments[gripIndex], route.labelPoint);
      drag.handleAlong = drag.normal === "x" ? anchor.y : anchor.x;
    }
    const mapped = [...gripIndices].map((index) => {
      if (index === segmentIndex) return drag.segmentIndex;
      if (fullPoints.length === 2) return drag.segmentIndex;
      // An anchor-side split inserts two points at index 1 (Issue #215: any grab whose
      // parallel band reaches the source anchor splits there, not only grabbing segment 0),
      // so every grip past index 0 shifts by two.
      return index > 0 && drag.splitAtStart ? index + 2 : index;
    });
    edgeData.onPointDragStart?.(id, drag, { x: event.clientX, y: event.clientY }, [...new Set(mapped)]);
  };

  const beginDrag = (event: React.PointerEvent) => beginPointDrag(event);


  const beginEndpointDrag = (event: React.PointerEvent, which: "source" | "target") => {
      if (event.button !== 0) return;
      event.stopPropagation();
      onEndpointDragStart?.(id, which, { x: event.clientX, y: event.clientY }, fullPoints);
  };

  const resetOffset = useCallback(() => {
    onOffsetReset?.(id);
  }, [id, onOffsetReset]);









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
      {


}
      <path
        d={path}
        fill="none"
        stroke="transparent"
        strokeWidth={16}
        style={{ cursor: "grab" }}
        onPointerDown={(event) => {
          if (pointerNearConnectionPoint(event.clientX, event.clientY)) {
            return;
          }
          beginDrag(event);
        }}
        onDoubleClick={resetOffset}
      >
        {}
        <title>Double-click to restore the default route</title>
      </path>
      {showGrips && (
        <>
          {gripSegments.map((segment, index) => {
            if (!gripIndices.has(index) || (collapsedGrips.has(index) && index !== preview?.activeSegmentIndex)) return null;
            if (segment.a.x === segment.b.x && segment.a.y === segment.b.y) return null;
            const mid = index === preview?.activeSegmentIndex && preview.activeHandlePoint
              ? preview.activeHandlePoint
              : gripAnchor(segment, route.labelPoint);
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
                onPointerDown={(event) => beginPointDrag(event, index)}
                onDoubleClick={resetOffset}
              />
            );
          })}
        </>
      )}
      {
}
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






export interface CanvasEdgeColors {
  edge: string;
  accent: string;
}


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


export function mix(a: string, b: string, ratio: number): string {
  const ca = hexToRgb(a);
  const cb = hexToRgb(b);
  const blended = ca.map((channel, index) => Math.round(channel * (1 - ratio) + cb[index] * ratio));
  return `rgb(${blended[0]}, ${blended[1]}, ${blended[2]})`;
}


export interface EdgeInteraction {

  selectedEdgeIds?: Set<string>;

  onOffsetReset?: (edgeId: string) => void;
  onPointDragStart?: (edgeId: string, drag: SegmentDrag, startClient: Pt, gripIndices: number[]) => void;

  onEndpointDragStart?: (edgeId: string, which: "source" | "target", startClient: Pt, points: Pt[]) => void;

  edgeDragPreview?: { edgeId: string; points?: Pt[]; activeSegmentIndex?: number; activeHandlePoint?: Pt; gripIndices?: number[]; endpoint?: { which: "source" | "target"; handleId: string; pos: Pt; normal: Vec; pendingSide?: "left" | "right" | "top" | "bottom" | null } } | null;

  selectedEdgeId?: string | null;

  draggingNodeId?: string | null;
}











export interface ConnectionPointInteraction {

  edgeDragPreview: { edgeId: string; endpoint?: { which: "source" | "target"; handleId: string; pos: Pt; normal: Vec; pendingSide?: "left" | "right" | "top" | "bottom" | null } } | null;

  endpointDragAnchorNodeId?: string | null;

  draggingNodeId?: string | null;

  lineEnds?: {
    fromNodeId: string;
    fromSide: "left" | "right" | "top" | "bottom";
    toNodeId: string;
    toSide: "left" | "right" | "top" | "bottom";
  } | null;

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

  const pendingSideOf = (nodeId: string): "left" | "right" | "top" | "bottom" | null =>
    interaction?.endpointDragAnchorNodeId === nodeId ? interaction?.edgeDragPreview?.endpoint?.pendingSide ?? null : null;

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

      (prev.markerEnd as { color?: string })?.color === (next.markerEnd as { color?: string })?.color &&
      prevData !== undefined &&
      prevData.offset === nextData.offset &&

      prevData.anchorDragActive === nextData.anchorDragActive &&


      prevData.dragPreview === nextData.dragPreview &&


      prevData.onOffsetReset === nextData.onOffsetReset &&
      prevData.onPointDragStart === nextData.onPointDragStart &&
      prevData.onEndpointDragStart === nextData.onEndpointDragStart &&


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
        onOffsetReset: interaction?.onOffsetReset,

        onPointDragStart: interaction?.onPointDragStart,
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


export function edgeId(branch: BranchDraft, target: string): string {
  return `${branch.id}::${target}`;
}


export function parseEdgeId(id: string): { branchId: string; target: string } | null {
  const sep = id.indexOf("::");
  if (sep < 0) return null;
  return { branchId: id.slice(0, sep), target: id.slice(sep + 2) };
}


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
