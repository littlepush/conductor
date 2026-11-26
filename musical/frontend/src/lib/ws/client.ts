

//





import { getQueue } from "../api/sessions";
import {
  getTurnSnapshot,
  isTerminalTurnStatus,
  listEvents,
  listJobs,
  listRecentMessageChunks,
  listTurnMessages,
  listTurns,
  type TurnSnapshot,
} from "../api/turns";
import type { ServerEntry, Turn } from "../api/types";
import { EventDeduper } from "./events";
import type { BatonEvent, ClientFrame, ServerFrame, ServerListFrame } from "./frames";
import { buildWsUrl } from "./frames";
import { WsHeartbeat } from "./heartbeat";
import { PollChannel } from "./polling";
import { QueueSnapshotSync } from "./queueSync";


const BACKOFF_BASE_MS = 1000;
const BACKOFF_MAX_MS = 30_000;

const MAX_PAGES = 20;


const LAZY_SYNC_CONCURRENCY = 3;


export interface SessionChannel {
  readonly mode: "ws" | "polling";
  close(): void;
}


export type ConnectionState = "connecting" | "open" | "closed";

export interface SubscribeOptions {

  WebSocketImpl?: typeof WebSocket;
  onConnectionChange?: (state: ConnectionState) => void;
  onError?: (error: unknown) => void;

  backoffBaseMs?: number;

  backoffMaxMs?: number;

  pollIntervalMs?: number;
}


interface SessionSubscription {
  emit: (frame: ClientFrame) => void;

  emitBatch: (frames: ClientFrame[]) => void;

  count: number;

  subId: string | null;

  dedupers: Map<string, EventDeduper>;

  messageIds: Map<string, Set<number>>;

  snapshotTurns: Set<string>;

  snapshotInflight: Map<string, Promise<boolean>>;

  queueSync: QueueSnapshotSync;
}






interface ServerScopeSubscription {
  onEvent: (frame: ServerListFrame) => void;




  onReconnected: () => void;
}

class ServerWsConnection {
  private ws: WebSocket | null = null;
  private readonly sessions = new Map<string, SessionSubscription>();

  private serverScope: ServerScopeSubscription | null = null;
  private serverScopeCount = 0;
  private serverScopeSubId: string | null = null;

  private everConnected = false;
  private reconnectAttempts = 0;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private disposed = false;


  private readonly heartbeat = new WsHeartbeat();

  constructor(
    private readonly server: ServerEntry,
    private readonly options: SubscribeOptions,

    private readonly onDispose: () => void,
  ) {}


  get sessionCount(): number {
    return this.sessions.size;
  }


  get serverScopeRefCount(): number {
    return this.serverScopeCount;
  }

  get isOpen(): boolean {

    return this.ws !== null && this.ws.readyState === 1;
  }


  subscribe(
    sessionId: string,
    emit: (frame: ClientFrame) => void,
    emitBatch: (frames: ClientFrame[]) => void,
  ): SessionChannel {

    this.disposed = false;
    this.reconnectAttempts = 0;
    const existing = this.sessions.get(sessionId);
    if (existing) {
      existing.count += 1;
    } else {
      this.sessions.set(sessionId, {
        emit,
        emitBatch,
        count: 1,
        subId: null,
        dedupers: new Map(),
        messageIds: new Map(),
        snapshotTurns: new Set(),
        snapshotInflight: new Map(),
        queueSync: new QueueSnapshotSync(sessionId),
      });
      this.sendSubscribe(sessionId);
      void this.syncSession(sessionId);
    }
    return {
      mode: "ws",
      close: () => this.unsubscribe(sessionId),
    };
  }

  private unsubscribe(sessionId: string): void {
    const subscription = this.sessions.get(sessionId);
    if (!subscription) {
      return;
    }
    subscription.count -= 1;
    if (subscription.count > 0) {
      return;
    }
    this.sessions.delete(sessionId);
    if (subscription.subId !== null && this.isOpen && this.ws) {
      this.ws.send(JSON.stringify({ frame: "unsubscribe", sub_id: subscription.subId }));
    }
    if (this.sessions.size === 0 && this.serverScope === null) {
      this.dispose();
    }
  }






