

//








import { create } from "zustand";

import { listJobs, listArtifacts, listTransitions } from "../../../lib/api/turns";
import type { Job, QueueItem, ServerEntry } from "../../../lib/api/types";
import type { ClientFrame } from "../../../lib/ws/frames";
import {
  applyFrame,
  emptyTimeline,
  expandCollapsed,
  isJobTerminal,
  isTerminalStatus,
  seedTurn,
  setArtifacts,
  setJobs,
  setQueue,
  setTransitions,
  toggleCollapsed,
  type SessionTimeline,
  type TurnTimeline,
} from "./model";
import { nextWaitObservationOrder } from "./waitOrdering";


export interface LocateRequest {
  kind: "turn" | "job";

  id: string;

  at: number;
}

interface EnrichOptions {
  force: boolean;
  live: boolean;
  markEnriched: boolean;
  retryCount?: number;
}

const ENRICH_RETRY_DELAYS_MS = [100, 500, 1_500];

interface TimelineStoreState {
  /** key = `${serverId}/${sessionId}` */
  sessions: Record<string, SessionTimeline>;
  /** Incremented when a session is cleared so older requests cannot update a reopened session. */
  sessionVersions: Record<string, number>;

  hydrated: Record<string, true>;

  enriched: Record<string, true>;

  inflight: Record<string, boolean>;





  enrichInflight: Record<string, boolean>;
  /** The latest request received while an artifact and transition request is running. */
  enrichQueued: Record<string, EnrichOptions>;

  nowOverride: number | null;

  clock: number;

  uiHints: UiHints;





  selection: Record<string, string>;







  locateRequests: Record<string, LocateRequest>;









  followRequests: Record<string, number>;

  ingestFrame: (server: ServerEntry, sessionId: string, frame: ClientFrame) => void;






  ingestFrames: (server: ServerEntry, sessionId: string, frames: ClientFrame[]) => void;
  hydrateTurn: (
    server: ServerEntry,
    sessionId: string,
    turnId: string,
    options?: { acceptWaitingSnapshot?: boolean },
  ) => void;
  /** Reload one turn's complete job list even when it was already hydrated. */
  refreshTurnJobs: (server: ServerEntry, sessionId: string, turnId: string) => void;
  toggleTurn: (serverId: string, sessionId: string, turnId: string) => void;

  expandTurn: (serverId: string, sessionId: string, turnId: string) => void;

  selectTurn: (serverId: string, sessionId: string, turnId: string) => void;

  requestFollow: (serverId: string, sessionId: string) => void;

  consumeFollowRequest: (serverId: string, sessionId: string) => boolean;

  requestLocate: (serverId: string, sessionId: string, kind: LocateRequest["kind"], id: string) => void;

  consumeLocateRequest: (serverId: string, sessionId: string) => LocateRequest | null;
  resetSession: (serverId: string, sessionId: string) => void;
  setNowOverride: (ts: number | null) => void;

  seedSession: (
    serverId: string,
    sessionId: string,
    turns: TurnTimeline[],
    queue: QueueItem[],
    hints?: Partial<UiHints>,
  ) => void;
}


export interface UiHints {

  collapsedJobs: string[];

  expandedTools: string[];







  expandedThinking: string[];

  menuOpen: boolean;

  inspectorTab: "turn" | "files";

  downloadArtifacts: string[];
}

const EMPTY_HINTS: UiHints = {
  collapsedJobs: [],
  expandedTools: [],
  expandedThinking: [],
  menuOpen: false,
  inspectorTab: "turn",
  downloadArtifacts: [],
};

function sessionKey(serverId: string, sessionId: string): string {
  return `${serverId}/${sessionId}`;
}

function turnKey(serverId: string, sessionId: string, turnId: string): string {
  return `${serverId}/${sessionId}/${turnId}`;
}

type TimelineSet = (partial: Partial<TimelineStoreState>) => void;
type TimelineGet = () => TimelineStoreState;








