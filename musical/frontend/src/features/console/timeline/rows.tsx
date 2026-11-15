// S2 时间线的一等条目行（design-spec §一.3：thinking / tool_call / message /
// formatter / artifact 同级平铺）：ToolCall Row / Thinking Row / Artifact Row /
// Formatter 行 / VERDICT 行。全部 React.memo：流式高频更新只重渲染受影响行。

import { memo, useMemo, useState } from "react";

import { Markdown } from "../../../components/Markdown";
import { ScrollViewport } from "../../../components/ScrollViewport";
import { Tooltip } from "../../../components/Tooltip";
import { Icon } from "../../../components/icons";
import tipStyles from "../../../components/Tooltip.module.css";
import type { Artifact, Job, ToolCall } from "../../../lib/api/types";
import type { ServerEntry } from "../../../lib/api/types";
import { makePathTarget, useFileViewerStore } from "../../../stores/fileViewer";
import { formatDateTimeWithSeconds, formatTokenCount } from "../../../lib/format";
import {
  executionRow,
  extractContentText,
  FILE_ACTIONS,
  isPlausibleFilePath,
  relativizePath,
  toolCommandText,
  toolUsageFor,
} from "./model";
import { coerceDiffText } from "../../file-viewer/diff";
import type { VerdictRender } from "./model";
import { useTimelineStore } from "./store";
import styles from "./rows.module.css";

// ---------- 状态小图标 ----------

export function StatusMark({ status }: { status: string }) {
  if (status === "completed") {
    return (
      <span className={styles.statusOk}>
        <Icon name="check" size={10} />
      </span>
    );
  }
  if (status === "failed" || status === "error") {
    return <span className={styles.statusErr}>✗</span>;
  }
  if (status === "cancelled") {
    return <span className={styles.statusWarn}>■</span>;
  }
  return <span className={statusToneClass(status)}>●</span>;
}

/** 状态文字色调（running accent / waiting warn / failed err / 其余 dim）。 */
export function statusToneClass(status: string): string {
  if (status === "failed" || status === "error") {
    return styles.statusErr;
  }
  if (status === "waiting_human") {
    return styles.statusWarn;
  }
  if (status === "running" || status === "pending") {
    return styles.statusRunning;
  }
  if (status === "completed") {
    return styles.statusOk;
  }
  return "";
}

function formatSeconds(ms: number | null): string | null {
  return ms != null ? `${(ms / 1000).toFixed(1)}s` : null;
}

/** 工具耗时（ended - started）。 */
export function toolDuration(tool: ToolCall): string | null {
  if (!tool.started_at || !tool.ended_at) {
    return null;
  }
  const ms = new Date(tool.ended_at).getTime() - new Date(tool.started_at).getTime();
  return ms >= 0 ? `${(ms / 1000).toFixed(1)}s` : null;
}

// ---------- ToolCall Row ----------

interface ToolCallRowProps {
  server: ServerEntry;
  sessionId: string;
  turnId: string;
  tool: ToolCall;
  /** turn workdir（文件查看入口的根外判定与 chip 展示） */
  workdir: string;
  /** 展开区末尾的说明文字（如 spawn_subagent 的"提供者不提供子代理内部过程"，
      C/Subagent Group Row 定稿的说明行形态） */
  note?: string | null;
}

