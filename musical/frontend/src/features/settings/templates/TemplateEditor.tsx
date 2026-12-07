import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  BackgroundVariant,
  ConnectionMode,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  useStoreApi,
  type Connection,
  type Edge,
  type EdgeChange,
  type FinalConnectionState,
  type Node,
  type NodeChange,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";

import { Modal } from "../../../components/Modal";
import { Button } from "../../../components/Button";
import { ConfirmModal } from "../../../components/ConfirmModal";
import { Icon } from "../../../components/icons";
import { IconButton } from "../../../components/IconButton";
import type { MetadataEnvelope, ServerEntry, Template } from "../../../lib/api/types";
import { ApiError } from "../../../lib/api/request";
import { saveTemplate, type TemplateOriginal, type TemplateValidationIssue } from "../../../lib/api/templates";
import { queryKeys } from "../../../lib/query";
import { loadTemplateLayout } from "../../../lib/storage/templateLayout";
import { createUuid } from "../../../lib/uuid";
import { useUiStore } from "../../../stores/ui";
import { buildRoute, nearestEdgeOfRect, outwardNormal, type Pt } from "./edgeGeometry";
import { moveConnectionPoint, moveSegment, segmentSnapTargets, snapSegmentPosition, visiblePoints, type SegmentDrag } from "./pointRoute";
import {
  TERMINAL_SIZES,
  alignCanvasToDraft,
  canvasAnchor,
  canvasFromLegacy,
  DEFAULT_VIEWPORT,
  edgeKey,
  ensureEdgeSpecs,
  handleSide,
  initialCanvasFromTemplate,
  isDefaultViewport,
  moveEdgesForNodes,
  NODE_ALIGNMENT_TOLERANCE,
  parseCanvas,
  serializeCanvas,
  serializeCanvasForCompare,
  snapNodePosition,
  STEP_NODE_HEIGHT,
  STEP_NODE_WIDTH,
  type CanvasDraft,
  type CanvasPoint,
  type NodeAlignmentGuides,
} from "./canvasModel";
import {
  acceptsOutgoingRule,
  END_NODE_ID,
  newStepDraft,
  nextStepName,
  newTemplateDraft,
  parseTemplateBody,
  patchStepDraft,
  renameTemplateStep,
  serializeTemplateDraft,
  signalEntries,
  operatorsForSignal,
  type BranchDraft,
  type BranchWhen,
  type RoutingAtom,
  type StepDraft,
  type TemplateDraft,
} from "./model";
import { StepInspector, type InspectorTab } from "./StepInspector";
import { TemplateSettingsPanel } from "./TemplateSettingsDrawer";
import { TransitionPanel } from "./TransitionPanel";
import { firstIssue, useTemplateValidation } from "./useTemplateValidation";
import {
  buildCanvasEdges,
  buildCanvasNodes,
  CANVAS_EDGE_TYPES,
  CANVAS_NODE_TYPES,
  edgeId,
  parseEdgeId,
  specKeyForBranch,
  type CanvasColors,
  mix,
  type EdgeInteraction,
} from "./canvasNodes";

function configuredZoom(raw: string | undefined, fallback: number): number {
  const value = raw === undefined ? fallback : Number(raw);
  return Number.isFinite(value) && value > 0 ? value : fallback;
}

const TEMPLATE_MIN_ZOOM = configuredZoom(import.meta.env.VITE_TEMPLATE_MIN_ZOOM, 0.2);
const configuredMaxZoom = configuredZoom(import.meta.env.VITE_TEMPLATE_MAX_ZOOM, 2);
const TEMPLATE_MAX_ZOOM = configuredMaxZoom > TEMPLATE_MIN_ZOOM
  ? configuredMaxZoom
  : TEMPLATE_MIN_ZOOM * 2;
import styles from "./TemplateEditor.module.css";













export interface CanvasFixtureState {

  template: Template;

  positions: Record<string, { x: number; y: number }>;
  viewport?: { x: number; y: number; zoom: number };
  selectedStep: string | null;
  tab: InspectorTab;
  dirty: boolean;



  hideWarnings?: boolean;
}

export type CanvasSource =
  | { kind: "new" }
  | { kind: "template"; template: Template; canvas: Record<string, unknown> | null }
  | { kind: "missing" };

interface TemplateEditorProps {
  server: ServerEntry;

  routeName: string;
  source: CanvasSource;
  metadata: MetadataEnvelope | null;
  fixture: CanvasFixtureState | null;
}




function useCanvasColors(): CanvasColors {
  const skin = useUiStore((s) => s.skin);
  return useMemo(() => {
    void skin;
    const computed = getComputedStyle(document.documentElement);
    const value = (name: string) => computed.getPropertyValue(name).trim();
    const edge = value("--border-strong") || "#2e4030";
    const inset = value("--bg-inset") || "#070a07";
    const subtle = value("--border-subtle") || "#1d281d";
    return {
      edge,
      accent: value("--accent") || "#4aff8a",
      panel: value("--bg-panel") || "#0e140e",
      base: value("--bg-base") || "#0a0e0a",
      canvasBg: inset,
      grid: mix(inset, subtle, 0.45),
    };
  }, [skin]);
}

let localTransitionSeq = 0;
function nextLocalTransitionId(): string {
  localTransitionSeq += 1;
  return `local_${Date.now().toString(36)}_${localTransitionSeq}`;
}


const TERMINAL_MENU_ITEMS = [
  { id: END_NODE_ID, label: "✓ END" },
] as const;

function isTerminalNodeId(id: string): boolean {
  return id === END_NODE_ID;
}


function targetNodeIds(branch: BranchDraft): string[] {
  if (branch.to.kind === "end") return [END_NODE_ID];
  return branch.to.ids;
}




function dropBranchTarget(branches: BranchDraft[], removed: string): BranchDraft[] {
  const next: BranchDraft[] = [];
  for (const branch of branches) {
    if (branch.to.kind !== "steps") {
      next.push(branch);
      continue;
    }
    const ids = branch.to.ids.filter((id) => id !== removed);
    if (ids.length > 0) next.push({ ...branch, to: { kind: "steps", ids } });
  }
  return next;
}


function pruneBranchTarget(step: StepDraft, branchId: string, target: string): StepDraft {
  const next: BranchDraft[] = [];
  for (const branch of step.routing) {
    if (branch.id !== branchId) {
      next.push(branch);
      continue;
    }
    if (branch.to.kind !== "steps") {
      next.push(branch);
      continue;
    }
    const ids = branch.to.ids.filter((id) => id !== target);
    if (ids.length > 0) next.push({ ...branch, to: { kind: "steps", ids } });
  }
  return next.length !== step.routing.length || next.some((branch, index) => branch !== step.routing[index])
    ? { ...step, routing: next }
    : step;
}

let branchSeq = 0;



function defaultAtomFor(step: StepDraft): RoutingAtom {
  const first = signalEntries(step)[0];
  if (!first) return { output: "", op: "match", value: "", values: [] };
  return {
    output: first.name,
    op: operatorsForSignal(first.kind)[0],
    value:
      first.kind === "enum" && first.enumValues && first.enumValues.length > 0
        ? first.enumValues[0]
        : first.kind === "boolean"
          ? "false"
          : "",
    values: [],
  };
}


function newBranchDraft(step: StepDraft): BranchDraft {
  branchSeq += 1;
  return {
    id: `local_${Date.now().toString(36)}_${branchSeq}`,
    when: { kind: "conditions", atoms: [defaultAtomFor(step)] },
    to: { kind: "end" },
  };
}





function setTableModeOn(step: StepDraft, branchId: string, always: boolean): StepDraft {
  return {
    ...step,
    routing: step.routing.map((branch) => {
      if (branch.id !== branchId) return branch;
      if (always) return { ...branch, when: { kind: "true" } as BranchWhen, continue: false };
      return { ...branch, when: { kind: "conditions", atoms: [] } as BranchWhen };
    }),
  };
}


function addBranchAtOn(step: StepDraft, beforeIndex: number): StepDraft {
  const fresh = newBranchDraft(step);
  const next = [...step.routing];
  next.splice(Math.min(Math.max(beforeIndex, 0), next.length), 0, fresh);
  return { ...step, routing: next };
}