function ingestFramesInternal(
  get: TimelineGet,
  set: TimelineSet,
  server: ServerEntry,
  sessionId: string,
  frames: ClientFrame[],
  { live }: { live: boolean },
): void {
  if (frames.length === 0) {
    return;
  }
  const key = sessionKey(server.id, sessionId);
  const current = get().sessions[key] ?? emptyTimeline();
  const previousLast = current.order[current.order.length - 1] ?? null;
  const firstFill = current.order.length === 0;
  let next = current;



  const reachedTerminal: string[] = [];
  for (const frame of frames) {
    if (frame.frame === "turn") {
      const before = next.turns[frame.turn.turn_id]?.turn.status;
      if (before !== undefined && !isTerminalStatus(before) && isTerminalStatus(frame.turn.status)) {
        reachedTerminal.push(frame.turn.turn_id);
      }
    }
    next = applyFrame(next, frame, {
      live,
      waitObservationOrder: live && frame.frame === "job"
        ? nextWaitObservationOrder()
        : undefined,
    });
  }
  if (next === current) {
    return;
  }
  set({ sessions: { ...get().sessions, [key]: next } });

  const newLast = next.order[next.order.length - 1] ?? null;
  if (newLast && newLast !== previousLast) {
    const selected = get().selection[key];
    if (!selected || selected === previousLast) {
      set({ selection: { ...get().selection, [key]: newLast } });
    }


    if (firstFill) {
      set({ followRequests: { ...get().followRequests, [key]: Date.now() } });
    }
  }



  const turnFrames = frames.filter((frame) => frame.frame === "turn");
  if (live) {
    for (const frame of turnFrames) {
      get().hydrateTurn(server, sessionId, (frame as { turn: { turn_id: string } }).turn.turn_id);
    }
  } else if (turnFrames.length > 0 && newLast) {
    get().hydrateTurn(server, sessionId, newLast);
  }
  for (const frame of frames) {
    if (frame.frame === "job") {
      maybeEnrich(set, get, server, sessionId, frame.job.turn_id, frame.job, live);
    }
  }
  for (const turnId of reachedTerminal) {
    enrichTurn(set, get, server, sessionId, turnId, {
      force: true,
      live,
      markEnriched: true,
    });
  }
}


export function timelineNow(state: { nowOverride: number | null; clock: number }): number {
  return state.nowOverride ?? state.clock;
}


const FOLLOW_REQUEST_TTL_MS = 10_000;