function truncate(text: string, max = 160): string {
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

/** rawInput / rawOutput → 单行摘要。 */
function summarize(value: unknown): string {
  if (value === null || value === undefined) {
    return "";
  }
  const text = typeof value === "string" ? value : JSON.stringify(value);
  return truncate(text.replace(/\s+/g, " ").trim(), 120);
}

/** edit 类动作的 +/- 行数（与 model.ts fileRows 同口径的局部实现）。 */
function diffStatsLocal(tool: ToolCall): { added: number; removed: number } | null {
  if (tool.action !== "edit_file") {
    return null;
  }
  const text = extractContentText(tool.content);
  if (!text) {
    return null;
  }
  let added = 0;
  let removed = 0;
  for (const line of text.split("\n")) {
    if (line.startsWith("+") && !line.startsWith("+++")) {
      added += 1;
    } else if (line.startsWith("-") && !line.startsWith("---")) {
      removed += 1;
    }
  }
  return added > 0 || removed > 0 ? { added, removed } : null;
}

function ToolCallRowInner({ server, sessionId, turnId, tool, workdir, note = null }: ToolCallRowProps) {
  const hints = useTimelineStore((s) => s.uiHints);
  const [expandedOverride, setExpandedOverride] = useState<boolean | null>(null);
  const [rawOpen, setRawOpen] = useState(false);
  // fixture 种子可指定默认展开；真实态默认收起
  const expanded = expandedOverride ?? hints.expandedTools.includes(tool.tool_call_id);

  // raw（原始入参 / 出参）随事件快照自带（2026-11-03 事件模型定稿：tool_calls
  // 聚合端点已删，展开行直接读快照，不再按 turn 全量拉取）
  const raw = useMemo<{ input: unknown; output: unknown } | null>(() => {
    const value = tool.raw;
    if (value && typeof value === "object") {
      const record = value as { rawInput?: unknown; rawOutput?: unknown };
      return { input: record.rawInput ?? null, output: record.rawOutput ?? null };
    }
    return null;
  }, [tool.raw]);

  // 文件类 tool_call 的标题 = 文件查看抽屉入口（navigation.md「S2 消息区」：
  // 文件路径链接 → 顶层右抽屉）。根外目标同样可点——以所在目录为浏览根打开
  // （Issue #232，api.md §13.4），与 FILES 行同一口径。可点动作 = 读取 + 改动
  // （FILES 行只列改动，读文件从消息链接进——同一抽屉）。
  const openFile = useFileViewerStore((s) => s.open);
  const absoluteTarget =
    Array.isArray(tool.targets) && tool.targets.length > 0 ? String(tool.targets[0]) : null;
  // 历史垃圾 targets 的展示过滤（isPlausibleFilePath）：明显不是路径的
  // targets 不渲染成链接（点了也必然 File not found），行头回退命令摘要
  const viewableAction =
    absoluteTarget !== null &&
    isPlausibleFilePath(absoluteTarget) &&
    (tool.action === "read_file" || FILE_ACTIONS.has(tool.action));
  const fileTarget = viewableAction && absoluteTarget ? relativizePath(absoluteTarget, workdir) : null;
  const diffText = tool.kind === "edit" ? coerceDiffText(extractContentText(tool.content)) : "";
  // 打开目标（Issue #232 统一入口 makePathTarget）：workdir 内 = 会话相对路径；
  // 根外 = 以所在目录为浏览根的无会话取数形态，fileTarget 只管显示口径
  const pathTarget =
    viewableAction && absoluteTarget
      ? makePathTarget(
          absoluteTarget,
          workdir,
          { serverId: server.id, sessionId },
          diffText ? { toolCallId: tool.tool_call_id, text: diffText } : null,
        )
      : null;

  const duration = toolDuration(tool);
  const running = tool.status === "in_progress" || tool.status === "pending";
  const failed = tool.status === "failed";

  // 悬停 1.5s 的行级提示（2026-11-04 用户反馈）：id + started + duration + tokens。
  // 行头本身只放耗时，调用 id 与开始时间没有呈现位置；tooltip 往下弹、多行。
  // tokens = toolUsageFor 配对（该行所属模型响应完成时的上下文累计 + 这一步的
  // 上下文增量）；无 usage 采样 / 早于首个采样时不显示该行。
  // 行内所有原生 title 已删（2026-11-06 用户反馈）：原生 title 和这个 tooltip
  // 同时弹出会叠在一起，悬停信息只留这一个 tooltip，命令 / 路径全文展开看。
  const startedText = tool.started_at ? formatDateTimeWithSeconds(tool.started_at) : null;
  const turnUsage = useTimelineStore(
    (s) => s.sessions[`${server.id}/${sessionId}`]?.turns[turnId]?.usage,
  );
  const usage = toolUsageFor(turnUsage ?? [], tool);
  const costText =
    usage?.cost == null
      ? null
      : usage.cost.currency === "USD"
        ? `$${usage.cost.amount < 0.01 ? usage.cost.amount.toFixed(4) : usage.cost.amount.toFixed(2)}`
        : `${usage.cost.amount} ${usage.cost.currency}`;
  const tipContent = (
    <>
      <div>
        <span className={tipStyles.tipLabel}>id</span>
        {tool.tool_call_id}
      </div>
      <div>
        <span className={tipStyles.tipLabel}>started</span>
        {startedText ?? "–"}
      </div>
      <div>
        <span className={tipStyles.tipLabel}>duration</span>
        {duration ?? (running ? "running…" : "–")}
      </div>
      {usage && (
        <div>
          <span className={tipStyles.tipLabel}>tokens</span>
          {formatTokenCount(usage.used)}
          {usage.stepDelta !== null && usage.stepDelta !== 0
            ? ` · step +${formatTokenCount(usage.stepDelta)}`
            : ""}
          {costText != null ? ` · ${costText}` : ""}
        </div>
      )}
    </>
  );

  const toggle = () => {
    const next = !expanded;
    setExpandedOverride(next);
  };

  const contentText = extractContentText(tool.content);
  const inputSummary = raw ? summarize(raw.input) : "";
  const outputSummary = raw ? summarize(raw.output) : "";
  // Bash 类工具（无可点文件目标时）行头展示命令首行——title 只是 "Bash"
  // 看不出做了什么；命令全文不放原生 title（会和行级 tooltip 叠在一起，
  // 2026-11-06 用户反馈），要看全文展开行头看 input / raw
  const commandText = toolCommandText(tool);
  const nameText = tool.name ?? tool.title ?? "tool";
  const titleText = commandText ? truncate(commandText.split("\n")[0], 140) : (tool.title ?? "");

  // 无 raw 时的按动作推导摘要（raw 到达后以其为准）：
  // write/edit/read 的 input/output 一句话（设计稿 S2 展开形态）
  const target = Array.isArray(tool.targets) && tool.targets.length > 0 ? String(tool.targets[0]) : null;
  const contentLines = contentText ? contentText.split("\n").length : 0;
  const derivedInput =
    !raw && target
      ? tool.action === "write_file"
        ? `{ path, bytes: ${contentText.length} }`
        : `{ path }`
      : null;
  const stats = diffStatsLocal(tool);  const derivedOutput =
    !raw && target
      ? tool.action === "write_file"
        ? `written · ${contentLines} lines`
        : tool.action === "edit_file" && stats
          ? `edited · +${stats.added} -${stats.removed}`
          : tool.action === "read_file"
            ? `${contentLines} lines`
            : null
      : null;

  // 内容代码块预览：前 2 行（定稿图形态），超出补省略号；总长再封 600 字符
  // （超长单行换行展示后会占掉一整卡，截断兜底，2026-11-03 用户反馈）
  const contentLines2 = contentText.split("\n");
  const codePreview = truncate(
    contentLines2.length > 2
      ? `${contentLines2.slice(0, 2).join("\n")} …`
      : contentText,
    600,
  );

  return (
    <div className={styles.card}>
      <Tooltip delayMs={1500} block placement="bottom" multiline content={tipContent}>
        <div className={styles.toolRow} role="button" tabIndex={0} onClick={toggle}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              toggle();
            }
          }}
        >
        <span className={`${styles.toolGlyph} ${running ? styles.toolGlyphRunning : ""} ${failed ? styles.toolGlyphFailed : ""}`}>
          {failed ? "✗" : running ? "●" : <Icon name="check" size={11} />}
        </span>
        <span className={styles.toolName}>{nameText}</span>
        {fileTarget ? (
          <>
            <button
            type="button"
            className={styles.toolFileLink}
            onClick={(event) => {
              event.stopPropagation();
              if (pathTarget) {
                openFile(pathTarget);
              }
            }}
          >
            {/* 部分 provider（zcode）的 title 只给工具名（"Read"）——title 不像
                路径时回退到相对路径，链接必须有明确去向（design-spec §一）。
                根外目标（Issue #232）一律显示绝对路径：相对 workdir 的展示口径
                对它没有意义，点击后抽屉 chip 显示所在目录 */}
            {fileTarget.outsideRoot
              ? fileTarget.display
              : (() => {
                  const base = fileTarget.display.split("/").pop() ?? "";
                  const useful = tool.title && (tool.title.includes("/") || (base !== "" && tool.title.endsWith(base)));
                  return useful ? tool.title : fileTarget.display;
                })()}
          </button>
          {/* 纯占位弹性元素：把耗时/箭头推到行右缘。行头整体点击展开，
              只有上面这段文件路径文字可点开文件，因此路径之外的空白不进链接 */}
          <span className={styles.toolRowSpacer} />
          </>
        ) : (
          // 行内不放原生 title：悬停信息统一走外层 1.5s 的行级 tooltip，
          // 原生 title 会跟它叠在一起（2026-11-06 用户反馈）
          <span className={styles.toolTitle}>
            {/* provider 可能让 name 与 title 完全相同（kimi 的 "Invoke skill X"
                两行逐字一致）：再渲染一遍是纯重复，置空只留名字——flex:1 的空
                占位仍把耗时/箭头推到行右缘 */}
            {titleText === nameText ? "" : titleText}
          </span>
        )}
        {duration && <span className={styles.toolTime}>{duration}</span>}
        <span className={styles.toolChevron}>
          <Icon name={expanded ? "chevron-down" : "chevron-right"} size={11} />
        </span>
        </div>
      </Tooltip>
      {expanded && (
        <div className={styles.toolDetail}>
          {(inputSummary || derivedInput) && (
            <div className={styles.toolIo}>
              <span className={styles.toolIoArrow}>↳ input </span>
              {inputSummary || derivedInput}
            </div>
          )}
          {(outputSummary || derivedOutput) && (
            <div className={styles.toolIo}>
              <span className={styles.toolIoArrow}>↳ output </span>
              {outputSummary || derivedOutput}
            </div>
          )}
          {codePreview && <pre className={styles.toolCode}>{codePreview}</pre>}
          <button type="button" className={styles.toolRawToggle} onClick={() => setRawOpen((v) => !v)}>
            {rawOpen ? "▾ raw" : "▸ raw"}
          </button>
    {rawOpen && (
      <ScrollViewport className={styles.toolRawHost}>
        <pre className={styles.toolRaw}>
          {raw === null ? "loading…" : JSON.stringify(raw, null, 2)}
        </pre>
      </ScrollViewport>
    )}
          {note && <div className={styles.toolNote}>ⓘ {note}</div>}
        </div>
      )}
    </div>
  );
}

