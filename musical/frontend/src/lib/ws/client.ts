// 会话数据通道（方案 §4.4）：每服务器一条 WS 连接（懒建立、引用计数订阅、
// 断线指数退避重连），Basic 型服务器自动走 REST 轮询降级（§3.3-④）。
//
// 打开会话时 subscribeSession(server, sessionId, emit)：
// - NONE / TOKEN：WS /ws/client 建连，先订阅、再拉历史（turn 全量 + events
//   补洞 + messages），按 event_id 去重合并；重连后按游标补洞 + queue 快照重建；
// - BASIC：PollChannel 轮询（见 polling.ts），帧形态与 WS 一致，消费方无感。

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

/** 重连退避参数：1s 起步、倍率 2、上限 30s、±10% 抖动。 */
const BACKOFF_BASE_MS = 1000;
const BACKOFF_MAX_MS = 30_000;
/** 单轮历史翻页的安全上限 */
const MAX_PAGES = 20;
/** 懒加载详情（视口触发的 ensureTurnHistory）的最大并发路数：快速滚动到顶
 *  时一次性触发十几个 turn，超过的路数排队等前面的跑完再发。 */
const LAZY_SYNC_CONCURRENCY = 3;

/** 会话数据通道：close() 退订（引用计数归零释放连接 / 停止轮询）。 */
export interface SessionChannel {
  readonly mode: "ws" | "polling";
  close(): void;
}

/** 连接状态变化回调（S2 顶栏在线徽章的数据源之一）。 */
export type ConnectionState = "connecting" | "open" | "closed";

export interface SubscribeOptions {
  /** 注入 WebSocket 实现（测试用；缺省用浏览器原生） */
  WebSocketImpl?: typeof WebSocket;
  onConnectionChange?: (state: ConnectionState) => void;
  onError?: (error: unknown) => void;
  /** 重连退避起步毫秒（测试用） */
  backoffBaseMs?: number;
  /** 重连退避上限毫秒（测试用） */
  backoffMaxMs?: number;
  /** 轮询通道间隔毫秒（Basic 降级用；测试注入短间隔） */
  pollIntervalMs?: number;
}

/** 单个会话的订阅状态（挂在连接上，跨重连保留——去重游标存活）。 */
interface SessionSubscription {
  emit: (frame: ClientFrame) => void;
  /** 批量帧出口（历史装载通道）：整批折完一次提交 store，避免逐帧重渲染 */
  emitBatch: (frames: ClientFrame[]) => void;
  /** 引用计数：同一会话多个组件订阅共享一条通道 */
  count: number;
  /** WS sub_id（重连重新订阅后更新） */
  subId: string | null;
  /** turnId → 事件去重游标（补洞依据，跨重连存活） */
  dedupers: Map<string, EventDeduper>;
  /** turnId → 已知消息 id（message 帧只推一次，轮询 / 重拉据此去重） */
  messageIds: Map<string, Set<number>>;
  /** 已装载过 snapshot 的终态 turn（终态不会变，重连补洞不再重复下载） */
  snapshotTurns: Set<string>;
  /** 在途的 snapshot 装载（订阅时与 onopen 的 syncSession 会并发，按 turn 去重） */
  snapshotInflight: Map<string, Promise<boolean>>;
  /** 队列快照同步（重连后 resetSnapshot 重建） */
  queueSync: QueueSnapshotSync;
}

/**
 * 服务器作用域订阅（api.md §7 服务器作用域通知帧）：会话列表变更通知
 * （sessions_changed / opened_sessions_changed）的接收端。回调集合全局唯一
 * ——app/serverEventSync.ts 是唯一的接线方，多路订阅只做引用计数。
 */
interface ServerScopeSubscription {
  onEvent: (frame: ServerListFrame) => void;
  /**
   * 断线恢复时调用一次（首连不触发）：断线期间的服务器作用域帧不补发
   * （服务端不做补发游标），接线层在这里重拉列表与清单补齐遗漏。
   */
  onReconnected: () => void;
}

class ServerWsConnection {
  private ws: WebSocket | null = null;
  private readonly sessions = new Map<string, SessionSubscription>();
  /** 服务器作用域订阅（null = 未订阅；引用计数见 serverScopeCount） */
  private serverScope: ServerScopeSubscription | null = null;
  private serverScopeCount = 0;
  private serverScopeSubId: string | null = null;
  /** 是否至少成功连上过一次（onReconnected 只在断线恢复时触发） */
  private everConnected = false;
  private reconnectAttempts = 0;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private disposed = false;
  /** 心跳保活（lib/ws/heartbeat.ts）：空闲连接保持流量，防休眠 / NAT / 代理
   *  空闲超时静默掐断；ping 无应答提前判死，触发快速重连（不等 TCP 超时）。 */
  private readonly heartbeat = new WsHeartbeat();

