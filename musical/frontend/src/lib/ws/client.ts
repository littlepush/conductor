// 会话数据通道（方案 §4.4）：每服务器一条 WS 连接（懒建立、引用计数订阅、
// 断线指数退避重连），Basic 型服务器自动走 REST 轮询降级（§3.3-④）。
//
// 打开会话时 subscribeSession(server, sessionId, emit)：
// - NONE / TOKEN：WS /ws/client 建连，先订阅、再拉历史（turn 全量 + events
//   补洞 + messages），按 event_id 去重合并；重连后按游标补洞 + queue 快照重建；
// - BASIC：PollChannel 轮询（见 polling.ts），帧形态与 WS 一致，消费方无感。

import { getQueue } from "../api/sessions";
import { listEvents, listTurnMessages, listTurns } from "../api/turns";
import type { ServerEntry, Turn } from "../api/types";
import { EventDeduper } from "./events";
import type { BatonEvent, ClientFrame, ServerFrame } from "./frames";
import { buildWsUrl } from "./frames";
import { PollChannel } from "./polling";
import { QueueSnapshotSync } from "./queueSync";

/** 重连退避参数：1s 起步、倍率 2、上限 30s、±10% 抖动。 */
const BACKOFF_BASE_MS = 1000;
const BACKOFF_MAX_MS = 30_000;
/** 单轮历史翻页的安全上限 */
const MAX_PAGES = 20;
/** 逐 turn 历史装载的并发路数（2026-11-03 用户反馈：串行装载十多个 turn
 *  耗时一分多钟；4 路并发把装载时间压到最慢批次的耗时）。 */
const SYNC_CONCURRENCY = 4;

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
  /** 引用计数：同一会话多个组件订阅共享一条通道 */
  count: number;
  /** WS sub_id（重连重新订阅后更新） */
  subId: string | null;
  /** turnId → 事件去重游标（补洞依据，跨重连存活） */
  dedupers: Map<string, EventDeduper>;
  /** turnId → 已知消息 id（message 帧只推一次，轮询 / 重拉据此去重） */
  messageIds: Map<string, Set<number>>;
  /** 队列快照同步（重连后 resetSnapshot 重建） */
  queueSync: QueueSnapshotSync;
}

class ServerWsConnection {
  private ws: WebSocket | null = null;
  private readonly sessions = new Map<string, SessionSubscription>();
  private reconnectAttempts = 0;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private disposed = false;

  constructor(
    private readonly server: ServerEntry,
    private readonly options: SubscribeOptions,
    /** 全部退订后的回调：把连接从注册表移除（模块级 registry 惰性清理） */
    private readonly onDispose: () => void,
  ) {}

  /** 当前连接数（测试与断言用）。 */
  get sessionCount(): number {
    return this.sessions.size;
  }

  get isOpen(): boolean {
    // readyState：0 = CONNECTING，1 = OPEN（用数值字面量，不依赖全局 WebSocket 常量，测试可注入假实现）
    return this.ws !== null && this.ws.readyState === 1;
  }

