// S2 消息时间线容器（design-spec §一.3：消息事件平级排列，turn 为组按序平铺）：
// - 多 turn 时每组带折叠行（S2.5：TURN #n + status + jobs 数 + duration +
//   prompt_summary；展开行 = TURN #n · status · turn_id）；点击行头 = 选中该 turn
//   （右栏随之切换）+ 折叠/展开，选中态 accent-soft 高亮，默认选中最新 turn；
// - 组内条目按 buildItems 装配结果平铺（user / job 卡 / formatter / tool / artifact /
//   FINAL RESPONSE / TURN FAILED）；
// - 组尾：等待人工 → Human Banner（在 QUEUED 区之后，S2 定稿图序）；
// - 列尾：QueueSection（排队区在输入区上方）。
// 滚动行为：流式期间贴底跟随（用户在底部时才自动滚）。

import { memo, useEffect, useLayoutEffect, useRef } from "react";

import { Icon } from "../../../components/icons";
import type { ServerEntry } from "../../../lib/api/types";
import {
  flushScroll,
  saveScrollThrottled,
  selectInstanceUi,
  useInstanceUiStore,
} from "../../../stores/instanceUi";
import { buildItems, foldInfo, type SessionTimeline, type TurnTimeline } from "./model";
import { HumanBanner } from "./HumanBanner";
import { JobCard } from "./JobCard";
import { MsgUser } from "./MsgUser";
import { QueueSection } from "./QueueSection";
import { ArtifactRow, FormatterRow, ToolCallRow } from "./rows";
import { useTimelineStore, timelineNow } from "./store";
import { FinalResponse, TurnFailed } from "./TurnEnd";
import styles from "./Timeline.module.css";

interface TimelineProps {
  server: ServerEntry;
  sessionId: string;
  timeline: SessionTimeline;
  draftKey: string;
  /** 实例是否可见（display:none 隐藏的实例也在挂载中）：驱动滚动位置的显式保存 / 恢复 */
  visible: boolean;
  onQueueChanged: () => void;
  onError: (message: string) => void;
}

/** 折叠行 / 展开行头（多 turn 时分组用）。点击 = 选中该 turn（右栏 TURN / FILES
 * 随之切换）+ 折叠/展开；选中态高亮（accent-soft 底 + accent 左边线），
 * 默认选中最新 turn（未显式选择时最新组带选中态）。 */
function TurnHeader({
  entry,
  index,
  isLast,
  serverId,
  sessionId,
}: {
  entry: TurnTimeline;
  index: number;
  isLast: boolean;
  serverId: string;
  sessionId: string;
}) {
  const toggle = useTimelineStore((s) => s.toggleTurn);
  const selectTurn = useTimelineStore((s) => s.selectTurn);
  const storedSelection = useTimelineStore((s) => s.selection[`${serverId}/${sessionId}`]);
  const selected = storedSelection ? storedSelection === entry.turn.turn_id : isLast;
  const info = foldInfo(entry, index + 1);
  const statusTone =
    entry.turn.status === "failed" || entry.turn.status === "error"
      ? styles.statusErr
      : entry.turn.status === "waiting_human"
        ? styles.statusWarn
        : entry.turn.status === "running" || entry.turn.status === "pending"
          ? styles.statusRunning
          : styles.statusOk;

  return (
    <button
      type="button"
      className={`${styles.turnHeader} ${selected ? styles.turnHeaderSelected : ""}`}
      aria-pressed={selected}
      onClick={() => {
        selectTurn(serverId, sessionId, entry.turn.turn_id);
        toggle(serverId, sessionId, entry.turn.turn_id);
      }}
    >
      {entry.collapsed ? (
        <>
          <span className={styles.turnTitle}>TURN #{info.index}</span>
          <span className={`${styles.turnStatus} ${statusTone}`}>· {info.status}</span>
          <span className={styles.turnMeta}>
            · {info.jobCount} jobs
            {info.durationText && <span> · {info.durationText}</span>}
          </span>
          {info.promptSummary && <span className={styles.turnPrompt}>{info.promptSummary}</span>}
          <span className={styles.turnChevron}>
            <Icon name="chevron-right" size={12} />
          </span>
        </>
      ) : (
        <>
          <span className={styles.turnTitle}>TURN #{info.index}</span>
          <span className={`${styles.turnStatus} ${statusTone}`}>· {info.status}</span>
          <span className={styles.turnMeta}>· {entry.turn.turn_id}</span>
          <span className={styles.turnChevron}>
            <Icon name="chevron-down" size={12} />
          </span>
        </>
      )}
    </button>
  );
}