  subscribeServerScope(
    onEvent: (frame: ServerListFrame) => void,
    onReconnected: () => void,
  ): () => void {
    this.disposed = false;
    this.reconnectAttempts = 0;
    this.serverScopeCount += 1;
    this.serverScope = { onEvent, onReconnected };
    this.sendServerSubscribe();
    return () => this.unsubscribeServerScope();
  }

  private unsubscribeServerScope(): void {
    if (this.serverScope === null) {
      return;
    }
    this.serverScopeCount -= 1;
    if (this.serverScopeCount > 0) {
      return;
    }
    this.serverScope = null;
    if (this.serverScopeSubId !== null && this.isOpen && this.ws) {
      this.ws.send(JSON.stringify({ frame: "unsubscribe", sub_id: this.serverScopeSubId }));
    }
    this.serverScopeSubId = null;
    if (this.sessions.size === 0) {
      this.dispose();
    }
  }

  private sendServerSubscribe(): void {
    this.ensureOpen();

    if (this.isOpen && this.serverScope !== null) {
      this.ws?.send(JSON.stringify({ frame: "subscribe", scope: "server" }));
    }
  }


  private dispose(): void {
    this.disposed = true;
    this.heartbeat.stop();
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }

    this.serverScopeSubId = null;
    if (this.ws) {
      const ws = this.ws;
      this.ws = null;

      ws.onclose = null;
      ws.onerror = null;
      ws.close();
    }
    this.onDispose();
  }

  private ensureOpen(): void {

    if (this.disposed || this.isOpen || (this.ws && this.ws.readyState === 0)) {
      return;
    }
    const WSImpl = this.options.WebSocketImpl ?? WebSocket;
    this.options.onConnectionChange?.("connecting");
    notifyConnectionState(this.server.id, "connecting");
    const ws = new WSImpl(buildWsUrl(this.server, "/ws/client"));
    this.ws = ws;




    ws.onopen = () => {
      const isReconnect = this.everConnected;
      this.everConnected = true;
      this.reconnectAttempts = 0;
      this.heartbeat.start(
        () => {
          if (this.isOpen && this.ws) {
            this.ws.send(JSON.stringify({ frame: "ping" }));
          }
        },
        () => this.handleDeadLink(),
      );
      this.options.onConnectionChange?.("open");
      notifyConnectionState(this.server.id, "open");

      this.sendServerSubscribe();

      for (const sessionId of this.sessions.keys()) {
        this.sendSubscribe(sessionId);
        void this.syncSession(sessionId, isReconnect);
      }


      if (isReconnect) {
        this.serverScope?.onReconnected();
      }
    };
    ws.onmessage = (message: MessageEvent<string>) => {

      this.heartbeat.noteActivity();
      this.handleMessage(message.data);
    };
    ws.onerror = () => {
      this.options.onError?.(new Error("WebSocket connection error"));
    };
    ws.onclose = () => {
      this.heartbeat.stop();
      this.ws = null;
      this.options.onConnectionChange?.("closed");
      notifyConnectionState(this.server.id, "closed");
      this.scheduleReconnect();
    };
  }





  private handleDeadLink(): void {
    const ws = this.ws;
    if (!ws || this.disposed) {
      return;
    }
    ws.onopen = null;
    ws.onmessage = null;
    ws.onerror = null;
    ws.onclose = null;
    try {
      ws.close();
    } catch {
      // Ignore expected cleanup failures.
    }
    this.ws = null;
    this.options.onConnectionChange?.("closed");
    notifyConnectionState(this.server.id, "closed");
    this.scheduleReconnect();
  }

  private sendSubscribe(sessionId: string): void {
    this.ensureOpen();

    if (this.isOpen) {
      this.ws?.send(JSON.stringify({ frame: "subscribe", session_id: sessionId }));
    }
  }

  private scheduleReconnect(): void {
    if (this.disposed || (this.sessions.size === 0 && this.serverScope === null) || this.reconnectTimer !== null) {
      return;
    }
    const base = this.options.backoffBaseMs ?? BACKOFF_BASE_MS;
    const max = this.options.backoffMaxMs ?? BACKOFF_MAX_MS;
    const delay = Math.min(base * 2 ** this.reconnectAttempts, max) * (0.9 + Math.random() * 0.2);
    this.reconnectAttempts += 1;
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      if (!this.disposed && (this.sessions.size > 0 || this.serverScope !== null)) {
        this.ensureOpen();
      }
    }, delay);
  }


  private handleMessage(raw: string): void {
    let frame: ServerFrame;
    try {
      frame = JSON.parse(raw) as ServerFrame;
    } catch {
      return;
    }
    switch (frame.frame) {
      case "hello":
      case "sub_ack":
        if (frame.frame === "sub_ack") {
          if (frame.scope.server) {

            this.serverScopeSubId = frame.sub_id;
          } else if (frame.scope.session_id) {
            const subscription = this.sessions.get(frame.scope.session_id);
            if (subscription) {
              subscription.subId = frame.sub_id;
            }
          }
        }
        return;
      case "pong":

        return;
      case "error":
        this.options.onError?.(new Error(`${frame.code}: ${frame.message}`));
        return;
      case "sessions_changed":
      case "opened_sessions_changed":
      case "custom_skins_changed":
      case "providers_changed":
      case "metadata_updated":

        this.serverScope?.onEvent(frame);
        return;
      case "turn":
      case "event":
      case "message":
      case "job":
      case "queue":
      case "session_title":
        this.dispatch(frame);
        return;
    }
  }

  private dispatch(frame: ClientFrame): void {


    const scopeKey = this.sessionIdOf(frame);
    if (scopeKey === null) {
      return;
    }
    const subscription = this.sessions.get(scopeKey);
    if (!subscription) {
      return;
    }
    switch (frame.frame) {
      case "turn":
        subscription.emit(frame);
        return;
      case "event": {
        const deduper = this.deduperFor(subscription, frame.turn_id);
        if (deduper.noteLive(frame.event.event_id)) {
          subscription.emit(frame);
        }
        return;
      }
      case "chunk_history":
        subscription.emit(frame);
        return;
      case "message": {
        let known = subscription.messageIds.get(frame.turn_id);
        if (!known) {
          known = new Set();
          subscription.messageIds.set(frame.turn_id, known);
        }
        if (!known.has(frame.message.id)) {
          known.add(frame.message.id);
          subscription.emit(frame);
        }
        return;
      }
      case "job":
        subscription.emit(frame);
        return;
      case "queue":
        subscription.queueSync.noteLiveFrame(frame);
        subscription.emit(frame);
        return;
      case "session_title":


        subscription.emit(frame);
        return;
    }
  }

  private sessionIdOf(frame: ClientFrame): string | null {
    switch (frame.frame) {
      case "turn":
        return frame.turn.session_id ?? null;
      case "event":
        return frame.event.session_id ?? null;
      case "chunk_history":
        return frame.session_id;
      case "message":
        return frame.message.session_id ?? null;
      case "job":
        return frame.job.session_id ?? null;
      case "queue":
        return frame.session_id;
      case "session_title":
        return frame.session_id;
    }
  }

  private deduperFor(subscription: SessionSubscription, turnId: string): EventDeduper {
    let deduper = subscription.dedupers.get(turnId);
    if (!deduper) {
      deduper = new EventDeduper();
      subscription.dedupers.set(turnId, deduper);
    }
    return deduper;
  }















  private async syncSession(sessionId: string, recoverJobs = false): Promise<void> {
    const subscription = this.sessions.get(sessionId);
    if (!subscription) {
      return;
    }
    let latestTurnId: string | null = null;
    try {
      const turns = await this.fetchAllTurns(sessionId);
      subscription.emitBatch(
        turns.map((turn) => ({ frame: "turn", turn_id: turn.turn_id, turn }) as ClientFrame),
      );

      latestTurnId = turns[0]?.turn_id ?? null;
      if (latestTurnId !== null) {
        const latest = turns[0];
        if (recoverJobs && !isTerminalTurnStatus(latest.status)) {
          await this.syncTurnJobs(subscription, sessionId, latest, subscription.emitBatch);
        }
        await this.syncTurn(subscription, sessionId, latest, subscription.emitBatch);
      }
    } catch (error) {

      this.options.onError?.(error);
    }
    try {
      const queue = await getQueue(this.server, sessionId);
      subscription.queueSync.resetSnapshot(queue.items, (frame) => subscription.emit(frame));
    } catch (error) {
      this.options.onError?.(error);
    }
  }

  /** Reload active jobs after reconnect so saved completion facts missed while offline are delivered. */
  private async syncTurnJobs(
    subscription: SessionSubscription,
    sessionId: string,
    turn: Turn,
    batch: (frames: ClientFrame[]) => void,
  ): Promise<void> {
    if (!this.sessions.has(sessionId)) {
      return;
    }
    try {
      const jobs = await listJobs(this.server, sessionId, turn.turn_id);
      if (jobs.items.length > 0 && this.sessions.get(sessionId) === subscription) {
        batch(
          jobs.items.map((job) => ({
            frame: "job",
            turn_id: turn.turn_id,
            job,
          }) as ClientFrame),
        );
      }
    } catch (error) {
      this.options.onError?.(error);
    }
  }


  async resyncQueueFor(sessionId: string): Promise<void> {
    const subscription = this.sessions.get(sessionId);
    if (!subscription) {
      return;
    }
    try {
      const queue = await getQueue(this.server, sessionId);
      subscription.queueSync.applySnapshot(queue.items, (frame) => subscription.emit(frame));
    } catch (error) {
      this.options.onError?.(error);
    }
  }

  private async fetchAllTurns(sessionId: string): Promise<Turn[]> {
    const turns: Turn[] = [];
    for (let page = 0; page < MAX_PAGES; page += 1) {
      const result = await listTurns(this.server, sessionId, { limit: 1000, offset: turns.length });
      turns.push(...result.items);
      if (result.items.length < 1000) {
        break;
      }
    }
    return turns;
  }
















  private async syncTurn(
    subscription: SessionSubscription,
    sessionId: string,
    turn: Turn,
    batch: (frames: ClientFrame[]) => void,
  ): Promise<void> {
    const deduper = this.deduperFor(subscription, turn.turn_id);
    let snapshotLoaded = false;
    if (isTerminalTurnStatus(turn.status)) {
      snapshotLoaded = await this.syncTurnSnapshot(sessionId, turn, batch);

    }

    if (snapshotLoaded && await this.syncRecentChunks(subscription, sessionId, turn, batch)) {
      await this.syncTurnMessages(subscription, sessionId, turn, batch);
      return;
    }

    while (true) {
      const previousSeq = deduper.afterSeq;
      const events = await listEvents(
        this.server,
        sessionId,
        turn.turn_id,
        deduper.afterSeq,
        1000,
      );
      const fresh = deduper.mergeBackfill(events.items);
      const relevant = snapshotLoaded
        ? fresh.filter((stored) => stored.event === "message_chunk")
        : fresh;
      if (relevant.length > 0) {
        batch(
          relevant.map((stored) => ({
            frame: "event",
            turn_id: turn.turn_id,
            job_id: stored.job_id,
            event: stored.payload as BatonEvent,
          }) as ClientFrame),
        );
      }
      if (events.items.length < 1000) {
        break;
      }
      if (deduper.afterSeq <= previousSeq) {
        break;
      }
    }

    if (!snapshotLoaded) {
      await this.syncRecentChunks(subscription, sessionId, turn, batch);
    }

    await this.syncTurnMessages(subscription, sessionId, turn, batch);
  }

  private async syncRecentChunks(
    subscription: SessionSubscription,
    sessionId: string,
    turn: Turn,
    batch: (frames: ClientFrame[]) => void,
  ): Promise<boolean> {
    try {
      const chunks = await listRecentMessageChunks(this.server, sessionId, turn.turn_id, 512);
      const deduper = this.deduperFor(subscription, turn.turn_id);
      // This endpoint returns a sparse tail, not a contiguous event page. Register
      // identifiers without advancing the events cursor past unseen records.
      const fresh = chunks.items
        .filter((stored) => deduper.noteLive(stored.event_id))
        .sort((left, right) => left.seq - right.seq);
      const frames: ClientFrame[] = [];
      if (Array.isArray(chunks.identities)) {
        frames.push({
          frame: "chunk_history",
          session_id: sessionId,
          turn_id: turn.turn_id,
          identities: chunks.identities,
        });
      }
      frames.push(
        ...fresh.map((stored) => ({
            frame: "event",
            turn_id: turn.turn_id,
            job_id: stored.job_id,
            event: stored.payload as BatonEvent,
          }) as ClientFrame),
      );
      if (frames.length > 0) {
        batch(frames);
      }
      return true;
    } catch {
      return false;
    }
  }








  private async syncTurnSnapshot(
    sessionId: string,
    turn: Turn,
    batch: (frames: ClientFrame[]) => void,
  ): Promise<boolean> {
    const subscription = this.sessions.get(sessionId);
    if (!subscription) {
      return false;
    }



    if (subscription.snapshotTurns.has(turn.turn_id)) {
      return true;
    }
    const inflight = subscription.snapshotInflight.get(turn.turn_id);
    if (inflight) {
      return inflight;
    }
    const task = this.loadTurnSnapshot(sessionId, turn, subscription, batch);
    subscription.snapshotInflight.set(turn.turn_id, task);
    return task;
  }

  private async loadTurnSnapshot(
    sessionId: string,
    turn: Turn,
    subscription: SessionSubscription,
    batch: (frames: ClientFrame[]) => void,
  ): Promise<boolean> {
    let snapshot: TurnSnapshot;
    try {
      snapshot = await getTurnSnapshot(this.server, sessionId, turn.turn_id);
    } catch {

      subscription.snapshotInflight.delete(turn.turn_id);
      return false;
    }
    subscription.snapshotTurns.add(turn.turn_id);
    subscription.snapshotInflight.delete(turn.turn_id);
    const frames: ClientFrame[] = [];
    const envelope = (
      event: string,
      eventId: string,
      ts: string,
      subagent: string | null,
      data: Record<string, unknown>,
      jobId: string | null = null,
    ): ClientFrame =>
      ({
        frame: "event",
        turn_id: turn.turn_id,
        job_id: jobId,
        event: {
          frame: "event",
          protocol: 1,
          event,
          event_id: eventId,
          ts,
          baton_instance: "",
          session_id: turn.session_id ?? sessionId,
          agent_session_id: "",
          provider: "",
          subagent,
          cmd_id: null,
          data,
        },
      }) as ClientFrame;
    for (const item of snapshot.tool_calls) {
      frames.push(
        envelope(
          "tool_call",
          `snap_tc_${item.tool_call_id}`,
          (typeof item.ended_at === "string" && item.ended_at) ||
            (typeof item.started_at === "string" && item.started_at) ||
            "",
          item.subagent,
          item as Record<string, unknown>,
        ),
      );
    }
    for (const request of snapshot.human_requests) {
      frames.push(
        envelope(
          "human_request",
          `snap_hr_${request.request_id}`,
          typeof request.ts === "string" ? request.ts : "",
          (request.subagent as string | null) ?? null,
          request as Record<string, unknown>,
          request.job_id,
        ),
      );
    }
    for (const sample of snapshot.usage) {
      frames.push(
        envelope(
          "usage",
          `snap_u_${sample.ts}_${sample.used}`,
          sample.ts,
          null,
          sample as unknown as Record<string, unknown>,
        ),
      );
    }
    if (frames.length > 0) {
      batch(frames);
    }
    return true;
  }


  private async syncTurnMessages(
    subscription: SessionSubscription,
    sessionId: string,
    turn: Turn,
    batch: (frames: ClientFrame[]) => void,
  ): Promise<void> {
    let known = subscription.messageIds.get(turn.turn_id);
    if (!known) {
      known = new Set();
      subscription.messageIds.set(turn.turn_id, known);
    }
    for (let page = 0; page < MAX_PAGES; page += 1) {
      const messages = await listTurnMessages(this.server, sessionId, turn.turn_id, {
        limit: 1000,
        offset: known.size,
      });
      const freshMessages = messages.items.filter((message) => !known.has(message.id));
      for (const message of freshMessages) {
        known.add(message.id);
      }
      if (freshMessages.length > 0) {
        batch(
          freshMessages.map(
            (message) => ({ frame: "message", turn_id: turn.turn_id, message }) as ClientFrame,
          ),
        );
      }
      if (messages.items.length < 1000 || known.size >= messages.total) {
        break;
      }
    }
  }


  private lazyQueue: (() => Promise<void>)[] = [];
  private lazyRunning = 0;

  private enqueueLazy(task: () => Promise<void>): void {
    this.lazyQueue.push(task);
    this.pumpLazy();
  }

  private pumpLazy(): void {
    while (this.lazyRunning < LAZY_SYNC_CONCURRENCY && this.lazyQueue.length > 0) {
      const task = this.lazyQueue.shift();
      if (!task) {
        break;
      }
      this.lazyRunning += 1;
      void task().finally(() => {
        this.lazyRunning -= 1;
        this.pumpLazy();
      });
    }
  }





  ensureTurnHistory(sessionId: string, turn: Turn): void {
    const subscription = this.sessions.get(sessionId);
    if (!subscription) {
      return;
    }
    this.enqueueLazy(() => this.syncTurn(subscription, sessionId, turn, subscription.emitBatch));
  }
}


