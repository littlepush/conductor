


import { get, send } from "./request";
import type {
  Artifact,
  ExecutionRecordsPage,
  Job,
  MessageItem,
  Paged,
  ServerEntry,
  StoredEvent,
  TransitionRecord,
  Turn,
} from "./types";
import { pagingQuery } from "./sessions";


export function listTurns(
  server: ServerEntry,
  sessionId: string,
  filter?: {
    provider?: string;
    mode?: string;
    limit?: number;
    offset?: number;
  },
): Promise<Paged<Turn>> {
  const params = new URLSearchParams();
  if (filter?.provider) {
    params.set("provider", filter.provider);
  }
  if (filter?.mode) {
    params.set("mode", filter.mode);
  }
  if (filter?.limit !== undefined) {
    params.set("limit", String(filter.limit));
  }
  if (filter?.offset !== undefined) {
    params.set("offset", String(filter.offset));
  }
  const query = params.size > 0 ? `?${params.toString()}` : "";
  return get<Paged<Turn>>(server, `/api/sessions/${sessionId}/turns${query}`);
}


const TURN_TERMINAL_STATUSES = new Set([
  "completed",
  "failed",
  "cancelled",
  "incomplete",
  "error",
]);








export function isTerminalTurnStatus(status: string): boolean {
  return TURN_TERMINAL_STATUSES.has(status);
}


export function getTurn(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
): Promise<Turn> {
  return get<Turn>(server, `/api/sessions/${sessionId}/turns/${turnId}`);
}


export function cancelTurn(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
): Promise<{ turn_id: string; cancel_via: string }> {
  return send(
    server,
    "POST",
    `/api/sessions/${sessionId}/turns/${turnId}/cancel`,
  );
}



export interface HumanAnswer {
  choice?: string | string[];
  text?: string;
}










export type HumanInputBody =
  | { verdict: string }
  | { text: string; verdict?: never }
  | { choice: string; text?: string }
  | { answers: HumanAnswer[] }
  | { decline: true };


export function submitHumanInput(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  body: HumanInputBody,
): Promise<{ job_id: string; status: string }> {
  return send(
    server,
    "POST",
    `/api/sessions/${sessionId}/turns/${turnId}/human-input`,
    body,
  );
}


export function listTurnMessages(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  paging?: { limit?: number; offset?: number },
): Promise<Paged<MessageItem>> {
  return get<Paged<MessageItem>>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/messages${pagingQuery(paging)}`,
  );
}


export function listSessionMessages(
  server: ServerEntry,
  sessionId: string,
  paging?: { limit?: number; offset?: number },
): Promise<Paged<MessageItem>> {
  return get<Paged<MessageItem>>(
    server,
    `/api/sessions/${sessionId}/messages${pagingQuery(paging)}`,
  );
}






export function listEvents(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  afterSeq: number,
  limit = 1000,
): Promise<{ items: StoredEvent[] }> {
  return get<{ items: StoredEvent[] }>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/events?after_seq=${afterSeq}&limit=${limit}`,
  );
}

export interface MessageChunkIdentity {
  message_id: string;
  role: "assistant" | "reasoning";
  subagent: string | null;
  job_id: string | null;
}

/** Return the newest real chunks and every message identity with stored chunk history. */
export function listRecentMessageChunks(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  limit = 512,
): Promise<{ items: StoredEvent[]; identities?: MessageChunkIdentity[] }> {
  return get<{ items: StoredEvent[]; identities?: MessageChunkIdentity[] }>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/chunks?limit=${limit}`,
  );
}


export interface TurnSnapshot {

  tool_calls: Array<
    Partial<ToolCallSnapshot> & {
      tool_call_id: string;
      job_id: string | null;
      step_id: string | null;
      subagent: string | null;
    }
  >;

  usage: Array<{
    ts: string;
    used: number;
    size: number | null;
    cost: { amount: number; currency: string } | null;
  }>;

  human_requests: Array<{ request_id: string; job_id: string | null; [key: string]: unknown }>;
}


export interface ToolCallSnapshot {
  tool_call_id: string;
  title: string | null;
  name: string | null;
  kind: string | null;
  action: string;
  targets: unknown[] | null;
  status: string;
  background: boolean;
  content: unknown;
  locations: unknown;
  started_at: string | null;
  ended_at: string | null;
  raw: unknown;
}






export function getTurnSnapshot(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
): Promise<TurnSnapshot> {
  return get<TurnSnapshot>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/snapshot`,
  );
}


export function listJobs(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
): Promise<{ items: Job[]; total: number }> {
  return get<{ items: Job[]; total: number }>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/jobs`,
  );
}


export function getJob(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  jobId: string,
  includePromptHistory = false,
): Promise<Job & { prompt_history?: string[] }> {
  return get<Job & { prompt_history?: string[] }>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/jobs/${jobId}${includePromptHistory ? "?include=prompt_history" : ""}`,
  );
}







export function listExecutionRecords(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  jobId: string,
  after = 0,
  limit = 50,
): Promise<ExecutionRecordsPage> {
  return get<ExecutionRecordsPage>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/jobs/${jobId}/execution-records?after=${after}&limit=${limit}`,
  );
}


export function listArtifacts(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
): Promise<{ items: Artifact[] }> {
  return get<{ items: Artifact[] }>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/artifacts`,
  );
}


export function getArtifact(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  name: string,
): Promise<Artifact> {
  return get<Artifact>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/artifacts/${encodeURIComponent(name)}`,
  );
}


export function listTransitions(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  paging?: { limit?: number; offset?: number },
): Promise<Paged<TransitionRecord>> {
  return get<Paged<TransitionRecord>>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/transitions${pagingQuery(paging)}`,
  );
}
