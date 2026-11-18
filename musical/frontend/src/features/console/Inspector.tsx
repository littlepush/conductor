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

// S2 右栏 inspector（navigation.md「S2 消息区与右侧面板」）：
// TURN / FILES 页签 + » 收起（页签行高 48，与侧栏头 / 会话头线同一水平面）。
// 右栏是跨实例共享的单一 DOM（多实例方案 §4.6）：页签 / 内容滚动外置
// instanceUi store 按当前路由实例分键，切换实例只是换键读写，内容随数据
// 分键零重建；折叠是全局唯一偏好（ui store 持久化，只有手动切换才改变，
// ConsoleShell 的 InspectorSlot 按它决定渲染面板还是窄轨）。
// TURN 页签 = 手风琴（定稿，无计数标题，正序——#1 在顶、最新在底部，与左
// 侧时间线阅读方向一致）：
// - 每行一个 turn：#n + input 前 n 字符单行截断 + 状态标识 + 耗时；
//   收起行 bg-elevated 浮起底 + 圆角 3、序号加粗 text-secondary（Issue #19
//   强化对比定稿，旧版 bg-inset + dim 序号像全收起 / 禁用）；
// - 点击 turn 行 = 选中该 turn（左侧行头高亮）+ 展开该 turn（同时只展开一个；
//   目标处于折叠态时先自动展开再定位）；默认展开最新 turn；
//   展开块 accent-soft 底 + accent 左边线，块内行头 / 详情统一左缘对齐；
// - 点击同时经 locateRequests 一次性通道请求左侧定位——由该实例自己的
//   Timeline 在视口内查询目标元素滚动（turn 顶部对齐 + scroll-margin 8px、
//   job 居中），替代原 document.querySelector 全局查询（多实例常驻挂载下可能
//   命中 display:none 隐藏实例，且 block:"nearest" 落点与目标开头对不上）。
// FILES 页签 = 整个会话的 files 变更汇总（tool_call targets 聚合，不按 turn
// 归属，api.md §13.4 口径不变：根外路径置灰不可点带提示）。
// 空白草稿（S2.4）面板维持 U5 定稿形态。

/** 从 URL 解析当前会话归属（与 Sidebar 同一口径）。 */
function useRouteRef(): { sid: string | null; serverId: string | null } {
  const location = useLocation();
  const match = /^\/session\/([^/]+)$/.exec(location.pathname);
  const serverId = new URLSearchParams(location.search).get("server");
  return { sid: match ? decodeURIComponent(match[1]) : null, serverId };
}

// ---------- TURNS 手风琴 / JOBS / ARTIFACTS / FILES 列表 ----------

/** 右栏 turn 行的状态标识（✓ 完成 / ✗ 失败与被杀 / ✗ 取消（灰）/ ● 在途，配色同 JOBS 状态点口径）。
 *  incomplete（进程被杀 / 服务重启）此前没有专属分支，落进末尾的默认分支渲染成绿点，
 *  和在途的绿点肉眼难分（Issue #136），这里与侧栏会话圆点的配色规则对齐：
 *  异常收尾红、用户取消灰。 */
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

/** turn 的固定耗时（ms）：优先 duration_ms；终态 turn 缺它（进程被杀，baton
 *  无法自报，Issue #136）时按 finished_at - started_at 补算；非终态返回 null
 *  （调用方从 started_at 起实时累加）。 */
function turnFixedDurationMs(turn: TurnTimeline["turn"]): number | null {
  if (turn.duration_ms != null) {
    return turn.duration_ms;
  }
  if (isTerminalStatus(turn.status) && turn.started_at && turn.finished_at) {
    return Math.max(0, new Date(turn.finished_at).getTime() - new Date(turn.started_at).getTime());
  }
  return null;
}