/** 单个 turn 组的平铺条目。 */
function TurnItems({
  server,
  sessionId,
  entry,
}: {
  server: ServerEntry;
  sessionId: string;
  entry: TurnTimeline;
}) {
  const now = useTimelineStore((s) => timelineNow(s));
  const downloadArtifacts = useTimelineStore((s) => s.uiHints.downloadArtifacts);
  const items = buildItems(entry);
  return (
    <>
      {items.map((item) => {
        switch (item.kind) {
          case "user":
            return <MsgUser key={`u${item.message.id}`} message={item.message} />;
          case "job":
            return <JobCard key={`j${item.job.job_id}`} item={item} now={now} />;
          case "formatter":
            return <FormatterRow key={`f${item.job.job_id}`} job={item.job} ordinal={item.ordinal} />;
          case "tool":
            return (
              <ToolCallRow
                key={`t${item.tool.tool_call_id}`}
                server={server}
                sessionId={sessionId}
                turnId={entry.turn.turn_id}
                tool={item.tool}
                workdir={entry.turn.workdir}
              />
            );
          case "artifact": {
            const note =
              typeof item.artifact.format === "string" ? item.artifact.format : null;
            return (
              <ArtifactRow
                key={`a${item.artifact.name}`}
                artifact={item.artifact}
                viewer={{ serverId: server.id, sessionId, workdir: entry.turn.workdir }}
                note={note}
                actionIcon={downloadArtifacts.includes(item.artifact.name) ? "download" : "eye"}
              />
            );
          }
          case "final":
            return (
              <FinalResponse
                key="final"
                item={item}
                viewer={{ serverId: server.id, sessionId, workdir: entry.turn.workdir }}
              />
            );
          case "turnError":
            return <TurnFailed key="failed" item={item} />;
        }
      })}
    </>
  );
}

