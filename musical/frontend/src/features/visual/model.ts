import type { Job, MessageItem, ToolCall, TurnUsage } from "../../lib/api/types";
import type { TurnTimeline, VisualChunk } from "../console/timeline/model";

export interface TrajectoryPoint {
  x: number;
  y: number;
}

/** Ballistic path used by output blocks: h = 0.6R and g = 30R/s². */
export function trajectoryPoint(radius: number, progress: number): TrajectoryPoint {
  const clamped = Math.min(1, Math.max(0, progress));
  const gravity = 30 * radius;
  const height = 0.6 * radius;
  const duration = Math.sqrt((8 * height) / gravity);
  const initialVelocity = (gravity * duration) / 2;
  const time = duration * clamped;
  return {
    x: radius * clamped,
    y: initialVelocity * time - 0.5 * gravity * time * time,
  };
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

export function activeJob(entry: TurnTimeline): Job | null {
  const live = [...entry.jobs].reverse().find((job) => ["running", "waiting_human", "pending"].includes(job.status));
  return live ?? entry.jobs[entry.jobs.length - 1] ?? null;
}

export function visualChunks(entry: TurnTimeline): VisualChunk[] {
  if ((entry.visualChunks?.length ?? 0) > 0) {
    return (entry.visualChunks ?? []).slice(-512);
  }
  return entry.messages
    .filter((message) => ["assistant", "reasoning"].includes(message.role))
    .flatMap((message) => {
      const text = message.text || "Output";
      const pieces = text.match(/[\s\S]{1,80}/g) ?? [text];
      return pieces.map((piece, index): VisualChunk => ({
        eventId: `message-${message.id}-${index}`,
        messageId: message.message_id,
        jobId: message.job_id ?? null,
        role: message.role === "reasoning" ? "reasoning" : "assistant",
        subagent: message.subagent,
        blockIndex: index,
        text: piece,
        ts: message.ended_at ?? message.started_at,
      }));
    })
    .slice(-512);
}

export interface CompletedRecord {
  id: string;
  kind: "message" | "tool";
  title: string;
  summary: string;
  endedAt: string;
}

function messageRecord(message: MessageItem): CompletedRecord | null {
  if (!message.ended_at || !["assistant", "reasoning"].includes(message.role)) {
    return null;
  }
  return {
    id: `message-${message.id}`,
    kind: "message",
    title: message.role === "reasoning" ? "Reasoning output" : "Assistant output",
    summary: message.text.trim() || "Output completed",
    endedAt: message.ended_at,
  };
}

function toolRecord(tool: ToolCall): CompletedRecord | null {
  if (!tool.ended_at || !["completed", "failed", "cancelled", "error"].includes(tool.status)) {
    return null;
  }
  return {
    id: `tool-${tool.tool_call_id}`,
    kind: "tool",
    title: tool.title || tool.name || "Tool call",
    summary: tool.status,
    endedAt: tool.ended_at,
  };
}

export function completedRecords(entry: TurnTimeline): CompletedRecord[] {
  return [
    ...entry.messages.map(messageRecord).filter((item): item is CompletedRecord => item !== null),
    ...entry.toolCalls.map(toolRecord).filter((item): item is CompletedRecord => item !== null),
  ].sort((a, b) => b.endedAt.localeCompare(a.endedAt));
}

export function jobCounts(entry: TurnTimeline): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const job of entry.jobs) {
    counts[job.status] = (counts[job.status] ?? 0) + 1;
  }
  return counts;
}
