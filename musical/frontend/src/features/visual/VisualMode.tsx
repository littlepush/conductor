import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties, PointerEvent, WheelEvent } from "react";

import { ScrollViewport } from "../../components/ScrollViewport";
import { getTurn, isTerminalTurnStatus } from "../../lib/api/turns";
import type { Job, ServerEntry, Turn } from "../../lib/api/types";
import { ensureTurnHistoryFor } from "../../lib/ws/client";
import { useFileViewerStore } from "../../stores/fileViewer";
import {
  flushScroll,
  saveScrollThrottled,
  selectInstanceUi,
  useInstanceUiStore,
} from "../../stores/instanceUi";
import type { SessionTimeline, TurnTimeline, VisualChunk } from "../console/timeline/model";
import { useTimelineStore } from "../console/timeline/store";
import {
  PROVIDER_RADIUS,
  SCENE_HEIGHT,
  SCENE_WIDTH,
  ballisticMotion,
  buildVisualScene,
  chunkAppearance,
  chunkSurfacePoint,
  completedRecords,
  currentFinalResponse,
  currentUserInput,
  fitCameraToPoints,
  hasNewCompletedRecord,
  isExecutionListJob,
  isProviderJob,
  isSubTemplateJob,
  jobCounts,
  messageObjectId,
  missingChunkHistoryCount,
  overflowObjectId,
  projectWorldPoint,
  subTemplateCallJobs,
  turnElapsed,
  usageRows,
  visualChunks,
} from "./model";
import type {
  CompletedRecord,
  SceneCamera,
  SceneObject,
  SceneRegion,
  SceneViewport,
  WorldPoint,
} from "./model";
import styles from "./VisualMode.module.css";

interface VisualModeProps {
  timeline: SessionTimeline | undefined;
  now: number;
  onOpenMessage: () => void;
  server: ServerEntry;
  sessionId: string;
  instanceKey: string;
  enableHistoryLoad: boolean;
  connectionState: "online" | "reconnecting" | "offline";
}

type PointStyle = CSSProperties & {
  "--x": string;
  "--y": string;
  "--projection-scale": string;
};

type CubeStyle = CSSProperties & {
  "--size": string;
  "--x25": string;
  "--y25": string;
  "--x50": string;
  "--y50": string;
  "--x75": string;
  "--y75": string;
  "--x100": string;
  "--y100": string;
  "--duration": string;
  "--rotation": string;
};

interface FlightChunk {
  chunk: VisualChunk;
}

type SelectedDetail =
  | { type: "record"; record: CompletedRecord }
  | { type: "chunk"; chunk: VisualChunk };

function latestEntry(timeline: SessionTimeline | undefined): TurnTimeline | null {
  const id = timeline?.order[timeline.order.length - 1];
  return id ? (timeline?.turns[id] ?? null) : null;
}

function safeSvgId(value: string): string {
  return value.replace(/[^a-zA-Z0-9_-]/g, "-");
}

function CrystalGraphic({ id, provider }: { id: string; provider: boolean }) {
  const gradientId = `crystal-${safeSvgId(id)}`;
  return (
    <svg className={styles.crystal} viewBox="0 0 100 100" aria-hidden="true">
      <defs>
        <radialGradient id={gradientId} cx="32%" cy="24%" r="74%">
          <stop offset="0" stopColor="var(--text-primary)" />
          <stop offset="0.12" stopColor={provider ? "var(--accent)" : "var(--info)"} />
          <stop offset="0.56" stopColor={provider ? "var(--accent-soft)" : "var(--info)"} stopOpacity="0.72" />
          <stop offset="1" stopColor="var(--bg-inset)" />
        </radialGradient>
      </defs>
      <circle className={styles.crystalBody} cx="50" cy="50" r="47" fill={`url(#${gradientId})`} />
      {provider ? (
        <g className={styles.crystalFacets}>
          <path d="M50 4 72 18 72 47 50 61 28 47 28 18Z" />
          <path d="M28 47 50 61 50 96 24 79Z" />
          <path d="M72 47 50 61 50 96 76 79Z" />
          <path d="M28 18 50 32 72 18" />
          <path d="M50 32V61" />
        </g>
      ) : null}
      <ellipse className={styles.crystalGlint} cx="31" cy="24" rx="9" ry="6" />
    </svg>
  );
}

function ProviderCrystal({ region, camera, selected, onSelect }: {
  region: SceneRegion;
  camera: SceneCamera;
  selected: boolean;
  onSelect: () => void;
}) {
  const label = region.job.provider
    || region.job.agent
    || region.job.step_type
    || region.job.kind
    || region.job.step_id
    || "Execution";
  const stepName = region.job.step_id || region.job.kind || "Step not reported";
  const point = projectWorldPoint(region.center, camera);
  return (
    <button
      type="button"
      className={`${styles.sceneObject} ${styles.provider} ${region.active ? styles.providerActive : styles.providerStill} ${selected ? styles.selectedObject : ""}`}
      style={{
        "--x": `${point.x}px`,
        "--y": `${point.y}px`,
        "--projection-scale": String(point.scale),
        zIndex: Math.round(10_000 - point.depth),
      } as PointStyle}
      aria-label={`${label}, ${stepName}, ${region.job.status} provider job`}
      onClick={onSelect}
    >
      <span className={styles.upright}>
        <CrystalGraphic id={`provider-${region.job.job_id}`} provider />
        <span className={styles.objectLabel}>{label}</span>
        <span className={styles.objectStep}>{stepName}</span>
        <span className={styles.objectStatus}>{region.job.status}</span>
      </span>
    </button>
  );
}

function ExecutionMarker({ region, camera, selected, onSelect }: {
  region: SceneRegion;
  camera: SceneCamera;
  selected: boolean;
  onSelect: () => void;
}) {
  const controlProviders = new Set(["human", "for_each", "loop_count_detector", "sub_template"]);
  const type = region.job.step_type
    || (controlProviders.has(region.job.provider ?? "") ? region.job.provider : null)
    || region.job.kind
    || "execution";
  const summary = region.job.execution_summary;
  const markerText = (job: Job): string => {
    if (type === "for_each" && summary?.type === "for_each" && summary.total != null) {
      if (summary.has_item === false) return `DONE · ${summary.total}`;
      const position = summary.index != null ? String(summary.index + 1) : "—";
      return `${position} / ${summary.total}`;
    }
    if (type === "loop_count_detector" && summary?.type === "loop_count_detector"
      && summary.count != null && summary.limit != null) {
      return `${summary.count} / ${summary.limit}`;
    }
    if (type === "human") return "?";
    if (type === "sub_template") return "CALL";
    return job.step_id || "DATA";
  };
  const marker = type === "human"
    ? { kind: "wait marker", text: "?", className: styles.waitMarker }
    : type === "for_each" || type === "loop_count_detector"
      ? { kind: "data marker", text: markerText(region.job), className: styles.dataMarker }
      : { kind: "call marker", text: "CALL", className: styles.callMarker };
  const point = projectWorldPoint(region.center, camera);
  return (
    <button
      type="button"
      className={`${styles.sceneObject} ${marker.className} ${selected ? styles.selectedObject : ""}`}
      style={{
        "--x": `${point.x}px`,
        "--y": `${point.y}px`,
        "--projection-scale": String(point.scale),
        zIndex: Math.round(10_000 - point.depth),
      } as PointStyle}
      aria-label={`${type}, ${region.job.status} ${marker.kind}`}
      onClick={onSelect}
    >
      <span className={styles.upright}>
        <span className={styles.markerGlyph} aria-hidden="true">{marker.text}</span>
        <span className={styles.objectLabel}>{type}</span>
        <span className={styles.objectStatus}>{region.job.status}</span>
      </span>
    </button>
  );
}

