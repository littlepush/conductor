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
// 回到底部浮动按钮（2026-11-07 用户反馈 + 设计方案）：上翻后没有快捷回底
// 手段，视口右下浮动一个圆形按钮（距底 ≥40px 浮现），点击平滑回底并恢复
// 贴底跟随。右栏 turn / job 行点击的定位走 locateRequests 一次性通道：由本
// 实例在自己的视口内查询目标元素滚动（turn 顶部对齐 + scroll-margin 8px、
// job 居中），替代原 document.querySelector 全局查询（多实例下可能命中
// 隐藏实例，且 block:"nearest" 落点与目标 turn 开头对不上）。

import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import { Icon } from "../../../components/icons";
import type { Job, ServerEntry } from "../../../lib/api/types";
import {
  flushScroll,
  saveScrollThrottled,
  selectInstanceUi,
  useInstanceUiStore,
} from "../../../stores/instanceUi";
import { makePathTarget, useFileViewerStore } from "../../../stores/fileViewer";
import {
  assembleSegments,
  finalResponseRedundant,
  foldInfo,
  humanRequestOutcome,
  liveKey,
  type SessionTimeline,
  type TimelineNode,
  type TurnTimeline,
} from "./model";
import { HumanBanner } from "./HumanBanner";
import { HumanRequestRow } from "./HumanRequestRow";
import { InputDetailDrawer } from "./InputDetailDrawer";
import { JobSection } from "./JobSectionHeader";
import { MsgUser } from "./MsgUser";
import { QueueSection } from "./QueueSection";
import { SubagentGroup } from "./SubagentGroupRow";
import { ArtifactRow, AssistantProse, FormatterRow, ThinkingBlock, ToolCallRow, VerdictRow } from "./rows";
import { useTimelineStore } from "./store";
import { FinalResponse, TurnFailed } from "./TurnEnd";
import { ensureTurnHistoryFor } from "../../../lib/ws/client";
import styles from "./Timeline.module.css";

interface TimelineProps {
  server: ServerEntry;
  sessionId: string;
  timeline: SessionTimeline;
  draftKey: string;
  /** 实例是否可见（display:none 隐藏的实例也在挂载中）：驱动滚动位置的显式保存 / 恢复 */
  visible: boolean;
  waitingDetailsPending?: boolean;
  onQueueChanged: () => void;
  onError: (message: string) => void;
}

/** 距底阈值（px）：贴底判定与回到底部按钮显隐共用，保证「按钮消失 ⇔ 已贴底跟随」。 */
const BOTTOM_AWAY_THRESHOLD_PX = 40;

/** 折叠行 / 展开行头（多 turn 时分组用）。点击 = 选中该 turn（右栏 TURN / FILES
 * 随之切换）+ 折叠/展开；选中态高亮（accent-soft 底 + accent 左边线），
 * 默认选中最新 turn（未显式选择时最新组带选中态）。memo 隔离与 TurnItems 同
 * 一依据：未变化 turn 的 entry / index / isLast 引用与值不变，跳过重渲染。 */
const TurnHeader = memo(function TurnHeader({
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
          {/* 展开态行头同样带全基本信息（prompt 摘要 / 时长）：这些字段来自
              turn 列表接口、随行头立即渲染——详情懒加载时行头不再是一排
              只有编号的空行（2026-11-03 用户反馈） */}
          {info.promptSummary && <span className={styles.turnPrompt}>{info.promptSummary}</span>}
          <span className={styles.turnMeta}>
            {info.durationText && <span>· {info.durationText} </span>}· {entry.turn.turn_id}
          </span>
          <span className={styles.turnChevron}>
            <Icon name="chevron-down" size={12} />
          </span>
        </>
      )}
    </button>
  );
});

/** 单个 turn 组的事件流条目（事件流模型三层渲染：type 选行组件 → subagent
    嵌套 → job 分段头分段，见 model.assembleSegments）。memo 隔离（2026-11-09
    Issue #86 性能项）：时间线状态按不可变方式更新，任何帧只替换发生变化的
    turn 的 entry 引用——未变化 turn 的 props 引用不变，memo 直接跳过整棵子
    树（装配 + 行组件 + markdown 解析 + 高亮），流式成本从 O(全会话) 收敛到
    O(发生变化的 turn)。组件内部的 uiHints store 订阅不受 memo 影响。 */
