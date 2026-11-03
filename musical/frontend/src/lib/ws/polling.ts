// Basic 型服务器的 S2 数据通道降级（方案 §3.3-④）：浏览器 WebSocket 握手
// 带不了 Basic 头，WS 必失败，自动降级为 REST 轮询——
// - 3 秒间隔轮询 turn / job / message 列表 + queue 快照；
// - 写操作（发送 / 人工提交 / 撤销等）完成后调用 kick() 立即拉取；
// - queue 快照必须进轮询集：出队是服务端自动行为（当前 turn 终态后自动取
//   队首），客户端没有可触发的写操作，不轮询队列会导致 Queue Row 残留、
//   且拿不到 queue_id → turn_id 的卡片转换依据；
// - 发出的帧与 WS 通道同构（turn / event 外的四类），消费方无感；
// - 轮询通道没有 WS 的 dequeue 帧，出队配对靠「队列项消失 + 出现未知新 turn」
//   还原成 dequeue 帧（queue_id → turn_id 映射的唯一出现点的等价替代）。

import { getQueue } from "../api/sessions";
import { listJobs, listTurnMessages, listTurns } from "../api/turns";
import type { QueueItem, ServerEntry, Turn } from "../api/types";
import type { ClientFrame, QueueFrame } from "./frames";
import { QueueSnapshotSync } from "./queueSync";

/** 轮询间隔（§3.3-④：3 秒）。 */
export const POLL_INTERVAL_MS = 3000;

/** 单轮拉取的分页安全上限（防异常数据导致无限翻页）。 */
const MAX_PAGES = 20;

export interface PollChannelOptions {
  /** 轮询间隔，缺省 3 秒 */
  intervalMs?: number;
  /** 单轮拉取失败回调（服务器离线等；下一轮照常重试） */
  onError?: (error: unknown) => void;
}

/**
 * Basic 服务器的会话数据通道：REST 轮询合成帧流。
 * start() 开始轮询；kick() 写操作后立即拉取；stop() 停止并释放。
 */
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

  /** 已知 turn（识别「新出现的 turn」用于出队配对） */
  private readonly knownTurnIds = new Set<string>();
  /** 已完整加载过历史的消息 / jobs 的 turn（此后只跟活跃 turn） */
  private readonly loadedTurnIds = new Set<string>();
  /** turn 快照 JSON：只在变化时发 turn 帧，避免 3 秒一次的无谓全量刷新 */
  private readonly turnJson = new Map<string, string>();
  /** 每 turn 上次轮询时的状态：终态跃迁轮多拉一次 jobs / messages（收尾消息） */
  private readonly lastStatus = new Map<string, string>();
  /** job 快照 JSON（同上） */
  private readonly jobJson = new Map<string, string>();
  /** 每 turn 已知消息 id（WS message 帧只在闭合时推一次，轮询据此去重） */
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

  /** 开始轮询：立即拉取一轮，然后按间隔循环。 */
  start(): void {
    if (this.timer !== null || this.stopped) {
      return;
    }
    void this.poll();
    this.timer = setInterval(() => void this.poll(), this.intervalMs);
  }

  /** 写操作完成后立即拉取（§3.3-④：写后即拉）。轮询进行中则排一轮补拉。 */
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

  /**
   * 队列快照对账（SessionChannel 契约，2026-11-03 用户反馈）：轮询通道每轮
   * 都是全量快照比对，等价于直接补拉一轮。
   */
  resyncQueue(): void {
    this.kick();
  }

  /** 停止轮询并释放定时器（SessionChannel 契约的释放入口）。 */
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
      // 离线 / 单轮失败：安静等待下一轮（界面离线态由 health 查询负责）
      this.onError?.(error);
    } finally {
      this.inFlight = false;
      if (this.pendingKick && !this.stopped) {
        this.pendingKick = false;
        void this.poll();
      }
    }
  }

  /** 一轮拉取：turn 列表 →（新 turn / 活跃 turn 的）jobs 与 messages → queue 快照。 */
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
        continue; // 终态且历史已加载的 turn 不会再变
      }
      this.loadedTurnIds.add(turn.turn_id);
      await this.pollTurnDetail(turn, emit);
    }

    await this.pollQueue(emit, turns, newTurnIds);

    for (const frame of collected) {
      this.emit(frame);
    }
  }

  /** 翻页拉全量 turn 列表（创建时间倒序，新的在前）。 */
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

  /** 拉单个 turn 的 jobs 与 messages（快照比对去重后合成 job / message 帧）。 */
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
      // 消息按 id 升序、只增不删：offset 直接用已知条数，跨轮增量拉取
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

  /**
   * 队列快照比对：新发 enqueue / prefer / withdraw 帧；
   * 消失的项尝试与本轮新出现的 turn 配对成 dequeue 帧。
   */
  private async pollQueue(emit: (frame: ClientFrame) => void, turns: Turn[], newTurnIds: string[]): Promise<void> {
    const queue = await getQueue(this.server, this.sessionId);
    const items: QueueItem[] = queue.items;

    const intercepted: QueueFrame[] = [];
    const removed = this.queueSync.applySnapshot(items, (frame) => intercepted.push(frame));

    // 出队配对：消失的队列项 + 未知的新 turn → dequeue 帧（最多一一配对）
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
        // 结构变化 = 一帧整体替换（顺序权威）；消失项里能与出队新 turn 配对
        // 的，再补发 dequeue 帧保留 queue_id → turn_id 映射（api.md §4.2h，
        // 该映射的唯一出现点；store 对已移除项的 dequeue 帧是安全空操作）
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
        // prefer 帧（仅优先级变化）原样
        emit(frame);
      }
    }
  }
}