const connections = new Map<string, ServerWsConnection>();






const connectionListeners = new Map<string, Set<(state: ConnectionState) => void>>();

const lastConnectionStates = new Map<string, ConnectionState>();


export function onConnectionState(
  serverId: string,
  listener: (state: ConnectionState) => void,
): () => void {
  let set = connectionListeners.get(serverId);
  if (!set) {
    set = new Set();
    connectionListeners.set(serverId, set);
  }
  set.add(listener);
  return () => {
    set.delete(listener);
    if (set.size === 0) {
      connectionListeners.delete(serverId);
    }
  };
}


export function lastConnectionState(serverId: string): ConnectionState | null {
  return lastConnectionStates.get(serverId) ?? null;
}

function notifyConnectionState(serverId: string, state: ConnectionState): void {
  lastConnectionStates.set(serverId, state);
  connectionListeners.get(serverId)?.forEach((listener) => listener(state));
}

function getConnection(server: ServerEntry, options: SubscribeOptions): ServerWsConnection {
  let connection = connections.get(server.id);
  if (!connection) {
    connection = new ServerWsConnection(server, options, () => {

      if (connections.get(server.id) === connection) {
        connections.delete(server.id);
      }
    });
    connections.set(server.id, connection);
  }
  return connection;
}






export function ensureTurnHistoryFor(
  serverId: string,
  sessionId: string,
  turn: Turn,
): void {
  const connection = connections.get(serverId);
  if (connection) {
    connection.ensureTurnHistory(sessionId, turn);
  }
}