  /** 订阅一个会话：引用计数 +1，首次订阅懒建连。返回退订句柄。 */
  subscribe(sessionId: string, emit: (frame: ClientFrame) => void): SessionChannel {
    // 连接可能曾被全部退订过（disposed）：重新订阅时复活
    this.disposed = false;
    this.reconnectAttempts = 0;
    const existing = this.sessions.get(sessionId);
    if (existing) {
      existing.count += 1;
    } else {
      this.sessions.set(sessionId, {
        emit,
        count: 1,
        subId: null,
        dedupers: new Map(),
        messageIds: new Map(),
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
    if (this.sessions.size === 0) {
      this.dispose();
    }
  }

  /** 全部退订：关连接、清定时器、从注册表移除。 */
  private dispose(): void {
    this.disposed = true;
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.ws) {
      const ws = this.ws;
      this.ws = null;
      // 正常退订关闭（不是断线）：不再重连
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
    const ws = new WSImpl(buildWsUrl(this.server, "/ws/client"));
    this.ws = ws;
    // 注意：暂不发 ping（api.md §7 列了 ping→pong，但服务端无空闲超时关闭逻辑），
    // 心跳留待真实部署需要时再补——若日后经反向代理部署出现周期性断连，先查代理空闲超时
    ws.onopen = () => {
      this.reconnectAttempts = 0;
      this.options.onConnectionChange?.("open");
      // 重连成功：重新订阅全部会话，然后逐会话补洞 + 队列快照重建
      for (const sessionId of this.sessions.keys()) {
        this.sendSubscribe(sessionId);
        void this.syncSession(sessionId);
      }
    };
    ws.onmessage = (message: MessageEvent<string>) => {
      this.handleMessage(message.data);
    };
    ws.onerror = () => {
      this.options.onError?.(new Error("WebSocket 连接出错"));
    };
    ws.onclose = () => {
      this.ws = null;
      this.options.onConnectionChange?.("closed");
      this.scheduleReconnect();
    };
  }

  private sendSubscribe(sessionId: string): void {
    this.ensureOpen();
    // 连接还在握手时不能发帧：onopen 会重新订阅全部会话，这里跳过即可
    if (this.isOpen) {
      this.ws?.send(JSON.stringify({ frame: "subscribe", session_id: sessionId }));
    }
  }

  private scheduleReconnect(): void {
    if (this.disposed || this.sessions.size === 0 || this.reconnectTimer !== null) {
      return;
    }
    const base = this.options.backoffBaseMs ?? BACKOFF_BASE_MS;
    const max = this.options.backoffMaxMs ?? BACKOFF_MAX_MS;
    const delay = Math.min(base * 2 ** this.reconnectAttempts, max) * (0.9 + Math.random() * 0.2);
    this.reconnectAttempts += 1;
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      if (!this.disposed && this.sessions.size > 0) {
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
        if (frame.frame === "sub_ack" && frame.scope.session_id) {
          const subscription = this.sessions.get(frame.scope.session_id);
          if (subscription) {
            subscription.subId = frame.sub_id;
          }
        }
        return;
      case "error":
        this.options.onError?.(new Error(`${frame.code}: ${frame.message}`));
        return;
      case "turn":
      case "event":
      case "message":
      case "job":
      case "queue":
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
    }
  }

  private sessionIdOf(frame: ClientFrame): string | null {
    switch (frame.frame) {
      case "turn":
        return frame.turn.session_id ?? null;
      case "event":
        return frame.event.session_id ?? null;
      case "message":
        return frame.message.session_id ?? null;
      case "job":
        return frame.job.session_id ?? null;
      case "queue":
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
   * 逐 turn 详情并发受限批（2026-11-03 用户反馈：十多个 turn 串行装载耗时
   * 一分多钟）——4 路并发把装载时间压到最慢一批的耗时；帧自带数据与 turn_id，
   * 到达顺序不影响装配正确性。
   */
  private async syncSession(sessionId: string): Promise<void> {
    const subscription = this.sessions.get(sessionId);
    if (!subscription) {
      return;
    }
    try {
      const turns = await this.fetchAllTurns(sessionId);
      for (const turn of turns) {
        subscription.emit({ frame: "turn", turn_id: turn.turn_id, turn });
      }
      let cursor = 0;
      const workers = Array.from(
        { length: Math.min(SYNC_CONCURRENCY, turns.length) },
        async () => {
          while (cursor < turns.length) {
            const turn = turns[cursor++];
            await this.syncTurn(subscription, sessionId, turn);
          }
        },
      );
      await Promise.all(workers);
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

  private async syncTurn(subscription: SessionSubscription, sessionId: string, turn: Turn): Promise<void> {
    const deduper = this.deduperFor(subscription, turn.turn_id);

    for (let page = 0; page < MAX_PAGES; page += 1) {
      const events = await listEvents(this.server, sessionId, turn.turn_id, deduper.afterSeq, 1000);
      const fresh = deduper.mergeBackfill(events.items);
      for (const stored of fresh) {
        const envelope = stored.payload as BatonEvent;
        subscription.emit({ frame: "event", turn_id: turn.turn_id, event: envelope });
      }
      if (events.items.length < 1000) {
        break;
      }
    }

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
      for (const message of messages.items) {
        if (!known.has(message.id)) {
          known.add(message.id);
          subscription.emit({ frame: "message", turn_id: turn.turn_id, message });
        }
      }
      if (messages.items.length < 1000 || known.size >= messages.total) {
        break;
      }
    }
  }
}

/** 每服务器一条连接的注册表（懒建立，引用计数归零后移除）。 */
const connections = new Map<string, ServerWsConnection>();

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

/** 当前连接数（测试用）。 */
export function connectionCount(): number {
  return connections.size;
}

/** 清空连接注册表（测试用）。 */
export function resetConnectionsForTest(): void {
  connections.clear();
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
): SessionChannel {
  if (server.auth.type === "basic") {
    const channel = new PollChannel(server, sessionId, emit, {
      onError: options.onError,
      intervalMs: options.pollIntervalMs,
    });
    channel.start();
    return channel;
  }
  return getConnection(server, options).subscribe(sessionId, emit);
}

/** 写操作完成后立即拉取（轮询通道的写后即拉；WS 通道无需操作）。 */
export function kickChannel(channel: SessionChannel): void {
  if (channel.mode === "polling") {
    (channel as PollChannel).kick();
  }
}