export const ToolCallRow = memo(ToolCallRowInner);

// ---------- Thinking Row ----------

interface ThinkingRowProps {
  durationSec: number | null;
  live: boolean;
  open: boolean;
  onToggle: () => void;
}

/** THINKING 行头（不带卡壳）：卡壳归 ThinkingBlock（行 + 正文共用一张卡）。
    行头左侧预留一个工具行 glyph 同宽的空位，THINKING 标签与工具名同列对齐；
    live 圆点放在箭头之前，箭头列不随流式态左右移动（2026-11-04 用户反馈）。 */
function ThinkingRowInner({ durationSec, live, open, onToggle }: ThinkingRowProps) {
  return (
    <div
      className={styles.thinkingRow}
      role="button"
      tabIndex={-1}
      title={open ? "Click to collapse" : "Click to expand"}
      onClick={onToggle}
    >
      <span className={styles.thinkingGlyph} />
      <span className={styles.thinkingLabel}>THINKING</span>
      {durationSec !== null && <span>· {(durationSec).toFixed(1)}s</span>}
      {/* 纯占位弹性元素：把 live 圆点/箭头推到行右缘。原提示文字
          （collapsed · click to expand）已删：thinking 行连排时每行一句
          视觉噪音太大，且工具行没有同款提示；去向由箭头（▸/▾）+ 整行可点
          + 悬停 tooltip 表达（2026-11-05 用户决定） */}
      <span className={styles.thinkingSpacer} />
      {live ? <span>●</span> : null}
      <span className={styles.thinkingChevron}>
        <Icon name={open ? "chevron-down" : "chevron-right"} size={11} />
      </span>
    </div>
  );
}

