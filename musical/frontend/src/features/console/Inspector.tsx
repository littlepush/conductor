import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation } from "react-router";

import { IconButton } from "../../components/IconButton";
import { Icon } from "../../components/icons";
import { listTemplates } from "../../lib/api/templates";
import { useFixture } from "../../lib/fixture";
import { formatTokenCount } from "../../lib/format";
import { queryKeys } from "../../lib/query";
import { DRAFT_KEY_BLANK, EMPTY_DRAFT, useDraftStore } from "../../stores/draft";
import { useFileViewerStore } from "../../stores/fileViewer";
import { useServersStore } from "../../stores/servers";
import { usePanelsStore } from "../../stores/panels";
import type { ConsoleFixture } from "./consoleFixture";
import { fileRows, type TurnTimeline } from "./timeline/model";
import { useTimelineStore } from "./timeline/store";
import styles from "./Inspector.module.css";

// S2 右栏 inspector（navigation.md「S2 消息区与右侧面板」）：
// TURN / FILES 页签 + » 收起。
// TURN 面板（U6 完整数据，来源 = 时间线 store 的最新 turn）：
// - 状态芯片 + 字段（turn_id / template / started / duration · resumed_from）；
// - tokens in/out 条：turn.usage 有 input_tokens / output_tokens 才渲染对应行
//   （api.md §4.2b：agent 未上报时整体 null，前端隐藏该两行）；
// - JOBS · n：#序号 step_id · iN kind 状态耗时，点击定位到时间线对应 job 卡；
// - ARTIFACTS · n：产物行（名 · update_mode · 大小/pending · 👁 行内预览）。
// FILES 页签：turn 内改动文件（tool_call targets），根外路径置灰不可点带提示
//（api.md §13.4）。空白草稿（S2.4）面板维持 U5 定稿形态。

/** 从 URL 解析当前会话归属（与 Sidebar 同一口径）。 */
function useRouteRef(): { sid: string | null; serverId: string | null } {
  const location = useLocation();
  const match = /^\/session\/([^/]+)$/.exec(location.pathname);
  const serverId = new URLSearchParams(location.search).get("server");
  return { sid: match ? decodeURIComponent(match[1]) : null, serverId };
}

function statusTone(status: string | null): "ok" | "warn" | "err" | "dim" {
  if (!status) {
    return "dim";
  }
  if (status === "failed" || status === "error") {
    return "err";
  }
  if (status === "waiting_human") {
    return "warn";
  }
  if (status === "running" || status === "pending") {
    return "ok";
  }
  return "ok";
}