function TimelineInner({ server, sessionId, timeline, draftKey, visible, onQueueChanged, onError }: TimelineProps) {
  // 贴底默认关：打开会话从顶部开始（S2 定稿图形态）；发送新 turn / 出队时跳底并恢复跟随。
  const viewportRef = useRef<HTMLDivElement>(null);
  const stickToBottom = useRef(false);
  const order = timeline.order;
  const multiTurn = order.length > 1;
  const instanceKey = `${server.id}/${sessionId}`;
  // 滚动处理器经 ref 读最新 visible：display:none 清零 scrollTop 可能触发滚动
  // 事件，隐藏期间的这些事件不能覆盖已保存的位置（也不参与贴底判定）。
  // ref 在 layoutEffect 里同步（渲染期写 ref 违反 react-hooks/refs 规则）。
  const visibleRef = useRef(visible);
  useLayoutEffect(() => {
    visibleRef.current = visible;
  }, [visible]);

  // 等待人工的横幅数据：最新非终态 turn 里 status=waiting_human 的 job
  //（declared 等待的 waiting_request 由服务端从步骤 config + marker 枚举
  // 合成，api.md §4.2d；podium U9 缺陷归位后两种等待都有请求原文）
  const waitingEntry = (() => {
    for (let i = order.length - 1; i >= 0; i -= 1) {
      const entry = timeline.turns[order[i]];
      if (entry && !["completed", "failed", "cancelled"].includes(entry.turn.status)) {
        return entry;
      }
    }
    return null;
  })();
  const waitingJob = waitingEntry?.jobs.find((job) => job.status === "waiting_human") ?? null;
  const request = waitingJob?.waiting_request ?? waitingEntry?.turn.waiting_request ?? null;
  const waitKind = waitingJob?.wait_kind ?? waitingEntry?.turn.wait_kind ?? null;

  // 贴底跟随：用户上翻后停住，回到底部附近恢复。
  // 首帧不滚动（打开历史会话从顶部开始，S2 定稿图形态）；新 turn 到达时跳到底部
  //（用户刚发送，要看新 turn）；同 turn 内流式更新只在贴底时跟随。
  const handleScroll = () => {
    const el = viewportRef.current;
    if (!el || !visibleRef.current) {
      return;
    }
    stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
    // 滚动位置节流存 instanceUi（方案 §4.5）：切回实例时显式恢复，不依赖浏览器
    // 对 display:none 滚动容器的隐式保留（Firefox / Safari 不保证，G1 归位）
    saveScrollThrottled(instanceKey, "timelineScroll", el.scrollTop);
  };

  // 滚动位置显式恢复（方案 §4.5）：实例由隐藏转显示时从 instanceUi 设回
  // scrollTop——useLayoutEffect 设一次，requestAnimationFrame 再补设一次
  //（display:none 切回后布局要一帧才恢复高度，两次设置是必要保护）。
  // 转隐藏瞬间只冲刷节流的挂起值，不读 DOM：同一帧内 scrollTop 可能已被清零。
  useLayoutEffect(() => {
    if (!visible) {
      flushScroll(instanceKey, "timelineScroll");
      return;
    }
    const el = viewportRef.current;
    if (!el) {
      return;
    }
    const restore = () => {
      el.scrollTop = selectInstanceUi(useInstanceUiStore.getState(), instanceKey).timelineScroll;
    };
    restore();
    const raf = requestAnimationFrame(restore);
    return () => cancelAnimationFrame(raf);
  }, [visible, instanceKey]);

  const mountedRef = useRef(false);
  const prevTurnCount = useRef(0);
  const lastKey = order[order.length - 1] ?? "";
  const lastItemCount = timeline.turns[lastKey] ? buildItems(timeline.turns[lastKey]).length : 0;
  useEffect(() => {
    const el = viewportRef.current;
    if (!el) {
      return;
    }
    if (!mountedRef.current) {
      mountedRef.current = true;
      prevTurnCount.current = order.length;
      return;
    }
    // 首次填充（0→1，含 fixture 种子 / 历史同步首轮）不跳动——打开会话从顶部开始；
    // 其后新 turn 到达（用户发送 / 出队）跳到底部
    if (order.length > prevTurnCount.current && prevTurnCount.current > 0) {
      prevTurnCount.current = order.length;
      stickToBottom.current = true;
      el.scrollTop = el.scrollHeight;
      return;
    }
    prevTurnCount.current = order.length;
    if (stickToBottom.current) {
      el.scrollTop = el.scrollHeight;
    }
  }, [lastKey, lastItemCount, timeline.queue.length, order.length]);

  return (
    <div className={`${styles.timeline} overlay-scroll`} ref={viewportRef} onScroll={handleScroll}>
      <div className={styles.contentCol}>
        {order.map((turnId, index) => {
          const entry = timeline.turns[turnId];
          if (!entry) {
            return null;
          }
          return (
            <section key={turnId} data-turn-id={turnId} className={styles.turnGroup}>
              {multiTurn && (
                <TurnHeader
                  entry={entry}
                  index={index}
                  isLast={index === order.length - 1}
                  serverId={server.id}
                  sessionId={sessionId}
                />
              )}
              {!entry.collapsed && <TurnItems server={server} sessionId={sessionId} entry={entry} />}
            </section>
          );
        })}

        {timeline.queue.length > 0 && (
          <QueueSection
            server={server}
            sessionId={sessionId}
            queue={timeline.queue}
            draftKey={draftKey}
            onChanged={onQueueChanged}
            onError={onError}
          />
        )}

        {waitingEntry && (waitingJob !== null || request !== null) && (
          <HumanBanner
            server={server}
            sessionId={sessionId}
            turnId={waitingEntry.turn.turn_id}
            request={request}
            requestId={waitingEntry.humanRequestId}
            waitKind={waitKind}
            stepLabel={waitingJob?.step_id ?? null}
            onSubmitted={onQueueChanged}
            onError={onError}
          />
        )}
      </div>
    </div>
  );
}

export const Timeline = memo(TimelineInner);