export const ThinkingRow = memo(ThinkingRowInner);

// ---------- Thinking 块（平级事件：行 + 可折叠正文） ----------

interface ThinkingBlockProps {
  text: string;
  durationSec: number | null;
  live: boolean;
  /** 默认展开的例外入口（测试数据经 uiHints.expandedThinking 固定定稿图中
      展开的演示块）；真实态默认收起——推理正文太长，默认整段展开影响阅读
      （2026-11-03 用户反馈），点行头随时展开 */
  defaultOpen?: boolean;
  /**
   * 跨闭合保留开关状态的稳定键（liveKey 三元组：message_id/role/subagent）。
   * thinking 节点在流式闭合时会换键重建（live<消息id> → m<数据库id>），组件
   * 内 useState 随重建重置——用户在输出过程中点下的展开/收起会丢（2026-11-03
   * 用户反馈：收起后在闭合那一刻自动全部展开）。这里的映射以闭合前后不变的
   * 三元组为键，重建挂载时读回。只登记用户点过的块，内存占用可忽略。
   */
  persistKey?: string;
  /** 正文文件路径链接点击（Issue #232）：引用需稳定（本组件 memo） */
  onFileLink?: (path: string) => void;
}

/** 用户点过的 thinking 开关状态（persistKey → open）。模块级：重建挂载时读回，
    会话重开后同一消息仍沿用用户上次的展开/收起选择。 */
