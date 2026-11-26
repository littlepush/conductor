



//




//













import { create } from "zustand";


export const BLANK_INSTANCE_KEY = "blank";


export function instanceUiKey(serverId: string | null, sessionId: string | null): string {
  return serverId && sessionId ? `${serverId}/${sessionId}` : BLANK_INSTANCE_KEY;
}


export interface InstanceUi {
  /** Per-session console presentation. */
  viewMode: "message" | "visual";

  timelineScroll: number;

  inspectorTab: "turn" | "files" | null;

  inspectorScroll: number;

  composerFocused: boolean;
  /** Visual record list reading state, retained across Message / Visual switches. */
  visualRecordScroll: number;
  visualFollowingRecords: boolean;
  visualUnreadRecords: number;
  visualNewestRecordAt: string | null;
  visualCamera: { zoom: number; yaw: number; pitch: number; panX: number; panY: number };
  visualFollowLive: boolean;
  visualSelectedObjectId: string | null;
  visualTurnId: string | null;
}

const DEFAULT_INSTANCE_UI: InstanceUi = {
  viewMode: "message",
  timelineScroll: 0,
  inspectorTab: null,
  inspectorScroll: 0,
  composerFocused: false,
  visualRecordScroll: 0,
  visualFollowingRecords: true,
  visualUnreadRecords: 0,
  visualNewestRecordAt: null,
  visualCamera: { zoom: 0.9, yaw: 0, pitch: 54, panX: 0, panY: 35 },
  visualFollowLive: true,
  visualSelectedObjectId: null,
  visualTurnId: null,
};

const VISUAL_INSTANCE_UI_KEY = "conductor.instanceUi.visual";

type PersistedVisualUi = Pick<
  InstanceUi,
  | "visualRecordScroll"
  | "visualFollowingRecords"
  | "visualUnreadRecords"
  | "visualNewestRecordAt"
  | "visualCamera"
  | "visualFollowLive"
  | "visualSelectedObjectId"
  | "visualTurnId"
>;

function validCamera(value: unknown): value is InstanceUi["visualCamera"] {
  if (!value || typeof value !== "object") return false;
  const camera = value as Record<string, unknown>;
  return ["zoom", "yaw", "pitch", "panX", "panY"].every(
    (key) => typeof camera[key] === "number" && Number.isFinite(camera[key]),
  );
}

function validPersistedVisualUi(value: unknown): value is PersistedVisualUi {
  if (!value || typeof value !== "object") return false;
  const item = value as Partial<PersistedVisualUi>;
  return (
    typeof item.visualRecordScroll === "number" &&
    Number.isFinite(item.visualRecordScroll) &&
    typeof item.visualFollowingRecords === "boolean" &&
    typeof item.visualUnreadRecords === "number" &&
    Number.isFinite(item.visualUnreadRecords) &&
    (item.visualNewestRecordAt === null || typeof item.visualNewestRecordAt === "string") &&
    validCamera(item.visualCamera) &&
    typeof item.visualFollowLive === "boolean" &&
    (item.visualSelectedObjectId === null || typeof item.visualSelectedObjectId === "string") &&
    (item.visualTurnId === null || typeof item.visualTurnId === "string")
  );
}

function loadPersistedVisualUi(): Record<string, PersistedVisualUi> {
  try {
    const parsed = JSON.parse(sessionStorage.getItem(VISUAL_INSTANCE_UI_KEY) ?? "null") as unknown;
    if (!parsed || typeof parsed !== "object") return {};
    const envelope = parsed as { version?: unknown; items?: unknown };
    if (envelope.version !== 1 || !envelope.items || typeof envelope.items !== "object") return {};
    return Object.fromEntries(
      Object.entries(envelope.items as Record<string, unknown>)
        .filter((entry): entry is [string, PersistedVisualUi] => validPersistedVisualUi(entry[1])),
    );
  } catch {
    return {};
  }
}