export const useTimelineStore = create<TimelineStoreState>((set, get) => ({
  sessions: {},
  sessionVersions: {},
  hydrated: {},
  enriched: {},
  inflight: {},
  enrichInflight: {},
  enrichQueued: {},
  nowOverride: null,
  clock: Date.now(),
  uiHints: EMPTY_HINTS,
  selection: {},
  followRequests: {},
  locateRequests: {},

  ingestFrame: (server, sessionId, frame) => {
    ingestFramesInternal(get, set, server, sessionId, [frame], { live: true });
  },

  ingestFrames: (server, sessionId, frames) => {
    ingestFramesInternal(get, set, server, sessionId, frames, { live: false });
  },

  hydrateTurn: (server, sessionId, turnId, options = {}) => {
    const key = turnKey(server.id, sessionId, turnId);
    const sessionKeyFull = sessionKey(server.id, sessionId);
    const sessionVersion = get().sessionVersions[sessionKeyFull] ?? 0;
    if (get().hydrated[key] || get().inflight[key]) {
      return;
    }
    set({ inflight: { ...get().inflight, [key]: true } });
    const snapshotStartedOrder = nextWaitObservationOrder();
    void (async () => {
      try {


        const jobs = await listJobs(server, sessionId, turnId);
        const current = get().sessions[sessionKeyFull];
        if (
          (get().sessionVersions[sessionKeyFull] ?? 0) !== sessionVersion
          || !current?.turns[turnId]
        ) {
          return;
        }
        const next = setJobs(
          current,
          turnId,
          jobs.items,
          snapshotStartedOrder,
          options,
        );
        set({
          sessions: { ...get().sessions, [sessionKeyFull]: next },
          hydrated: { ...get().hydrated, [key]: true },
          inflight: { ...get().inflight, [key]: false },
        });


        for (const job of next.turns[turnId].jobs) {
          maybeEnrich(set, get, server, sessionId, turnId, job, false);
        }
      } catch {
        if ((get().sessionVersions[sessionKeyFull] ?? 0) === sessionVersion) {
          set({ inflight: { ...get().inflight, [key]: false } });
        }
      }
    })();
  },

  refreshTurnJobs: (server, sessionId, turnId) => {
    const key = turnKey(server.id, sessionId, turnId);
    if (get().inflight[key]) {
      return;
    }
    const hydrated = { ...get().hydrated };
    delete hydrated[key];
    set({ hydrated });
    get().hydrateTurn(server, sessionId, turnId, { acceptWaitingSnapshot: true });
  },

  toggleTurn: (serverId, sessionId, turnId) => {
    const key = sessionKey(serverId, sessionId);
    const current = get().sessions[key];
    if (!current) {
      return;
    }
    set({ sessions: { ...get().sessions, [key]: toggleCollapsed(current, turnId) } });
  },

  expandTurn: (serverId, sessionId, turnId) => {
    const key = sessionKey(serverId, sessionId);
    const current = get().sessions[key];
    if (!current) {
      return;
    }
    set({ sessions: { ...get().sessions, [key]: expandCollapsed(current, turnId) } });
  },

  selectTurn: (serverId, sessionId, turnId) => {
    const key = sessionKey(serverId, sessionId);
    set({ selection: { ...get().selection, [key]: turnId } });
  },

  requestFollow: (serverId, sessionId) => {
    const key = sessionKey(serverId, sessionId);
    set({ followRequests: { ...get().followRequests, [key]: Date.now() } });
  },

  consumeFollowRequest: (serverId, sessionId) => {
    const key = sessionKey(serverId, sessionId);
    const requestedAt = get().followRequests[key];
    const next = { ...get().followRequests };
    delete next[key];
    set({ followRequests: next });
    return requestedAt !== undefined && Date.now() - requestedAt <= FOLLOW_REQUEST_TTL_MS;
  },

  requestLocate: (serverId, sessionId, kind, id) => {
    const key = sessionKey(serverId, sessionId);
    set({ locateRequests: { ...get().locateRequests, [key]: { kind, id, at: Date.now() } } });
  },

  consumeLocateRequest: (serverId, sessionId) => {
    const key = sessionKey(serverId, sessionId);
    const request = get().locateRequests[key];
    const next = { ...get().locateRequests };
    delete next[key];
    set({ locateRequests: next });
    if (!request || Date.now() - request.at > FOLLOW_REQUEST_TTL_MS) {
      return null;
    }
    return request;
  },

  resetSession: (serverId, sessionId) => {
    const key = sessionKey(serverId, sessionId);
    const sessions = { ...get().sessions };
    delete sessions[key];
    const selection = { ...get().selection };
    delete selection[key];

    const followRequests = { ...get().followRequests };
    delete followRequests[key];

    const locateRequests = { ...get().locateRequests };
    delete locateRequests[key];




    const prefix = `${key}/`;
    const hydrated: Record<string, true> = {};
    for (const [cacheKey, flag] of Object.entries(get().hydrated)) {
      if (!cacheKey.startsWith(prefix)) hydrated[cacheKey] = flag;
    }
    const enriched: Record<string, true> = {};
    for (const [cacheKey, flag] of Object.entries(get().enriched)) {
      if (!cacheKey.startsWith(prefix)) enriched[cacheKey] = flag;
    }
    const inflight: Record<string, boolean> = {};
    for (const [cacheKey, flag] of Object.entries(get().inflight)) {
      if (!cacheKey.startsWith(prefix)) inflight[cacheKey] = flag;
    }
    const enrichInflight: Record<string, boolean> = {};
    for (const [cacheKey, flag] of Object.entries(get().enrichInflight)) {
      if (!cacheKey.startsWith(prefix)) enrichInflight[cacheKey] = flag;
    }
    const enrichQueued: Record<string, EnrichOptions> = {};
    for (const [cacheKey, request] of Object.entries(get().enrichQueued)) {
      if (!cacheKey.startsWith(prefix)) enrichQueued[cacheKey] = request;
    }
    const sessionVersions = {
      ...get().sessionVersions,
      [key]: (get().sessionVersions[key] ?? 0) + 1,
    };
    set({
      sessions,
      sessionVersions,
      selection,
      followRequests,
      locateRequests,
      hydrated,
      enriched,
      inflight,
      enrichInflight,
      enrichQueued,
    });
  },

  setNowOverride: (ts) => {
    if (get().nowOverride !== ts) {
      set({ nowOverride: ts });
    }
  },

  seedSession: (serverId, sessionId, turns, queue, hints) => {
    let timeline = emptyTimeline();
    for (const turn of turns) {
      timeline = seedTurn(timeline, turn);
    }
    timeline = setQueue(timeline, queue);
    const seedKey = sessionKey(serverId, sessionId);
    set({
      sessions: { ...get().sessions, [seedKey]: timeline },
      hydrated: {},
      enriched: {},
      enrichInflight: {},
      enrichQueued: {},
      uiHints: hints ? { ...EMPTY_HINTS, ...hints } : EMPTY_HINTS,

      selection: { ...get().selection, [seedKey]: timeline.order[timeline.order.length - 1] ?? "" },
    });
  },
}));