/** mm:ss（右栏 duration 行：02:41）。 */
function formatClock(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const mm = String(Math.floor(total / 60)).padStart(2, "0");
  const ss = String(total % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

/** 定位到时间线里对应的 job 卡（navigation.md：JOBS 列表条目点击定位到对应消息）。 */
function locateJob(jobId: string): void {
  const el = document.querySelector(`[data-job-id="${CSS.escape(jobId)}"]`);
  el?.scrollIntoView({ behavior: "smooth", block: "center" });
}

// ---------- JOBS / ARTIFACTS / FILES 列表 ----------

function JobList({ entry }: { entry: TurnTimeline }) {
  const now = useTimelineStore((s) => s.nowOverride ?? s.clock);
  return (
    <div className={styles.block}>
      <div className={`${styles.blockTitle} text-section-title`}>JOBS · {entry.jobs.length}</div>
      {entry.jobs.map((job, index) => {
        const tone =
          job.status === "failed" || job.status === "error"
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
            onClick={() => locateJob(job.job_id)}
            title="Locate in timeline"
          >
            <span className={styles.jobOrdinal}>#{index + 1}</span>
            <span className={styles.jobName}>
              {job.step_id ?? job.job_id}
              {job.iteration != null && job.iteration > 1 ? ` · i${job.iteration}` : ""}
            </span>
            <span className={styles.jobKind}>{job.kind}</span>
            <span className={`${styles.jobStatus} ${tone}`}>
              {job.status === "completed" ? "✓" : job.status === "failed" || job.status === "error" ? "✗" : "●"}
              {elapsed && <span>{elapsed}</span>}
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
          <div key={artifact.name} className={styles.artifactRowWrap}>
            <div className={styles.artifactRow}>
              <span className={styles.artifactIcon}>
                <Icon name="database" size={11} />
              </span>
              <span className={styles.artifactName}>{artifact.name}</span>
              <span className={styles.artifactMode}>{artifact.update_mode}</span>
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

function FilesList({ entry, serverId, sessionId }: { entry: TurnTimeline; serverId: string; sessionId: string }) {
  const rows = fileRows(entry);
  const openFile = useFileViewerStore((s) => s.open);
  return (
    <div className={styles.block}>
      <div className={`${styles.blockTitle} text-section-title`}>FILES · {rows.length}</div>
      <div className={`${styles.blockNote} text-note`}>files changed this turn (from tool_call targets)</div>
      {rows.map((row, index) =>
        row.outsideRoot ? (
          <div
            key={`${row.path}-${index}`}
            className={`${styles.fileRow} ${styles.fileRowOutside}`}
            title="outside workdir · file viewer unavailable"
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
          </div>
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
                workdir: entry.turn.workdir,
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

// ---------- 会话 TURN 面板 ----------

function SessionTurnPanel({ entry, serverId, sessionId }: { entry: TurnTimeline; serverId: string; sessionId: string }) {
  const turn = entry.turn;
  const tone = statusTone(turn.wait_kind ? "waiting_human" : turn.status);
  const usage = turn.usage;
  const input = usage?.input_tokens;
  const output = usage?.output_tokens;
  const usageMax = Math.max(input ?? 0, output ?? 0, 1);

  return (
    <div>
      <div className={`${styles.sectionTitle} text-section-title`}>TURN</div>
      <div className={styles.statusChip}>
        <span className={`${styles.chipDot} ${styles[`chipDot-${tone}`]}`} />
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
          {turn.started_at ? turn.started_at.slice(0, 19).replace("T", " ") : "–"}
        </span>
      </div>
      <div className={styles.fieldRow}>
        <span className={styles.fieldLabel}>duration</span>
        <span className={styles.fieldValue}>
          {turn.duration_ms != null
            ? `${formatClock(turn.duration_ms)} · resumed_from ${turn.resumed_from ?? "–"}`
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

      <JobList entry={entry} />
      <ArtifactList entry={entry} serverId={serverId} sessionId={sessionId} />
    </div>
  );
}

// ---------- 面板主体 ----------

function InspectorBody() {
  const route = useRouteRef();
  const servers = useServersStore((s) => s.servers);
  const activeServerId = useServersStore((s) => s.activeServerId);
  const draft = useDraftStore((s) => s.drafts[DRAFT_KEY_BLANK]) ?? EMPTY_DRAFT;

  const fx = useFixture<ConsoleFixture>();
  const fixtureInspector = fx.kind === "on" ? (fx.data.inspector ?? null) : null;
  const fixtureTemplates = fx.kind === "on" ? (fx.data.templates ?? null) : null;

  const serverId = route.serverId ?? activeServerId;
  const server = servers.find((item) => item.id === serverId) ?? null;
  const isDraft = route.sid === null;

  // 时间线 store：最新 turn（右栏 TURN / FILES 页签的数据源）
  const timeline = useTimelineStore((s) =>
    route.sid && serverId ? s.sessions[`${serverId}/${route.sid}`] : undefined,
  );
  const latestTurnId = timeline?.order[timeline.order.length - 1] ?? null;
  const latestEntry = latestTurnId ? (timeline?.turns[latestTurnId] ?? null) : null;

  // 草稿模板 chip 值：模板名 + 版本（GET /api/templates，fixture 态用固定数据）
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
    return found ? `${found.name} v${found.version}` : draft.template;
  })();

  // ---------- 空白草稿面板（S2.4 定稿形态） ----------
  if (isDraft) {
    if (fixtureInspector) {
      const usageMax = Math.max(fixtureInspector.usage?.input ?? 0, fixtureInspector.usage?.output ?? 0, 1);
      return (
        <div>
          <div className={`${styles.sectionTitle} text-section-title`}>TURN</div>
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
        <div className={`${styles.sectionTitle} text-section-title`}>TURN</div>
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

  // ---------- 会话面板（时间线 store 数据；未加载时占位） ----------
  if (latestEntry) {
    return (
      <SessionTurnPanel
        entry={latestEntry}
        serverId={serverId ?? ""}
        sessionId={route.sid ?? ""}
      />
    );
  }
  return (
    <div>
      <div className={`${styles.sectionTitle} text-section-title`}>TURN</div>
      <div className={styles.statusChip}>
        <span className={styles.chipDot} />
        LOADING
      </div>
    </div>
  );
}

export function Inspector() {
  const activeServerId = useServersStore((s) => s.activeServerId);
  const collapsedServerId = activeServerId;
  const toggleInspector = usePanelsStore((s) => s.toggleInspector);
  const [tabOverride, setTab] = useState<"turn" | "files" | null>(null);
  const hintTab = useTimelineStore((s) => s.uiHints.inspectorTab);
  const tab = tabOverride ?? hintTab;
  const route = useRouteRef();
  const activeServerIdForRoute = useServersStore((s) => s.activeServerId);
  const serverId = route.serverId ?? activeServerIdForRoute;
  const timeline = useTimelineStore((s) =>
    route.sid && serverId ? s.sessions[`${serverId}/${route.sid}`] : undefined,
  );
  const latestTurnId = timeline?.order[timeline.order.length - 1] ?? null;
  const latestEntry = latestTurnId ? (timeline?.turns[latestTurnId] ?? null) : null;

  return (
    <div className={styles.panel}>
      <div className={styles.tabRow}>
        <div className={styles.tabs} role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "turn"}
            className={`${styles.tab} ${tab === "turn" ? styles.tabActive : ""}`}
            onClick={() => setTab("turn")}
          >
            TURN
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "files"}
            className={`${styles.tab} ${tab === "files" ? styles.tabActive : ""}`}
            onClick={() => setTab("files")}
          >
            FILES
          </button>
        </div>
        <IconButton
          icon="panel-right-close"
          size={14}
          label="Collapse panel"
          onClick={() => collapsedServerId && toggleInspector(collapsedServerId)}
        />
      </div>
      <div className={`${styles.content} overlay-scroll`}>
        {tab === "turn" ? (
          <InspectorBody />
        ) : latestEntry && serverId && route.sid ? (
          <FilesList entry={latestEntry} serverId={serverId} sessionId={route.sid} />
        ) : (
          <div className={styles.filesEmpty} />
        )}
      </div>
    </div>
  );
}
