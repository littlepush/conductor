// /ws/client 帧协议类型（api.md §7）：推送帧 + 握手帧 + 服务器作用域通知帧。
// 消费方（S2 时间线，U6 接线）只认 ClientFrame 联合类型；服务器作用域的
// 列表通知帧走 ServerListFrame（app/serverEventSync.ts 接线）。

import type { Job, MessageItem, QueueItem, Turn } from "../api/types";
import type { MessageChunkIdentity } from "../api/turns";

/** baton 事件信封原样（baton/docs/report-protocol-v1.md §5.1；event_id 是去重唯一依据）。 */
export interface BatonEvent {
  frame: "event";
  protocol: number;
  event: string;
  event_id: string;
  ts: string;
  baton_instance: string;
  session_id: string;
  agent_session_id: string;
  provider: string;
  subagent: string | null;
  cmd_id: string | null;
  /** 事件归属 turn（podium 落库时写入信封；WS 实时帧由框架层另行携带） */
  turn_id?: string;
  data: Record<string, unknown>;
}

export interface HelloFrame {
  frame: "hello";
  version: string;
  protocol: number;
}

export interface SubAckFrame {
  frame: "sub_ack";
  sub_id: string;
  scope: { session_id?: string; turn_id?: string; server?: boolean };
}

/** S→C turn 帧：turn 创建 / 运行 / 终态每次变更推全量快照。 */
export interface TurnFrame {
  frame: "turn";
  turn_id: string;
  turn: Turn;
}

/** S→C event 帧：baton envelope 原样转发。 */
export interface EventFrame {
  frame: "event";
  turn_id: string;
  /** Owning job supplied by podium; null for turn-level events. */
  job_id?: string | null;
  event: BatonEvent;
}

/** Client-only history metadata returned with the recent chunk list. */
export interface ChunkHistoryFrame {
  frame: "chunk_history";
  session_id: string;
  turn_id: string;
  identities: MessageChunkIdentity[];
}

/** S→C message 帧：聚合闭合即推（同历史接口条目）。 */
export interface MessageFrame {
  frame: "message";
  turn_id: string;
  message: MessageItem;
}

/** S→C job 帧：job 创建 / 运行 / 终态每次变更推全量快照。 */
export interface JobFrame {
  frame: "job";
  turn_id: string;
  job: Job;
}

/** S→C queue 帧：会话作用域的排队队列变更（§4.2h 四种 action）。 */
export interface QueueFrame {
  frame: "queue";
  session_id: string;
  /**
   * enqueue / prefer / dequeue / withdraw 来自服务端；snapshot 是客户端内部
   * 动作（订阅期重建与切回对账，2026-11-03）：整体替换本地队列——逐条
   * enqueue 追加在本地丢过部分条目后会把顺序排错，快照顺序才是权威顺序。
   */
  action: "enqueue" | "prefer" | "dequeue" | "withdraw" | "snapshot";
  queued_count: number;
  /** enqueue 时附完整排队项 */
  item?: QueueItem;
  /** snapshot（客户端内部）附全量排队项，顺序 = 服务端 FIFO 权威顺序 */
  items?: QueueItem[];
  /** prefer / dequeue / withdraw 时附目标排队项 id */
  queue_id?: string;
  /** dequeue 时附出队产生的新 turn（queue_id → turn_id 映射的唯一出现点） */
  turn_id?: string;
}

/**
 * S→C session_title 帧：会话标题被更新且实际写入数据库后才发（会话作用域，
 * 2026-11-06）。标题实时更新的唯一通知源——通用 event 帧虽也透传 baton 的
 * session_title 事件，但来源过滤只在服务端做一次，前端不从那里取标题。
 * 2026-11-08 起 source 增加 "user"（手动改名，api.md §4.3）。
 */
export interface SessionTitleFrame {
  frame: "session_title";
  session_id: string;
  title: string;
  /** generated / custom（agent 侧生成或 agent 客户端里手动改的）/ llm（自建端点生成）/ user（手动改名） */
  source: string | null;
}

/**
 * S→C sessions_changed 帧：会话出现 / 消失的列表变更通知（服务器作用域，
 * 2026-11-08，api.md §7）。只送达持有 scope:"server" 订阅的连接；帧不带
 * 条目快照——客户端失效重拉 GET /api/sessions（重拉幂等，乱序安全）。
 */
export interface SessionsChangedFrame {
  frame: "sessions_changed";
  action: "created" | "deleted";
  session_id: string;
}

/**
 * S→C opened_sessions_changed 帧：已打开清单登记 / 移除的通知（服务器作用域，
 * 2026-11-08，api.md §4.6 / §7）。registered 只在新登记实际生效时发（重复
 * 登记不发）；客户端刷新 GET /api/opened-sessions。
 */