type Set = (partial: Partial<TimelineStoreState>) => void;
type Get = () => TimelineStoreState;

async function listAllTransitions(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
): ReturnType<typeof listTransitions> {
  const first = await listTransitions(server, sessionId, turnId);
  const items = [...first.items];
  let total = typeof first.total === "number" ? first.total : items.length;
  while (items.length < total) {
    const page = await listTransitions(server, sessionId, turnId, {
      limit: 1_000,
      offset: items.length,
    });
    if (page.items.length === 0) {
      break;
    }
    items.push(...page.items);
    total = Math.max(total, page.total);
  }
  return { items, total };
}

/**
 * Fetch artifacts and transitions for a turn. Live jobs request a refresh only
 * after the server reports that both lists contain the completed step data.
 * Requests received during an active read are combined into one later read.
 */
function enrichTurn(
  set: Set,
  get: Get,
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  options: EnrichOptions,
): void {
  const { force, live, markEnriched } = options;
  const key = turnKey(server.id, sessionId, turnId);
  const sessionKeyFull = sessionKey(server.id, sessionId);
  const sessionVersion = get().sessionVersions[sessionKeyFull] ?? 0;
  if (!get().sessions[sessionKeyFull]?.turns[turnId]) {
    return;
  }
  if (!force && get().enriched[key]) {
    return;
  }
  if (get().enrichInflight[key]) {
    const current = get().enrichQueued[key];
    const queued = current
      ? {
          force: current.force || force,
          live: current.live || live,
          markEnriched: current.markEnriched || markEnriched,
        }
      : options;
    set({ enrichQueued: { ...get().enrichQueued, [key]: queued } });
    return;
  }
  set({ enrichInflight: { ...get().enrichInflight, [key]: true } });
  void (async () => {
    let retryAfterFailure: EnrichOptions | null = null;
    try {
      const [artifacts, transitions] = await Promise.all([
        listArtifacts(server, sessionId, turnId),
        listAllTransitions(server, sessionId, turnId),
      ]);
      const current = get().sessions[sessionKeyFull];
      if (
        (get().sessionVersions[sessionKeyFull] ?? 0) !== sessionVersion
        || !current?.turns[turnId]
      ) {
        return;
      }
      let next = setArtifacts(current, turnId, artifacts.items, live);
      next = setTransitions(next, turnId, transitions.items);
      set({
        sessions: { ...get().sessions, [sessionKeyFull]: next },
        ...(markEnriched
          ? { enriched: { ...get().enriched, [key]: true as const } }
          : {}),
      });
    } catch {
      const retryCount = options.retryCount ?? 0;
      if (
        retryCount < ENRICH_RETRY_DELAYS_MS.length
        && (get().sessionVersions[sessionKeyFull] ?? 0) === sessionVersion
        && get().sessions[sessionKeyFull]?.turns[turnId]
      ) {
        retryAfterFailure = { ...options, retryCount: retryCount + 1 };
      }
    } finally {
      if ((get().sessionVersions[sessionKeyFull] ?? 0) === sessionVersion) {
        const queued = get().enrichQueued[key];
        const enrichQueued = { ...get().enrichQueued };
        const enrichInflight = { ...get().enrichInflight };
        delete enrichQueued[key];
        delete enrichInflight[key];
        set({
          enrichInflight,
          enrichQueued,
        });
        if (queued) {
          enrichTurn(set, get, server, sessionId, turnId, queued);
        } else if (retryAfterFailure) {
          const retryOptions = retryAfterFailure;
          const retryCount = retryOptions.retryCount ?? 1;
          const delay = ENRICH_RETRY_DELAYS_MS[retryCount - 1];
          setTimeout(() => {
            if ((get().sessionVersions[sessionKeyFull] ?? 0) === sessionVersion) {
              enrichTurn(set, get, server, sessionId, turnId, retryOptions);
            }
          }, delay);
        }
      }
    }
  })();
}

