// /ws/client 帧协议类型（api.md §7）：五类推送帧 + 握手帧。
// 消费方（S2 时间线，U6 接线）只认 ClientFrame 联合类型。

import type { Job, MessageItem, QueueItem, Turn } from "../api/types";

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
  scope: { session_id?: string; turn_id?: string };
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
  event: BatonEvent;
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
 * S→C session_title 帧：会话标题被 agent 侧更新且实际落库后才发（会话作用域，
 * 2026-11-06）。标题实时更新的唯一通知源——通用 event 帧虽也透传 baton 的
 * session_title 事件，但来源过滤只在服务端做一次，前端不从那里取标题。
 */
export interface SessionTitleFrame {
  frame: "session_title";
  session_id: string;
  title: string;
  /** generated / custom（agent 侧生成或 agent 客户端里手动改的） */
  source: string | null;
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
  | ErrorFrame
  | PongFrame;

/** 推给上层消费者（S2 时间线）的帧：五类时间线业务帧 + 会话标题帧（元数据，不进时间线归约）。 */
export type ClientFrame =
  | TurnFrame
  | EventFrame
  | MessageFrame
  | JobFrame
  | QueueFrame
  | SessionTitleFrame;

/** C→S subscribe 帧。 */
export interface SubscribeFrame {
  frame: "subscribe";
  session_id?: string;
  turn_id?: string;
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