const thinkingOpenOverrides = new Map<string, boolean>();

/** THINKING 行 + 推理正文（斜体）。原在 job 卡内使用，事件流模型下提升为
    平级事件行（thinking 与 tool_call / message 同级）。memo 隔离（2026-11-09
    Issue #86 性能项）：props 全是原始值与稳定引用，流式增量只该重渲染正在
    变化的行——未变化行的 markdown 全量重新解析是最贵的隐藏成本。 */
const ThinkingBlockInner = function ThinkingBlock({ text, durationSec, live, defaultOpen = false, persistKey, onFileLink }: ThinkingBlockProps) {
  const [open, setOpen] = useState(() =>
    persistKey ? (thinkingOpenOverrides.get(persistKey) ?? defaultOpen) : defaultOpen,
  );
  const toggle = () => {
    setOpen((previous) => {
      const next = !previous;
      if (persistKey) {
        thinkingOpenOverrides.set(persistKey, next);
      }
      return next;
    });
  };
  return (
    <div className={styles.thinkingCard}>
      <ThinkingRow durationSec={durationSec} live={live} open={open} onToggle={toggle} />
      {open && (
        <div className={styles.thinkingBody}>
          <Markdown text={text} trailingCursor={live} onFileLink={onFileLink} />
        </div>
      )}
    </div>
  );
};
export const ThinkingBlock = memo(ThinkingBlockInner);

// ---------- Assistant 正文（平级事件：散文不套卡） ----------

/** assistant 正文散文行（design-spec §一.3：正文散文不套卡）。markdown 渲染
    （2026-11-03 用户反馈），流式态带行尾光标。memo 隔离依据同 ThinkingBlock。
    onFileLink：正文文件路径链接点击（Issue #232），引用需稳定。 */
const AssistantProseInner = function AssistantProse({
  text,
  live,
  onFileLink,
}: {
  text: string;
  live: boolean;
  onFileLink?: (path: string) => void;
}) {
  return (
    <div className={styles.assistantProse}>
      <Markdown text={text} trailingCursor={live} onFileLink={onFileLink} />
    </div>
  );
};
export const AssistantProse = memo(AssistantProseInner);

// ---------- Artifact Row ----------

interface ArtifactRowProps {
  artifact: Artifact;
  /** 文件查看抽屉入口上下文（serverId / sessionId / workdir） */
  viewer: { serverId: string; sessionId: string; workdir: string };
  actionIcon?: "eye" | "download";
  note?: string | null;
}

function formatArtifactSize(artifact: Artifact): string | null {
  const size = artifact.content?.length ?? 0;
  if (size <= 0) {
    return null;
  }
  if (size >= 1024) {
    return `${(size / 1024).toFixed(1)} KB`;
  }
  return `${size} B`;
}