/**
 * Read sub-template identity when an internal job starts. Live results use the
 * server's data-ready frame; historical terminal jobs are already persisted.
 */
function maybeEnrich(
  set: Set,
  get: Get,
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  job: Job,
  live: boolean,
): void {
  const entry = get().sessions[sessionKey(server.id, sessionId)]?.turns[turnId];
  const isSubTemplateParent = job.step_type === "sub_template"
    || job.kind === "sub_template"
    || job.provider === "sub_template";
  const unresolvedRunningCall = entry?.jobs.some((candidate) => {
    const candidateIsParent = candidate.step_type === "sub_template"
      || candidate.kind === "sub_template"
      || candidate.provider === "sub_template";
    if (!candidateIsParent || candidate.status !== "running") return false;
    return !(entry.transitions ?? []).some((record) => {
      if (record.from_job_id !== candidate.job_id) return false;
      const detail = record.detail && typeof record.detail === "object"
        ? record.detail as Record<string, unknown>
        : null;
      return typeof detail?.sub_call === "string";
    });
  }) ?? false;
  if (job.execution_data_ready) {
    enrichTurn(set, get, server, sessionId, turnId, {
      force: true,
      live,
      markEnriched: true,
    });
    return;
  }
  if (!isSubTemplateParent && unresolvedRunningCall) {
    enrichTurn(set, get, server, sessionId, turnId, {
      force: true,
      live,
      markEnriched: false,
    });
  }
  if (!isJobTerminal(job.status)) {
    return;
  }
  if (live) {
    return;
  }
  if (job.kind === "formatter" || isSubTemplateParent) {
    enrichTurn(set, get, server, sessionId, turnId, {
      force: true,
      live,
      markEnriched: true,
    });
    return;
  }
  if (job.kind === "step") {
    enrichTurn(set, get, server, sessionId, turnId, {
      force: false,
      live,
      markEnriched: true,
    });
  }
}
