import { useEffect, useLayoutEffect, useRef } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation } from "react-router";

import { IconButton } from "../../components/IconButton";
import { Icon } from "../../components/icons";
import { listTemplates } from "../../lib/api/templates";
import { useFixture } from "../../lib/fixture";
import { formatDateTimeWithSeconds, formatTokenCount } from "../../lib/format";
import { queryKeys } from "../../lib/query";
import { DRAFT_KEY_BLANK, EMPTY_DRAFT, useDraftStore } from "../../stores/draft";
import { makePathTarget, useFileViewerStore } from "../../stores/fileViewer";
import { useServersStore } from "../../stores/servers";
import { useUiStore } from "../../stores/ui";
import {
  flushScroll,
  instanceUiKey,
  saveScrollThrottled,
  selectInstanceUi,
  useInstanceUiStore,
} from "../../stores/instanceUi";
import type { ConsoleFixture } from "./consoleFixture";
import { isTerminalStatus, sessionFileRows, type SessionTimeline, type TurnTimeline } from "./timeline/model";
import { useTimelineStore, timelineNow } from "./timeline/store";
import styles from "./Inspector.module.css";
























function useRouteRef(): { sid: string | null; serverId: string | null } {
  const location = useLocation();
  const match = /^\/session\/([^/]+)$/.exec(location.pathname);
  const serverId = new URLSearchParams(location.search).get("server");
  return { sid: match ? decodeURIComponent(match[1]) : null, serverId };
}







function turnGlyph(turn: TurnTimeline["turn"]): { glyph: string; tone: string } {
  const stylesRef = styles;
  if (turn.status === "completed") {
    return { glyph: "✓", tone: stylesRef.dotOk };
  }
  if (turn.status === "failed" || turn.status === "error" || turn.status === "incomplete") {
    return { glyph: "✗", tone: stylesRef.dotErr };
  }
  if (turn.status === "cancelled") {
    return { glyph: "✗", tone: stylesRef.dotDim };
  }
  if (turn.wait_kind || turn.status === "waiting_human") {
    return { glyph: "●", tone: stylesRef.dotWarn };
  }
  if (turn.status === "running" || turn.status === "pending") {
    return { glyph: "●", tone: stylesRef.dotRunning };
  }
  return { glyph: "●", tone: stylesRef.dotOk };
}




function turnFixedDurationMs(turn: TurnTimeline["turn"]): number | null {
  if (turn.duration_ms != null) {
    return turn.duration_ms;
  }
  if (isTerminalStatus(turn.status) && turn.started_at && turn.finished_at) {
    return Math.max(0, new Date(turn.finished_at).getTime() - new Date(turn.started_at).getTime());
  }
  return null;
}