  constructor(
    private readonly server: ServerEntry,
    private readonly options: SubscribeOptions,
    /** 全部退订后的回调：把连接从注册表移除（模块级 registry 惰性清理） */
    private readonly onDispose: () => void,
  ) {}

  /** 当前会话订阅数（测试与断言用）。 */
  get sessionCount(): number {
    return this.sessions.size;
  }

  /** 服务器作用域订阅的引用计数（测试与断言用）。 */
  get serverScopeRefCount(): number {
    return this.serverScopeCount;
  }

  get isOpen(): boolean {
    // readyState：0 = CONNECTING，1 = OPEN（用数值字面量，不依赖全局 WebSocket 常量，测试可注入假实现）
    return this.ws !== null && this.ws.readyState === 1;
  }

  /** 订阅一个会话：引用计数 +1，首次订阅懒建连。返回退订句柄。 */
  subscribe(
    sessionId: string,
    emit: (frame: ClientFrame) => void,
    emitBatch: (frames: ClientFrame[]) => void,
  ): SessionChannel {
    // 连接可能曾被全部退订过（disposed）：重新订阅时复活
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

  /**
   * 订阅服务器作用域（api.md §7）：会话列表 / 已打开清单变更通知。
   * 与会话订阅共用同一条连接（心跳、重连、慢消费者保护全部复用）；
   * 连接常驻由本订阅维持（dispose 只在会话订阅与服务器订阅都归零时发生）。
   */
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
    // 连接还在握手时不能发帧：onopen 会重新订阅（含服务器作用域），这里跳过
    if (this.isOpen && this.serverScope !== null) {
      this.ws?.send(JSON.stringify({ frame: "subscribe", scope: "server" }));
    }
  }

  /** 全部退订：关连接、清定时器、从注册表移除。 */
  private dispose(): void {
    this.disposed = true;
    this.heartbeat.stop();
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    // sub_id 随连接一起失效：复活后 onopen 会拿到新的
    this.serverScopeSubId = null;
    if (this.ws) {
      const ws = this.ws;
      this.ws = null;
      // 正常退订关闭（不是断线）：不再重连，也不广播连接状态
      ws.onclose = null;
      ws.onerror = null;
      ws.close();
    }
    this.onDispose();
  }

