



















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

  visible: boolean;
  waitingDetailsPending?: boolean;
  onQueueChanged: () => void;
  onError: (message: string) => void;
}


const BOTTOM_AWAY_THRESHOLD_PX = 40;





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
          {

}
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

  const expandedThinking = useTimelineStore((s) => s.uiHints.expandedThinking);
  const segments = assembleSegments(entry);



  const [drawerJobId, setDrawerJobId] = useState<string | null>(null);
  const openDrawer = useCallback((job: Job) => setDrawerJobId(job.job_id), []);
  const closeDrawer = useCallback(() => setDrawerJobId(null), []);
  const drawerJob = drawerJobId ? (entry.jobs.find((item) => item.job_id === drawerJobId) ?? null) : null;


  const viewer = useMemo(
    () => ({ serverId: server.id, sessionId, workdir: entry.turn.workdir }),
    [server.id, sessionId, entry.turn.workdir],
  );


  const openFile = useFileViewerStore((s) => s.open);
  const onFileLink = useCallback(
    (path: string) => openFile(makePathTarget(path, entry.turn.workdir, viewer)),
    [openFile, viewer, entry.turn.workdir],
  );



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
      {
}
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





  const followGraceUntilRef = useRef(0);
  const order = timeline.order;
  const multiTurn = order.length > 1;
  const instanceKey = `${server.id}/${sessionId}`;



  const visibleRef = useRef(visible);
  useLayoutEffect(() => {
    visibleRef.current = visible;
  }, [visible]);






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




  const handleScroll = () => {
    const el = viewportRef.current;
    if (!el || !visibleRef.current) {
      return;
    }


    updateAwayFromBottom();
    if (Date.now() < followGraceUntilRef.current) {
      return;
    }
    stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < BOTTOM_AWAY_THRESHOLD_PX;


    saveScrollThrottled(instanceKey, "timelineScroll", el.scrollTop);
  };




  const scrollToBottomNow = () => {
    const el = viewportRef.current;
    if (!el) {
      return;
    }
    stickToBottom.current = true;
    followGraceUntilRef.current = Date.now() + 1500;
    el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  };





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




    if (order.length > prevTurnCount.current && prevTurnCount.current > 0) {
      stickToBottom.current = true;
      followGraceUntilRef.current = Date.now() + 1500;
      el.scrollTop = el.scrollHeight;
    }
    prevTurnCount.current = order.length;
  }, [order.length, server.id, sessionId, instanceKey]);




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



      if (request.kind === "turn" && useTimelineStore.getState().sessions[instanceKey]?.turns[request.id]) {
        useTimelineStore.getState().hydrateTurn(server, sessionId, request.id);
      }
      const attr = request.kind === "turn" ? "data-turn-id" : "data-job-id";
      const target = el.querySelector(`[${attr}="${CSS.escape(request.id)}"]`);
      target?.scrollIntoView({ behavior: "smooth", block: request.kind === "turn" ? "start" : "center" });
    });
    return () => cancelAnimationFrame(raf);


  }, [locateRequestAt, server, sessionId, instanceKey]);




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


  }, [order.length, firstTurnId, lastTurnId, server, sessionId, visible]);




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
        {

}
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