function ArtifactRowInner({ artifact, viewer, actionIcon = "eye", note = null }: ArtifactRowProps) {
  const size = formatArtifactSize(artifact);
  const openFile = useFileViewerStore((s) => s.open);

  // 👁 → 文件查看抽屉（artifact 形态，内容已在手不走 fs；navigation.md：弹层演示见 S2.6）
  // ⬇ → 真下载（blob 落盘，文件名 = artifact 名）
  const onAction = () => {
    if (actionIcon === "download") {
      const blob = new Blob([artifact.content ?? ""], { type: "application/octet-stream" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = artifact.name;
      anchor.click();
      URL.revokeObjectURL(url);
      return;
    }
    openFile({
      kind: "artifact",
      serverId: viewer.serverId,
      sessionId: viewer.sessionId,
      name: artifact.name,
      content: artifact.content ?? "",
      workdir: viewer.workdir,
    });
  };

  return (
    <div className={styles.artifactCard}>
      <div className={styles.artifactRow}>
        <span className={styles.artifactIcon}>
          <Icon name="database" size={14} />
        </span>
        <span className={styles.artifactKind}>ARTIFACT</span>
        <span className={styles.artifactName}>{artifact.name}</span>
        <span className={styles.artifactMeta}>· {artifact.update_mode}</span>
        {note ? (
          <span className={styles.artifactNote}>· {note}</span>
        ) : (
          size && <span className={styles.artifactSize}>{size}</span>
        )}
        <button
          type="button"
          className={styles.artifactAction}
          aria-label={actionIcon === "download" ? `Download ${artifact.name}` : `Preview ${artifact.name}`}
          onClick={onAction}
        >
          <Icon name={actionIcon} size={13} />
        </button>
      </div>
    </div>
  );
}
export const ArtifactRow = memo(ArtifactRowInner);

// ---------- Formatter 行 ----------

interface FormatterRowProps {
  job: Job;
  ordinal: number;
  /** 打开输入详情抽屉（格式修复摘要行 View prompt 触发；Timeline 提供） */
  onOpenDrawer?: (job: Job) => void;
}

function FormatterRowInner({ job, ordinal, onOpenDrawer }: FormatterRowProps) {
  const duration = formatSeconds(job.duration_ms);
  const row = executionRow(job);
  return (
    <div className={`${styles.card} ${styles.formatterRow}`}>
      <span className={styles.formatterGlyph}>⌞</span>
      <span>JOB #{ordinal}</span>
      <span className={styles.formatterName}>{job.step_id ?? job.job_id}</span>
      <span className={styles.formatterKind}>· kind=formatter</span>
      {job.provider && <span className={styles.formatterProvider}>· {job.provider}</span>}
      {row?.lines.map((line) => (
        <span key={line.text} className={styles.formatterSummary}>
          {line.text}
        </span>
      ))}
      <span className={`${styles.formatterStatus} ${statusToneClass(job.status)}`}>
        <StatusMark status={job.status} />
        {job.status}
        {duration && <span>· {duration}</span>}
      </span>
      {row?.detailAction && onOpenDrawer && (
        <button
          type="button"
          className={styles.formatterAction}
          onClick={(event) => {
            event.stopPropagation();
            onOpenDrawer(job);
          }}
        >
          {row.detailAction}
        </button>
      )}
    </div>
  );
}

export const FormatterRow = memo(FormatterRowInner);

// ---------- VERDICT 行 ----------

interface VerdictRowProps {
  verdict: VerdictRender;
}

function VerdictRowInner({ verdict }: VerdictRowProps) {
  const label =
    verdict.matched !== null && verdict.rule
      ? `${verdict.rule.when} ⇒ ${verdict.rule.to}`
      : verdict.nextStepId
        ? `⇒ ${verdict.nextStepId}`
        : "no rule matched";
  return (
    <div className={styles.verdictRow}>
      <span className={styles.verdictChip}>VERDICT: {verdict.matched !== null && verdict.rule ? verdict.rule.to : "—"}</span>
      <span className={styles.verdictDetail}>· {label}</span>
    </div>
  );
}

export const VerdictRow = memo(VerdictRowInner);