  private ensureOpen(): void {
    // readyState：0 = CONNECTING，1 = OPEN
    if (this.disposed || this.isOpen || (this.ws && this.ws.readyState === 0)) {
      return;
    }
    const WSImpl = this.options.WebSocketImpl ?? WebSocket;
    this.options.onConnectionChange?.("connecting");
    notifyConnectionState(this.server.id, "connecting");
    const ws = new WSImpl(buildWsUrl(this.server, "/ws/client"));
    this.ws = ws;
    // 心跳保活（api.md §7 ping→pong）：此前注释「暂不发 ping、留待真实部署
    // 需要」的顾虑已被现实推翻——休眠 / NAT / 反向代理的空闲超时会静默掐断
    // 空闲 WS（2026-11-06 用户反馈终端断开无提示的根因）。心跳既保活，也让
    // 死链路尽早被发现主动重连，不等浏览器 TCP 自身的超时。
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
      // 服务器作用域订阅重发（重连后 sub 随旧连接失效）
      this.sendServerSubscribe();
      // 重连成功：重新订阅全部会话，然后逐会话补洞 + 队列快照重建
      for (const sessionId of this.sessions.keys()) {
        this.sendSubscribe(sessionId);
        void this.syncSession(sessionId, isReconnect);
      }
      // 断线恢复（首连不触发）：断线期间的服务器作用域帧不补发，接线层在
      // 这里重拉列表与清单补齐遗漏（api.md §7）
      if (isReconnect) {
        this.serverScope?.onReconnected();
      }
    };
    ws.onmessage = (message: MessageEvent<string>) => {
      // 对端来帧即链路活跃（pong / 业务帧都算，见 heartbeat.ts 判活口径）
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

  /**
   * 心跳判死（ping 无应答）：链路已死，但浏览器可能要等 TCP 自身超时（数分钟）
   * 才触发 onclose。摘掉回调主动走断线路径，让重连退避立刻起步。
   */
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
      // 已死的连接 close 抛错可忽略
    }
    this.ws = null;
    this.options.onConnectionChange?.("closed");
    notifyConnectionState(this.server.id, "closed");
    this.scheduleReconnect();
  }

  private sendSubscribe(sessionId: string): void {
    this.ensureOpen();
    // 连接还在握手时不能发帧：onopen 会重新订阅全部会话，这里跳过即可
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

  /** 帧分发：五类业务帧去重后推给消费者；握手帧只维护状态。 */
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
            // 服务器作用域订阅确认（scope:"server"）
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
        // 心跳应答：链路活跃标记已在 onmessage 入口处理，无业务载荷
        return;
      case "error":
        this.options.onError?.(new Error(`${frame.code}: ${frame.message}`));
        return;
      case "sessions_changed":
      case "opened_sessions_changed":
      case "custom_skins_changed":
      case "providers_changed":
      case "metadata_updated":
        // 服务器作用域通知帧：不走会话路由，直接推给接线层（app/serverEventSync.ts）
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
    // 每类帧内部都带 session_id（turn/event → 载荷信封；message/job → 条目；queue → 顶层），
    // 订阅作用域是 session：按它路由到对应订阅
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
        // 服务端只在标题实际变更时发（来源过滤与 user 改名守卫都在服务端），
        // 无需去重，直接推给消费者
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

  /**
   * 先订阅、再拉历史（api.md §7 补洞口径）：
   * turn 全量快照（列表帧全部先发，侧栏 / 时间线骨架立即渲染）→ 逐 turn
   * events 按游标翻页（去重合并，缺口填齐）→ messages 去重合并 → queue 快照
   * 重建。重连后复用同一批游标，只补断线期间的缺口。
   * 队列快照与 turn 拉取解耦（各自独立 try）：turn 历史拉取失败（瞬时错误）
   * 不该连带丢掉队列恢复——队列丢了没有自愈入口，排队面板就一直空着。
   *
   * 装载形态（2026-11-03 用户定稿）：turn 列表（含 prompt_summary / 状态 /
   * 时长，行头信息完整）一个请求拉全、整批一次提交立刻渲染；随后只装载
   * 最新 turn 的详情（用户落地处），历史 turn 的详情由时间线的视口观察器
   * 按「滚到谁装谁」驱动（ensureTurnHistory），不再打开会话就全量拉二十
   * 几个 turn 的事件和消息。
   */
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
      // 列表创建时间倒序：index 0 = 最新 turn（用户落地处，详情立即装载）
      latestTurnId = turns[0]?.turn_id ?? null;
      if (latestTurnId !== null) {
        const latest = turns[0];
        if (recoverJobs && !isTerminalTurnStatus(latest.status)) {
          await this.syncTurnJobs(subscription, sessionId, latest, subscription.emitBatch);
        }
        await this.syncTurn(subscription, sessionId, latest, subscription.emitBatch);
      }
    } catch (error) {
      // 历史拉取失败（离线等）：连接层的帧流不受影响，下一轮重连再补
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

  /** 队列快照对账：拉当前快照做最小 diff（切回会话时的自愈入口）。 */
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

  /**
   * 装载一个 turn 的详情（记录 + 消息）。批次走 emitBatch（一页一提交）；
   * live 出口用于最后一页之后到达的增量（与实时帧同通道）。
   * 去重游标（EventDeduper / messageIds）保证重复调用安全：懒加载重复触发、
   * 重连后的补拉都只补缺口。
   *
   * 终态 / 进行中分道（2026-11-04 用户反馈：终态 turn 不需要逐补丁重放，
   * 终态记录应是独立接口而不是在 events 上叠过滤参数）：
   * - 终态 turn：GET …/snapshot 一次拿结构化最终状态（tool_calls 每调用一条
   *   最终快照、usage 采样、human_requests），再从 recent chunks 端点补回最新
   *   512 个 message_chunk。快照不含原始输出块，而 Visual 必须按真实事件恢复块，
   *   不得按正文长度生成。旧版 podium 没有相关端点（404）时回退 events 全量重放。
   * - 进行中的 turn：events 全量重放——断线期间的流式文本只在 chunk 事件里，
   *   状态补丁的时序合成也依赖逐补丁到达。
   */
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
      // snapshot 不可用（旧版 podium 404 等）：回退原始事件全量重放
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

  /**
   * 终态 turn 的 snapshot 装载：把结构化记录折成事件帧（tool_call / usage /
   * human_request）走既有入库通道。帧的 event_id 用稳定合成键（snap_…），
   * 快照重复触发时入库层按键幂等（tool_call 按 id upsert、usage 按 event_id
   * 去重、human_request 按 request_id 去重）。端点不存在（旧版 podium 404）
   * 或请求失败返回 false，调用方回退事件重放。
   */
  private async syncTurnSnapshot(
    sessionId: string,
    turn: Turn,
    batch: (frames: ClientFrame[]) => void,
  ): Promise<boolean> {
    const subscription = this.sessions.get(sessionId);
    if (!subscription) {
      return false;
    }
    // 终态不会变：装载过就不再重复下载（订阅时与每次重连的 onopen 都会跑
    // syncSession，没有这道闸同一个快照会被拉两遍）；在途的并发调用共享同
    // 一个 Promise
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
      // 失败不驻留在途标记：下一次 syncSession（重连等）可以重试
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

  /** 终态 / 进行中共用的消息装载（聚合落库的最终文本，分页去重）。 */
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

  /** 懒加载执行队列：视口一次性触发多个 turn 时按 LAZY_SYNC_CONCURRENCY 排队。 */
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

  /**
   * 视口懒加载入口：装载指定 turn 的事件与消息（时间线滚到该组时触发）。
   * 订阅不存在（实例已关）是安全空操作；同一 turn 重复触发由去重游标兜住。
   */
  ensureTurnHistory(sessionId: string, turn: Turn): void {
    const subscription = this.sessions.get(sessionId);
    if (!subscription) {
      return;
    }
    this.enqueueLazy(() => this.syncTurn(subscription, sessionId, turn, subscription.emitBatch));
  }
}

/** 每服务器一条连接的注册表（懒建立，引用计数归零后移除）。 */
const connections = new Map<string, ServerWsConnection>();

/**
 * 每服务器连接状态的广播注册表。订阅的 options 回调（onConnectionChange）只在
 * 建连那一刻被捕获一次——同一服务器的连接被多个会话实例共享，后来的订阅者拿
 * 不到它；页面级的断线提示（useConnectionOffline）统一从这里消费状态变化。
 */
const connectionListeners = new Map<string, Set<(state: ConnectionState) => void>>();
/** 各服务器最近一次连接状态（hook 挂载时取初值，避免错过挂载前发生的断线）。 */
const lastConnectionStates = new Map<string, ConnectionState>();

/** 订阅某服务器的连接状态变化；返回退订函数。 */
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

/** 某服务器最近一次的连接状态（从未建连过返回 null）。 */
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
      // 仅当注册表里还是这条连接时才移除（防误删重建的新连接）
      if (connections.get(server.id) === connection) {
        connections.delete(server.id);
      }
    });
    connections.set(server.id, connection);
  }
  return connection;
}