export interface OpenedSessionsChangedFrame {
  frame: "opened_sessions_changed";
  action: "registered" | "removed";
  session_id: string;
  /** registered 时附首次打开时间（与服务端 INSERT OR IGNORE 语义一致） */
  opened_at?: string;
}

/**
 * S→C providers_changed 帧：provider 可用性变化通知（服务器作用域，
 * 2026-11-13，Issue #178，api.md §7）。podium 后台定期探测（providers list
 * 纯本地探测），任一 provider 的 available 翻转时发一帧；帧不带能力清单
 * 快照——客户端失效重拉 GET /api/metadata（重拉幂等，乱序安全），provider
 * 与 model 下拉随之更新（用户后装 provider 无需刷新页面）。
 */
export interface ProvidersChangedFrame {
  frame: "providers_changed";
  providers: { name: string; available: boolean }[];
}

/**
 * S→C metadata_updated 帧：单个 provider 能力清单重采完成（服务器作用域，
 * Issue #184，api.md §7）。podium 后台每采完一个 provider 落库即发一帧
 * （预热 / 巡检 / 翻转触发 / 手动强刷共用）；帧不携带能力清单——客户端
 * 失效重拉 GET /api/providers/metadata（重拉必然拼装命中，毫秒级），页面
 * 逐 provider 更新（collecting 名单随响应收敛）。
 */
export interface MetadataUpdatedFrame {
  frame: "metadata_updated";
  provider: string;
  ok: boolean;
  collected_at: string;
}

/** S→C error 帧：protocol_error（连接保持）/ slow_consumer（随后断开）。 */
export interface ErrorFrame {
  frame: "error";
  code: string;
  message: string;
}

/** S→C pong 帧：心跳应答（api.md §7：C→S ping 的回帧，仅作链路活跃标记）。 */
export interface PongFrame {
  frame: "pong";
}

/** 服务端发来的全部帧形态。 */
export type ServerFrame =
  | HelloFrame
  | SubAckFrame
  | TurnFrame
  | EventFrame
  | MessageFrame
  | JobFrame
  | QueueFrame
  | SessionTitleFrame
  | SessionsChangedFrame
  | OpenedSessionsChangedFrame
  | CustomSkinsChangedFrame
  | ProvidersChangedFrame
  | MetadataUpdatedFrame
  | ErrorFrame
  | PongFrame;

/** 推给上层消费者（S2 时间线）的帧：五类时间线业务帧 + 会话标题帧（元数据，不进时间线归约）。 */
export type ClientFrame =
  | TurnFrame
  | EventFrame
  | ChunkHistoryFrame
  | MessageFrame
  | JobFrame
  | QueueFrame
  | SessionTitleFrame;

/**
 * S→C custom_skins_changed 帧：自定义皮肤库变更通知（服务器作用域，
 * 2026-11-11，api.md §4.8 / §7）。创建 / 更新 / 删除实际生效后各发一帧；
 * 帧不带条目快照——客户端重拉 GET /api/custom-skins（重拉幂等，乱序安全）。
 */
export interface CustomSkinsChangedFrame {
  frame: "custom_skins_changed";
  action: "created" | "updated" | "deleted";
  id: string;
}

/**
 * 服务器作用域通知帧（app/serverEventSync.ts 消费）：与 ClientFrame 分离——
 * 它们不进会话时间线，也没有 session 订阅路由。
 */
export type ServerListFrame =
  | SessionsChangedFrame
  | OpenedSessionsChangedFrame
  | CustomSkinsChangedFrame
  | ProvidersChangedFrame
  | MetadataUpdatedFrame;

/** C→S subscribe 帧（session_id / turn_id / scope 三选一；scope 只支持 "server"）。 */
export interface SubscribeFrame {
  frame: "subscribe";
  session_id?: string;
  turn_id?: string;
  scope?: "server";
}

/**
 * 拼 WebSocket URL：baseUrl 的 http→ws / https→wss，附加路径；
 * 仅 TOKEN 型服务器带 ?token=（浏览器握手带不了自定义头，api.md §1.1）。
 * Basic 型永远不该走到这里——通道选择在上层（client.ts）拦截。
 */
export function buildWsUrl(server: { baseUrl: string; auth: { type: string; token?: string } }, path: string): string {
  const url = new URL(server.baseUrl);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  const basePath = url.pathname.replace(/\/+$/, "");
  url.pathname = `${basePath}${path}`;
  if (server.auth.type === "token" && server.auth.token) {
    url.search = `?token=${encodeURIComponent(server.auth.token)}`;
  } else {
    url.search = "";
  }
  return url.toString();
}