function persistVisualUi(byKey: Record<string, InstanceUi>): void {
  const items = Object.fromEntries(
    Object.entries(byKey).map(([key, item]) => [key, {
      visualRecordScroll: item.visualRecordScroll,
      visualFollowingRecords: item.visualFollowingRecords,
      visualUnreadRecords: item.visualUnreadRecords,
      visualNewestRecordAt: item.visualNewestRecordAt,
      visualCamera: item.visualCamera,
      visualFollowLive: item.visualFollowLive,
      visualSelectedObjectId: item.visualSelectedObjectId,
      visualTurnId: item.visualTurnId,
    } satisfies PersistedVisualUi]),
  );
  try {
    sessionStorage.setItem(VISUAL_INSTANCE_UI_KEY, JSON.stringify({ version: 1, items }));
  } catch {
    // Memory state remains available when browser storage is disabled or full.
  }
}

interface InstanceUiState {

  byKey: Record<string, InstanceUi>;

  save: (key: string, patch: Partial<InstanceUi>) => void;

  clear: (key: string) => void;
}


export function selectInstanceUi(state: InstanceUiState, key: string): InstanceUi {
  return state.byKey[key] ?? DEFAULT_INSTANCE_UI;
}

export const useInstanceUiStore = create<InstanceUiState>((set, get) => ({
  byKey: {},

  save: (key, patch) => {
    const current = get().byKey[key] ?? DEFAULT_INSTANCE_UI;
    const byKey = { ...get().byKey, [key]: { ...current, ...patch } };
    persistVisualUi(byKey);
    set({ byKey });
  },

  clear: (key) => {
    dropPendingScroll(key);
    const next = { ...get().byKey };
    delete next[key];
    persistVisualUi(next);
    set({ byKey: next });
  },
}));

export function initInstanceUi(): void {
  const persisted = loadPersistedVisualUi();
  const byKey = Object.fromEntries(
    Object.entries(persisted).map(([key, item]) => [key, { ...DEFAULT_INSTANCE_UI, ...item }]),
  );
  useInstanceUiStore.setState({ byKey });
}




export const SCROLL_SAVE_THROTTLE_MS = 200;


export type ScrollChannel = "timelineScroll" | "inspectorScroll" | "visualRecordScroll";

const scrollTimers = new Map<string, number>();
const pendingScroll = new Map<string, number>();

function timerKey(channel: ScrollChannel, key: string): string {
  return `${channel}:${key}`;
}


function dropPendingScroll(key: string): void {
  for (const channel of ["timelineScroll", "inspectorScroll", "visualRecordScroll"] as const) {
    const tKey = timerKey(channel, key);
    const timer = scrollTimers.get(tKey);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      scrollTimers.delete(tKey);
    }
    pendingScroll.delete(tKey);
  }
}





export function saveScrollThrottled(key: string, channel: ScrollChannel, top: number): void {
  const tKey = timerKey(channel, key);
  pendingScroll.set(tKey, top);
  if (scrollTimers.has(tKey)) {
    return;
  }
  scrollTimers.set(
    tKey,
    window.setTimeout(() => {
      scrollTimers.delete(tKey);
      const latest = pendingScroll.get(tKey);
      pendingScroll.delete(tKey);
      if (latest !== undefined) {
        useInstanceUiStore.getState().save(key, { [channel]: latest });
      }
    }, SCROLL_SAVE_THROTTLE_MS),
  );
}


export function flushScroll(key: string, channel: ScrollChannel): void {
  const tKey = timerKey(channel, key);
  const timer = scrollTimers.get(tKey);
  if (timer !== undefined) {
    window.clearTimeout(timer);
    scrollTimers.delete(tKey);
  }
  const latest = pendingScroll.get(tKey);
  pendingScroll.delete(tKey);
  if (latest !== undefined) {
    useInstanceUiStore.getState().save(key, { [channel]: latest });
  }
}