function addElseAtOn(step: StepDraft): StepDraft {
  branchSeq += 1;
  const fresh: BranchDraft = {
    id: `local_${Date.now().toString(36)}_${branchSeq}`,
    when: { kind: "otherwise" },
    to: { kind: "end" },
  };
  return { ...step, routing: [...step.routing, fresh] };
}

function findBranch(draft: TemplateDraft, branchId: string): { step: StepDraft; branch: BranchDraft } | null {
  for (const step of draft.steps) {
    const branch = step.routing.find((item) => item.id === branchId);
    if (branch) return { step, branch };
  }
  return null;
}


function countBranchesTo(draft: TemplateDraft, terminalId: string): number {
  const canvasTarget = terminalId === END_NODE_ID ? "end" : null;
  let count = 0;
  for (const step of draft.steps) {
    for (const branch of step.routing) {
      if (canvasTarget === "end" && branch.to.kind === "end") count += 1;
    }
  }
  return count;
}


function countAllBranches(draft: TemplateDraft): number {
  return draft.steps.reduce((count, step) => count + step.routing.length, 0);
}









function EdgeChangeBridge({ onEdgesChange }: { onEdgesChange: (changes: EdgeChange[]) => void }) {
  const store = useStoreApi();
  useEffect(() => {





    store.setState({ onEdgesChange });
  }, [store, onEdgesChange]);
  return null;
}

