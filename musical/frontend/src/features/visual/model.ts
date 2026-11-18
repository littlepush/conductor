import type { Artifact, Job, MessageItem, SessionItem, ToolCall, TurnUsage } from "../../lib/api/types";
import {
  humanRequestOutcome,
  humanRequestResolvedAt,
  isTerminalStatus,
  latestActiveTurn,
  visualChunkHistoryKey,
} from "../console/timeline/model";
import type { SessionTimeline, TurnTimeline, VisualChunk } from "../console/timeline/model";

export const SCENE_WIDTH = 1000;
export const SCENE_HEIGHT = 620;
export const PROVIDER_RADIUS = 38;

function formatDuration(milliseconds: number): string {
  const seconds = Math.max(0, Math.floor(milliseconds / 1000));
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remainder = seconds % 60;
  return hours > 0
    ? `${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`
    : `${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`;
}

export function turnElapsed(entry: TurnTimeline, now: number): string {
  const turn = entry.turn;
  if (turn.duration_ms != null) return formatDuration(turn.duration_ms);
  if (isTerminalStatus(turn.status)) {
    if (!turn.started_at || !turn.finished_at) return "—";
    return formatDuration(new Date(turn.finished_at).getTime() - new Date(turn.started_at).getTime());
  }
  if (!turn.started_at) return "—";
  return formatDuration(now - new Date(turn.started_at).getTime());
}

export interface WorldPoint {
  x: number;
  y: number;
  z: number;
}

export interface SceneCamera {
  zoom: number;
  yaw: number;
  pitch: number;
  panX: number;
  panY: number;
}

export interface ProjectedPoint {
  x: number;
  y: number;
  scale: number;
  depth: number;
}

