// S2 消息时间线容器（design-spec §一.3：消息事件平级排列，turn 为组按序平铺）：
// - 多 turn 时每组带折叠行（S2.5：TURN #n + status + jobs 数 + duration +
//   prompt_summary；展开行 = TURN #n · status · turn_id）；点击行头 = 选中该 turn
//   （右栏随之切换）+ 折叠/展开，选中态 accent-soft 高亮，默认选中最新 turn；
// - 组内条目按 buildItems 装配结果平铺（user / job 卡 / formatter / tool / artifact /
//   FINAL RESPONSE / TURN FAILED）；
// - 组尾：等待人工 → Human Banner（在 QUEUED 区之后，S2 定稿图序）；
// - 排队区（QUEUED）与 Human Banner 固定在时间线视口与输入区之间（bottomDock），
//   不随消息内容滚动——独立队列，▶/✎/✕ 快速操作随时可达（2026-11-03 用户反馈：
//   此前在滚动内容列内随消息流滚走，与定稿图「输入区上方固定排队区」不符）。
// 滚动行为（2026-11-03 缺陷修复）：打开会话从顶部开始；发送方（追加发送 /
// 空白草稿首发跳转）跳底并贴底跟随；同 turn 内流式增量由内容列高度变化驱动
//（ResizeObserver）——贴底时跟随新输出，用户上翻即停，滚回底部自动恢复。

import { memo, useEffect, useLayoutEffect, useRef } from "react";

import { Icon } from "../../../components/icons";
import type { ServerEntry } from "../../../lib/api/types";
import {
  flushScroll,
  saveScrollThrottled,
  selectInstanceUi,
  useInstanceUiStore,
} from "../../../stores/instanceUi";
import {
  assembleSegments,
  foldInfo,
  humanRequestOutcome,
  liveKey,
  type SessionTimeline,
  type TimelineNode,
  type TurnTimeline,
} from "./model";
import { HumanBanner } from "./HumanBanner";
import { HumanRequestRow } from "./HumanRequestRow";
import { JobSection } from "./JobSectionHeader";
import { MsgUser } from "./MsgUser";
import { QueueSection } from "./QueueSection";
import { SubagentGroup } from "./SubagentGroupRow";
import { ArtifactRow, AssistantProse, FormatterRow, ThinkingBlock, ToolCallRow, VerdictRow } from "./rows";
import { useTimelineStore } from "./store";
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

/** 单个 turn 组的事件流条目（事件流模型三层渲染：type 选行组件 → subagent
    嵌套 → job 分段头分段，见 model.assembleSegments）。 */
function TurnItems({
  server,
  sessionId,
  entry,
}: {
  server: ServerEntry;
  sessionId: string;
  entry: TurnTimeline;
}) {
  const downloadArtifacts = useTimelineStore((s) => s.uiHints.downloadArtifacts);
  // thinking 默认展开集合（测试数据按定稿图固定展开的演示块；真实态恒空 = 全部收起）
  const expandedThinking = useTimelineStore((s) => s.uiHints.expandedThinking);
  const segments = assembleSegments(entry);
  const viewer = { serverId: server.id, sessionId, workdir: entry.turn.workdir };

  // spawn_subagent 说明行条件（C/Subagent Group Row 定稿）：该 turn 没有任何
  // 子代理归属条目时，spawn_subagent 工具行展开区附说明文字
  const hasSubagent = segments.some((segment) =>
    segment.nodes.some((node) => node.type === "subagent_group"),
  );

  const renderNode = (node: TimelineNode): React.ReactNode => {
    switch (node.type) {
      case "user_input":
        return <MsgUser key={node.key} message={node.message} />;
      case "thinking":
        return (
          <ThinkingBlock
            key={node.key}
            text={node.text}
            durationSec={node.durationSec}
            live={node.live}
            defaultOpen={expandedThinking.includes(node.key)}
            persistKey={liveKey(node.messageId, "reasoning", node.subagent)}
          />
        );
      case "message":
        return <AssistantProse key={node.key} text={node.text} live={node.live} />;
      case "tool_call": {
        const note =
          !hasSubagent && (node.tool.name === "spawn_subagent" || node.tool.action === "spawn_subagent")
            ? "此提供者不提供子代理内部过程，工具调用按到达顺序平铺"
            : null;
        return (
          <ToolCallRow
            key={node.key}
            server={server}
            sessionId={sessionId}
            turnId={entry.turn.turn_id}
            tool={node.tool}
            workdir={entry.turn.workdir}
            note={note}
          />
        );
      }
      case "human_request": {
        const outcome = humanRequestOutcome(entry, node.request);
        return (
          <HumanRequestRow
            key={node.key}
            requestId={node.request.requestId}
            kind={node.request.kind}
            title={node.request.title}
            description={node.request.description}
            options={node.request.options}
            outcome={outcome}
          />
        );
      }
      case "formatter":
        return <FormatterRow key={node.key} job={node.job} ordinal={node.ordinal} />;
      case "artifact": {
        const note = typeof node.artifact.format === "string" ? node.artifact.format : null;
        return (
          <ArtifactRow
            key={node.key}
            artifact={node.artifact}
            viewer={viewer}
            note={note}
            actionIcon={downloadArtifacts.includes(node.artifact.name) ? "download" : "eye"}
          />
        );
      }
      case "verdict":
        return <VerdictRow key={node.key} verdict={node.verdict} />;
      case "subagent_group":
        return <SubagentGroup key={node.key} node={node} renderNode={renderNode} />;
      case "job_header":
        // 分段头由 JobSection 消费，不会走到这里
        return null;
    }
  };

  return (
    <>
      {segments.map((segment, index) =>
        segment.header ? (
          <JobSection
            key={segment.header.key}
            header={segment.header}
            nodes={segment.nodes}
            renderNode={renderNode}
          />
        ) : (
          <div key={`plain-${index}`}>{segment.nodes.map(renderNode)}</div>
        ),
      )}
      {entry.turn.status === "completed" && entry.turn.response && (
        <FinalResponse
          key="final"
          turn={entry.turn}
          artifacts={(entry.artifacts ?? []).filter((artifact) => artifact.formatted)}
          viewer={viewer}
        />
      )}
      {(entry.turn.status === "failed" || entry.turn.status === "error") && (
        <TurnFailed key="failed" turn={entry.turn} />
      )}
    </>
  );
}