/**
 * 视口懒加载入口（模块级，供 Timeline 的视口观察器调用——不在 React 组件里
 * 摸通道句柄，与 resyncQueueForSession 同一约束口径）。turn 行数据从时间线
 * store 里取（调用方传入），没有活跃订阅（实例已关）是安全空操作。
 */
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

/** 当前连接数（测试用）。 */
export function connectionCount(): number {
  return connections.size;
}

/** 清空连接注册表（测试用）。 */
export function resetConnectionsForTest(): void {
  connections.clear();
  connectionListeners.clear();
  lastConnectionStates.clear();
}

/**
 * 队列快照对账（2026-11-03 用户反馈：切走再切回后排队面板丢失，追加新任务
 * 也不带出历史项）：按 serverId / sessionId 定位活跃订阅，拉 GET …/queue
 * 当前快照与本地视图做最小 diff，订阅期间的快照重建若失败过（瞬时网络 /
 * 服务错误），切回会话时在这里补齐。没有活跃订阅时是安全空操作（轮询通道
 * 每轮全量快照比对，自带对账）。组件侧经此入口触发，不在 React 组件内读
 * 通道句柄（react-hooks/immutability 约束）。
 */
export function resyncQueueForSession(serverId: string, sessionId: string): void {
  const connection = connections.get(serverId);
  if (connection) {
    void connection.resyncQueueFor(sessionId);
  }
}

/**
 * 打开会话的数据通道（方案 §6.1 / §6.2 核心链路的订阅侧）：
 * - NONE / TOKEN 服务器 → WS 订阅通道；
 * - BASIC 服务器 → REST 轮询降级通道（§3.3-④，浏览器握手带不了 Basic 头）；
 * emit 收到五类业务帧；close() 退订。
 */
export function subscribeSession(
  server: ServerEntry,
  sessionId: string,
  emit: (frame: ClientFrame) => void,
  options: SubscribeOptions = {},
  /** 批量帧出口（历史装载通道；Basic 轮询降级通道不使用） */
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

/** 写操作完成后立即拉取（轮询通道的写后即拉；WS 通道无需操作）。 */
export function kickChannel(channel: SessionChannel): void {
  if (channel.mode === "polling") {
    (channel as PollChannel).kick();
  }
}

/**
 * 订阅一台服务器的「会话列表变更」通知（api.md §7 服务器作用域，2026-11-08）：
 * - NONE / TOKEN 服务器 → WS /ws/client 的 scope:"server" 订阅（与会话订阅
 *   共用同一条连接：心跳、断线重连、慢消费者保护全部复用）；
 * - BASIC 服务器 → 不建连（浏览器握手带不了 Basic 头，必失败），返回空退订
 *   函数——列表同步维持 15 秒轮询现状；
 * - onReconnected 在断线恢复时触发一次（首连不触发）：断线期间的通知帧不补
 *   发，接线层在这里重拉列表与清单补齐遗漏。
 * 返回退订函数。多台服务器的订阅由 app/serverEventSync.ts 统一管理。
 */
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