function TargetCrystal({ object, camera, selected, onSelect }: {
  object: SceneObject;
  camera: SceneCamera;
  selected: boolean;
  onSelect: () => void;
}) {
  const point = projectWorldPoint(object.position, camera);
  return (
    <button
      type="button"
      className={`${styles.sceneObject} ${styles.target} ${styles[`target${object.kind[0].toUpperCase()}${object.kind.slice(1)}`]} ${selected ? styles.selectedObject : ""}`}
      style={{
        "--x": `${point.x}px`,
        "--y": `${point.y}px`,
        "--projection-scale": String(point.scale),
        zIndex: Math.round(10_000 - point.depth),
      } as PointStyle}
      aria-label={`${object.label}, ${object.status}`}
      onClick={onSelect}
    >
      <span className={styles.upright}>
        <CrystalGraphic id={object.id} provider={false} />
        <span className={styles.objectLabel}>{object.label}</span>
        <span className={styles.objectStatus}>{object.status}</span>
      </span>
    </button>
  );
}

function flightMotion(chunk: VisualChunk, source: SceneRegion, target: SceneObject) {
  const sourcePoint = { ...source.center, y: PROVIDER_RADIUS * 1.45 };
  const directionX = target.position.x - source.center.x;
  const directionZ = target.position.z - source.center.z;
  const length = Math.max(1, Math.hypot(directionX, directionZ));
  const destination = chunkSurfacePoint(chunk.eventId, target.position);
  sourcePoint.x += (directionX / length) * (PROVIDER_RADIUS * 0.82);
  sourcePoint.z += (directionZ / length) * (PROVIDER_RADIUS * 0.82);
  return { sourcePoint, motion: ballisticMotion(PROVIDER_RADIUS, sourcePoint, destination) };
}

function flightStyle(chunk: VisualChunk, source: SceneRegion, target: SceneObject, camera: SceneCamera): CubeStyle {
  const { sourcePoint, motion } = flightMotion(chunk, source, target);
  const start = projectWorldPoint(sourcePoint, camera);
  const relative = motion.samples.map((sample) => {
    const point = projectWorldPoint(sample, camera);
    return { x: point.x - start.x, y: point.y - start.y };
  });
  const appearance = chunkAppearance(chunk.eventId);
  return {
    left: start.x,
    top: start.y,
    "--size": `${Math.max(3, appearance.size * start.scale)}px`,
    "--x25": `${relative[1].x}px`,
    "--y25": `${relative[1].y}px`,
    "--x50": `${relative[2].x}px`,
    "--y50": `${relative[2].y}px`,
    "--x75": `${relative[3].x}px`,
    "--y75": `${relative[3].y}px`,
    "--x100": `${relative[4].x}px`,
    "--y100": `${relative[4].y}px`,
    "--duration": `${motion.durationMs}ms`,
    "--rotation": `${appearance.rotation + 180}deg`,
  };
}

function SurfaceCube({ chunk, target, camera, onSelect }: {
  chunk: VisualChunk;
  target: SceneObject;
  camera: SceneCamera;
  onSelect: () => void;
}) {
  const appearance = chunkAppearance(chunk.eventId);
  const targetPoint = projectWorldPoint(chunkSurfacePoint(chunk.eventId, target.position), camera);
  const size = Math.max(3, appearance.size * targetPoint.scale);
  return (
    <button
      type="button"
      className={styles.surfaceCube}
      style={{
        left: targetPoint.x,
        top: targetPoint.y,
        width: size,
        height: size,
        transform: `rotate(${appearance.rotation}deg)`,
        zIndex: Math.round(10_000 - targetPoint.depth) + 1,
      }}
      title={chunk.text || `${chunk.role} output block`}
      aria-label={`Output block ${chunk.eventId}`}
      onClick={onSelect}
    />
  );
}

function groundLines(camera: SceneCamera) {
  const lines: Array<{ id: string; from: WorldPoint; to: WorldPoint }> = [];
  for (let x = -200; x <= SCENE_WIDTH + 200; x += 100) {
    lines.push({ id: `x-${x}`, from: { x, y: 0, z: -180 }, to: { x, y: 0, z: SCENE_HEIGHT + 220 } });
  }
  for (let z = -180; z <= SCENE_HEIGHT + 220; z += 80) {
    lines.push({ id: `z-${z}`, from: { x: -200, y: 0, z }, to: { x: SCENE_WIDTH + 200, y: 0, z } });
  }
  return lines.map((line) => ({
    id: line.id,
    from: projectWorldPoint(line.from, camera),
    to: projectWorldPoint(line.to, camera),
  }));
}

function targetKey(chunk: VisualChunk): string {
  return messageObjectId(chunk.messageId, chunk.role, chunk.jobId, chunk.subagent);
}

function chunkTarget(chunk: VisualChunk, objectById: Map<string, SceneObject>): SceneObject | undefined {
  return objectById.get(targetKey(chunk)) ?? objectById.get(overflowObjectId(chunk.jobId));
}

function newestRecordTime(records: CompletedRecord[]): string | null {
  return records.reduce<string | null>(
    (latest, record) => latest == null || record.endedAt > latest ? record.endedAt : latest,
    null,
  );
}

function dataUpdatedAt(entry: TurnTimeline): string | null {
  const timestamps = [
    entry.turn.finished_at,
    entry.turn.started_at,
    entry.turn.created_at,
    ...entry.messages.flatMap((message) => [message.ended_at, message.started_at]),
    ...(entry.visualChunks ?? []).map((chunk) => chunk.ts),
    ...entry.jobs.flatMap((job) => [job.finished_at, job.started_at, job.created_at]),
    ...entry.toolCalls.flatMap((tool) => [tool.ended_at, tool.started_at]),
    ...entry.humanRequests.flatMap((request) => [request.closedAt, request.ts]),
    ...entry.usage.map((point) => point.ts),
    ...(entry.artifacts ?? []).flatMap((artifact) => [artifact.consumed_at, artifact.created_at]),
    ...(entry.transitions ?? []).map((transition) => transition.created_at),
  ].filter((value): value is string => Boolean(value));
  return timestamps.reduce<string | null>((latest, value) => {
    const time = new Date(value).getTime();
    if (!Number.isFinite(time)) return latest;
    return latest === null || time > new Date(latest).getTime() ? value : latest;
  }, null);
}