export interface SceneViewport {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

/** Fit the currently visible scene points inside the unobstructed arena area. */
export function fitCameraToPoints(
  points: WorldPoint[],
  viewport: SceneViewport = { left: 120, top: 100, right: 880, bottom: 520 },
): SceneCamera {
  const baseCamera: SceneCamera = { zoom: 1, yaw: 0, pitch: 54, panX: 0, panY: 0 };
  if (points.length === 0) return { ...baseCamera, zoom: 0.9, panY: 35 };

  // Provider labels and selection outlines extend beyond the 38 px crystal radius.
  const fittedObjectRadius = PROVIDER_RADIUS + 26;
  const extent = points.flatMap((point) => [
    { ...point, x: point.x - fittedObjectRadius },
    { ...point, x: point.x + fittedObjectRadius },
    { ...point, y: point.y - fittedObjectRadius },
    { ...point, y: point.y + fittedObjectRadius },
    { ...point, z: point.z - fittedObjectRadius },
    { ...point, z: point.z + fittedObjectRadius },
  ]);
  const baseProjection = extent.map((point) => projectWorldPoint(point, baseCamera));
  const width = Math.max(1, Math.max(...baseProjection.map((point) => point.x))
    - Math.min(...baseProjection.map((point) => point.x)));
  const height = Math.max(1, Math.max(...baseProjection.map((point) => point.y))
    - Math.min(...baseProjection.map((point) => point.y)));
  const viewportWidth = Math.max(1, viewport.right - viewport.left);
  const viewportHeight = Math.max(1, viewport.bottom - viewport.top);
  const zoom = Math.min(1.12, viewportWidth / width, viewportHeight / height);
  const fitted = { ...baseCamera, zoom };
  const projection = extent.map((point) => projectWorldPoint(point, fitted));
  const centerX = (Math.min(...projection.map((point) => point.x))
    + Math.max(...projection.map((point) => point.x))) / 2;
  const centerY = (Math.min(...projection.map((point) => point.y))
    + Math.max(...projection.map((point) => point.y))) / 2;
  return {
    ...fitted,
    panX: (viewport.left + viewport.right) / 2 - centerX,
    panY: (viewport.top + viewport.bottom) / 2 - centerY,
  };
}

/** Project every arena element through the same perspective camera. */
export function projectWorldPoint(point: WorldPoint, camera: SceneCamera): ProjectedPoint {
  const yaw = (camera.yaw * Math.PI) / 180;
  const pitch = (camera.pitch * Math.PI) / 180;
  const relativeX = point.x - SCENE_WIDTH / 2;
  const relativeZ = point.z - SCENE_HEIGHT / 2;
  const rotatedX = relativeX * Math.cos(yaw) - relativeZ * Math.sin(yaw);
  const rotatedZ = relativeX * Math.sin(yaw) + relativeZ * Math.cos(yaw);
  const depth = Math.max(240, 920 + rotatedZ * Math.sin(pitch) + point.y * Math.cos(pitch));
  const scale = (920 / depth) * camera.zoom;
  return {
    x: SCENE_WIDTH / 2 + camera.panX + rotatedX * scale,
    y: SCENE_HEIGHT / 2 + camera.panY + (rotatedZ * Math.cos(pitch) - point.y * Math.sin(pitch)) * scale,
    scale,
    depth,
  };
}

export interface TrajectorySample {
  x: number;
  y: number;
  z: number;
  progress: number;
}

export interface BallisticMotion {
  durationMs: number;
  samples: TrajectorySample[];
}

/** Calculate the approved ballistic path with h = 0.6R and g = 30R/s². */
export function ballisticMotion(radius: number, source: WorldPoint, destination: WorldPoint): BallisticMotion {
  const gravity = 30 * radius;
  const peak = Math.max(source.y, destination.y) + 0.6 * radius;
  const initialVelocity = Math.sqrt(2 * gravity * (peak - source.y));
  const duration =
    initialVelocity / gravity + Math.sqrt((2 * (peak - destination.y)) / gravity);
  const samples = [0, 0.25, 0.5, 0.75, 1].map((progress): TrajectorySample => {
    const time = duration * progress;
    return {
      x: source.x + (destination.x - source.x) * progress,
      y: source.y + initialVelocity * time - 0.5 * gravity * time * time,
      z: source.z + (destination.z - source.z) * progress,
      progress,
    };
  });
  return { durationMs: duration * 1000, samples };
}

export interface UsageRow {
  label: string;
  value: number | null;
}

const USAGE_KEYS: Array<[string, string[]]> = [
  ["INPUT", ["input_tokens", "input", "prompt_tokens"]],
  ["OUTPUT", ["output_tokens", "output", "completion_tokens"]],
  ["CACHE READ", ["cache_read_tokens", "cache_read"]],
  ["CACHE WRITE", ["cache_write_tokens", "cache_write"]],
  ["REASONING", ["reasoning_output_tokens", "reasoning_tokens", "reasoning"]],
];

export function usageRows(usage: TurnUsage): UsageRow[] {
  return USAGE_KEYS.map(([label, keys]) => ({
    label,
    value: usage ? (keys.map((key) => usage[key]).find((value) => typeof value === "number") ?? null) : null,
  }));
}

export function activeJobs(entry: TurnTimeline): Job[] {
  return entry.jobs.filter((job) => job.status === "running" && isProviderJob(job));
}

export function activeJob(entry: TurnTimeline): Job | null {
  return activeJobs(entry).at(-1) ?? null;
}

/** Visual blocks always come from retained message_chunk events. */
export function visualChunks(entry: TurnTimeline): VisualChunk[] {
  return (entry.visualChunks ?? []).slice(-512);
}

export function missingChunkHistoryCount(entry: TurnTimeline): number {
  return entry.messages.filter((message) => {
    if (!message.ended_at || !["assistant", "reasoning"].includes(message.role)) return false;
    const role = message.role as "assistant" | "reasoning";
    const historyKey = visualChunkHistoryKey(
      message.message_id,
      role,
      message.subagent,
      message.job_id ?? null,
    );
    return entry.visualChunkHistory?.[historyKey] !== true;
  }).length;
}

function stableHash(value: string): number {
  let hash = 2166136261;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return hash >>> 0;
}

export interface ChunkAppearance {
  size: number;
  offsetX: number;
  offsetY: number;
  rotation: number;
}

/** Stable decoration only. Size and placement never represent output weight. */
export function chunkAppearance(eventId: string): ChunkAppearance {
  const hash = stableHash(eventId);
  const angle = ((hash % 360) * Math.PI) / 180;
  const distance = 5 + ((hash >>> 9) % 13);
  return {
    size: 3 + ((hash >>> 5) % 3),
    offsetX: Math.cos(angle) * distance,
    offsetY: Math.sin(angle) * distance,
    rotation: (hash >>> 13) % 90,
  };
}

/** Return the shared landing point used by the flying and retained chunk object. */
export function chunkSurfacePoint(eventId: string, target: WorldPoint): WorldPoint {
  const appearance = chunkAppearance(eventId);
  return {
    x: target.x + appearance.offsetX,
    y: target.y + appearance.offsetY,
    z: target.z,
  };
}

export type SceneObjectKind = "message" | "reasoning" | "tool";

export interface SceneRegion {
  job: Job;
  center: WorldPoint;
  active: boolean;
  callJobId: string | null;
}

export interface SceneObject {
  id: string;
  kind: SceneObjectKind;
  label: string;
  status: string;
  jobId: string | null;
  subagent: string | null;
  messageId: string | null;
  position: WorldPoint;
  timestamp: string;
}

export interface VisualScene {
  regions: SceneRegion[];
  objects: SceneObject[];
}

function regionCenters(count: number): WorldPoint[] {
  if (count <= 1) return [{ x: SCENE_WIDTH / 2, y: PROVIDER_RADIUS, z: 315 }];
  if (count === 2) {
    return [
      { x: 310, y: PROVIDER_RADIUS, z: 315 },
      { x: 690, y: PROVIDER_RADIUS, z: 315 },
    ];
  }
  const columns = Math.min(3, Math.ceil(Math.sqrt(count)));
  const rows = Math.ceil(count / columns);
  return Array.from({ length: count }, (_, index) => {
    const column = index % columns;
    const row = Math.floor(index / columns);
    return {
      x: ((column + 1) * SCENE_WIDTH) / (columns + 1),
      y: PROVIDER_RADIUS,
      z: 205 + ((row + 0.5) * 250) / rows,
    };
  });
}

export function messageObjectId(
  messageId: string,
  role: "assistant" | "reasoning",
  jobId: string | null,
  subagent: string | null,
): string {
  const kind = role === "reasoning" ? "reasoning" : "message";
  return `message:${jobId ?? "unassigned"}:${subagent ?? "main"}:${messageId}:${kind}`;
}

function matchingChunkJobId(
  entry: TurnTimeline,
  messageId: string,
  role: "assistant" | "reasoning",
  subagent: string | null,
): string | null {
  const chunks = visualChunks(entry);
  for (let index = chunks.length - 1; index >= 0; index -= 1) {
    const chunk = chunks[index];
    if (chunk.messageId === messageId && chunk.role === role && chunk.subagent === subagent) {
      return chunk.jobId;
    }
  }
  return null;
}

function messageObjects(entry: TurnTimeline): Omit<SceneObject, "position">[] {
  const objects = new Map<string, Omit<SceneObject, "position">>();
  for (const message of entry.messages) {
    if (!(["assistant", "reasoning"] as string[]).includes(message.role)) continue;
    const role = message.role as "assistant" | "reasoning";
    const jobId = message.job_id ?? matchingChunkJobId(entry, message.message_id, role, message.subagent);
    const id = messageObjectId(message.message_id, role, jobId, message.subagent);
    objects.set(id, {
      id,
      kind: message.role === "reasoning" ? "reasoning" : "message",
      label: message.role === "reasoning" ? "Reasoning" : "Message",
      status: message.ended_at ? "completed" : "running",
      jobId,
      subagent: message.subagent,
      messageId: message.message_id,
      timestamp: message.ended_at ?? message.started_at,
    });
  }
  for (const chunk of visualChunks(entry)) {
    const id = messageObjectId(chunk.messageId, chunk.role, chunk.jobId, chunk.subagent);
    if (!objects.has(id)) {
      objects.set(id, {
        id,
        kind: chunk.role === "reasoning" ? "reasoning" : "message",
        label: chunk.role === "reasoning" ? "Reasoning" : "Message",
        status: "running",
        jobId: chunk.jobId,
        subagent: chunk.subagent,
        messageId: chunk.messageId,
        timestamp: chunk.ts,
      });
    }
  }
  return [...objects.values()];
}

function toolObjects(entry: TurnTimeline): Omit<SceneObject, "position">[] {
  return entry.toolCalls.map((tool) => ({
    id: `tool:${tool.tool_call_id}`,
    kind: "tool",
    label: tool.title || tool.name || "Tool",
    status: tool.status,
    jobId: tool.job_id ?? null,
    subagent: tool.subagent,
    messageId: null,
    timestamp: tool.ended_at ?? tool.started_at ?? "",
  }));
}

export function overflowObjectId(jobId: string | null): string {
  return `overflow:${jobId ?? "unassigned"}`;
}

const CONTROL_JOB_TYPES = new Set(["human", "for_each", "loop_count_detector", "sub_template"]);
const SUB_TEMPLATE_JOB_TYPE = "sub_template";

export function isProviderJob(job: Job): boolean {
  return Boolean(job.provider)
    && !CONTROL_JOB_TYPES.has(job.step_type ?? "")
    && !CONTROL_JOB_TYPES.has(job.kind ?? "")
    && !CONTROL_JOB_TYPES.has(job.provider ?? "");
}

/** List provider executions and sub-template calls without rendering control jobs as providers. */
export function isExecutionListJob(job: Job): boolean {
  return isProviderJob(job)
    || job.step_type === SUB_TEMPLATE_JOB_TYPE
    || job.kind === SUB_TEMPLATE_JOB_TYPE
    || job.provider === SUB_TEMPLATE_JOB_TYPE;
}

export function isSubTemplateJob(job: Job): boolean {
  return job.step_type === SUB_TEMPLATE_JOB_TYPE
    || job.kind === SUB_TEMPLATE_JOB_TYPE
    || job.provider === SUB_TEMPLATE_JOB_TYPE;
}

/** Return jobs recorded inside one sub-template call namespace. */
export function subTemplateCallJobs(entry: TurnTimeline, parent: Job): Job[] {
  if (!isSubTemplateJob(parent) || !parent.step_id) return [];
  const namespace = subTemplateCallNamespaceByParent(entry).get(parent.job_id);
  if (!namespace) return [];
  const prefix = `${namespace}#`;
  return entry.jobs
    .filter((job) => job.step_id?.startsWith(prefix))
    .sort((left, right) => (left.seq ?? 0) - (right.seq ?? 0));
}

function subTemplateCallNamespaceByParent(entry: TurnTimeline): Map<string, string> {
  const result = new Map<string, string>();
  for (const parent of entry.jobs.filter(isSubTemplateJob)) {
    if (!parent.step_id) continue;
    const transition = (entry.transitions ?? []).find(
      (record) => record.from_job_id === parent.job_id,
    );
    const detail = transition?.detail && typeof transition.detail === "object"
      ? transition.detail as Record<string, unknown>
      : null;
    const recorded = typeof detail?.sub_call === "string" ? detail.sub_call : null;
    const prefix = `${parent.step_id}#`;
    const ordinal = recorded?.slice(prefix.length);
    if (recorded?.startsWith(prefix) && ordinal && /^\d+$/.test(ordinal)) {
      result.set(parent.job_id, recorded);
    }
  }
  return result;
}

function subTemplateParentByJob(entry: TurnTimeline): Map<string, string> {
  const parents = entry.jobs
    .filter(isSubTemplateJob)
    .sort((left, right) => (left.step_id?.length ?? 0) - (right.step_id?.length ?? 0));
  const parentByJob = new Map<string, string>();
  for (const parent of parents) {
    for (const job of subTemplateCallJobs(entry, parent)) {
      parentByJob.set(job.job_id, parent.job_id);
    }
  }
  return parentByJob;
}

function providerHistoryKey(job: Job): string {
  if (isSubTemplateJob(job)) return `${job.step_id ?? "sub_template"}:${job.job_id}`;
  return job.step_id ?? `${job.kind}:${job.agent ?? job.provider ?? job.job_id}`;
}

function isTopLevelMarkerJob(job: Job): boolean {
  const type = job.step_type ?? job.provider ?? job.kind;
  return type === "human"
    || type === "for_each"
    || type === "loop_count_detector"
    || type === "sub_template";
}

function visibleRegionJobs(
  entry: TurnTimeline,
  pinnedJobId: string | null,
  expandedJobs: readonly Job[],
): Job[] {
  const parentByJob = subTemplateParentByJob(entry);
  const providers = entry.jobs.filter((job) =>
    isProviderJob(job) && (!parentByJob.has(job.job_id) || !isTerminalStatus(job.status)));
  const controls = entry.jobs.filter(
    (job) => isTopLevelMarkerJob(job) && !parentByJob.has(job.job_id),
  );
  const running = providers.filter((job) => job.status === "running");
  const runningIds = new Set(running.map((job) => job.job_id));
  const runningKeys = new Set(running.map(providerHistoryKey));
  const latestByStep = new Map<string, Job>();
  for (const job of [...providers, ...controls]) {
    if (runningIds.has(job.job_id)) continue;
    const key = providerHistoryKey(job);
    if (runningKeys.has(key)) continue;
    const previous = latestByStep.get(key);
    if (!previous || (job.seq ?? 0) >= (previous.seq ?? 0)) latestByStep.set(key, job);
  }
  const visible = [...running, ...latestByStep.values()];
  const pinned = pinnedJobId
    ? entry.jobs.find((job) =>
        job.job_id === pinnedJobId
        && (isProviderJob(job) || isTopLevelMarkerJob(job) || parentByJob.has(job.job_id)))
    : null;
  if (pinned && !visible.some((job) => job.job_id === pinned.job_id)) visible.push(pinned);
  for (const job of expandedJobs) {
    if (!visible.some((item) => item.job_id === job.job_id)) {
      visible.push(job);
    }
  }
  return visible.sort((left, right) => (left.seq ?? 0) - (right.seq ?? 0));
}

export function buildVisualScene(
  entry: TurnTimeline,
  pinnedSelectionId: string | null = null,
  expandedCallJobId: string | null = null,
): VisualScene {
  const allObjects = [...messageObjects(entry), ...toolObjects(entry)];
  const pinnedObject = pinnedSelectionId
    ? allObjects.find((object) => object.id === pinnedSelectionId) ?? null
    : null;
  const selectedJobId = pinnedSelectionId?.startsWith("job:")
    ? pinnedSelectionId.slice("job:".length)
    : null;
  const expandedCall = expandedCallJobId
    ? entry.jobs.find((job) => job.job_id === expandedCallJobId && isSubTemplateJob(job)) ?? null
    : null;
  const expandedJobs = expandedCall ? subTemplateCallJobs(entry, expandedCall) : [];
  const regionJobs = visibleRegionJobs(
    entry,
    pinnedObject?.jobId ?? selectedJobId,
    expandedJobs,
  );
  const runningProviders = regionJobs.filter(
    (job) => job.status === "running" && isProviderJob(job),
  );
  const runningMarkers = regionJobs.filter(
    (job) => job.status === "running" && !isProviderJob(job),
  );
  const stopped = regionJobs.filter((job) => job.status !== "running");
  const running = runningProviders.length > 0 ? runningProviders : runningMarkers;
  const secondary = runningProviders.length > 0 ? [...runningMarkers, ...stopped] : stopped;
  const jobs = [...running, ...secondary];
  let centers: WorldPoint[];
  if (running.length === 1) {
    const secondaryCenters = regionCenters(Math.max(1, secondary.length)).map((point) => ({
      ...point,
      y: PROVIDER_RADIUS,
      z: Math.min(535, point.z + 210),
    }));
    centers = [
      { x: SCENE_WIDTH / 2, y: PROVIDER_RADIUS, z: 315 },
      ...secondaryCenters.slice(0, secondary.length),
    ];
  } else if (running.length > 1) {
    const runningCenters = regionCenters(running.length);
    const secondaryCenters = regionCenters(Math.max(1, secondary.length)).map((point) => ({
      ...point,
      z: 545,
    }));
    centers = [...runningCenters, ...secondaryCenters.slice(0, secondary.length)];
  } else {
    centers = regionCenters(jobs.length);
  }
  const callParentByJob = subTemplateParentByJob(entry);
  const regions = jobs.map((job, index): SceneRegion => ({
    job,
    center: centers[index],
    active: job.status === "running",
    callJobId: callParentByJob.get(job.job_id) ?? null,
  }));
  const regionByJob = new Map(regions.map((region) => [region.job.job_id, region]));
  const rawObjects = allObjects.filter(
    (object) => object.jobId == null || regionByJob.has(object.jobId),
  );
  const grouped = new Map<string, typeof rawObjects>();
  for (const object of rawObjects) {
    const group = object.jobId && regionByJob.has(object.jobId) ? object.jobId : "unassigned";
    grouped.set(group, [...(grouped.get(group) ?? []), object]);
  }
  const unassignedCenter: WorldPoint = { x: SCENE_WIDTH / 2, y: PROVIDER_RADIUS / 2, z: 545 };
  const objects: SceneObject[] = [];
  for (const [group, entries] of grouped) {
    const center = regionByJob.get(group)?.center ?? unassignedCenter;
    const sorted = entries.sort((left, right) => right.timestamp.localeCompare(left.timestamp));
    const pinned = pinnedSelectionId ? sorted.find((object) => object.id === pinnedSelectionId) : null;
    const primary = sorted.slice(0, 7);
    if (pinned && !primary.some((object) => object.id === pinned.id)) {
      primary.splice(6, 1, pinned);
    }
    const visible = sorted.length > 8
      ? [
          ...primary,
          {
            id: overflowObjectId(group === "unassigned" ? null : group),
            kind: "message" as const,
            label: "More outputs",
            status: "completed",
            jobId: group === "unassigned" ? null : group,
            subagent: null,
            messageId: null,
            timestamp: sorted[7]?.timestamp ?? "",
          },
        ]
      : sorted;
    visible
      .forEach((object, index) => {
        const ring = Math.floor(index / 8);
        const angle = (index % 8) * (Math.PI / 4) - Math.PI / 2;
        const distance = 112 + ring * 54;
        objects.push({
          ...object,
          position: {
            x: center.x + Math.cos(angle) * distance,
            y: PROVIDER_RADIUS / 2,
            z: center.z + Math.sin(angle) * distance * 0.66,
          },
        });
      });
  }
  return { regions, objects };
}

export type CompletedRecordKind = "input" | "message" | "reasoning" | "tool" | "artifact" | "human" | "final";

export interface CompletedRecord {
  id: string;
  turnId: string;
  kind: CompletedRecordKind;
  title: string;
  summary: string;
  body: string;
  endedAt: string;
  objectId: string | null;
  attachments: RecordAttachment[];
  /** True when the active connection delivered this record instead of history loading. */
  live?: boolean;
}

export function hasNewCompletedRecord(
  records: CompletedRecord[],
  knownIds: ReadonlySet<string>,
  previousNewestAt: string | null,
): boolean {
  return records.some((record) =>
    record.live === true && !knownIds.has(record.id) && (
      previousNewestAt === null || record.endedAt >= previousNewestAt
    ));
}

export interface RecordAttachment {
  name: string;
  uri: string;
}

function readableValue(value: unknown, depth = 0): string {
  if (value == null) return "";
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return String(value);
  if (depth >= 3) return "";
  if (Array.isArray(value)) return value.map((item) => readableValue(item, depth + 1)).filter(Boolean).join("\n");
  if (typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .map(([key, item]) => {
        const content = readableValue(item, depth + 1);
        return content ? `${key}: ${content}` : "";
      })
      .filter(Boolean)
      .join("\n");
  }
  return "";
}

function inputAttachments(message: MessageItem): RecordAttachment[] {
  return message.content
    .filter((block): block is Record<string, unknown> => Boolean(block && typeof block === "object"))
    .filter((block) => block.type === "resource_link")
    .map((block) => ({
      name: String(block.name ?? block.uri ?? "Attachment"),
      uri: String(block.uri ?? ""),
    }));
}

function userInputBody(message: MessageItem): string {
  const nonTextBlocks = message.content
    .filter((block): block is Record<string, unknown> => Boolean(block && typeof block === "object"))
    .filter((block) => !["text", "resource_link"].includes(String(block.type ?? "")))
    .map((block) => `${String(block.type ?? "Block")}: ${readableValue(block)}`);
  const attachments = inputAttachments(message);
  return [
    message.text.trim(),
    ...attachments.map((attachment) => `Attachment: ${attachment.name}`),
    ...nonTextBlocks,
  ].filter(Boolean).join("\n\n");
}

function messageRecord(
  entry: TurnTimeline,
  message: MessageItem,
  finalMessageId: number | null = null,
): CompletedRecord | null {
  if (message.role === "user") {
    const human = message.origin === "human";
    return {
      id: `message-${message.id}`,
      turnId: entry.turn.turn_id,
      kind: human ? "human" : "input",
      title: human ? "Human response" : "User input",
      summary: message.text.trim() || (human ? "Response submitted" : "Input submitted"),
      body: userInputBody(message),
      endedAt: message.ended_at ?? message.started_at,
      objectId: null,
      attachments: inputAttachments(message),
    };
  }
  if (!message.ended_at) return null;
  if (!(["assistant", "reasoning"] as string[]).includes(message.role)) return null;
  const final = message.id === finalMessageId;
  return {
    id: `message-${message.id}`,
    turnId: entry.turn.turn_id,
    kind: final ? "final" : message.role === "reasoning" ? "reasoning" : "message",
    title: final ? "Final response" : message.role === "reasoning" ? "Reasoning output" : "Assistant output",
    summary: message.text.trim() || "Output completed",
    body: message.text.trim() || "Output completed",
    endedAt: message.ended_at,
    objectId: messageObjectId(
      message.message_id,
      message.role as "assistant" | "reasoning",
      message.job_id ?? matchingChunkJobId(
        entry,
        message.message_id,
        message.role as "assistant" | "reasoning",
        message.subagent,
      ),
      message.subagent,
    ),
    attachments: [],
  };
}

function toolRecord(turnId: string, tool: ToolCall): CompletedRecord | null {
  if (!tool.ended_at || !["completed", "failed", "cancelled", "error"].includes(tool.status)) return null;
  const title = tool.title || tool.name || "Tool call";
  const content = readableValue(tool.content) || `Status: ${tool.status}`;
  return {
    id: `tool-${tool.tool_call_id}`,
    turnId,
    kind: "tool",
    title,
    summary: `${tool.status}${tool.action ? ` · ${tool.action}` : ""}`,
    body: content,
    endedAt: tool.ended_at,
    objectId: `tool:${tool.tool_call_id}`,
    attachments: [],
  };
}

function artifactRecord(artifact: Artifact): CompletedRecord {
  return {
    id: `artifact-${artifact.turn_id}-${artifact.name}`,
    turnId: artifact.turn_id,
    kind: "artifact",
    title: artifact.name,
    summary: `${artifact.update_mode}${artifact.formatted ? " · formatted" : ""}`,
    body: artifact.content || "Artifact content is not available.",
    endedAt: artifact.created_at,
    objectId: null,
    attachments: [],
  };
}

export function completedRecords(timeline: SessionTimeline | undefined): CompletedRecord[] {
  if (!timeline) return [];
  const records: CompletedRecord[] = [];
  for (const turnId of timeline.order) {
    const entry = timeline.turns[turnId];
    if (!entry) continue;
    const finalMessage = entry.turn.response
      ? entry.messages
          .filter((message) =>
            message.role === "assistant" && message.ended_at && message.text === entry.turn.response)
          .sort((left, right) =>
            (left.ended_at ?? "").localeCompare(right.ended_at ?? "") || left.id - right.id)
          .at(-1)
      : null;
    records.push(
      ...entry.messages
        .map((message) => messageRecord(entry, message, finalMessage?.id ?? null))
        .filter((record): record is CompletedRecord => record !== null),
      ...entry.toolCalls.map((tool) => toolRecord(turnId, tool)).filter((record): record is CompletedRecord => record !== null),
      ...(entry.artifacts ?? []).map(artifactRecord),
      ...entry.humanRequests
        .filter((request) => humanRequestOutcome(entry, request) !== "waiting")
        .map((request): CompletedRecord => {
          const outcome = humanRequestOutcome(entry, request);
          const summaries: Record<typeof outcome, string> = {
            waiting: "Waiting for response",
            answered: "Response submitted",
            cancelled: "Request cancelled",
            terminated: "Request declined",
            closed: "Request closed",
          };
          return {
            id: `human-${turnId}-${request.requestId}`,
            turnId,
            kind: "human",
            title: request.title || "Human request",
            summary: summaries[outcome],
            body: [request.description, ...request.options.map((option) => `Option: ${option}`)].filter(Boolean).join("\n\n"),
            endedAt: humanRequestResolvedAt(entry, request) ?? request.ts,
            objectId: null,
            attachments: [],
          };
        }),
    );
    const finalAlreadyPresent = records.some((record) => record.turnId === turnId && record.kind === "final");
    if (entry.turn.response && !finalAlreadyPresent) {
      records.push({
        id: `final-${turnId}`,
        turnId,
        kind: "final",
        title: "Final response",
        summary: entry.turn.response,
        body: entry.turn.response,
        endedAt: entry.turn.finished_at ?? entry.turn.created_at,
        objectId: null,
        attachments: [],
      });
    }
  }
  return records
    .map((record) => ({
      ...record,
      live: timeline.turns[record.turnId]?.liveRecordIds?.[record.id] === true,
    }))
    .sort((left, right) => right.endedAt.localeCompare(left.endedAt));
}

export function currentUserInput(entry: TurnTimeline): CompletedRecord | null {
  const message = entry.messages.find((item) => item.role === "user" && item.origin !== "human");
  return message ? messageRecord(entry, message) : null;
}

export function currentFinalResponse(entry: TurnTimeline): CompletedRecord | null {
  return completedRecords({ turns: { [entry.turn.turn_id]: entry }, order: [entry.turn.turn_id], queue: [] })
    .find((record) => record.kind === "final") ?? null;
}

export function jobCounts(entry: TurnTimeline): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const job of entry.jobs) counts[job.status] = (counts[job.status] ?? 0) + 1;
  return counts;
}

export function latestWaitingRequestCount(timeline: SessionTimeline | undefined): number {
  const latestEntry = latestActiveTurn(timeline);
  if (!latestEntry) return 0;
  const waitingJobCount = latestEntry.jobs.filter((job) => job.status === "waiting_human").length;
  if (waitingJobCount > 0) return waitingJobCount;
  return latestEntry.turn.waiting_request ? 1 : 0;
}

/** Return the waiting count and whether Visual may show the shared Composer. */
export function visualInputState(
  timeline: SessionTimeline | undefined,
  session: Pick<SessionItem, "waiting_human"> | null,
  sessionWaitPending: boolean,
): {
  waitingRequestCount: number;
  waitingDetailsPending: boolean;
  composerVisible: boolean;
} {
  const timelineWaitingRequestCount = latestWaitingRequestCount(timeline);
  const waitingDetailsPending = sessionWaitPending && timelineWaitingRequestCount === 0;
  const waitingRequestCount = timelineWaitingRequestCount || (waitingDetailsPending ? 1 : 0);
  return {
    waitingRequestCount,
    waitingDetailsPending,
    composerVisible: session !== null && waitingRequestCount === 0,
  };
}