const TurnItems = memo(function TurnItems({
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
  // 输入详情抽屉的打开目标（摘要行操作触发；同一时刻至多一个）。只记
  // job_id：job 帧更新 entry.jobs 后按 id 取最新对象，抽屉里的
  // execution_revision / 摘要 / 状态随帧更新（增量续读依赖这一点）
  const [drawerJobId, setDrawerJobId] = useState<string | null>(null);
  const openDrawer = useCallback((job: Job) => setDrawerJobId(job.job_id), []);
  const closeDrawer = useCallback(() => setDrawerJobId(null), []);
  const drawerJob = drawerJobId ? (entry.jobs.find((item) => item.job_id === drawerJobId) ?? null) : null;
  // 引用固定：viewer 以内联对象字面量传给 memo 化的 ArtifactRow / FinalResponse
  // 时每次渲染都是新引用，memo 失效
  const viewer = useMemo(
    () => ({ serverId: server.id, sessionId, workdir: entry.turn.workdir }),
    [server.id, sessionId, entry.turn.workdir],
  );
  // 正文文件路径链接点击（Issue #232）：makePathTarget 统一判定 workdir 内外，
  // 引用稳定（依赖固定），供 memo 化的 ThinkingBlock / AssistantProse 使用
  const openFile = useFileViewerStore((s) => s.open);
  const onFileLink = useCallback(
    (path: string) => openFile(makePathTarget(path, entry.turn.workdir, viewer)),
    [openFile, viewer, entry.turn.workdir],
  );

  // spawn_subagent 说明行条件（C/Subagent Group Row 定稿）：该 turn 没有任何
  // 子代理归属条目时，spawn_subagent 工具行展开区附说明文字
  const hasSubagent = segments.some((segment) =>
    segment.nodes.some((node) => node.type === "subagent_group"),
  );

  const renderNode = (node: TimelineNode): React.ReactNode => {
    switch (node.type) {
      case "user_input":
        return <MsgUser key={node.key} message={node.message} serverId={server.id} sessionId={sessionId} />;
      case "thinking":
        return (
          <ThinkingBlock
            key={node.key}
            text={node.text}
            durationSec={node.durationSec}
            live={node.live}
            onFileLink={onFileLink}
            defaultOpen={expandedThinking.includes(node.key)}
            persistKey={liveKey(node.messageId, "reasoning", node.subagent)}
          />
        );
      case "message":
        return <AssistantProse key={node.key} text={node.text} live={node.live} onFileLink={onFileLink} />;
      case "tool_call": {
        const note =
          !hasSubagent && (node.tool.name === "spawn_subagent" || node.tool.action === "spawn_subagent")
            ? "This provider does not expose subagent internals; tool calls are listed flat in arrival order"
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
            answers={node.answers}
            outcome={outcome}
          />
        );
      }
      case "formatter":
        return <FormatterRow key={node.key} job={node.job} ordinal={node.ordinal} onOpenDrawer={openDrawer} />;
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
            onOpenDrawer={openDrawer}
          />
        ) : (
          <div key={`plain-${index}`}>{segment.nodes.map(renderNode)}</div>
        ),
      )}
      {drawerJob && (
        <InputDetailDrawer
          job={drawerJob}
          server={server}
          sessionId={sessionId}
          turnId={entry.turn.turn_id}
          onClose={closeDrawer}
        />
      )}
      {/* 回复与时间线已渲染的最后一条 assistant 消息重复时省略终态卡
          （简单轮次服务端回复就取那条消息全文，finalResponseRedundant 判定） */}
      {entry.turn.status === "completed" && entry.turn.response && !finalResponseRedundant(entry) && (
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
});

function TimelineInner({
  server,
  sessionId,
  timeline,
  draftKey,
  visible,
  waitingDetailsPending = false,
  onQueueChanged,
  onError,
}: TimelineProps) {
  // 贴底默认关：打开会话从顶部开始（S2 定稿图形态）；发送方信号 / 新 turn 到达时
  // 跳底并恢复跟随。
  const viewportRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLDivElement>(null);
  const stickToBottom = useRef(false);
  // Reading position to restore (mobile single-instance remount): messages
  // have not been reloaded yet when the timeline remounts, so writing
  // scrollTop into the empty viewport on the first frame does nothing. The
  // target is kept here and applied once the content column is tall enough
  // (ResizeObserver), so returning to a session is no longer treated as a
  // first open that is forced to the bottom (Issue #277 item 5: position
  // 180 was overwritten by the bottom). Desktop keep-mounted instances still
  // have their content in the DOM, so the explicit restore applies
  // immediately and this path is never taken.
  const pendingRestoreRef = useRef<number | null>(null);
  // 落底宽限期：贴底落点后 1.5s 内内容仍在增长（最新 turn 的详情分页到达、
  // 历史 turn 详情按视口补齐），滚动事件算出的瞬时距离会把 stickToBottom
  // 误判为 false，随后增长就不再跟随（刷新后落不住底的缺陷根因）。宽限期内
  // 滚动事件不参与判定、ResizeObserver 强制钉底；用户真正的滚动发生在宽限
  // 期之后，行为不变。
  const followGraceUntilRef = useRef(0);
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

  // 回到底部按钮显隐：距底 ≥ 阈值（离开底部）显示。useState(true) 只是占位，
  // 真实初值由首帧 layoutEffect 在 paint 前修正（打开会话从顶部开始 → 显示；
  // 贴底场景由随后的跳底/滚动事件修正）。按钮常驻挂载、按显隐切 class 驱动
  // 150ms opacity 过渡——条件渲染卸载瞬间元素即消失，做不出淡出；只有跨越
  // 阈值才 setState，滚动高频经过阈值不产生多余重渲染。
  const [awayFromBottom, setAwayFromBottom] = useState(true);
  const awayRef = useRef(true);
  const updateAwayFromBottom = useCallback(() => {
    const el = viewportRef.current;
    if (!el || !visibleRef.current) {
      return;
    }
    const away = el.scrollHeight - el.scrollTop - el.clientHeight >= BOTTOM_AWAY_THRESHOLD_PX;
    if (away !== awayRef.current) {
      awayRef.current = away;
      setAwayFromBottom(away);
    }
  }, []);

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
    // 按钮显隐不受落底宽限期限制：点「回到底部」后 smooth 滚动途中的滚动
    // 事件必须能把按钮淡出在落底瞬间（宽限期只挡贴底判定与位置保存）。
    updateAwayFromBottom();
    if (Date.now() < followGraceUntilRef.current) {
      return;
    }
    stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < BOTTOM_AWAY_THRESHOLD_PX;
    // 滚动位置节流存 instanceUi（方案 §4.5）：切回实例时显式恢复，不依赖浏览器
    // 对 display:none 滚动容器的隐式保留（Firefox / Safari 不保证，G1 归位）
    saveScrollThrottled(instanceKey, "timelineScroll", el.scrollTop);
  };

  // 回到底部按钮点击：恢复贴底跟随（置真 + 落底宽限期，防滚动事件在动画
  // 途中把贴底误判断开），平滑滚到内容末尾；滚动事件经 handleScroll 继续
  // 驱动按钮淡出与位置保存。
  const scrollToBottomNow = () => {
    const el = viewportRef.current;
    if (!el) {
      return;
    }
    stickToBottom.current = true;
    followGraceUntilRef.current = Date.now() + 1500;
    el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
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
      const saved = selectInstanceUi(useInstanceUiStore.getState(), instanceKey).timelineScroll;
      el.scrollTop = saved;
      // content not reloaded yet (viewport not tall enough for the target)
      // -> keep it pending and restore once the height is in place
      pendingRestoreRef.current =
        saved > 0 && el.scrollHeight - el.clientHeight < saved ? saved : null;
      // 位置恢复后同步刷新按钮显隐：切回实例时滚动位置可能已离开底部
      updateAwayFromBottom();
    };
    restore();
    const raf = requestAnimationFrame(restore);
    return () => cancelAnimationFrame(raf);
  }, [visible, instanceKey, updateAwayFromBottom]);

  // Write the current scroll position back to instanceUi at unmount: scroll
  // saving is throttled by 200ms and the trailing write may not have run when
  // the component unmounts, while the mobile single instance remounts right
  // away and reads this value — reading the stale value would roll the
  // reading position back to before the last scrolls (Issue #277 item 5)
  useEffect(() => {
    const el = viewportRef.current;
    return () => {
      if (el) {
        useInstanceUiStore.getState().save(instanceKey, { timelineScroll: el.scrollTop });
      }
    };
  }, [instanceKey]);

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
      // Sender one-shot signal (blank-draft first send navigating to the new
      // session page, valid for 10s): the user just sent and wants to see the
      // new turn, so the first fill (0->1) also sticks to the bottom.
      // With a saved reading position (mobile remount after switching away)
      // the signal is consumed but the position is restored instead of
      // jumping to the bottom (Issue #277 item 5)
      if (useTimelineStore.getState().consumeFollowRequest(server.id, sessionId)) {
        const saved = selectInstanceUi(useInstanceUiStore.getState(), instanceKey).timelineScroll;
        if (saved > 0) {
          pendingRestoreRef.current = saved;
        } else {
          stickToBottom.current = true;
          followGraceUntilRef.current = Date.now() + 1500;
          el.scrollTop = el.scrollHeight;
        }
      }
      return;
    }
    // 新 turn 到达（用户追加发送 / 出队）：强制贴底并恢复跟随（用户刚发送，
    // 要看新 turn）。同 turn 内的流式跟随交给下面的 ResizeObserver——
    // 流式增量追加进同一节点（model.applyChunk），节点数不变，依赖条目数的
    // effect 不会触发（持续输出不滚动的缺陷根因），高度变化才是可靠信号。
    if (order.length > prevTurnCount.current && prevTurnCount.current > 0) {
      stickToBottom.current = true;
      followGraceUntilRef.current = Date.now() + 1500;
      el.scrollTop = el.scrollHeight;
    }
    prevTurnCount.current = order.length;
  }, [order.length, server.id, sessionId, instanceKey]);

  // 贴底跟随请求（store 驱动）：历史会话首次装载时 turn 列表整批到达（0→N
  // 填充）会发请求——直接落在最新 turn，历史详情随后按滚动逐步补齐
  // （2026-11-03 用户定稿的装载形态：打开会话先见最新，往回滚才装历史）。
  const followRequestAt = useTimelineStore((s) => s.followRequests[instanceKey]);
  useEffect(() => {
    if (!followRequestAt || !visibleRef.current) {
      return;
    }
    const el = viewportRef.current;
    if (!el) {
      return;
    }
    // With a saved reading position (session remounted after switching away)
    // the position is restored instead of jumping to the bottom on first open
    const saved = selectInstanceUi(useInstanceUiStore.getState(), instanceKey).timelineScroll;
    if (saved > 0) {
      pendingRestoreRef.current = saved;
      useTimelineStore.getState().consumeFollowRequest(server.id, sessionId);
      return;
    }
    stickToBottom.current = true;
    followGraceUntilRef.current = Date.now() + 1500;
    el.scrollTop = el.scrollHeight;
    useTimelineStore.getState().consumeFollowRequest(server.id, sessionId);
  }, [followRequestAt, server.id, sessionId, instanceKey]);

  // 右栏点击定位请求（store 驱动的一次性通道）：只消费自己实例键的请求，
  // 在自己的滚动视口内查询目标元素——document.querySelector 全局查询在多
  // 实例常驻挂载下可能命中 display:none 隐藏实例里的同名元素（fixture 态
  // turn_id 固定复用），scrollIntoView 静默无效。consume 放在 rAF 回调里：
  // effect 内同步删除请求会让 selector 归零触发自身重跑，cleanup 把刚注册的
  // rAF cancel 掉（自我取消），滚动永远不发生。rAF 一帧等展开 / 详情渲染
  // 完成（右栏点击已先 expandTurn + hydrateTurn，高度就位后落点才不漂）。
  // turn 统一顶部对齐（scroll-margin-top 8px 留呼吸位，替代原 block:"nearest"
  // 落点不一致），job 保持居中（既有走查定稿口径）。
  const locateRequestAt = useTimelineStore((s) => s.locateRequests[instanceKey]?.at ?? 0);
  useEffect(() => {
    if (!locateRequestAt || !visibleRef.current) {
      return;
    }
    const el = viewportRef.current;
    if (!el) {
      return;
    }
    const raf = requestAnimationFrame(() => {
      const request = useTimelineStore.getState().consumeLocateRequest(server.id, sessionId);
      if (!request) {
        return;
      }
      // 预装载目标 turn 详情（幂等，hydrateTurn 自带 hydrated/inflight 守卫）：
      // 装载只改变该 turn 自身高度，落点在组顶部不受影响，但滚动到位时
      // JOBS 分段等内容已就绪，不用等视口懒加载的 900px 预读带
      if (request.kind === "turn" && useTimelineStore.getState().sessions[instanceKey]?.turns[request.id]) {
        useTimelineStore.getState().hydrateTurn(server, sessionId, request.id);
      }
      const attr = request.kind === "turn" ? "data-turn-id" : "data-job-id";
      const target = el.querySelector(`[${attr}="${CSS.escape(request.id)}"]`);
      target?.scrollIntoView({ behavior: "smooth", block: request.kind === "turn" ? "start" : "center" });
    });
    return () => cancelAnimationFrame(raf);
    // server / instanceKey 供 hydrateTurn 与状态读取使用；引用变化时重跑仅重复
    // consume（已消费返回 null，无副作用）
  }, [locateRequestAt, server, sessionId, instanceKey]);

  // 视口懒加载（2026-11-03 用户定稿的装载形态）：滚到哪个 turn 组（含上下
  // 预读带）才装载它的详情（事件 / 消息 / jobs）。装载入口幂等——事件按
  // event_id 去重、jobs 有 hydrated/inflight 双守卫。隐藏实例不触发。
  const ensuredTurnsRef = useRef(new Set<string>());
  const firstTurnId = order[0];
  const lastTurnId = order[order.length - 1];
  useEffect(() => {
    const viewport = viewportRef.current;
    if (!viewport || order.length === 0 || !visible) {
      return;
    }
    const ensure = (turnId: string) => {
      if (ensuredTurnsRef.current.has(turnId)) {
        return;
      }
      // 从 store 取最新 entry（不用闭包里的 timeline——批帧晚到时闭包是旧的，
      // 取不到 entry 会把该 turn 永久跳过）
      const entry = useTimelineStore.getState().sessions[`${server.id}/${sessionId}`]?.turns[turnId];
      if (!entry) {
        return;
      }
      ensuredTurnsRef.current.add(turnId);
      useTimelineStore.getState().hydrateTurn(server, sessionId, turnId);
      ensureTurnHistoryFor(server.id, sessionId, entry.turn);
    };
    const observer = new IntersectionObserver(
      (entries) => {
        if (!visibleRef.current) {
          return;
        }
        for (const item of entries) {
          if (item.isIntersecting) {
            const turnId = (item.target as HTMLElement).dataset.turnId;
            if (turnId) {
              ensure(turnId);
            }
          }
        }
      },
      { root: viewport, rootMargin: "900px 0px" },
    );
    for (const section of viewport.querySelectorAll<HTMLElement>("[data-turn-id]")) {
      observer.observe(section);
    }
    return () => observer.disconnect();
    // order 数组每次提交都是新引用：键在长度 + 首尾 id（流式更新不触发重建，
    // 新 turn / 换会话才重建观察器）
  }, [order.length, firstTurnId, lastTurnId, server, sessionId, visible]);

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
      if (!el || !visibleRef.current) {
        return;
      }
      // A pending reading-position restore takes priority over bottom
      // following: apply it as soon as the content is tall enough, and do not
      // stick to the bottom afterwards (the user's reading position is not
      // the bottom, Issue #277 item 5)
      if (pendingRestoreRef.current !== null && el.scrollHeight > el.clientHeight) {
        const maxScroll = el.scrollHeight - el.clientHeight;
        el.scrollTop = Math.min(pendingRestoreRef.current, maxScroll);
        pendingRestoreRef.current = null;
        stickToBottom.current = false;
        // cancel the bottom grace too: content growth must not pull the
        // restored position back to the bottom afterwards
        followGraceUntilRef.current = 0;
        updateAwayFromBottom();
        return;
      }
      const inGrace = Date.now() < followGraceUntilRef.current;
      if (!stickToBottom.current && !inGrace) {
        return;
      }
      el.scrollTop = el.scrollHeight;
    });
    observer.observe(content);
    return () => observer.disconnect();
  }, [updateAwayFromBottom]);

  // 固定条（bottomDock）显隐：排队区有内容、或存在等待人工的横幅时渲染；
  // 顺序 = S2 定稿图序（QUEUED 在上、横幅在下）。
  const bannerVisible = waitingDetailsPending
    || Boolean(waitingEntry && (waitingJob !== null || request !== null));

  return (
    <>
      <div className={styles.timelineWrap}>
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
        {/* 回到底部浮动按钮：距底 ≥40px 浮现（class 切换 + 150ms 淡入淡出），
            点击平滑回底并恢复贴底跟随。空时间线 scrollHeight == clientHeight、
            距底为 0，初始计算后保持隐藏。 */}
        <button
          type="button"
          className={`${styles.scrollToBottom} ${awayFromBottom ? "" : styles.scrollToBottomHidden}`}
          aria-label="Scroll to bottom"
          title="Scroll to bottom"
          onClick={scrollToBottomNow}
        >
          <Icon name="arrow-down" size={16} />
        </button>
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
              detailsPending={waitingDetailsPending}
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