interface RelativeRect {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

function relativeVisibleRect(element: Element | null, root: DOMRect): RelativeRect | null {
  if (!(element instanceof HTMLElement)) return null;
  const rect = element.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return null;
  return {
    left: Math.max(0, rect.left - root.left),
    top: Math.max(0, rect.top - root.top),
    right: Math.min(root.width, rect.right - root.left),
    bottom: Math.min(root.height, rect.bottom - root.top),
  };
}

function measuredSceneViewport(
  root: HTMLElement | null,
  records: HTMLElement | null,
  turnInfo: HTMLElement | null,
  controls: HTMLElement | null,
): SceneViewport | undefined {
  if (!root) return undefined;
  const rootRect = root.getBoundingClientRect();
  if (rootRect.width <= 0 || rootRect.height <= 0) return undefined;
  const recordsRect = relativeVisibleRect(records, rootRect);
  const turnInfoRect = relativeVisibleRect(turnInfo, rootRect);
  const controlsRect = relativeVisibleRect(controls, rootRect);
  const composer = root.parentElement
    ? [...root.parentElement.children].find((element) =>
        element !== root && element.hasAttribute("data-visual-overlay")) ?? null
    : null;
  const composerRect = relativeVisibleRect(composer, rootRect);
  // S2.11 uses the shared 12 px spacing token between fitted objects and overlays.
  const gap = 12;
  const top = Math.max(gap, (controlsRect?.bottom ?? 0) + gap);
  const bottom = Math.min(rootRect.height - gap, (composerRect?.top ?? rootRect.height) - gap);
  const right = Math.min(rootRect.width - gap, (turnInfoRect?.left ?? rootRect.width) - gap);
  const candidates: RelativeRect[] = [
    {
      left: (recordsRect?.right ?? 0) + gap,
      top,
      right,
      bottom,
    },
    {
      left: gap,
      top: Math.max(top, (recordsRect?.bottom ?? 0) + gap),
      right,
      bottom,
    },
  ].filter((candidate) => candidate.right > candidate.left && candidate.bottom > candidate.top);
  const selected = candidates.sort((left, rightCandidate) =>
    (rightCandidate.right - rightCandidate.left) * (rightCandidate.bottom - rightCandidate.top)
    - (left.right - left.left) * (left.bottom - left.top))[0];
  if (!selected) return undefined;
  const worldOffsetX = (rootRect.width - SCENE_WIDTH) / 2;
  const worldOffsetY = (rootRect.height - SCENE_HEIGHT) / 2;
  return {
    left: selected.left - worldOffsetX,
    top: selected.top - worldOffsetY,
    right: selected.right - worldOffsetX,
    bottom: selected.bottom - worldOffsetY,
  };
}

function attachmentStoredName(uri: string, fallback: string): string {
  const segment = uri.split("/").filter(Boolean).at(-1);
  if (!segment) return fallback;
  try {
    return decodeURIComponent(segment);
  } catch {
    return segment;
  }
}

function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() =>
    typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReduced(query.matches);
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return reduced;
}

