










import { getQueue } from "../api/sessions";
import { listJobs, listTurnMessages, listTurns } from "../api/turns";
import type { QueueItem, ServerEntry, Turn } from "../api/types";
import type { ClientFrame, QueueFrame } from "./frames";
import { QueueSnapshotSync } from "./queueSync";


export const POLL_INTERVAL_MS = 3000;


const MAX_PAGES = 20;

export interface PollChannelOptions {

  intervalMs?: number;

  onError?: (error: unknown) => void;
}





export class PollChannel {
  readonly mode = "polling" as const;

  private readonly intervalMs: number;
  private readonly onError?: (error: unknown) => void;
  private readonly emit: (frame: ClientFrame) => void;
  private readonly queueSync: QueueSnapshotSync;

  private timer: ReturnType<typeof setInterval> | null = null;
  private stopped = false;
  private inFlight = false;
  private pendingKick = false;


  private readonly knownTurnIds = new Set<string>();

  private readonly loadedTurnIds = new Set<string>();

  private readonly turnJson = new Map<string, string>();

  private readonly lastStatus = new Map<string, string>();

  private readonly jobJson = new Map<string, string>();

  private readonly messageIds = new Map<string, Set<number>>();

  constructor(
    private readonly server: ServerEntry,
    private readonly sessionId: string,
    emit: (frame: ClientFrame) => void,
    options: PollChannelOptions = {},
  ) {
    this.emit = emit;
    this.intervalMs = options.intervalMs ?? POLL_INTERVAL_MS;
    this.onError = options.onError;
    this.queueSync = new QueueSnapshotSync(sessionId);
  }


  start(): void {
    if (this.timer !== null || this.stopped) {
      return;
    }
    void this.poll();
    this.timer = setInterval(() => void this.poll(), this.intervalMs);
  }


  kick(): void {
    if (this.stopped) {
      return;
    }
    if (this.inFlight) {
      this.pendingKick = true;
      return;
    }
    void this.poll();
  }


  close(): void {
    this.stopped = true;
    if (this.timer !== null) {
      clearInterval(this.timer);
      this.timer = null;
    }
  }

  private async poll(): Promise<void> {
    if (this.stopped || this.inFlight) {
      return;
    }
    this.inFlight = true;
    try {
      await this.pollOnce();
    } catch (error) {

      this.onError?.(error);
    } finally {
      this.inFlight = false;
      if (this.pendingKick && !this.stopped) {
        this.pendingKick = false;
        void this.poll();
      }
    }
  }


  private async pollOnce(): Promise<void> {
    const turns = await this.fetchAllTurns();
    const collected: ClientFrame[] = [];
    const emit = (frame: ClientFrame): void => {
      collected.push(frame);
    };

    const newTurnIds: string[] = [];
    for (const turn of turns) {
      if (!this.knownTurnIds.has(turn.turn_id)) {
        this.knownTurnIds.add(turn.turn_id);
        newTurnIds.push(turn.turn_id);
      }
      const serialized = JSON.stringify(turn);
      if (this.turnJson.get(turn.turn_id) !== serialized) {
        this.turnJson.set(turn.turn_id, serialized);
        emit({ frame: "turn", turn_id: turn.turn_id, turn });
      }
    }

    for (const turn of turns) {
      const active = turn.status === "pending" || turn.status === "running";
      const fresh = !this.loadedTurnIds.has(turn.turn_id);
      const statusChanged = this.lastStatus.get(turn.turn_id) !== undefined
        && this.lastStatus.get(turn.turn_id) !== turn.status;
      this.lastStatus.set(turn.turn_id, turn.status);
      if (!active && !fresh && !statusChanged) {
        continue;
      }
      this.loadedTurnIds.add(turn.turn_id);
      await this.pollTurnDetail(turn, emit);
    }

    await this.pollQueue(emit, turns, newTurnIds);

    for (const frame of collected) {
      this.emit(frame);
    }
  }


  private async fetchAllTurns(): Promise<Turn[]> {
    const turns: Turn[] = [];
    for (let page = 0; page < MAX_PAGES; page += 1) {
      const result = await listTurns(this.server, this.sessionId, { limit: 1000, offset: turns.length });
      turns.push(...result.items);
      if (result.items.length < 1000) {
        break;
      }
    }
    return turns;
  }


  private async pollTurnDetail(turn: Turn, emit: (frame: ClientFrame) => void): Promise<void> {
    const jobs = await listJobs(this.server, this.sessionId, turn.turn_id);
    for (const job of jobs.items) {
      const serialized = JSON.stringify(job);
      if (this.jobJson.get(job.job_id) !== serialized) {
        this.jobJson.set(job.job_id, serialized);
        emit({ frame: "job", turn_id: turn.turn_id, job });
      }
    }

    let known = this.messageIds.get(turn.turn_id);
    if (!known) {
      known = new Set();
      this.messageIds.set(turn.turn_id, known);
    }
    for (let page = 0; page < MAX_PAGES; page += 1) {

      const messages = await listTurnMessages(this.server, this.sessionId, turn.turn_id, {
        limit: 1000,
        offset: known.size,
      });
      for (const message of messages.items) {
        if (!known.has(message.id)) {
          known.add(message.id);
          emit({ frame: "message", turn_id: turn.turn_id, message });
        }
      }
      if (messages.items.length < 1000 || known.size >= messages.total) {
        break;
      }
    }
  }





  private async pollQueue(emit: (frame: ClientFrame) => void, turns: Turn[], newTurnIds: string[]): Promise<void> {
    const queue = await getQueue(this.server, this.sessionId);
    const items: QueueItem[] = queue.items;

    const intercepted: QueueFrame[] = [];
    const removed = this.queueSync.applySnapshot(items, (frame) => intercepted.push(frame));


    const pendingTurns = newTurnIds
      .map((turnId) => turns.find((turn) => turn.turn_id === turnId))
      .filter((turn): turn is Turn => turn !== undefined)
      .sort((a, b) => a.created_at.localeCompare(b.created_at));
    const pairedTurnIds = new Set<string>();
    const dequeueTurnByQueueId = new Map<string, string>();
    for (const queueId of removed) {
      const turn = pendingTurns.find((candidate) => !pairedTurnIds.has(candidate.turn_id));
      if (turn) {
        pairedTurnIds.add(turn.turn_id);
        dequeueTurnByQueueId.set(queueId, turn.turn_id);
      }
    }

    for (const frame of intercepted) {
      if (frame.action === "snapshot") {



        emit(frame);
        for (const queueId of removed) {
          const turnId = dequeueTurnByQueueId.get(queueId);
          if (turnId) {
            emit({
              frame: "queue",
              session_id: this.sessionId,
              action: "dequeue",
              queued_count: frame.queued_count,
              queue_id: queueId,
              turn_id: turnId,
            });
          }
        }
      } else {

        emit(frame);
      }
    }
  }
}
