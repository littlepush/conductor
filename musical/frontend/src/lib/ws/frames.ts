



import type { Job, MessageItem, QueueItem, Turn } from "../api/types";
import type { MessageChunkIdentity } from "../api/turns";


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


export interface TurnFrame {
  frame: "turn";
  turn_id: string;
  turn: Turn;
}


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


export interface MessageFrame {
  frame: "message";
  turn_id: string;
  message: MessageItem;
}


export interface JobFrame {
  frame: "job";
  turn_id: string;
  job: Job;
}


export interface QueueFrame {
  frame: "queue";
  session_id: string;





  action: "enqueue" | "prefer" | "dequeue" | "withdraw" | "snapshot";
  queued_count: number;

  item?: QueueItem;

  items?: QueueItem[];

  queue_id?: string;

  turn_id?: string;
}







export interface SessionTitleFrame {
  frame: "session_title";
  session_id: string;
  title: string;

  source: string | null;
}






export interface SessionsChangedFrame {
  frame: "sessions_changed";
  action: "created" | "deleted";
  session_id: string;
}






export interface OpenedSessionsChangedFrame {
  frame: "opened_sessions_changed";
  action: "registered" | "removed";
  session_id: string;

  opened_at?: string;
}








export interface ProvidersChangedFrame {
  frame: "providers_changed";
  providers: { name: string; available: boolean }[];
}








export interface MetadataUpdatedFrame {
  frame: "metadata_updated";
  provider: string;
  ok: boolean;
  collected_at: string;
}


export interface ErrorFrame {
  frame: "error";
  code: string;
  message: string;
}


export interface PongFrame {
  frame: "pong";
}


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


export type ClientFrame =
  | TurnFrame
  | EventFrame
  | ChunkHistoryFrame
  | MessageFrame
  | JobFrame
  | QueueFrame
  | SessionTitleFrame;






export interface CustomSkinsChangedFrame {
  frame: "custom_skins_changed";
  action: "created" | "updated" | "deleted";
  id: string;
}





export type ServerListFrame =
  | SessionsChangedFrame
  | OpenedSessionsChangedFrame
  | CustomSkinsChangedFrame
  | ProvidersChangedFrame
  | MetadataUpdatedFrame;


export interface SubscribeFrame {
  frame: "subscribe";
  session_id?: string;
  turn_id?: string;
  scope?: "server";
}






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