/** 右栏 TURNS 手风琴：每行一个 turn，点击展开该 turn 详情（同时只展开一个）。 */
// mobile TURN/FILES 底部抽屉（M4）复用同一组件，故 export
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
  // 正序展示（走查批 G7 改版，推翻 Issue #19 的倒序定稿）：#1 在顶、最新在底部，
  // 与左侧时间线阅读方向一致；「默认展开最新 turn」语义保留（用户推翻倒序时确认）。
  const display = order.map((turnId, index) => ({ turnId, ordinal: index + 1 }));
  return (
    <div className={styles.turnAccordion}>
      {display.map(({ turnId, ordinal }) => {
        const entry = timeline.turns[turnId];
        const turn = entry.turn;
        const userText = entry.messages.find((message) => message.role === "user")?.text ?? "";
        // 行内容 = input 前 n 字符（prompt_summary 优先，其次 user 消息原文），
        // CSS 单行截断（text-overflow: ellipsis），n 以设计稿单行宽度为准
        const prompt = turn.prompt_summary ?? userText ?? "–";
        const { glyph, tone } = turnGlyph(turn);
        // 耗时：1 分钟内用 "42.1s"（设计稿收起行口径），以上用 mm:ss；终态但缺
        // duration_ms（进程被杀无从上报，Issue #136）按 finished_at - started_at
        // 固定显示，不再对终态 turn 无限实时累加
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
                // 折叠的 turn 滚过去只剩一行行头，先幂等展开再定位
                // （expandTurn 只展开不反转折叠态，区别于左侧行头的 toggleTurn）；
                // 滚动由该实例自己的 Timeline 消费 locateRequests 执行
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

/** mm:ss（右栏 duration 行：02:41）。 */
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
        // 长名省略号截断后全名挂 title 悬停可见（Issue #236，同 fileRow 的 title 口径）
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

// mobile TURN/FILES 底部抽屉（M4）复用同一组件，故 export
export function FilesList({ timeline, serverId, sessionId }: { timeline: SessionTimeline; serverId: string; sessionId: string }) {
  // 会话级汇总：整个 chat session 的 files 变更（不按 turn 归属，同文件多次改动合并）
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
          // 根外行同样可点（Issue #232，api.md §13.4）：以所在目录为浏览根打开，
          // 走 §13.6 workdir 级端点；fileRowOutside 保留弱化色区分根内外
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

// ---------- 会话 TURN 面板 ----------

function SessionTurnPanel({ entry, serverId, sessionId }: { entry: TurnTimeline; serverId: string; sessionId: string }) {
  const turn = entry.turn;
  // 状态芯片着色（设计稿 Status Pill：透明底 + 状态色描边/文字/圆点）：
  // failed/err 红、waiting 橙、running/pending 强调绿、completed 绿、其余 dim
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
  // 与收起行同一口径（Issue #136）：终态缺 duration_ms 时按时间戳补算，
  // 收起行的固定耗时和展开行的 duration 行不再自相矛盾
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

// ---------- 面板主体 ----------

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

  // 时间线 store：会话时间线（右栏 TURN 手风琴 / FILES 页签的数据源）
  const timeline = useTimelineStore((s) =>
    route.sid && serverId ? s.sessions[`${serverId}/${route.sid}`] : undefined,
  );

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
    return found ? found.name : (draft.template ?? null);
  })();

  // ---------- 空白草稿面板（S2.4 定稿形态） ----------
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

  // ---------- 会话面板（时间线 store 数据；未加载时占位） ----------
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
  /** 收起按钮点击后回调（外壳用：抑制悬停浮出计时——点击后指针还停在
      轨内，Chromium 会给静止指针下新挂载的窄轨补发 mouseenter 立即开始
      计时，不抑制的话 0.5s 后刚收起又在原地浮回来，2026-11-05 走查实测） */
  onAfterCollapse?: () => void;
}) {
  const route = useRouteRef();
  const activeServerIdForRoute = useServersStore((s) => s.activeServerId);
  const serverId = route.serverId ?? activeServerIdForRoute;
  // 右栏是跨实例共享的单一 DOM：页签 / 内容滚动按当前路由实例的键读写
  // instanceUi（方案 §4.6），切换实例 = 换键，内容与状态零重建
  const instanceKey = instanceUiKey(serverId, route.sid);
  const saveInstanceUi = useInstanceUiStore((s) => s.save);
  const setInspectorCollapsed = useUiStore((s) => s.setInspectorCollapsed);
  const storedTab = useInstanceUiStore((s) => s.byKey[instanceKey]?.inspectorTab ?? null);
  const hintTab = useTimelineStore((s) => s.uiHints.inspectorTab);
  // 页签三级取值：用户点过的实例记忆优先；没点过回退 uiHints（fixture 种子），缺省 turn
  const tab = storedTab ?? hintTab;
  // FILES 页签 = 会话级 files 汇总，数据源为整条会话时间线（不按 turn 归属）
  const timeline = useTimelineStore((s) =>
    route.sid && serverId ? s.sessions[`${serverId}/${route.sid}`] : undefined,
  );

  // 右栏内容滚动：滚动事件节流存 instanceUi（trailing 200ms）；路由切到别的
  // 实例时冲刷上一键的挂起值再恢复新键的位置（layoutEffect + rAF 各设一次）。
  // 收起成窄轨时组件卸载，冲刷由下方卸载副作用执行；重新展开时按记忆恢复。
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
  // 卸载（右栏收起 / 离开控制台）时把挂起值写入 store，重新展开才能恢复到原位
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