export function VisualMode({
  timeline,
  now,
  onOpenMessage,
  server,
  sessionId,
  instanceKey,
  enableHistoryLoad,
  connectionState,
}: VisualModeProps) {
  const arenaRef = useRef<HTMLElement>(null);
  const recordsRef = useRef<HTMLElement>(null);
  const turnInfoRef = useRef<HTMLElement>(null);
  const cameraControlsRef = useRef<HTMLDivElement>(null);
  const detailBackdropRef = useRef<HTMLDivElement>(null);
  const detailPanelRef = useRef<HTMLElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);
  const dragRef = useRef<{ x: number; y: number; camera: SceneCamera } | null>(null);
  const knownChunksRef = useRef(new Set<string>());
  const knownTurnRef = useRef<string | null>(null);
  const flightTimersRef = useRef(new Map<string, number>());
  const previousRecordIdsRef = useRef(new Set<string>());
  const recordTimerRef = useRef<number | null>(null);
  const readingAnchorRef = useRef<{ id: string; top: number } | null>(null);
  const recordPositionsRef = useRef(new Map<string, number>());
  const recordBaselineReadyRef = useRef(false);
  const restoredRecordScrollRef = useRef(false);
  const ensuredTurnsRef = useRef(new Set<string>());
  const finalResponseRequestRef = useRef(0);
  const storedUi = useInstanceUiStore((state) => selectInstanceUi(state, instanceKey));
  const saveInstanceUi = useInstanceUiStore((state) => state.save);
  const [camera, setCamera] = useState<SceneCamera>(storedUi.visualCamera);
  const [followLive, setFollowLive] = useState(storedUi.visualFollowLive);
  const [selectedObjectId, setSelectedObjectId] = useState<string | null>(storedUi.visualSelectedObjectId);
  const [expandedCallJobId, setExpandedCallJobId] = useState<string | null>(null);
  const [viewedTurnId, setViewedTurnId] = useState<string | null>(storedUi.visualTurnId);
  const [selectedDetail, setSelectedDetail] = useState<SelectedDetail | null>(null);
  const [selectedRecordId, setSelectedRecordId] = useState<string | null>(null);
  const [finalResponseRead, setFinalResponseRead] = useState<{
    turnId: string;
    status: "loading" | "loaded" | "error";
    turn: Turn | null;
  } | null>(null);
  const [lastConnectedNow, setLastConnectedNow] = useState(now);
  const [inFlight, setInFlight] = useState<FlightChunk[]>([]);
  const [followingRecords, setFollowingRecords] = useState(storedUi.visualFollowingRecords);
  const [unreadRecords, setUnreadRecords] = useState(storedUi.visualUnreadRecords);
  const [recentRecordIds, setRecentRecordIds] = useState(new Set<string>());
  const [narrowDrawer, setNarrowDrawer] = useState<"messages" | "info" | null>(null);
  const newestRecordAtRef = useRef(storedUi.visualNewestRecordAt);
  const reducedMotion = useReducedMotion();

  const latest = latestEntry(timeline);
  const entry = !followLive && viewedTurnId && timeline?.turns[viewedTurnId]
    ? timeline.turns[viewedTurnId]
    : latest;
  const displayEntry = useMemo(
    () => entry && finalResponseRead?.turnId === entry.turn.turn_id && finalResponseRead.turn
      ? {
          ...entry,
          turn: {
            ...entry.turn,
            response: entry.turn.response ?? finalResponseRead.turn.response,
          },
        }
      : entry,
    [entry, finalResponseRead],
  );
  const [observedEntry, setObservedEntry] = useState(displayEntry);
  const [observedDataUpdate, setObservedDataUpdate] = useState<{
    turnId: string;
    value: string | null;
  } | null>(() => displayEntry
    ? {
        turnId: displayEntry.turn.turn_id,
        value: connectionState === "online"
          ? new Date(now).toISOString()
          : dataUpdatedAt(displayEntry),
      }
    : null);
  if (displayEntry !== observedEntry) {
    setObservedEntry(displayEntry);
    setObservedDataUpdate(displayEntry
      ? {
          turnId: displayEntry.turn.turn_id,
          value: connectionState === "online"
            || observedEntry?.turn.turn_id === displayEntry.turn.turn_id
            ? new Date(now).toISOString()
            : dataUpdatedAt(displayEntry),
        }
      : null);
  }
  const scene = useMemo(
    () => (entry
      ? buildVisualScene(entry, selectedObjectId, expandedCallJobId)
      : { regions: [], objects: [] }),
    [entry, expandedCallJobId, selectedObjectId],
  );
  const expandedCallJobIds = useMemo(() => {
    if (!entry || !expandedCallJobId) return new Set<string>();
    const parent = entry.jobs.find((job) => job.job_id === expandedCallJobId);
    return new Set(parent ? subTemplateCallJobs(entry, parent).map((job) => job.job_id) : []);
  }, [entry, expandedCallJobId]);
  const displayTimeline = useMemo<SessionTimeline | undefined>(() => {
    if (!timeline || !displayEntry || displayEntry === entry) return timeline;
    return {
      ...timeline,
      turns: { ...timeline.turns, [displayEntry.turn.turn_id]: displayEntry },
    };
  }, [displayEntry, entry, timeline]);
  const records = useMemo(() => completedRecords(displayTimeline), [displayTimeline]);
  const currentInput = displayEntry ? currentUserInput(displayEntry) : null;
  const finalResponse = displayEntry ? currentFinalResponse(displayEntry) : null;
  const currentInputId = currentInput?.id ?? null;
  const visibleRecords = useMemo(
    () => currentInputId ? records.filter((record) => record.id !== currentInputId) : records,
    [currentInputId, records],
  );
  const chunks = entry ? visualChunks(entry) : [];
  const chunksKey = chunks.map((chunk) => chunk.eventId).join("\u0000");
  const recordsKey = visibleRecords.map((record) => record.id).join("\u0000");
  const active = scene.regions
    .filter((region) => region.active && isProviderJob(region.job))
    .map((region) => region.job);
  const activeJobId = active.length === 1 ? active[0].job_id : null;
  const activeCount = active.length;
  const counts = entry ? jobCounts(entry) : {};
  const usage = entry ? usageRows(entry.turn.usage) : [];
  const reportedTotal = usage.reduce((total, row) => total + (row.value ?? 0), 0);
  const hasReportedUsage = usage.some((row) => row.value != null);
  const usagePartial = usage.some((row) => row.value == null);
  const executions = entry
    ? entry.jobs.filter(isExecutionListJob).sort((left, right) => (right.seq ?? 0) - (left.seq ?? 0))
    : [];
  const waitingJobs = entry?.jobs.filter((job) => job.status === "waiting_human") ?? [];
  const waitingCount = waitingJobs.length || (entry?.turn.wait_kind || entry?.turn.waiting_request ? 1 : 0);
  const missingChunkHistories = entry ? missingChunkHistoryCount(entry) : 0;
  const objectById = useMemo(() => new Map(scene.objects.map((object) => [object.id, object])), [scene.objects]);
  const regionByJob = useMemo(() => new Map(scene.regions.map((region) => [region.job.job_id, region])), [scene.regions]);
  const projectedGround = useMemo(() => groundLines(camera), [camera]);

  const readFinalResponse = useCallback(async (turnId: string) => {
    const requestId = finalResponseRequestRef.current + 1;
    finalResponseRequestRef.current = requestId;
    setFinalResponseRead({ turnId, status: "loading", turn: null });
    try {
      const turn = await getTurn(server, sessionId, turnId);
      if (finalResponseRequestRef.current !== requestId) return;
      setFinalResponseRead({ turnId, status: "loaded", turn });
    } catch {
      if (finalResponseRequestRef.current !== requestId) return;
      setFinalResponseRead({ turnId, status: "error", turn: null });
    }
  }, [server, sessionId]);

  useEffect(() => {
    if (
      !enableHistoryLoad
      || connectionState !== "online"
      || !entry
      || entry.turn.response
      || !isTerminalTurnStatus(entry.turn.status)
      || finalResponseRead?.turnId === entry.turn.turn_id
    ) return;
    const frame = window.requestAnimationFrame(() => {
      void readFinalResponse(entry.turn.turn_id);
    });
    return () => window.cancelAnimationFrame(frame);
  }, [connectionState, enableHistoryLoad, entry, finalResponseRead?.turnId, readFinalResponse]);

  useEffect(() => {
    if (connectionState !== "online") return;
    const frame = window.requestAnimationFrame(() => setLastConnectedNow(now));
    return () => window.cancelAnimationFrame(frame);
  }, [connectionState, now]);

  useEffect(() => {
    if (!enableHistoryLoad || !timeline) return;
    const frame = window.requestAnimationFrame(() => {
      for (const turnId of timeline.order) {
        if (ensuredTurnsRef.current.has(turnId)) continue;
        const turn = timeline.turns[turnId]?.turn;
        if (!turn) continue;
        useTimelineStore.getState().hydrateTurn(server, sessionId, turnId);
        ensureTurnHistoryFor(server.id, sessionId, turn);
        ensuredTurnsRef.current.add(turnId);
      }
    });
    return () => window.cancelAnimationFrame(frame);
  }, [enableHistoryLoad, server, sessionId, timeline]);

  useLayoutEffect(() => {
    const currentChunks = entry ? visualChunks(entry) : [];
    const turnId = entry?.turn.turn_id ?? null;
    if (knownTurnRef.current !== turnId) {
      for (const timer of flightTimersRef.current.values()) window.clearTimeout(timer);
      flightTimersRef.current.clear();
      knownTurnRef.current = turnId;
      knownChunksRef.current = new Set(currentChunks.map((chunk) => chunk.eventId));
      setInFlight([]);
      return;
    }
    const fresh = currentChunks
      .filter((chunk) => chunk.live === true && !knownChunksRef.current.has(chunk.eventId))
      .slice(-96);
    currentChunks.forEach((chunk) => knownChunksRef.current.add(chunk.eventId));
    if (fresh.length === 0 || reducedMotion) return;
    const animated = fresh.filter((chunk) =>
      chunkTarget(chunk, objectById) && chunk.jobId && regionByJob.has(chunk.jobId));
    if (animated.length === 0) return;
    setInFlight((current) => [...current, ...animated.map((chunk) => ({ chunk }))].slice(-96));
    for (const chunk of animated) {
      const target = chunkTarget(chunk, objectById);
      const source = chunk.jobId ? regionByJob.get(chunk.jobId) : null;
      const duration = target && source ? flightMotion(chunk, source, target).motion.durationMs : 0;
      const timer = window.setTimeout(() => {
        setInFlight((current) => current.filter((item) => item.chunk.eventId !== chunk.eventId));
        flightTimersRef.current.delete(chunk.eventId);
      }, duration + 120);
      flightTimersRef.current.set(chunk.eventId, timer);
    }
  }, [chunksKey, entry, objectById, reducedMotion, regionByJob]);

  useEffect(() => () => {
    for (const timer of flightTimersRef.current.values()) window.clearTimeout(timer);
    if (recordTimerRef.current != null) window.clearTimeout(recordTimerRef.current);
    flushScroll(instanceKey, "visualRecordScroll");
  }, [instanceKey]);

  const recordScroller = useCallback(
    () => recordsRef.current?.querySelector<HTMLElement>(".overlay-scroll") ?? null,
    [],
  );
  const captureReadingAnchor = useCallback(() => {
    const scroller = recordScroller();
    if (!scroller) return;
    const viewportTop = scroller.getBoundingClientRect().top;
    const firstVisible = [...scroller.querySelectorAll<HTMLElement>("[data-record-id]")]
      .find((element) => element.getBoundingClientRect().bottom > viewportTop);
    readingAnchorRef.current = firstVisible
      ? { id: firstVisible.dataset.recordId ?? "", top: firstVisible.getBoundingClientRect().top }
      : null;
  }, [recordScroller]);

  useLayoutEffect(() => {
    if (recordBaselineReadyRef.current) return;
    previousRecordIdsRef.current = new Set(visibleRecords.map((record) => record.id));
    const currentNewest = newestRecordTime(visibleRecords);
    if (currentNewest && currentNewest !== newestRecordAtRef.current) {
      newestRecordAtRef.current = currentNewest;
      saveInstanceUi(instanceKey, { visualNewestRecordAt: currentNewest });
    }
    recordBaselineReadyRef.current = true;
  }, [instanceKey, saveInstanceUi, visibleRecords]);

  useLayoutEffect(() => {
    const scroller = recordScroller();
    if (!scroller) return;
    if (!restoredRecordScrollRef.current) {
      scroller.scrollTop = storedUi.visualRecordScroll;
      restoredRecordScrollRef.current = true;
      captureReadingAnchor();
      return;
    }
    if (!followingRecords && readingAnchorRef.current) {
      const anchor = readingAnchorRef.current;
      const element = scroller.querySelector<HTMLElement>(`[data-record-id="${CSS.escape(anchor.id)}"]`);
      if (element) scroller.scrollTop += element.getBoundingClientRect().top - anchor.top;
    }
    captureReadingAnchor();
  }, [captureReadingAnchor, followingRecords, recordScroller, recordsKey, storedUi.visualRecordScroll]);

  useLayoutEffect(() => {
    const scroller = recordScroller();
    if (!scroller) return;
    const hasNewCompletion = hasNewCompletedRecord(
      visibleRecords,
      previousRecordIdsRef.current,
      newestRecordAtRef.current,
    );
    const next = new Map<string, number>();
    for (const element of scroller.querySelectorAll<HTMLElement>("[data-record-id]")) {
      const id = element.dataset.recordId;
      if (!id) continue;
      const top = element.getBoundingClientRect().top;
      next.set(id, top);
      const previousTop = recordPositionsRef.current.get(id);
      const delta = previousTop == null ? 0 : previousTop - top;
      if (hasNewCompletion && !reducedMotion && Math.abs(delta) >= 1 && typeof element.animate === "function") {
        element.animate(
          [{ transform: `translateY(${delta}px)` }, { transform: "translateY(0)" }],
          { duration: 200, easing: "ease-out" },
        );
      }
    }
    recordPositionsRef.current = next;
  }, [recordScroller, recordsKey, reducedMotion, visibleRecords]);

  useEffect(() => {
    const previous = previousRecordIdsRef.current;
    const added = visibleRecords.filter((record) => !previous.has(record.id));
    previousRecordIdsRef.current = new Set(visibleRecords.map((record) => record.id));
    const previousNewest = newestRecordAtRef.current;
    const currentNewest = newestRecordTime(visibleRecords);
    const genuinelyNew = added.filter((record) =>
      hasNewCompletedRecord([record], previous, previousNewest));
    if (currentNewest && (previousNewest == null || currentNewest > previousNewest)) {
      newestRecordAtRef.current = currentNewest;
      saveInstanceUi(instanceKey, { visualNewestRecordAt: currentNewest });
    }
    if (genuinelyNew.length === 0) return;
    if (followingRecords) {
      recordScroller()?.scrollTo({ top: 0, behavior: reducedMotion ? "auto" : "smooth" });
      setRecentRecordIds(new Set(genuinelyNew.map((record) => record.id)));
      if (recordTimerRef.current != null) window.clearTimeout(recordTimerRef.current);
      recordTimerRef.current = window.setTimeout(() => setRecentRecordIds(new Set()), 260);
    } else {
      setUnreadRecords((count) => count + genuinelyNew.length);
    }
  }, [recordsKey, visibleRecords, followingRecords, instanceKey, recordScroller, reducedMotion, saveInstanceUi]);

  useEffect(() => {
    saveInstanceUi(instanceKey, { visualFollowingRecords: followingRecords, visualUnreadRecords: unreadRecords });
  }, [followingRecords, instanceKey, saveInstanceUi, unreadRecords]);

  useEffect(() => {
    saveInstanceUi(instanceKey, {
      visualCamera: camera,
      visualFollowLive: followLive,
      visualSelectedObjectId: selectedObjectId,
      visualTurnId: viewedTurnId,
    });
  }, [camera, followLive, instanceKey, saveInstanceUi, selectedObjectId, viewedTurnId]);

  useEffect(() => {
    if (!followLive || !entry) return;
    const frame = window.requestAnimationFrame(() => {
      if (activeJobId) {
        const region = scene.regions.find((item) => item.job.job_id === activeJobId);
        if (region) {
          setSelectedObjectId(`job:${region.job.job_id}`);
          setCamera({ zoom: 0.82, yaw: 0, pitch: 54, panX: SCENE_WIDTH / 2 - region.center.x, panY: 35 });
        }
      } else {
        setCamera({ zoom: activeCount > 1 ? 0.76 : 0.88, yaw: 0, pitch: 54, panX: 0, panY: 35 });
      }
    });
    return () => window.cancelAnimationFrame(frame);
  }, [activeCount, activeJobId, entry, followLive, scene.regions]);

  const closeDetail = () => {
    setSelectedDetail(null);
    window.requestAnimationFrame(() => returnFocusRef.current?.focus());
  };
  const openDetail = (detail: SelectedDetail) => {
    returnFocusRef.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setSelectedDetail(detail);
  };

  useEffect(() => {
    if (!selectedDetail) return;
    const root = arenaRef.current;
    const backdrop = detailBackdropRef.current;
    const panel = detailPanelRef.current;
    if (!root || !backdrop || !panel) return;
    const background = [...root.children].filter((node) => node !== backdrop) as HTMLElement[];
    const previous = background.map((node) => ({ node, inert: node.inert, ariaHidden: node.getAttribute("aria-hidden") }));
    for (const node of background) {
      node.inert = true;
      node.setAttribute("aria-hidden", "true");
    }
    panel.querySelector<HTMLElement>("[data-detail-close]")?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeDetail();
        return;
      }
      if (event.key !== "Tab") return;
      const focusable = [...panel.querySelectorAll<HTMLElement>('button:not(:disabled), [href], [tabindex]:not([tabindex="-1"])')];
      if (focusable.length === 0) {
        event.preventDefault();
        panel.focus();
        return;
      }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      for (const item of previous) {
        item.node.inert = item.inert;
        if (item.ariaHidden == null) item.node.removeAttribute("aria-hidden");
        else item.node.setAttribute("aria-hidden", item.ariaHidden);
      }
    };
  }, [selectedDetail]);

  const selectForReading = () => {
    captureReadingAnchor();
    setFollowingRecords(false);
  };
  const followLatestRecords = () => {
    setFollowingRecords(true);
    setUnreadRecords(0);
    recordScroller()?.scrollTo({ top: 0, behavior: reducedMotion ? "auto" : "smooth" });
  };
  const focusRegion = (jobId: string, selectionId = `job:${jobId}`) => {
    const region = regionByJob.get(jobId);
    if (!region) return;
    setFollowLive(false);
    setSelectedObjectId(selectionId);
    setCamera({ zoom: 0.84, yaw: 0, pitch: 54, panX: SCENE_WIDTH / 2 - region.center.x, panY: 35 });
  };
  const locateJob = (jobId: string): boolean => {
    if (!entry) return false;
    const selectionId = `job:${jobId}`;
    const execution = entry.jobs.find((job) => job.job_id === jobId && isExecutionListJob(job));
    const subTemplateCall = execution ? isSubTemplateJob(execution) : false;
    if (subTemplateCall && expandedCallJobId === jobId) {
      setViewedTurnId(entry.turn.turn_id);
      setFollowLive(false);
      setExpandedCallJobId(null);
      setSelectedObjectId(null);
      return true;
    }
    const callJobs = subTemplateCall ? subTemplateCallJobs(entry, execution!) : [];
    const nextExpandedCallJobId = subTemplateCall && callJobs.length > 0 ? jobId : null;
    const targetScene = buildVisualScene(entry, selectionId, nextExpandedCallJobId);
    const region = targetScene.regions.find((item) => item.job.job_id === jobId);
    if (!region && !execution) return false;
    const callJobIds = new Set(callJobs.map((job) => job.job_id));
    const callRegions = targetScene.regions.filter((item) => callJobIds.has(item.job.job_id));
    const targetRegions = callRegions.length > 0 ? callRegions : region ? [region] : [];
    setViewedTurnId(entry.turn.turn_id);
    setFollowLive(false);
    setExpandedCallJobId(nextExpandedCallJobId);
    setSelectedObjectId(selectionId);
    if (targetRegions.length > 0) {
      const center = targetRegions.reduce(
        (total, item) => ({ x: total.x + item.center.x, z: total.z + item.center.z }),
        { x: 0, z: 0 },
      );
      center.x /= targetRegions.length;
      center.z /= targetRegions.length;
      setCamera({
        zoom: targetRegions.length > 1 ? 0.72 : 0.84,
        yaw: 0,
        pitch: 54,
        panX: SCENE_WIDTH / 2 - center.x,
        panY: 35 + (315 - center.z) * 0.2,
      });
    }
    return true;
  };
  const locateRecordObject = (record: CompletedRecord): boolean => {
    if (!record.objectId) return false;
    const targetEntry = timeline?.turns[record.turnId];
    if (!targetEntry) return false;
    const targetScene = buildVisualScene(targetEntry, record.objectId);
    const object = targetScene.objects.find((item) => item.id === record.objectId);
    if (!object) return false;
    setViewedTurnId(record.turnId);
    setFollowLive(false);
    setSelectedObjectId(object.id);
    setCamera({
      zoom: 0.94,
      yaw: 0,
      pitch: 54,
      panX: SCENE_WIDTH / 2 - object.position.x,
      panY: 35,
    });
    return true;
  };
  const showOverview = () => {
    setFollowLive(false);
    setCamera({ zoom: scene.regions.length > 1 ? 0.76 : 0.9, yaw: 0, pitch: 54, panX: 0, panY: 35 });
  };
  const fitScene = () => {
    const points = [
      ...scene.regions.map((region) => region.center),
      ...scene.objects.map((object) => object.position),
    ];
    const viewport = measuredSceneViewport(
      arenaRef.current,
      recordsRef.current,
      turnInfoRef.current,
      cameraControlsRef.current,
    );
    setCamera(fitCameraToPoints(points, viewport));
  };
  const toggleFollowLive = () => {
    const next = !followLive;
    setFollowLive(next);
    if (next) {
      setViewedTurnId(null);
      setExpandedCallJobId(null);
      setSelectedObjectId(null);
    }
  };
  const onPointerDown = (event: PointerEvent<HTMLElement>) => {
    if ((event.target as HTMLElement).closest("[data-visual-overlay], button")) return;
    dragRef.current = { x: event.clientX, y: event.clientY, camera };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const onPointerMove = (event: PointerEvent<HTMLElement>) => {
    const drag = dragRef.current;
    if (!drag) return;
    setFollowLive(false);
    setCamera({
      ...drag.camera,
      yaw: drag.camera.yaw + (event.clientX - drag.x) * 0.18,
      pitch: Math.max(28, Math.min(70, drag.camera.pitch - (event.clientY - drag.y) * 0.12)),
    });
  };
  const onPointerUp = (event: PointerEvent<HTMLElement>) => {
    dragRef.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  };
  const onWheel = (event: WheelEvent<HTMLElement>) => {
    if ((event.target as HTMLElement).closest("[data-visual-overlay]")) return;
    setFollowLive(false);
    setCamera((value) => ({ ...value, zoom: Math.min(1.3, Math.max(0.58, value.zoom - event.deltaY * 0.0008)) }));
  };

  if (!entry) return <div className={styles.empty}>Visual mode is ready when the session has a turn.</div>;

  const detailTitle = selectedDetail?.type === "record" ? selectedDetail.record.title : "Output block";
  const detailKind = selectedDetail?.type === "record" ? selectedDetail.record.kind : "chunk";
  const detailBody = selectedDetail?.type === "record"
    ? selectedDetail.record.body || "No content reported."
    : selectedDetail
      ? [
          `Event: ${selectedDetail.chunk.eventId}`,
          `Message: ${selectedDetail.chunk.messageId}`,
          `Job: ${selectedDetail.chunk.jobId ?? "Not reported"}`,
          `Producer: ${selectedDetail.chunk.subagent ?? "Main agent"}`,
          `Block: ${selectedDetail.chunk.blockIndex ?? "Not reported"}`,
          `Time: ${selectedDetail.chunk.ts}`,
          "",
          selectedDetail.chunk.text || "No text content reported.",
        ].join("\n")
      : "";
  const pendingFlightIds = new Set(inFlight.map(({ chunk }) => chunk.eventId));
  const surfaceChunks = chunks.filter((chunk) =>
    !pendingFlightIds.has(chunk.eventId) && chunkTarget(chunk, objectById));
  const finalReadStatus = finalResponseRead?.turnId === entry.turn.turn_id
    ? finalResponseRead.status
    : null;
  const terminal = isTerminalTurnStatus(entry.turn.status);
  const finalResponseStatus = finalResponse
    ? entry.turn.status === "completed"
      ? "READY"
      : `${entry.turn.status.toUpperCase()} · RESULT AVAILABLE`
    : !terminal
      ? "PENDING"
      : finalReadStatus === "loading"
        ? "LOADING FINAL RESPONSE"
        : finalReadStatus === "error"
          ? "COULD NOT LOAD FINAL RESPONSE"
          : `${entry.turn.status.toUpperCase()} · NO FINAL RESPONSE`;
  const updatedAt = observedDataUpdate?.turnId === entry.turn.turn_id
    ? observedDataUpdate.value
    : dataUpdatedAt(entry);
  const elapsedNow = connectionState === "online" ? now : lastConnectedNow;

  return (
    <section
      ref={arenaRef}
      className={styles.root}
      aria-label="Visual execution view"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onWheel={onWheel}
    >
      <div className={styles.horizon} aria-hidden="true" />
      <div className={styles.world}>
        <svg className={styles.ground} viewBox={`0 0 ${SCENE_WIDTH} ${SCENE_HEIGHT}`} aria-hidden="true">
          {projectedGround.map((line) => <line key={line.id} x1={line.from.x} y1={line.from.y} x2={line.to.x} y2={line.to.y} />)}
        </svg>
        {scene.regions.map((region) => {
          const selected = selectedObjectId === `job:${region.job.job_id}`
            || (expandedCallJobId !== null
              && selectedObjectId === `job:${expandedCallJobId}`
              && expandedCallJobIds.has(region.job.job_id));
          const props = {
            key: region.job.job_id,
            region,
            camera,
            selected,
            onSelect: () => {
              setSelectedObjectId(`job:${region.job.job_id}`);
              setFollowLive(false);
            },
          };
          return isProviderJob(region.job)
            ? <ProviderCrystal {...props} />
            : <ExecutionMarker {...props} />;
        })}
        {scene.objects.map((object) => (
          <TargetCrystal
            key={object.id}
            object={object}
            camera={camera}
            selected={selectedObjectId === object.id}
            onSelect={() => {
              setSelectedObjectId(object.id);
              setFollowLive(false);
            }}
          />
        ))}
        <div className={styles.surface} aria-label={`${surfaceChunks.length} output blocks retained`}>
          {surfaceChunks.map((chunk) => {
            const target = chunkTarget(chunk, objectById);
            return target ? (
              <SurfaceCube key={chunk.eventId} chunk={chunk} target={target} camera={camera} onSelect={() => openDetail({ type: "chunk", chunk })} />
            ) : null;
          })}
        </div>
        <div className={styles.flight} aria-hidden="true">
          {inFlight.map(({ chunk }) => {
            const target = chunkTarget(chunk, objectById);
            const source = chunk.jobId ? regionByJob.get(chunk.jobId) : null;
            return target && source ? <span key={chunk.eventId} className={styles.flyingCube} style={flightStyle(chunk, source, target, camera)} /> : null;
          })}
        </div>
        {scene.objects.some((object) => object.jobId == null) ? <div className={styles.unassignedLabel}>UNASSIGNED OUTPUT</div> : null}
        {missingChunkHistories > 0 ? (
          <div className={styles.chunkUnavailable}>
            Chunk history unavailable · {missingChunkHistories} {missingChunkHistories === 1 ? "message" : "messages"}
          </div>
        ) : null}
      </div>

      <div ref={cameraControlsRef} className={styles.cameraControls} data-visual-overlay>
        <button type="button" onClick={() => active[0] && focusRegion(active[0].job_id)} disabled={active.length === 0}>FOCUS</button>
        <button type="button" onClick={showOverview}>OVERVIEW</button>
        <button type="button" onClick={fitScene}>FIT</button>
        <button type="button" className={followLive ? styles.controlActive : ""} aria-pressed={followLive} onClick={toggleFollowLive}>FOLLOW LIVE</button>
      </div>

      <div className={styles.narrowTabs} data-visual-overlay>
        <button type="button" className={narrowDrawer === "messages" ? styles.controlActive : ""} onClick={() => setNarrowDrawer((value) => value === "messages" ? null : "messages")}>MESSAGES{unreadRecords > 0 ? ` · ${unreadRecords}` : ""}</button>
        <button type="button" className={narrowDrawer === "info" ? styles.controlActive : ""} onClick={() => setNarrowDrawer((value) => value === "info" ? null : "info")}>TURN INFO</button>
      </div>

      <aside
        ref={recordsRef}
        className={`${styles.records} ${narrowDrawer === "messages" ? styles.narrowOpen : ""}`}
        data-visual-overlay
        onPointerEnter={selectForReading}
        onFocusCapture={selectForReading}
      >
        <div className={styles.overlayTitleRow}>
          <div className={styles.overlayTitle}>MESSAGES</div>
          <button type="button" className={styles.closeNarrow} onClick={() => setNarrowDrawer(null)}>CLOSE</button>
        </div>
        <div className={styles.fixedEntries}>
          <button type="button" disabled={!currentInput} onClick={() => currentInput && openDetail({ type: "record", record: currentInput })}>USER INPUT{currentInput ? "" : " · UNAVAILABLE"}</button>
          <div className={styles.finalResponseEntry}>
            <button type="button" disabled={!finalResponse} onClick={() => finalResponse && openDetail({ type: "record", record: finalResponse })}>FINAL RESPONSE · {finalResponseStatus}</button>
            {!finalResponse && (finalReadStatus === "loading" || finalReadStatus === "error") ? (
              <button type="button" onClick={() => void readFinalResponse(entry.turn.turn_id)}>RETRY</button>
            ) : null}
          </div>
        </div>
        <button type="button" className={styles.followRecords} onClick={followLatestRecords}>
          {unreadRecords > 0 ? `NEW MESSAGES (${unreadRecords})` : followingRecords ? "FOLLOWING LATEST" : "RETURN TO LATEST"}
        </button>
        <ScrollViewport
          className={styles.recordScroll}
          onScroll={(event) => {
            const target = event.currentTarget;
            saveScrollThrottled(instanceKey, "visualRecordScroll", target.scrollTop);
            captureReadingAnchor();
            if (target.scrollTop > 2) setFollowingRecords(false);
          }}
        >
          {visibleRecords.length === 0 ? <div className={styles.muted}>No completed objects yet</div> : null}
          {visibleRecords.map((record, index) => (
            <article
              key={record.id}
              data-record-id={record.id}
              className={`${styles.recordCard} ${selectedRecordId === record.id ? styles.recordCardSelected : ""} ${recentRecordIds.has(record.id) ? styles.recordCardNew : ""}`}
              style={{ opacity: followingRecords ? Math.max(0.25, 1 - index * 0.2) : 1 }}
            >
              <button
                type="button"
                className={styles.recordSelect}
                aria-label={`Select ${record.title}`}
                aria-pressed={selectedRecordId === record.id}
                onClick={() => setSelectedRecordId(record.id)}
              >
                <span className={styles.recordMeta}>{record.kind.toUpperCase()} · {new Date(record.endedAt).toLocaleTimeString()}</span>
                <span className={styles.recordTitle}>{record.title}</span>
                <span className={styles.recordSummary}>{record.summary}</span>
              </button>
              <div className={styles.recordActions}>
                <button type="button" onClick={() => openDetail({ type: "record", record })}>OPEN</button>
                <button
                  type="button"
                  disabled={!record.objectId}
                  onClick={() => {
                    setSelectedRecordId(record.id);
                    locateRecordObject(record);
                  }}
                >
                  LOCATE
                </button>
              </div>
            </article>
          ))}
        </ScrollViewport>
      </aside>

      <aside ref={turnInfoRef} className={`${styles.turnSlab} ${narrowDrawer === "info" ? styles.narrowOpen : ""}`} data-visual-overlay>
        <div className={styles.overlayTitleRow}>
          <div className={styles.overlayTitle}>TURN INFO</div>
          <button type="button" className={styles.closeNarrow} onClick={() => setNarrowDrawer(null)}>CLOSE</button>
        </div>
        <ScrollViewport className={styles.turnInfoBody}>
          <div className={styles.turnInfoContent}>
            <div className={styles.statusLine}><span className={styles.statusDot} />{entry.turn.status.toUpperCase()}</div>
            <dl className={styles.facts}>
              <div><dt>TURN</dt><dd>{entry.turn.turn_id}</dd></div>
              <div><dt>TEMPLATE</dt><dd>{entry.turn.template_name || "Simple provider"}</dd></div>
              <div><dt>ELAPSED</dt><dd>{turnElapsed(entry, elapsedNow)}</dd></div>
              {connectionState !== "online" ? (
                <>
                  <div><dt>CONNECTION</dt><dd>{connectionState.toUpperCase()}</dd></div>
                  <div><dt>DATA UPDATED</dt><dd>{updatedAt ? new Date(updatedAt).toLocaleTimeString() : "Not reported"}</dd></div>
                </>
              ) : null}
              <div><dt>REPORTED TOKENS</dt><dd>{hasReportedUsage ? reportedTotal.toLocaleString() : "Not reported"}{usagePartial && hasReportedUsage ? " · PARTIAL USAGE" : ""}</dd></div>
            </dl>
            <div className={styles.usageChart}>
              {usage.map((row) => {
                const percent = row.value != null && reportedTotal > 0 ? (row.value / reportedTotal) * 100 : 0;
                return (
                  <div className={styles.usageRow} key={row.label}>
                    <div><span>{row.label}</span><strong>{row.value == null ? "Not reported" : row.value.toLocaleString()}</strong></div>
                    <span className={styles.usageTrack} aria-hidden="true"><span style={{ width: `${percent}%` }} /></span>
                  </div>
                );
              })}
            </div>
            <div className={styles.jobCounts}>{Object.entries(counts).map(([status, count]) => <span key={status}>{status} {count}</span>)}</div>
            {executions.length > 0 ? (
              <div className={styles.executionList}>
                <div className={styles.executionTitle}>EXECUTIONS</div>
                {executions.map((job) => {
                  const label = job.step_id || job.agent || job.provider || job.job_id;
                  const subTemplateCall = job.step_type === "sub_template"
                    || job.kind === "sub_template"
                    || job.provider === "sub_template";
                  const executionType = subTemplateCall ? "Sub-template call" : job.provider || "Provider not reported";
                  const selected = selectedObjectId === `job:${job.job_id}`;
                  const expanded = expandedCallJobId === job.job_id;
                  return (
                    <button
                      type="button"
                      key={job.job_id}
                      className={selected ? styles.executionSelected : ""}
                      aria-label={`View execution ${label} · ${executionType} · ${job.status}`}
                      aria-expanded={subTemplateCall ? expanded : undefined}
                      onClick={() => locateJob(job.job_id)}
                    >
                      <span>{label}</span>
                      <span>{executionType} · {job.status}</span>
                    </button>
                  );
                })}
              </div>
            ) : null}
            {usagePartial ? <div className={styles.partial}>PARTIAL · Missing categories were not reported.</div> : null}
          </div>
        </ScrollViewport>
      </aside>

      <div className={styles.cameraHint} data-visual-overlay>DRAG TO ORBIT · SCROLL TO ZOOM · TAB TO SELECT</div>
      {waitingCount > 0 ? (
        <div className={styles.waitingBar} data-visual-overlay>
          <span><strong>WAITING</strong> · {waitingCount} {waitingCount === 1 ? "request" : "requests"}</span>
          <button type="button" onClick={onOpenMessage}>OPEN MESSAGE</button>
        </div>
      ) : null}

      {selectedDetail ? (
        <div
          ref={detailBackdropRef}
          className={styles.detailBackdrop}
          data-visual-overlay
          onPointerDown={(event) => {
            if (event.target === event.currentTarget) closeDetail();
          }}
        >
          <section ref={detailPanelRef} className={styles.detailPanel} role="dialog" aria-modal="true" aria-label={detailTitle} tabIndex={-1}>
            <div className={styles.detailHead}>
              <div><span>{detailKind.toUpperCase()}</span><strong>{detailTitle}</strong></div>
              <button type="button" data-detail-close onClick={closeDetail}>CLOSE</button>
            </div>
            <ScrollViewport className={styles.detailScroll}><pre>{detailBody}</pre></ScrollViewport>
            {selectedDetail.type === "record" && selectedDetail.record.attachments.length > 0 ? (
              <div className={styles.detailAttachments}>
                {selectedDetail.record.attachments.map((attachment) => (
                  <button
                    type="button"
                    key={`${attachment.name}:${attachment.uri}`}
                    onClick={() => {
                      useFileViewerStore.getState().open({
                        kind: "attachment",
                        serverId: server.id,
                        sessionId,
                        name: attachmentStoredName(attachment.uri, attachment.name),
                      });
                      closeDetail();
                    }}
                  >
                    OPEN ATTACHMENT · {attachment.name}
                  </button>
                ))}
              </div>
            ) : null}
            {selectedDetail.type === "record" && selectedDetail.record.objectId ? (
              <button
                type="button"
                className={styles.locateButton}
                onClick={() => {
                  if (locateRecordObject(selectedDetail.record)) closeDetail();
                }}
              >
                LOCATE OBJECT
              </button>
            ) : null}
          </section>
        </div>
      ) : null}
    </section>
  );
}