function TimelineInner({ server, sessionId, timeline, draftKey, visible, onQueueChanged, onError }: TimelineProps) {
  // 贴底默认关：打开会话从顶部开始（S2 定稿图形态）；发送方信号 / 新 turn 到达时
  // 跳底并恢复跟随。
  const viewportRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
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
  useEffect(() => {
    const el = viewportRef.current;
    if (!el) {
      return;
    }
    if (!mountedRef.current) {
      mountedRef.current = true;
      prevTurnCount.current = order.length;
      // 发送方一次性信号（空白草稿首发跳转到新建会话页，10 秒内有效）：
      // 用户刚发送要看新 turn，首帧填充（0→1）也贴底跟随；
      // 历史会话打开没有信号，维持顶部开始
      if (useTimelineStore.getState().consumeFollowRequest(server.id, sessionId)) {
        stickToBottom.current = true;
        el.scrollTop = el.scrollHeight;
      }
      return;
    }
    // 新 turn 到达（用户追加发送 / 出队）：强制贴底并恢复跟随（用户刚发送，
    // 要看新 turn）。同 turn 内的流式跟随交给下面的 ResizeObserver——
    // 流式增量追加进同一节点（model.applyChunk），节点数不变，依赖条目数的
    // effect 不会触发（持续输出不滚动的缺陷根因），高度变化才是可靠信号。
    if (order.length > prevTurnCount.current && prevTurnCount.current > 0) {
      stickToBottom.current = true;
      el.scrollTop = el.scrollHeight;
    }
    prevTurnCount.current = order.length;
  }, [order.length, server.id, sessionId]);

  // 流式贴底跟随：观察内容列高度变化，贴底时跟随新输出。ResizeObserver 在
  // 布局后、绘制前回调，这里设 scrollTop 无闪烁；隐藏实例（display:none）
  // 不参与，用户上翻（贴底断开）后自动停住。
  useEffect(() => {
    const content = contentRef.current;
    if (!content) {
      return;
    }
    const observer = new ResizeObserver(() => {
      const el = viewportRef.current;
      if (!el || !visibleRef.current || !stickToBottom.current) {
        return;
      }
      el.scrollTop = el.scrollHeight;
    });
    observer.observe(content);
    return () => observer.disconnect();
  }, []);

  // 固定条（bottomDock）显隐：排队区有内容、或存在等待人工的横幅时渲染；
  // 顺序 = S2 定稿图序（QUEUED 在上、横幅在下）。
  const bannerVisible = Boolean(waitingEntry && (waitingJob !== null || request !== null));

  return (
    <>
      <div className={`${styles.timeline} overlay-scroll`} ref={viewportRef} onScroll={handleScroll}>
        <div className={styles.contentCol} ref={contentRef}>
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
        </div>
      </div>

      {(timeline.queue.length > 0 || bannerVisible) && (
        <div className={styles.bottomDock}>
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
          {bannerVisible && (
            <HumanBanner
              server={server}
              sessionId={sessionId}
              turnId={waitingEntry?.turn.turn_id ?? ""}
              request={request}
              requestId={waitingEntry?.humanRequestId ?? null}
              waitKind={waitKind}
              stepLabel={waitingJob?.step_id ?? null}
              onSubmitted={onQueueChanged}
              onError={onError}
            />
          )}
        </div>
      )}
    </>
  );
}

export const Timeline = memo(TimelineInner);