function TemplateEditorBody({ server, routeName, source, metadata, fixture }: TemplateEditorProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const reactFlow = useReactFlow();
  const colors = useCanvasColors();
  const isNew = source.kind === "new";







  const canvasRecorded = source.kind === "template" && source.canvas !== null;
  const sourceKey = `${server.id}:${routeName}:${source.kind}:${source.kind === "template" ? `${source.template.name}@${source.template.updated_at}@${canvasRecorded ? 1 : 0}` : "new"}`;






  const [draft, setDraft] = useState<TemplateDraft>(() =>
    source.kind === "template" ? parseTemplateBody(source.template.body) : newTemplateDraft(),
  );
  const [canvasDraft, setCanvasDraft] = useState<CanvasDraft>(() => {
    if (fixture) {
      const parsed = source.kind === "template" ? parseTemplateBody(source.template.body) : newTemplateDraft();
      const canvas = ensureEdgeSpecs(initialCanvasFromTemplate(parsed, fixture.positions), parsed);

      return { ...canvas, viewport: fixture.viewport ?? canvas.viewport };
    }
    if (source.kind === "template") {
      const parsed = parseTemplateBody(source.template.body);
      const stored = source.canvas !== null ? parseCanvas(source.canvas) : null;
      if (stored) return ensureEdgeSpecs(alignCanvasToDraft(stored, parsed), parsed);


      const legacy = loadTemplateLayout(server.id, routeName);
      return legacy
        ? ensureEdgeSpecs(canvasFromLegacy(parsed, legacy), parsed)
        : ensureEdgeSpecs(initialCanvasFromTemplate(parsed), parsed);
    }
    return { nodes: {}, edges: {}, viewport: DEFAULT_VIEWPORT };
  });



  const draftRef = useRef(draft);
  useEffect(() => {
    draftRef.current = draft;
  }, [draft]);

  const canvasDraftRef = useRef(canvasDraft);
  useEffect(() => {
    canvasDraftRef.current = canvasDraft;
  }, [canvasDraft]);

  const [baselineDraft, setBaselineDraft] = useState<TemplateDraft>(() => draft);
  const [baselineCanvas, setBaselineCanvas] = useState<CanvasDraft>(() => canvasDraft);
  const [baselineOriginal, setBaselineOriginal] = useState<TemplateOriginal | null>(() =>
    source.kind === "template" ? { body: source.template.body, canvas: source.canvas } : null,
  );
  const pendingSaveRef = useRef<{ key: string; requestId: string } | null>(null);
  const [selectedStep, setSelectedStep] = useState<string | null>(() => fixture?.selectedStep ?? null);
  const [selectedTerminal, setSelectedTerminal] = useState<string | null>(null);

  const selectedTerminalRef = useRef(selectedTerminal);
  useEffect(() => {
    selectedTerminalRef.current = selectedTerminal;
  }, [selectedTerminal]);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);


  const [draggingNodeId, setDraggingNodeId] = useState<string | null>(null);

  const [endpointDragAnchorNodeId, setEndpointDragAnchorNodeId] = useState<string | null>(null);

  const [alignmentGuides, setAlignmentGuides] = useState<NodeAlignmentGuides | null>(null);



  const [edgeDragPreview, setEdgeDragPreview] = useState<NonNullable<EdgeInteraction["edgeDragPreview"]> | null>(null);
  const edgeDragPreviewRef = useRef<NonNullable<EdgeInteraction["edgeDragPreview"]> | null>(null);
  const handleEndpointChangeRef = useRef<((edgeId: string, which: "source" | "target", handleId: string, points: Pt[]) => void) | null>(null);
  const [tab, setTab] = useState<InspectorTab>(() => fixture?.tab ?? "basic");
  const [focusSection, setFocusSection] = useState<string | null>(null);
  const [focusRequest, setFocusRequest] = useState(0);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveConflict, setSaveConflict] = useState(false);
  const [viewportLabel, setViewportLabel] = useState("100%");
  const [addMenuOpen, setAddMenuOpen] = useState(false);
  const [terminalConfirm, setTerminalConfirm] = useState<{ id: string; ruleCount: number } | null>(null);

  const [prevSourceKey, setPrevSourceKey] = useState(sourceKey);
  // A save updates this ref before the cache refresh arrives. Reading it during
  // render distinguishes a same-source refresh from an actual source change,
  // so the editor keeps the current selection and viewport.
  /* eslint-disable react-hooks/refs */
  const savedSourceKeyRef = useRef<string | null>(null);
  if (prevSourceKey !== sourceKey) {
    if (savedSourceKeyRef.current === sourceKey) {
      // The saved draft is already current; only align the source key.
      setPrevSourceKey(sourceKey);
    } else if (savedSourceKeyRef.current !== null && prevSourceKey === savedSourceKeyRef.current) {
      // Navigation can lag one render behind a save. Wait for the new source
      // instead of resetting the draft to the previous source.
    } else {
      setPrevSourceKey(sourceKey);
      const nextDraft = source.kind === "template" ? parseTemplateBody(source.template.body) : newTemplateDraft();
      const stored = source.kind === "template" && source.canvas !== null ? parseCanvas(source.canvas) : null;
      const nextCanvas = stored
        ? ensureEdgeSpecs(alignCanvasToDraft(stored, nextDraft), nextDraft)
        : source.kind === "template"
          ? ensureEdgeSpecs(initialCanvasFromTemplate(nextDraft), nextDraft)
          : { nodes: {}, edges: {}, viewport: DEFAULT_VIEWPORT };
      setDraft(nextDraft);
      setCanvasDraft(nextCanvas);
      setBaselineDraft(nextDraft);
      setBaselineCanvas(nextCanvas);
      setBaselineOriginal(
        source.kind === "template" ? { body: source.template.body, canvas: source.canvas } : null,
      );
      pendingSaveRef.current = null;
      setSelectedStep(fixture?.selectedStep ?? null);
      setSelectedTerminal(null);
      setSelectedEdgeId(null);
      setTab(fixture?.tab ?? "basic");
      setSaveError(null);
      setSaveConflict(false);
    }
  }
  /* eslint-enable react-hooks/refs */








  const viewportAppliedRef = useRef<string | null>(null);
  const viewportAppliedRouteRef = useRef<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    const applyViewport = async () => {
      await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      if (cancelled || viewportAppliedRef.current === sourceKey) return;







      const routeIdentity = `${server.id}:${routeName}`;
      if (
        viewportAppliedRef.current !== null &&
        (viewportAppliedRouteRef.current === routeIdentity || savedSourceKeyRef.current === sourceKey)
      ) {
        viewportAppliedRef.current = sourceKey;
        viewportAppliedRouteRef.current = routeIdentity;
        return;
      }
      viewportAppliedRef.current = sourceKey;
      viewportAppliedRouteRef.current = routeIdentity;
      if (!isDefaultViewport(canvasDraft.viewport)) {
        await reactFlow.setViewport(canvasDraft.viewport);
      } else {
        await reactFlow.fitView({ padding: 0.15, maxZoom: 1 });
      }
      if (!cancelled) {
        setViewportLabel(`${Math.round(reactFlow.getViewport().zoom * 100)}%`);
      }
    };
    void applyViewport();
    return () => {
      cancelled = true;
    };


    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sourceKey]);







  /* eslint-disable react-hooks/refs */


  const connectionPointTarget = useCallback((nodeId: string, side: "left" | "right" | "top" | "bottom") => {
    const draft = draftRef.current;
    const candidates: Array<{ edgeId: string; which: "source" | "target"; handleId: string }> = [];
    const targetsOf = (branch: BranchDraft): string[] => targetNodeIds(branch);
    for (const step of draft.steps) {
      for (const branch of step.routing) {
        for (const target of targetsOf(branch)) {
          const key = edgeKey(step.id, target, 0);
          const spec = canvasDraft.edges[key];
          if (!spec) continue;
          if (step.id === nodeId && spec.sourceHandle.endsWith(side)) {
            candidates.push({ edgeId: edgeId(branch, target), which: "source", handleId: spec.sourceHandle });
          }
          if (target === nodeId && spec.targetHandle.endsWith(side)) {
            candidates.push({ edgeId: edgeId(branch, target), which: "target", handleId: spec.targetHandle });
          }
        }
      }
    }
    if (candidates.length === 0) return null;
    const selected = candidates.find((c) => selectedEdgeId === c.edgeId);
    return selected ?? candidates[candidates.length - 1];
  }, [canvasDraft, selectedEdgeId]);

  const onConnectionPointGrabRef = useRef<(nodeId: string, side: "left" | "right" | "top" | "bottom") => void>(() => {});
  function onConnectionPointGrab(nodeId: string, side: "left" | "right" | "top" | "bottom") {
    const target = connectionPointTarget(nodeId, side);
    if (!target) return;
    const parsed = parseEdgeId(target.edgeId);
    const owner = parsed ? findBranch(draftRef.current, parsed.branchId) : null;
    const key = parsed ? specKeyForBranch(draftRef.current, parsed.branchId, parsed.target) : null;
    const spec = key ? canvasDraft.edges[key] : null;
    if (!parsed || !owner || !spec) return;
    const source = canvasAnchor(canvasDraft.nodes, owner.step.id, spec.sourceHandle);
    const destination = canvasAnchor(canvasDraft.nodes, parsed.target, spec.targetHandle);
    const points = spec.waypoints
      ? [source, ...spec.waypoints, destination]
      : buildRoute({ source, target: destination, sourceNormal: outwardNormal(spec.sourceHandle), targetNormal: outwardNormal(spec.targetHandle), offset: spec.offset }).points;
    beginEdgeEndpointDrag(target.edgeId, target.which, { x: 0, y: 0 }, points);
  }

  onConnectionPointGrabRef.current = onConnectionPointGrab;




  const prevNodesRef = useRef<Node[]>([]);

  const lineEnds = useMemo(() => {
    if (!selectedEdgeId) return null;
    const parsed = parseEdgeId(selectedEdgeId);
    if (!parsed) return null;
    const branchOwner = findBranch(draftRef.current, parsed.branchId);
    if (!branchOwner) return null;
    const key = specKeyForBranch(draftRef.current, parsed.branchId, parsed.target);
    const spec = key ? canvasDraft.edges[key] : undefined;
    if (!spec) return null;
    return {
      fromNodeId: branchOwner.step.id,
      fromSide: handleSide(spec.sourceHandle),
      toNodeId: parsed.target,
      toSide: handleSide(spec.targetHandle),
    };
  }, [selectedEdgeId, canvasDraft]);
  const nodes = useMemo(() => {
    const next = buildCanvasNodes(draft, canvasDraft, selectedStep, selectedTerminal, prevNodesRef.current, {
      edgeDragPreview,
      endpointDragAnchorNodeId,
      draggingNodeId,
      lineEnds,
      onConnectionPointGrab: onConnectionPointGrabRef.current,
    });
    prevNodesRef.current = next;
    return next;
  }, [draft, canvasDraft, selectedStep, selectedTerminal, edgeDragPreview, endpointDragAnchorNodeId, draggingNodeId, lineEnds]);






  const handleOffsetReset = useCallback((edgeId: string) => {
    const parsed = parseEdgeId(edgeId);
    if (!parsed) return;
    const key = specKeyForBranch(draftRef.current, parsed.branchId, parsed.target);
    if (!key) return;
    setCanvasDraft((current) => {
      const spec = current.edges[key];
      if (!spec || (spec.offset === 0 && !spec.waypoints)) return current;
      return { ...current, edges: { ...current.edges, [key]: { sourceHandle: spec.sourceHandle, targetHandle: spec.targetHandle, offset: 0 } } };
    });
  }, []);

  /** Save the exact route that the user saw on the last drag frame. */
  const commitPointRoute = useCallback((edgeId: string, points: Pt[], endpoint?: { which: "source" | "target"; handleId: string }) => {
    const parsed = parseEdgeId(edgeId);
    if (!parsed) return;
    const key = specKeyForBranch(draftRef.current, parsed.branchId, parsed.target);
    if (!key) return;
    const corners = visiblePoints(points).slice(1, -1);
    setCanvasDraft((current) => {
      const spec = current.edges[key];
      if (!spec) return current;
      const sourceHandle = endpoint?.which === "source" ? endpoint.handleId : spec.sourceHandle;
      const targetHandle = endpoint?.which === "target" ? endpoint.handleId : spec.targetHandle;
      return { ...current, edges: { ...current.edges, [key]: { sourceHandle, targetHandle, offset: 0, waypoints: corners } } };
    });
  }, []);
  const handleEndpointChange = useCallback((edgeId: string, which: "source" | "target", handleId: string, points: Pt[]) => {
    commitPointRoute(edgeId, points, { which, handleId });
  }, [commitPointRoute]);
  useEffect(() => {
    handleEndpointChangeRef.current = handleEndpointChange;
  }, [handleEndpointChange]);

  /** Edit the two points of the grabbed segment; preview retains point identity until release. */
  const beginPointDrag = useCallback((edgeId: string, drag: SegmentDrag, startClient: Pt, gripIndices: number[]) => {
    const zoom = reactFlow.getViewport().zoom || 1;
    const targets = segmentSnapTargets(drag);
    let activeSnap: number | null = null;
    let movedAway = false;
    const move = (event: PointerEvent) => {
      const delta = (drag.normal === "x" ? event.clientX - startClient.x : event.clientY - startClient.y) / zoom;
      const raw = drag.start + delta;
      if (Math.abs(delta * zoom) > 12) movedAway = true;
      const snapped = snapSegmentPosition(raw, targets, zoom, activeSnap, drag.start, movedAway);
      activeSnap = snapped.active;
      const activeHandlePoint = drag.normal === "x"
        ? { x: snapped.position, y: drag.handleAlong }
        : { x: drag.handleAlong, y: snapped.position };
      const next = { edgeId, points: moveSegment(drag, snapped.position), activeSegmentIndex: drag.segmentIndex, activeHandlePoint, gripIndices };
      edgeDragPreviewRef.current = next;
      setEdgeDragPreview(next);
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      const final = edgeDragPreviewRef.current;
      if (final?.edgeId === edgeId && final.points) commitPointRoute(edgeId, final.points);
      edgeDragPreviewRef.current = null;
      setEdgeDragPreview(null);
    };
    const cancel = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      edgeDragPreviewRef.current = null;
      setEdgeDragPreview(null);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", cancel);
  }, [commitPointRoute, reactFlow]);







  const beginEdgeEndpointDrag = useCallback((edgeId: string, which: "source" | "target", _startClient: Pt, points: Pt[]) => {
    const parsed = parseEdgeId(edgeId);
    const branchOwner = parsed ? findBranch(draftRef.current, parsed.branchId) : null;
    const nodeId = which === "source" ? (branchOwner?.step.id ?? "") : (parsed?.target ?? "");
    setEndpointDragAnchorNodeId(nodeId || null);
    const move = (event: PointerEvent) => {
      const nodeEl = Array.from(document.querySelectorAll(".react-flow__node")).find((node) => node.getAttribute("data-id") === nodeId);
      if (!nodeEl) return;
      const rect = nodeEl.getBoundingClientRect();
      const side = nearestEdgeOfRect({ left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom }, { x: event.clientX, y: event.clientY });
      const screenPoint = side === "left" ? { x: rect.left, y: rect.top + rect.height / 2 }
        : side === "right" ? { x: rect.right, y: rect.top + rect.height / 2 }
        : side === "top" ? { x: rect.left + rect.width / 2, y: rect.top }
        : { x: rect.left + rect.width / 2, y: rect.bottom };
      const anchor = reactFlow.screenToFlowPosition(screenPoint);
      const handleId = (which === "source" ? "out-" : "in-") + side;
      const next = { edgeId, points: moveConnectionPoint(points, which, anchor, side), endpoint: { which, handleId, pos: anchor, normal: outwardNormal(handleId), pendingSide: side } };
      edgeDragPreviewRef.current = next;
      setEdgeDragPreview(next);
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      setEndpointDragAnchorNodeId(null);
      const final = edgeDragPreviewRef.current;
      if (final?.edgeId === edgeId && final.endpoint && final.points) {
        handleEndpointChangeRef.current?.(edgeId, which, final.endpoint.handleId, final.points);
      }
      edgeDragPreviewRef.current = null;
      setEdgeDragPreview(null);
    };
    const cancel = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      setEndpointDragAnchorNodeId(null);
      edgeDragPreviewRef.current = null;
      setEdgeDragPreview(null);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", cancel);
  }, [reactFlow]);










  /* eslint-disable react-hooks/refs */
  const prevEdgesRef = useRef<Edge[]>([]);

  const selectedEdgeIds = useMemo(() => {
    const parsed = selectedEdgeId ? parseEdgeId(selectedEdgeId) : null;
    if (!parsed) return new Set<string>();
    const ids = new Set<string>();
    for (const step of draft.steps) {
      for (const branch of step.routing) {
        if (branch.id !== parsed.branchId) continue;
        if (branch.to.kind === "end") ids.add(`${branch.id}::$end`);
        else branch.to.ids.forEach((id) => ids.add(`${branch.id}::${id}`));
      }
    }
    return ids;
  }, [draft, selectedEdgeId]);
  const edges = useMemo(() => {
    const next = buildCanvasEdges(
      draft,
      canvasDraft,
      colors,
      {
        selectedEdgeIds,
        draggingNodeId,
        onOffsetReset: handleOffsetReset,
        onPointDragStart: beginPointDrag,
        onEndpointDragStart: beginEdgeEndpointDrag,
        edgeDragPreview,
      },
      prevEdgesRef.current,
    );
    prevEdgesRef.current = next;
    return next;
  }, [draft, canvasDraft, colors, selectedEdgeIds, draggingNodeId, handleOffsetReset, beginPointDrag, beginEdgeEndpointDrag, edgeDragPreview]);
  /* eslint-enable react-hooks/refs */








  const onNodesChange = useCallback((changes: NodeChange[]) => {
    const moved: Record<string, CanvasPoint> = {};
    let dragging: string | null = null;
    let dragEnded: string | null = null;
    for (const change of changes) {
      if (change.type === "position" && change.position) {
        moved[change.id] = change.position;


        if (change.dragging) dragging = change.id;
        else dragEnded = change.id;
      } else if (change.type === "select") {

        if (isTerminalNodeId(change.id)) {
          setSelectedTerminal(change.selected ? change.id : (current) => (current === change.id ? null : current));
        } else if (change.selected) {
          setSelectedStep(change.id);
          setSelectedTerminal(null);
        } else {
          setSelectedStep((current) => (current === change.id ? null : current));
        }
      }
    }
    if (dragging) setDraggingNodeId(dragging);
    else if (dragEnded) setDraggingNodeId((current) => (current === dragEnded ? null : current));
    if (Object.keys(moved).length === 1) {



      const [[nodeId, position]] = Object.entries(moved);
      const size = isTerminalNodeId(nodeId) ? TERMINAL_SIZES[nodeId] : { width: STEP_NODE_WIDTH, height: STEP_NODE_HEIGHT };
      const others = Object.entries(canvasDraft.nodes)
        .filter(([id]) => id !== nodeId)
        .map(([id, point]) => ({ position: point, size: isTerminalNodeId(id) ? TERMINAL_SIZES[id] : { width: STEP_NODE_WIDTH, height: STEP_NODE_HEIGHT } }));
      const snapped = snapNodePosition(position, size, others, NODE_ALIGNMENT_TOLERANCE);
      moved[nodeId] = snapped.position;
      setAlignmentGuides(snapped.guides);
      setCanvasDraft((current) => {
        const nodes = { ...current.nodes, ...moved };
        return { ...current, nodes, edges: moveEdgesForNodes(current, nodes, new Set([nodeId])) };
      });
      return;
    }
    if (Object.keys(moved).length > 1) {
      setAlignmentGuides(null);
      setCanvasDraft((current) => {
        const nodes = { ...current.nodes, ...moved };
        return { ...current, nodes, edges: moveEdgesForNodes(current, nodes, new Set(Object.keys(moved))) };
      });
    }
  }, [canvasDraft]);

  const onEdgesChange = useCallback((changes: EdgeChange[]) => {
    for (const change of changes) {
      if (change.type === "select") {
        setSelectedEdgeId((current) => (change.selected ? change.id : current === change.id ? null : current));
      }
    }
  }, []);


  const patchDraft = useCallback((patch: Partial<TemplateDraft>) => {
    setDraft((current) => ({ ...current, ...patch }));
  }, []);

  const patchStep = useCallback(
    (id: string, patch: Partial<TemplateDraft["steps"][number]>) => {



      if (patch.id !== undefined && patch.id !== id && draftRef.current.steps.some((step) => step.id === patch.id)) {
        return;
      }
      setDraft((current) => {
        const next = { ...current, steps: current.steps.map((step) => step.id === id
          ? patchStepDraft(step, { ...patch, id }) : step) };
        return patch.id && patch.id !== id ? renameTemplateStep(next, id, patch.id) : next;
      });
      if (patch.id !== undefined && patch.id !== id) {
        setSelectedStep((current) => (current === id ? patch.id! : current));


        setCanvasDraft((current) => {
          const nodes = { ...current.nodes };
          if (id in nodes) {
            nodes[patch.id!] = nodes[id];
            delete nodes[id];
          }
          const edges: typeof current.edges = {};
          for (const [key, spec] of Object.entries(current.edges)) {
            const parsed = key.match(/^(.+)->(.+)#(\d+)$/);
            if (!parsed) {
              edges[key] = spec;
              continue;
            }
            const [, from, to, ordinal] = parsed;
            edges[`${from === id ? patch.id! : from}->${to === id ? patch.id! : to}#${ordinal}`] = spec;
          }
          return { ...current, nodes, edges };
        });
      }
    },
    [],
  );

  const removeStep = useCallback(
    (id: string) => {
      const current = draftRef.current;
      const steps = current.steps
        .filter((step) => step.id !== id)
        .map((step) => ({ ...step, routing: dropBranchTarget(step.routing, id) }));
      const next: TemplateDraft = { ...current, steps, entry: current.entry === id ? "" : current.entry };
      draftRef.current = next;
      setDraft(next);
      setSelectedStep((currentSelected) => (currentSelected === id ? null : currentSelected));

      setCanvasDraft((currentCanvas) => alignCanvasToDraft(currentCanvas, next));
    },
    [],
  );

  const patchBranch = useCallback((stepId: string, branchId: string, patch: Partial<BranchDraft>) => {
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step) =>
        step.id === stepId
          ? { ...step, routing: step.routing.map((b) => (b.id === branchId ? { ...b, ...patch } : b)) }
          : step,
      ),
    }));
  }, []);

  const removeBranch = useCallback((stepId: string, branchId: string) => {
    const current = draftRef.current;
    const next: TemplateDraft = {
      ...current,
      steps: current.steps.map((step) =>
        step.id === stepId ? { ...step, routing: step.routing.filter((b) => b.id !== branchId) } : step,
      ),
    };
    draftRef.current = next;
    setDraft(next);

    setCanvasDraft((currentCanvas) => alignCanvasToDraft(currentCanvas, next));
  }, []);


  const addBranchAt = useCallback((stepId: string, beforeIndex: number) => {
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step) => (step.id === stepId ? addBranchAtOn(step, beforeIndex) : step)),
    }));

  }, []);


  const addElseAt = useCallback((stepId: string) => {
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step) => (step.id === stepId ? addElseAtOn(step) : step)),
    }));
  }, []);


  const setTableMode = useCallback((stepId: string, branchId: string, always: boolean) => {
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step) => (step.id === stepId ? setTableModeOn(step, branchId, always) : step)),
    }));
  }, []);


  const addStep = useCallback(
    (type: "agent" | "human" | "loop_count_detector" | "for_each") => {
      const id = nextStepName(draftRef.current, type);
      const defaultProvider = metadata?.providers.find((provider) => provider.ok)?.provider ?? metadata?.providers[0]?.provider;

      setCanvasDraft((current) => {
        const ys = Object.values(current.nodes).map((point) => point.y);
        const xs = Object.values(current.nodes).map((point) => point.x);
        return {
          ...current,
          nodes: {
            ...current.nodes,
            [id]: { x: xs.length > 0 ? Math.min(...xs) : 56, y: (ys.length > 0 ? Math.max(...ys) : 0) + 116 },
          },
        };
      });
      setDraft((current) => ({
        ...current,
        steps: [...current.steps, newStepDraft(id, type, defaultProvider)],

        entry: current.entry === "" ? id : current.entry,
      }));
      setSelectedStep(id);
      setTab("basic");
    },
    [metadata],
  );


  const addTerminal = useCallback((id: string) => {
    setCanvasDraft((current) => {
      if (current.nodes[id]) return current;
      const ys = Object.values(current.nodes).map((point) => point.y);
      const xs = Object.values(current.nodes).map((point) => point.x);
      return {
        ...current,
        nodes: {
          ...current.nodes,
          [id]: { x: xs.length > 0 ? Math.min(...xs) : 56, y: (ys.length > 0 ? Math.max(...ys) : 0) + 116 },
        },
      };
    });
  }, []);


  const deleteTerminalNode = useCallback((id: string) => {
    setSelectedTerminal((current) => (current === id ? null : current));
    setCanvasDraft((current) => {
      if (!(id in current.nodes)) return current;
      const nodes = { ...current.nodes };
      delete nodes[id];
      return { ...current, nodes };
    });
  }, []);


  const requestTerminalDelete = useCallback(
    (id: string) => {
      const ruleCount = countBranchesTo(draftRef.current, id);
      if (ruleCount === 0) {
        deleteTerminalNode(id);
        return;
      }
      setTerminalConfirm({ id, ruleCount });
    },
    [deleteTerminalNode],
  );










  const createRule = useCallback((connection: Connection) => {
    if (!connection.source || !connection.target || connection.source === connection.target) return;
    if (isTerminalNodeId(connection.source)) return;
    const sourceStep = draftRef.current.steps.find((step) => step.id === connection.source);
    // The canvas drag-out entry must enforce the same shape as the rule panel:
    // an auto_reply table holds exactly two rules, so further drag-outs are dropped.
    if (!sourceStep || !acceptsOutgoingRule(sourceStep)) return;
    const signals = signalEntries(sourceStep);
    const uniqueEnum = signals.length === 1 && signals[0].kind === "enum" && (signals[0].enumValues?.length ?? 0) > 0
      ? signals[0]
      : undefined;
    const hasOtherwise = sourceStep.routing.some((branch) => branch.when.kind === "otherwise");
    const soleTrue = sourceStep.routing.length === 1 && sourceStep.routing[0].when.kind === "true";

    let when: BranchWhen;
    if (sourceStep.type === "for_each") {
      when = { kind: "conditions", atoms: [{ output: "has_item", op: "match", value: sourceStep.routing.length === 0 ? "true" : "false", values: [] }] };
    } else if (sourceStep.type === "loop_count_detector") {





      when = { kind: "conditions", atoms: [{ output: "loop", op: "match", value: "true", values: [] }] };
    } else if (sourceStep.type === "auto_reply") {
      // auto_reply drag-out default atom (Issue #276): the server accepts only
      // the two single-condition auto_reply rules, so a dragged route defaults
      // to the value not yet used — two drags produce the required
      // auto_reply=true / auto_reply=false pair; the draft value is the string
      // "true"/"false" (RoutingAtom.value is a string) and serialization
      // converts it back to a JSON boolean via the signal type
      const hasTrueBranch = sourceStep.routing.some(
        (branch) => branch.when.kind === "conditions"
          && branch.when.atoms.some((atom) => atom.output === "auto_reply" && atom.value === "true"),
      );
      when = { kind: "conditions", atoms: [{ output: "auto_reply", op: "match", value: hasTrueBranch ? "false" : "true", values: [] }] };
    } else if (uniqueEnum) {
      when = { kind: "conditions", atoms: [{ output: uniqueEnum.name, op: "match", value: uniqueEnum.enumValues![0], values: [] }] };
    } else if (sourceStep.routing.length === 0) {
      when = { kind: "true" };
    } else if (hasOtherwise || soleTrue) {

      when = { kind: "conditions", atoms: [defaultAtomFor(sourceStep)] };
    } else {

      when = { kind: "otherwise" };
    }

    const branch: BranchDraft = {
      id: nextLocalTransitionId(),
      when,
      to: connection.target === END_NODE_ID ? { kind: "end" } : { kind: "steps", ids: [connection.target] },
    };
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step) => {
        if (step.id !== connection.source) return step;

        if (step.routing.length === 1 && step.routing[0].when.kind === "true" && branch.when.kind === "conditions") {
          return {
            ...step,
            routing: [branch, { ...step.routing[0], when: { kind: "otherwise" } as BranchWhen, continue: false }],
          };
        }

        if (branch.when.kind !== "otherwise" && step.routing.some((b) => b.when.kind === "otherwise")) {
          const insertAt = step.routing.findIndex((b) => b.when.kind === "otherwise");
          const next = [...step.routing];
          next.splice(insertAt, 0, branch);
          return { ...step, routing: next };
        }
        return { ...step, routing: [...step.routing, branch] };
      }),
    }));

    if (connection.sourceHandle && connection.targetHandle) {
      const ordinal = draftRef.current.steps.reduce(
        (count, step) =>
          step.id === connection.source
            ? count + step.routing.filter((b) => targetNodeIds(b).includes(connection.target!)).length
            : count,
        0,
      );
      const key = edgeKey(connection.source, connection.target, ordinal);
      const sourceHandle = connection.sourceHandle;
      const targetHandle = connection.targetHandle;
      setCanvasDraft((current) => ({
        ...current,
        edges: { ...current.edges, [key]: { sourceHandle, targetHandle, offset: 0 } },
      }));
    }

    setSelectedStep(null);
    setSelectedTerminal(null);
    setSelectedEdgeId(edgeId(branch, connection.target));
  }, []);

  const onConnect = useCallback((connection: Connection) => {
    createRule(connection);
  }, [createRule]);




  const onConnectEnd = useCallback(
    (event: MouseEvent | TouchEvent, state: FinalConnectionState) => {
      if (state.toHandle) return;
      const fromNodeId = state.fromHandle?.nodeId;
      const sourceHandle = state.fromHandle?.id;
      if (!fromNodeId || !sourceHandle) return;
      if (isTerminalNodeId(fromNodeId)) return;
      const clientX = "changedTouches" in event ? event.changedTouches[0]?.clientX : event.clientX;
      const clientY = "changedTouches" in event ? event.changedTouches[0]?.clientY : event.clientY;
      if (clientX == null || clientY == null) return;
      const pos = reactFlow.screenToFlowPosition({ x: clientX, y: clientY });
      const nodes = canvasDraftRef.current.nodes;



      const tolerance = 24;
      for (const [id, point] of Object.entries(nodes)) {
        if (id === fromNodeId) continue;
        const size = isTerminalNodeId(id) ? TERMINAL_SIZES[id] : { width: STEP_NODE_WIDTH, height: STEP_NODE_HEIGHT };
        const rect = { left: point.x, top: point.y, right: point.x + size.width, bottom: point.y + size.height };
        if (
          pos.x < rect.left - tolerance ||
          pos.x > rect.right + tolerance ||
          pos.y < rect.top - tolerance ||
          pos.y > rect.bottom + tolerance
        ) {
          continue;
        }
        const side = nearestEdgeOfRect(rect, pos);
        createRule({ source: fromNodeId, sourceHandle, target: id, targetHandle: `in-${side}` });
        return;
      }
    },
    [createRule, reactFlow],
  );

  const onEdgesDelete = useCallback((deleted: Edge[]) => {
    const current = draftRef.current;
    let steps = current.steps;
    for (const edge of deleted) {
      const parsed = parseEdgeId(edge.id);
      if (!parsed) continue;


      if (isTerminalNodeId(parsed.target) && selectedTerminalRef.current === parsed.target) continue;
      steps = steps.map((step) => pruneBranchTarget(step, parsed.branchId, parsed.target));
    }
    const next: TemplateDraft = { ...current, steps };
    draftRef.current = next;
    setDraft(next);
    setSelectedEdgeId(null);

    setCanvasDraft((currentCanvas) => alignCanvasToDraft(currentCanvas, next));
  }, []);


  const onNodesDelete = useCallback(
    (deleted: Node[]) => {
      for (const node of deleted) {
        if (node.type === "step") {
          removeStep(node.id);
        } else if (node.type === "terminal") {
          requestTerminalDelete(node.id);
        }
      }
    },
    [removeStep, requestTerminalDelete],
  );




  const draftBody = useMemo(() => serializeTemplateDraft(draft), [draft]);
  const validation = useTemplateValidation(server, draftBody, fixture === null);
  const { report, reportBody, unavailable, serializedBody } = validation;
  const hasErrors = !unavailable && report !== null && reportBody === serializedBody && report.errors.length > 0;
  const hasWarnings = !unavailable && report !== null && reportBody === serializedBody && report.warnings.length > 0;
  const [issueSelection, setIssueSelection] = useState({ body: "", index: 0 });
  const reportedIssues: TemplateValidationIssue[] = report?.issues ?? [
    ...(report?.errors ?? []).map((message) => ({ severity: "error" as const, message })),
    ...(report?.warnings ?? []).map((message) => ({ severity: "warning" as const, message })),
  ];
  const errorIssues = reportedIssues.filter((issue) => issue.severity !== "warning");
  const warningIssues = reportedIssues.filter((issue) => issue.severity === "warning");
  const issues = hasErrors ? errorIssues : hasWarnings ? warningIssues : [];
  const issueIndex = issueSelection.body === serializedBody ? issueSelection.index % Math.max(issues.length, 1) : 0;
  const currentIssue = issues[issueIndex];
  const blockingIssue = currentIssue?.message ?? firstIssue(report);
  const invalidSteps = new Set(errorIssues.map((issue) => issue.step_id).filter(Boolean));
  const invalidBranches = new Set(errorIssues.flatMap((issue) => {
    const step = draft.steps.find((item) => item.id === issue.step_id);
    return issue.field === "routing" && step
      ? step.routing.filter((_, index) => issue.rule_index === undefined || index === issue.rule_index).map((branch) => branch.id) : [];
  }));
  const displayNodes = nodes.map((node) => invalidSteps.has(node.id) ? { ...node, data: { ...node.data, invalid: true } } : node);
  const displayEdges = edges.map((edge) => invalidBranches.has(parseEdgeId(edge.id)?.branchId ?? "")
    ? { ...edge, className: styles.invalidEdge, style: { ...edge.style, stroke: "var(--err)", strokeWidth: 2 } } : edge);
  const templateFields = new Set([
    "name",
    "entry",
    "final_response",
    "timeout_seconds",
    "max_parallel",
    "on_abnormal_exit",
    "max_resume_depth",
  ]);
  const canLocateIssue = (issue: TemplateValidationIssue | undefined) => Boolean(
    issue?.step_id || (issue?.field !== undefined && templateFields.has(issue.field)),
  );
  const locateIssue = (issue: typeof currentIssue) => {
    if (!issue) return;
    setSelectedTerminal(null);
    setSelectedEdgeId(null);
    setSelectedStep(issue.step_id ?? null);
    if (!issue.step_id && issue.field && templateFields.has(issue.field)) {
      setFocusSection(issue.field === "final_response" ? "final-response" : issue.field);
      setFocusRequest((value) => value + 1);
    }
    if (!issue.step_id) return;
    const step = draft.steps.find((item) => item.id === issue.step_id);
    const branch = step?.routing[issue.rule_index ?? 0];
    if (issue.field === "routing" && branch) {
      setSelectedStep(null);
      setSelectedEdgeId(edgeId(branch, targetNodeIds(branch)[0] ?? END_NODE_ID));
    } else setTab(["extra_inputs", "extra_input_titles", "outputs", "inputs", "step_response"].includes(issue.field ?? "") ? "io" : "basic");
    void reactFlow.fitView({ nodes: [{ id: issue.step_id }], maxZoom: 1, duration: 200 });
  };



  const baselineBodyJson = useMemo(() => JSON.stringify(serializeTemplateDraft(baselineDraft)), [baselineDraft]);
  const canvasJson = useMemo(() => serializeCanvasForCompare(canvasDraft), [canvasDraft]);
  const baselineCanvasJson = useMemo(() => serializeCanvasForCompare(baselineCanvas), [baselineCanvas]);
  const derivedDirty = JSON.stringify(draftBody) !== baselineBodyJson || canvasJson !== baselineCanvasJson;
  const dirty = (fixture?.dirty ?? false) || derivedDirty;

  const save = useCallback(async () => {
    if (saving) return false;
    if (!derivedDirty) return true;



    let current = report;
    if (reportBody !== serializedBody) {
      current = await validation.refresh();
    }
    if (current !== null && current.errors.length > 0) {
      return false;
    }
    setSaving(true);
    setSaveError(null);


    const aligned = ensureEdgeSpecs(alignCanvasToDraft(canvasDraft, draft), draft);
    if (aligned !== canvasDraft) setCanvasDraft(aligned);
    const body = serializeTemplateDraft(draft);
    const canvasBody = serializeCanvas(aligned, reactFlow.getViewport());
    const payloadKey = JSON.stringify({
      original_name: isNew ? null : routeName,
      original: baselineOriginal,
      body,
      canvas: canvasBody,
    });
    if (pendingSaveRef.current?.key !== payloadKey) {
      pendingSaveRef.current = { key: payloadKey, requestId: createUuid() };
    }
    try {
      const updated = await saveTemplate(server, {
        request_id: pendingSaveRef.current.requestId,
        original_name: isNew ? null : routeName,
        original: isNew ? null : baselineOriginal,
        body,
        canvas: canvasBody,
      });
      pendingSaveRef.current = null;
      if (updated.current === false) {
        await queryClient.invalidateQueries({ queryKey: queryKeys.templates(server.id) });
        navigate(`/settings/templates?server=${encodeURIComponent(server.id)}`, { replace: true });
        return true;
      }
      setBaselineOriginal({ body: updated.body, canvas: updated.canvas ?? null });
      setSaveConflict(false);
      if (isNew || draft.name !== routeName) {

        const savedKey = `${server.id}:${updated.name}:template:${updated.name}@${updated.updated_at}@1`;
        savedSourceKeyRef.current = savedKey;
        await queryClient.invalidateQueries({ queryKey: queryKeys.templates(server.id) });



        queryClient.setQueryData(queryKeys.template(server.id, updated.name), updated);
        queryClient.setQueryData(queryKeys.templateCanvas(server.id, updated.name), {
          name: updated.name,
          canvas: updated.canvas ?? null,
          created_at: updated.created_at,
          updated_at: updated.updated_at,
        });


        setBaselineDraft(draft);
        setBaselineCanvas(aligned);
        setPrevSourceKey(savedKey);
        navigate(`/settings/templates/${encodeURIComponent(updated.name)}?server=${encodeURIComponent(server.id)}`, {
          replace: true,
        });
        return true;
      }

      const savedKey = `${server.id}:${routeName}:template:${routeName}@${updated.updated_at}@1`;
      savedSourceKeyRef.current = savedKey;
      queryClient.setQueryData(queryKeys.templateCanvas(server.id, routeName), {
        name: routeName,
        canvas: updated.canvas ?? null,
        created_at: updated.created_at,
        updated_at: updated.updated_at,
      });
      setBaselineDraft(draft);
      setBaselineCanvas(aligned);


      setPrevSourceKey(savedKey);
      queryClient.setQueryData(queryKeys.template(server.id, routeName), updated);
      await queryClient.invalidateQueries({ queryKey: queryKeys.templates(server.id) });
      return true;
    } catch (error) {
      setSaveError(error instanceof ApiError ? `${error.code} · ${error.message}` : String(error));
      if (error instanceof ApiError && error.code === "template_changed") setSaveConflict(true);
      return false;
    } finally {
      setSaving(false);
    }
  }, [saving, report, reportBody, serializedBody, validation, draft, canvasDraft, derivedDirty, isNew, routeName, server, navigate, queryClient, reactFlow, baselineOriginal]);

  const [openTarget, setOpenTarget] = useState<string | null>(null);
  const openTemplate = (name: string) => navigate(`/settings/templates/${encodeURIComponent(name)}?server=${encodeURIComponent(server.id)}`);
  const requestOpenTemplate = (name: string) => {
    if (dirty) setOpenTarget(name);
    else openTemplate(name);
  };

  const selected = draft.steps.find((step) => step.id === selectedStep) ?? null;




  const selectedEdgeParsed = selectedEdgeId ? parseEdgeId(selectedEdgeId) : null;
  const selectedBranch = selectedEdgeParsed ? findBranch(draft, selectedEdgeParsed.branchId) : null;
  const selectedTable = selectedBranch !== null ? selectedBranch.step.routing : [];

  return (
    <div className={styles.editor}>
      <Modal
        open={saveConflict}
        onClose={() => setSaveConflict(false)}
        title="Template changed"
        footer={<>
          <Button variant="ghost" onClick={() => setSaveConflict(false)}>Keep editing</Button>
          <Button onClick={() => window.location.reload()}>Reload template</Button>
        </>}
      >
        This template changed after you opened it. Reload before saving again. Your edits remain here until you reload.
      </Modal>
      <Modal open={openTarget !== null} onClose={() => setOpenTarget(null)} title="Open template" footer={<>
        <Button variant="ghost" onClick={() => setOpenTarget(null)}>Cancel</Button>
        <Button variant="danger" onClick={() => { if (openTarget) openTemplate(openTarget); setOpenTarget(null); }}>Discard and open</Button>
        <Button disabled={saving} onClick={() => { const target = openTarget; void save().then((saved) => { if (saved && target) { setOpenTarget(null); openTemplate(target); } }); }}>Save and open</Button>
      </>}>Save your changes before opening another template?{saveError && <p role="alert">{saveError}</p>}{report?.errors.map((message, index) => <p key={index} role="alert">{message}</p>)}</Modal>
      {}
      <header className={styles.topbar}>
        <IconButton icon="arrow-left" size={14} label="back to templates" onClick={() => navigate("/settings/templates")} />
        {
}
        <button type="button" className={styles.title} onClick={() => setSelectedStep(null)} title="template settings">
          <span className={styles.titleDim}>TEMPLATES</span>
          <span className={styles.titleSep}>/</span>
          <span className={styles.titleName}>{draft.name || "unnamed"}</span>
        </button>
        {dirty && <span className={styles.unsaved}>● unsaved</span>}
        <span className={styles.spacer} />
       {
}
      <div className={styles.addWrap}>
          <Button variant="ghost" className={styles.topbarAction} onClick={() => setAddMenuOpen((open) => !open)}>
            <Icon name="plus" size={12} /> ADD STEP
          </Button>
          {addMenuOpen && (
            <>
              {}
              <button type="button" className={styles.addMenuBackdrop} aria-label="close menu" onClick={() => setAddMenuOpen(false)} />
              <div className={styles.addMenu}>
                {
}
                <button
                  type="button"
                  className={styles.addMenuItem}
                  onClick={() => {
                    setAddMenuOpen(false);
                    addStep("agent");
                  }}
                >
                  <Icon name="bot" size={12} /> STEP
                </button>
                {TERMINAL_MENU_ITEMS.map((terminal) => (
                  <button
                    key={terminal.id}
                    type="button"
                    className={styles.addMenuItem}
                    onClick={() => {
                      setAddMenuOpen(false);
                      addTerminal(terminal.id);
                    }}
                  >
                    {terminal.label}
                  </button>
                ))}
              </div>
            </>
          )}
        </div>
        <Button className={styles.topbarAction} disabled={saving || !dirty || hasErrors} onClick={() => void save()}>
          <Icon name="save" size={12} />
          <span className={styles.saveLabel}>{saving ? "SAVING" : "SAVE"}</span>
        </Button>
      </header>

      {saveError && (
        <div className={styles.saveError} role="alert">
          <span className={styles.saveErrorText}>SAVE FAILED · {saveError}</span>
          <button type="button" className={styles.saveErrorClose} aria-label="dismiss" onClick={() => setSaveError(null)}>
            <Icon name="x" size={11} />
          </button>
        </div>
      )}

      <div className={styles.main}>
        {}
        <div className={styles.canvasWrap}>
          <ReactFlow
            className={styles.canvas}
            nodes={displayNodes}
            edges={displayEdges}
            nodeTypes={CANVAS_NODE_TYPES}
            edgeTypes={CANVAS_EDGE_TYPES}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onNodesDelete={onNodesDelete}
            onEdgesDelete={onEdgesDelete}
            onConnect={onConnect}


            onConnectEnd={onConnectEnd}


            onNodeDragStop={() => {



              setAlignmentGuides(null);
              setDraggingNodeId(null);
              setCanvasDraft((current) => ensureEdgeSpecs(current, draftRef.current));
            }}
            onNodeClick={(_, node) => {
              if (node.type === "step") {
                setSelectedStep(node.id);
                setSelectedTerminal(null);
                setSelectedEdgeId(null);
              }


              if (node.type === "terminal") {
                setSelectedStep(null);
                setSelectedTerminal(node.id);
                if (node.id === END_NODE_ID) {
                  setFocusSection("final-response");
                  setFocusRequest((value) => value + 1);
                }
              }
            }}
            onPaneClick={() => {
              setSelectedStep(null);
              setSelectedTerminal(null);
              setSelectedEdgeId(null);
            }}
            onMove={(_, viewport) => setViewportLabel(`${Math.round(viewport.zoom * 100)}%`)}



            connectionMode={ConnectionMode.Loose}
            connectionRadius={28}


            elevateEdgesOnSelect={true}
            deleteKeyCode={["Delete", "Backspace"]}
            minZoom={TEMPLATE_MIN_ZOOM}
            maxZoom={TEMPLATE_MAX_ZOOM}
            proOptions={{ hideAttribution: true }}
          >
            {



}
            <EdgeChangeBridge onEdgesChange={onEdgesChange} />
            <MiniMap
              className={styles.minimap}
              pannable
              zoomable
              nodeColor={colors.edge}
              nodeComponent={(node) => {
                const kind = draft.steps.find((step) => step.id === node.id)?.type;
                const control = kind === "loop_count_detector" || kind === "for_each";
                return (
                  <g onClick={(event) => node.onClick?.(event, node.id)}>
                    <rect x={node.x} y={node.y} width={node.width} height={node.height} rx={node.borderRadius} fill={colors.edge}
                      stroke={node.selected ? colors.accent : undefined} strokeWidth={node.selected ? 2 : 0} />
                    {kind === "human" && <rect x={node.x + 2} y={node.y + node.height * 0.44} width={node.width - 4} height={node.height * 0.52} fill={colors.panel} />}
                    {control && <rect x={node.x + node.width * 0.12} y={node.y + 2} width={node.width * 0.86 - 2} height={node.height - 4} fill={colors.canvasBg} />}
                    {kind === "for_each" && [0.36, 0.52, 0.68].map((fraction) => (
                      <rect key={fraction} x={node.x + node.width * 0.3} y={node.y + node.height * fraction} width={node.width * 0.5} height={2} fill={colors.edge} />
                    ))}
                  </g>
                );
              }}
              maskColor="rgba(10, 14, 10, 0.6)"
              maskStrokeColor={colors.accent}
              bgColor={colors.panel}
            />
            <Background variant={BackgroundVariant.Lines} gap={88} size={1} color={colors.grid} />
          </ReactFlow>
          {
}
          {alignmentGuides && (() => {
            const viewport = reactFlow.getViewport();
            return (
              <div className={styles.alignmentGuides} aria-hidden>
                {alignmentGuides.vertical !== null && (
                  <div className={styles.alignmentGuideV} style={{ left: `${alignmentGuides.vertical * viewport.zoom + viewport.x}px` }} />
                )}
                {alignmentGuides.horizontal !== null && (
                  <div className={styles.alignmentGuideH} style={{ top: `${alignmentGuides.horizontal * viewport.zoom + viewport.y}px` }} />
                )}
              </div>
            );
          })()}
          <div className={styles.zoomControls}>
            <IconButton icon="minus" size={12} label="zoom out" onClick={() => void reactFlow.zoomOut()} />
            <span className={styles.zoomLabel}>{viewportLabel}</span>
            <IconButton icon="plus" size={12} label="zoom in" onClick={() => void reactFlow.zoomIn()} />
            <IconButton icon="maximize" size={12} label="fit view" onClick={() => void reactFlow.fitView({ padding: 0.15 })} />
          </div>
        </div>

        {

}
        {selectedBranch ? (
          <TransitionPanel
            fromStep={selectedBranch.step}
            branches={selectedTable}
            selectedBranchId={selectedBranch.branch.id}
            stepIds={draft.steps.map((step) => step.id)}
            watchedStepIds={draft.steps.flatMap((s) => (s.detector !== undefined ? [s.detector.watch] : []))}
            onPatchBranch={(branchId, patch) => patchBranch(selectedBranch.step.id, branchId, patch)}
            onSelectBranch={(branchId) => {

              const target = selectedTable.find((b) => b.id === branchId)?.to;
              const firstEdgeId =
                target === undefined
                  ? null
                  : target.kind === "end"
                    ? `${branchId}::$end`
                    : (target.ids[0] !== undefined ? `${branchId}::${target.ids[0]}` : null);
              if (firstEdgeId !== null) setSelectedEdgeId(firstEdgeId);
            }}
            onAddBranch={(beforeIndex) => addBranchAt(selectedBranch.step.id, beforeIndex)}
            onAddElse={() => addElseAt(selectedBranch.step.id)}
            onSetMode={(always) => setTableMode(selectedBranch.step.id, selectedBranch.branch.id, always)}
            onRemoveBranch={(branchId) => {
              removeBranch(selectedBranch.step.id, branchId);
              if (branchId === selectedBranch.branch.id) setSelectedEdgeId(null);
            }}
          />
        ) : selected ? (
          <StepInspector
            server={server}
            onOpenTemplate={requestOpenTemplate}
            draft={draft}
            step={selected}
            tab={tab}
            onTabChange={setTab}
            metadata={metadata}
            validationIssues={hasErrors ? errorIssues.filter((issue) => issue.step_id === selected.id) : []}
            onPatchStep={(patch) => patchStep(selected.id, patch)}
            onRemoveStep={() => removeStep(selected.id)}
          />
        ) : (
          <TemplateSettingsPanel
            draft={draft}
            onPatch={patchDraft}
            focusSection={focusSection}
            focusRequest={focusRequest}
          />
        )}
      </div>

      {


}
      <footer className={styles.statusbar}>
        <span className={styles.counts}>
          {draft.steps.length} STEPS · {countAllBranches(draft)} BRANCHES
        </span>
        {unavailable ? (
          <span className={styles.statusWarn}>⚠ Validation service unavailable (you can still save; the server does the final check)</span>
        ) : hasErrors ? (
          <>
            {canLocateIssue(currentIssue) ? (
              <button type="button" className={styles.issueButton} title={blockingIssue ?? undefined} onClick={() => locateIssue(currentIssue)}>
                ✗ {issueIndex + 1} / {issues.length} · {blockingIssue}
              </button>
            ) : (
              <span className={styles.statusError} title={blockingIssue ?? undefined}>✗ {issueIndex + 1} / {issues.length} · {blockingIssue}</span>
            )}
            {canLocateIssue(currentIssue) && <button type="button" className={styles.issueAction} onClick={() => locateIssue(currentIssue)}>Locate</button>}
            {issues.length > 1 && <button type="button" className={styles.issueAction} onClick={() => {
              const next = (issueIndex + 1) % issues.length;
              setIssueSelection({ body: serializedBody ?? "", index: next });
              locateIssue(issues[next]);
            }}>Next →</button>}
          </>
        ) : hasWarnings && !fixture?.hideWarnings ? (
          <>
            {canLocateIssue(currentIssue) ? (
              <button type="button" className={`${styles.issueButton} ${styles.warningIssue}`} title={blockingIssue ?? undefined} onClick={() => locateIssue(currentIssue)}>
                ⚠ {issueIndex + 1} / {issues.length} · {blockingIssue}
              </button>
            ) : (
              <span className={styles.statusWarn} title={blockingIssue ?? undefined}>⚠ {issueIndex + 1} / {issues.length} · {blockingIssue}</span>
            )}
            {canLocateIssue(currentIssue) && <button type="button" className={`${styles.issueAction} ${styles.warningIssue}`} onClick={() => locateIssue(currentIssue)}>Locate</button>}
            {issues.length > 1 && <button type="button" className={`${styles.issueAction} ${styles.warningIssue}`} onClick={() => {
              const next = (issueIndex + 1) % issues.length;
              setIssueSelection({ body: serializedBody ?? "", index: next });
              if (canLocateIssue(issues[next])) locateIssue(issues[next]);
            }}>Next →</button>}
          </>
        ) : (
          <span className={styles.statusOk}>✓ VALID</span>
        )}
      </footer>

      {}
      <ConfirmModal
        open={terminalConfirm !== null}
        onClose={() => setTerminalConfirm(null)}
        title="Delete END node"
        confirmLabel="Delete node"
        onConfirm={() => {
          if (terminalConfirm) deleteTerminalNode(terminalConfirm.id);
        }}
      >
        {terminalConfirm?.ruleCount} branch{terminalConfirm?.ruleCount === 1 ? "" : "es"} pointing at this terminal
        will be kept and still run — the canvas just stops showing the node and its lines.
      </ConfirmModal>

    </div>
  );
}


export function TemplateMissing({ name }: { name: string }) {
  const navigate = useNavigate();
  return (
    <div className={styles.editor}>
      <header className={styles.topbar}>
        <IconButton icon="arrow-left" size={14} label="back to templates" onClick={() => navigate("/settings/templates")} />
        <span className={styles.title}>
          <span className={styles.titleDim}>TEMPLATES</span>
          <span className={styles.titleSep}>/</span>
          <span className={styles.titleName}>{name}</span>
        </span>
      </header>
      <div className={styles.missing}>
        <span className="text-note">template not found — it may have been deleted</span>
        <Button variant="ghost" onClick={() => navigate("/settings/templates")}>
          back to templates
        </Button>
      </div>
    </div>
  );
}

export function TemplateEditor(props: TemplateEditorProps) {
  return (
    <ReactFlowProvider>
      <TemplateEditorBody {...props} />
    </ReactFlowProvider>
  );
}