export function TurnAccordion({
  timeline,
  serverId,
  sessionId,
}: {
  timeline: SessionTimeline;
  serverId: string;
  sessionId: string;
}) {
  const stored = useTimelineStore((s) => s.selection[`${serverId}/${sessionId}`]);
  const selectTurn = useTimelineStore((s) => s.selectTurn);
  const expandTurn = useTimelineStore((s) => s.expandTurn);
  const requestLocate = useTimelineStore((s) => s.requestLocate);
  const now = useTimelineStore((s) => timelineNow(s));
  const order = timeline.order;
  const expandedId = stored && timeline.turns[stored] ? stored : (order[order.length - 1] ?? null);


  const display = order.map((turnId, index) => ({ turnId, ordinal: index + 1 }));
  return (
    <div className={styles.turnAccordion}>
      {display.map(({ turnId, ordinal }) => {
        const entry = timeline.turns[turnId];
        const turn = entry.turn;
        const userText = entry.messages.find((message) => message.role === "user")?.text ?? "";


        const prompt = turn.prompt_summary ?? userText ?? "–";
        const { glyph, tone } = turnGlyph(turn);



        const fixedMs = turnFixedDurationMs(turn);
        const elapsed =
          fixedMs != null
            ? fixedMs < 60_000
              ? `${(fixedMs / 1000).toFixed(1)}s`
              : formatClock(fixedMs)
            : turn.started_at
              ? formatClock(now - new Date(turn.started_at).getTime())
              : "–";
        const expanded = turnId === expandedId;
        return (
          <div
            key={turnId}
            data-turn-item={turnId}
            className={`${styles.turnItem} ${expanded ? styles.turnItemExpanded : ""}`}
          >
            <button
              type="button"
              className={styles.turnRow}
              aria-expanded={expanded}
              title={prompt}
              onClick={() => {
                selectTurn(serverId, sessionId, turnId);



                expandTurn(serverId, sessionId, turnId);
                requestLocate(serverId, sessionId, "turn", turnId);
              }}
            >
              <span className={styles.turnOrdinal}>#{ordinal}</span>
              <span className={styles.turnPrompt}>{prompt}</span>
              <span className={`${styles.turnGlyph} ${tone}`}>{glyph}</span>
              <span className={styles.turnElapsed}>{elapsed}</span>
            </button>
            {expanded && (
              <div className={styles.turnDetail}>
                <SessionTurnPanel entry={entry} serverId={serverId} sessionId={sessionId} />
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}


function formatClock(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const mm = String(Math.floor(total / 60)).padStart(2, "0");
  const ss = String(total % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

function JobList({ entry, serverId, sessionId }: { entry: TurnTimeline; serverId: string; sessionId: string }) {
  const now = useTimelineStore((s) => s.nowOverride ?? s.clock);
  const requestLocate = useTimelineStore((s) => s.requestLocate);
  return (
    <div className={styles.block}>
      <div className={`${styles.blockTitle} text-section-title`}>JOBS · {entry.jobs.length}</div>
      {entry.jobs.map((job, index) => {
        const tone =
          job.status === "failed" || job.status === "error" || job.status === "incomplete"
            ? styles.dotErr
            : job.status === "waiting_human"
              ? styles.dotWarn
              : job.status === "running" || job.status === "pending"
                ? styles.dotRunning
                : styles.dotOk;
        const elapsed =
          job.duration_ms != null
            ? `${(job.duration_ms / 1000).toFixed(1)}s`
            : job.started_at
              ? (() => {
                  const end = job.finished_at ? new Date(job.finished_at).getTime() : now;
                  const total = Math.max(0, Math.floor((end - new Date(job.started_at).getTime()) / 1000));
                  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
                })()
              : null;
        return (
          <button
            key={job.job_id}
            type="button"
            className={styles.jobRow}
            onClick={() => requestLocate(serverId, sessionId, "job", job.job_id)}
            title={
              job.inputs?.length
                ? `${job.inputs.map((input) => `${input.name}:${input.present ? "read" : "missing"}`).join(" · ")} — locate in timeline`
                : "Locate in timeline"
            }
          >
            <span className={styles.jobOrdinal}>#{index + 1}</span>
            <span className={styles.jobName}>
              {job.step_id ?? job.job_id}
              {job.iteration != null && job.iteration > 1 ? ` · i${job.iteration}` : ""}
            </span>
            <span className={styles.jobKind}>{job.kind}</span>
            <span className={styles.jobStatus}>
              <span className={tone}>{job.status === "completed" ? "✓" : job.status === "failed" || job.status === "error" || job.status === "incomplete" ? "✗" : "●"}</span>
              {elapsed && <span className={styles.jobElapsed}>{elapsed}</span>}
            </span>
          </button>
        );
      })}
    </div>
  );
}

function ArtifactList({ entry, serverId, sessionId }: { entry: TurnTimeline; serverId: string; sessionId: string }) {
  const openFile = useFileViewerStore((s) => s.open);
  const artifacts = entry.artifacts ?? [];
  return (
    <div className={styles.block}>
      <div className={`${styles.blockTitle} text-section-title`}>ARTIFACTS · {artifacts.length}</div>
      {artifacts.map((artifact) => {
        const size = artifact.content?.length ?? 0;

        return (
          <div key={artifact.name} className={styles.artifactRowWrap} title={artifact.name}>
            <div className={styles.artifactRow}>
              <span className={styles.artifactIcon}>
                <Icon name="database" size={11} />
              </span>
              <span className={styles.artifactName}>{artifact.name}</span>
              <span className={styles.artifactMode}>
                {artifact.update_mode}
                {artifact.consume === "once" ? " · once" : ""}
                {artifact.consumed_at ? " · consumed" : ""}
              </span>
              <span className={styles.artifactSize}>
                {size > 0 ? (size >= 1024 ? `${(size / 1024).toFixed(1)} KB` : `${size} B`) : "pending"}
              </span>
              <button
                type="button"
                className={styles.artifactEye}
                aria-label={`Preview ${artifact.name}`}
                onClick={() =>
                  openFile({
                    kind: "artifact",
                    serverId,
                    sessionId,
                    name: artifact.name,
                    content: artifact.content ?? "",
                    workdir: entry.turn.workdir,
                  })
                }
              >
                <Icon name="eye" size={12} />
              </button>
            </div>
          </div>
        );
      })}
    </div>
  );
}


export function FilesList({ timeline, serverId, sessionId }: { timeline: SessionTimeline; serverId: string; sessionId: string }) {

  const rows = sessionFileRows(timeline);
  const lastTurn = timeline.turns[timeline.order[timeline.order.length - 1]];
  const workdir = lastTurn?.turn.workdir ?? "";
  const openFile = useFileViewerStore((s) => s.open);
  return (
    <div className={styles.block}>
      <div className={`${styles.blockTitle} text-section-title`}>FILES · {rows.length}</div>
      <div className={`${styles.blockNote} text-note`}>files changed this session (from tool_call targets, aggregated across turns)</div>
      {rows.map((row, index) =>
        row.outsideRoot ? (


          <button
            key={`${row.path}-${index}`}
            type="button"
            className={`${styles.fileRow} ${styles.fileRowButton} ${styles.fileRowOutside}`}
            title={row.path}
            onClick={() => openFile(makePathTarget(row.path, workdir, { serverId, sessionId }))}
          >
            <span className={styles.fileIcon}>
              <Icon name="file-text" size={11} />
            </span>
            <span className={styles.filePath}>{row.path}</span>
            {row.added !== null && row.removed !== null && (
              <span className={styles.fileStats}>
                <span className={styles.fileAdded}>+{row.added}</span>
                <span className={styles.fileRemoved}>-{row.removed}</span>
              </span>
            )}
            {row.jobOrdinal !== null && <span className={styles.fileJob}>#{row.jobOrdinal}</span>}
          </button>
        ) : (
          <button
            key={`${row.path}-${index}`}
            type="button"
            className={`${styles.fileRow} ${styles.fileRowButton}`}
            title={row.path}
            onClick={() =>
              openFile({
                kind: "path",
                serverId,
                sessionId,
                path: row.path,
                workdir,
                diff: null,
              })
            }
          >
            <span className={styles.fileIcon}>
              <Icon name="file-text" size={11} />
            </span>
            <span className={styles.filePath}>{row.path}</span>
            {row.added !== null && row.removed !== null && (
              <span className={styles.fileStats}>
                <span className={styles.fileAdded}>+{row.added}</span>
                <span className={styles.fileRemoved}>-{row.removed}</span>
              </span>
            )}
            {row.jobOrdinal !== null && <span className={styles.fileJob}>#{row.jobOrdinal}</span>}
          </button>
        ),
      )}
    </div>
  );
}



function SessionTurnPanel({ entry, serverId, sessionId }: { entry: TurnTimeline; serverId: string; sessionId: string }) {
  const turn = entry.turn;


  const chipTone =
    turn.status === "failed" || turn.status === "error"
      ? "err"
      : turn.wait_kind || turn.status === "waiting_human"
        ? "warn"
        : turn.status === "running" || turn.status === "pending"
          ? "accent"
          : turn.status === "completed"
            ? "ok"
            : "dim";


  const fixedDurationMs = turnFixedDurationMs(turn);
  const usage = turn.usage;
  const input = usage?.input_tokens;
  const output = usage?.output_tokens;
  const usageMax = Math.max(input ?? 0, output ?? 0, 1);

  return (
    <div>
      <div className={`${styles.statusChip} ${styles[`chip-${chipTone}`]}`}>
        <span className={`${styles.chipDot} ${styles[`chipDot-${chipTone}`]}`} />
        {(turn.wait_kind ? "waiting_human" : turn.status).replace(/_/g, " ").toUpperCase()}
      </div>
      <div className={styles.fieldRow}>
        <span className={styles.fieldLabel}>turn_id</span>
        <span className={styles.fieldValue}>{turn.turn_id}</span>
      </div>
      <div className={styles.fieldRow}>
        <span className={styles.fieldLabel}>template</span>
        <span className={styles.fieldValue}>
          {turn.template_name ? `${turn.template_name} v${turn.template_version ?? "?"}` : "–"}
        </span>
      </div>
      <div className={styles.fieldRow}>
        <span className={styles.fieldLabel}>started</span>
        <span className={`${styles.fieldValue} ${styles.dim}`}>
          {turn.started_at ? formatDateTimeWithSeconds(turn.started_at) : "–"}
        </span>
      </div>
      <div className={styles.fieldRow}>
        <span className={styles.fieldLabel}>duration</span>
        <span className={styles.fieldValue}>
          {fixedDurationMs != null
            ? `${formatClock(fixedDurationMs)} · resumed_from ${turn.resumed_from ?? "–"}`
            : "–"}
        </span>
      </div>

      {(input !== undefined || output !== undefined) && (
        <div className={styles.usage}>
          {input !== undefined && (
            <div className={styles.usageRow}>
              <span className={styles.usageLabel}>tokens in</span>
              <span className={styles.track}>
                <span className={styles.fill} style={{ width: `${(input / usageMax) * 100}%` }} />
              </span>
              <span className={styles.usageValue}>{formatTokenCount(input).toLowerCase()}</span>
            </div>
          )}
          {output !== undefined && (
            <div className={styles.usageRow}>
              <span className={styles.usageLabel}>tokens out</span>
              <span className={styles.track}>
                <span className={styles.fill} style={{ width: `${(output / usageMax) * 100}%` }} />
              </span>
              <span className={styles.usageValue}>{formatTokenCount(output).toLowerCase()}</span>
            </div>
          )}
        </div>
      )}

      <JobList entry={entry} serverId={serverId} sessionId={sessionId} />
      <ArtifactList entry={entry} serverId={serverId} sessionId={sessionId} />
    </div>
  );
}



function InspectorBody() {
  const route = useRouteRef();
  const servers = useServersStore((s) => s.servers);
  const activeServerId = useServersStore((s) => s.activeServerId);
  const draft = useDraftStore((s) => s.drafts[DRAFT_KEY_BLANK]) ?? EMPTY_DRAFT;

  const fx = useFixture<ConsoleFixture>();
  const fixtureInspector = fx.kind === "on" ? (fx.data.inspector ?? null) : null;
  const fixtureTemplates = fx.kind === "on" && Array.isArray(fx.data.templates)
    ? fx.data.templates
    : null;

  const serverId = route.serverId ?? activeServerId;
  const server = servers.find((item) => item.id === serverId) ?? null;
  const isDraft = route.sid === null;


  const timeline = useTimelineStore((s) =>
    route.sid && serverId ? s.sessions[`${serverId}/${route.sid}`] : undefined,
  );


  const templatesQuery = useQuery({
    queryKey: queryKeys.templates(serverId ?? ""),
    enabled: server !== null && isDraft && fixtureInspector === null && draft.template !== null,
    queryFn: () => listTemplates(server as NonNullable<typeof server>),
  });
  const draftTemplateLabel = (() => {
    if (!draft.template) {
      return null;
    }
    const templates = fixtureTemplates ?? templatesQuery.data?.items ?? [];
    const found = templates.find((item) => item.name === draft.template);
    return found ? found.name : (draft.template ?? null);
  })();


  if (isDraft) {
    if (fixtureInspector) {
      const usageMax = Math.max(fixtureInspector.usage?.input ?? 0, fixtureInspector.usage?.output ?? 0, 1);
      return (
        <div>
          <div className={styles.statusChip}>
            <span className={`${styles.chipDot} ${styles[`chipDot-${fixtureInspector.status.tone}`]}`} />
            {fixtureInspector.status.label}
          </div>
          <div className={styles.fieldRow}>
            <span className={styles.fieldLabel}>turn_id</span>
            <span className={`${styles.fieldValue} ${styles.dim}`}>{fixtureInspector.turnId}</span>
          </div>
          <div className={styles.fieldRow}>
            <span className={styles.fieldLabel}>template</span>
            <span className={styles.fieldValue}>{fixtureInspector.template}</span>
          </div>
          <div className={styles.fieldRow}>
            <span className={styles.fieldLabel}>started</span>
            <span className={`${styles.fieldValue} ${styles.dim}`}>{fixtureInspector.started}</span>
          </div>
          <div className={styles.fieldRow}>
            <span className={styles.fieldLabel}>duration</span>
            <span className={`${styles.fieldValue} ${styles.dim}`}>{fixtureInspector.duration}</span>
          </div>
          {fixtureInspector.usage && (
            <div className={styles.usage}>
              <div className={styles.usageRow}>
                <span className={styles.usageLabel}>tokens in</span>
                <span className={styles.track}>
                  <span className={styles.fill} style={{ width: `${(fixtureInspector.usage.input / usageMax) * 100}%` }} />
                </span>
                <span className={styles.usageValue}>{formatTokenCount(fixtureInspector.usage.input).toLowerCase()}</span>
              </div>
              <div className={styles.usageRow}>
                <span className={styles.usageLabel}>tokens out</span>
                <span className={styles.track}>
                  <span className={styles.fill} style={{ width: `${(fixtureInspector.usage.output / usageMax) * 100}%` }} />
                </span>
                <span className={styles.usageValue}>{formatTokenCount(fixtureInspector.usage.output).toLowerCase()}</span>
              </div>
            </div>
          )}
        </div>
      );
    }
    return (
      <div>
        <div className={styles.statusChip}>
          <span className={styles.chipDot} />
          DRAFT
        </div>
        <div className={styles.fieldRow}>
          <span className={styles.fieldLabel}>turn_id</span>
          <span className={`${styles.fieldValue} ${styles.dim}`}>– (assigned on send)</span>
        </div>
        <div className={styles.fieldRow}>
          <span className={styles.fieldLabel}>template</span>
          <span className={styles.fieldValue}>{draftTemplateLabel ?? "–"}</span>
        </div>
        <div className={styles.fieldRow}>
          <span className={styles.fieldLabel}>started</span>
          <span className={`${styles.fieldValue} ${styles.dim}`}>–</span>
        </div>
        <div className={styles.fieldRow}>
          <span className={styles.fieldLabel}>duration</span>
          <span className={`${styles.fieldValue} ${styles.dim}`}>–</span>
        </div>
      </div>
    );
  }


  if (timeline && timeline.order.length > 0 && serverId && route.sid) {
    return <TurnAccordion timeline={timeline} serverId={serverId} sessionId={route.sid} />;
  }
  return (
    <div>
      <div className={styles.statusChip}>
        <span className={styles.chipDot} />
        LOADING
      </div>
    </div>
  );
}

export function Inspector({
  onAfterCollapse,
}: {



  onAfterCollapse?: () => void;
}) {
  const route = useRouteRef();
  const activeServerIdForRoute = useServersStore((s) => s.activeServerId);
  const serverId = route.serverId ?? activeServerIdForRoute;


  const instanceKey = instanceUiKey(serverId, route.sid);
  const saveInstanceUi = useInstanceUiStore((s) => s.save);
  const setInspectorCollapsed = useUiStore((s) => s.setInspectorCollapsed);
  const storedTab = useInstanceUiStore((s) => s.byKey[instanceKey]?.inspectorTab ?? null);
  const hintTab = useTimelineStore((s) => s.uiHints.inspectorTab);

  const tab = storedTab ?? hintTab;

  const timeline = useTimelineStore((s) =>
    route.sid && serverId ? s.sessions[`${serverId}/${route.sid}`] : undefined,
  );




  const contentRef = useRef<HTMLDivElement>(null);
  const prevKeyRef = useRef<string | null>(null);
  const handleContentScroll = () => {
    const el = contentRef.current;
    if (!el) {
      return;
    }
    saveScrollThrottled(instanceKey, "inspectorScroll", el.scrollTop);
  };
  useLayoutEffect(() => {
    const el = contentRef.current;
    if (!el) {
      return;
    }
    if (prevKeyRef.current !== null && prevKeyRef.current !== instanceKey) {
      flushScroll(prevKeyRef.current, "inspectorScroll");
    }
    prevKeyRef.current = instanceKey;
    const restore = () => {
      el.scrollTop = selectInstanceUi(useInstanceUiStore.getState(), instanceKey).inspectorScroll;
    };
    restore();
    const raf = requestAnimationFrame(restore);
    return () => cancelAnimationFrame(raf);
  }, [instanceKey]);

  useEffect(() => {
    return () => {
      flushScroll(instanceKey, "inspectorScroll");
    };
  }, [instanceKey]);

  return (
    <div className={styles.panel}>
      <div className={styles.tabRow}>
        <div className={styles.tabs} role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "turn"}
            className={`${styles.tab} ${tab === "turn" ? styles.tabActive : ""}`}
            onClick={() => saveInstanceUi(instanceKey, { inspectorTab: "turn" })}
          >
            TURN
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "files"}
            className={`${styles.tab} ${tab === "files" ? styles.tabActive : ""}`}
            onClick={() => saveInstanceUi(instanceKey, { inspectorTab: "files" })}
          >
            FILES
          </button>
        </div>
        <IconButton
          icon="panel-right-close"
          size={14}
          label="Collapse panel"
          onClick={() => {
            setInspectorCollapsed(true);
            onAfterCollapse?.();
          }}
        />
      </div>
      <div className={`${styles.content} overlay-scroll`} ref={contentRef} onScroll={handleContentScroll}>
        {tab === "turn" ? (
          <InspectorBody />
        ) : timeline && serverId && route.sid ? (
          <FilesList timeline={timeline} serverId={serverId} sessionId={route.sid} />
        ) : (
          <div className={styles.filesEmpty} />
        )}
      </div>
    </div>
  );
}