export function connectionCount(): number {
  return connections.size;
}


export function resetConnectionsForTest(): void {
  connections.clear();
  connectionListeners.clear();
  lastConnectionStates.clear();
}









export function resyncQueueForSession(serverId: string, sessionId: string): void {
  const connection = connections.get(serverId);
  if (connection) {
    void connection.resyncQueueFor(sessionId);
  }
}







export function subscribeSession(
  server: ServerEntry,
  sessionId: string,
  emit: (frame: ClientFrame) => void,
  options: SubscribeOptions = {},

  emitBatch: (frames: ClientFrame[]) => void = () => {},
): SessionChannel {
  if (server.auth.type === "basic") {
    const channel = new PollChannel(server, sessionId, emit, {
      onError: options.onError,
      intervalMs: options.pollIntervalMs,
    });
    channel.start();
    return channel;
  }
  return getConnection(server, options).subscribe(sessionId, emit, emitBatch);
}


export function kickChannel(channel: SessionChannel): void {
  if (channel.mode === "polling") {
    (channel as PollChannel).kick();
  }
}











export function subscribeServerEvents(
  server: ServerEntry,
  onEvent: (frame: ServerListFrame) => void,
  onReconnected: () => void,
  options: SubscribeOptions = {},
): () => void {
  if (server.auth.type === "basic") {
    return () => {};
  }
  return getConnection(server, options).subscribeServerScope(onEvent, onReconnected);
}
