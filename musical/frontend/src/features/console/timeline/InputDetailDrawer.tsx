// InputDetailDrawer：模板步骤输入详情抽屉（C/Input Detail Drawer 定稿，
// 2026-11-15，模板执行可见性）。只读：打开后按 job 拉取执行记录分页
// （GET …/execution-records），INPUT 页签按记录类型平铺，OVERVIEW 页签
// 画 execution_summary 的类型事实。状态全部由数据推导：
// - agent / formatter：prepared / dispatch_attempted 记录平铺（旧数据走
//   legacy 历史输入视图）；无记录且 job 未到终态 → 输入未就绪；
// - 拉取失败 → Could not load input. + Retry；
// - human：提问预览 + 回答（outcome 驱动）；
// - 内置步骤：输入与结果行；
// - 无记录：Input was not recorded.
// job.execution_revision 变大时增量续读（已打开才读，按 record_index 去重）。

import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";

import { Icon } from "../../../components/icons";
import { listExecutionRecords } from "../../../lib/api/turns";
import type {
  ExecutionRecord,
  ExecutionRecordsPage,
  ExecutionSummary,
  Job,
  ServerEntry,
} from "../../../lib/api/types";
import { drawerTitle } from "./model";
import styles from "./InputDetailDrawer.module.css";

interface DrawerProps {
  job: Job;
  server: ServerEntry;
  sessionId: string;
  turnId: string;
  onClose: () => void;
}

/** 抽屉的记录载入状态（一页缓存 + 游标；revision 刷新往里增量合并）。 */
interface DrawerState {
  phase: "loading" | "ready" | "error";
  items: ExecutionRecord[];
  legacy: ExecutionRecordsPage["legacy"];
  hasMore: boolean;
  nextAfter: number;
  revision: number;
  /** 追加分页失败（首页正常）：提示重试，已加载的记录保留 */
  appendError: boolean;
}

const EMPTY_STATE: DrawerState = {
  phase: "loading",
  items: [],
  legacy: null,
  hasMore: false,
  nextAfter: 0,
  revision: 0,
  appendError: false,
};

/** 从一页结果合并进已有条目（record_index 去重，保持升序——服务端每页
 *  升序、增量续读的起点就是本地最大索引，直接尾部拼接即可）。 */
function mergePage(state: DrawerState, page: ExecutionRecordsPage): DrawerState {
  const seen = new Set(state.items.map((item) => item.record_index));
  const items = [...state.items];
  for (const record of page.items) {
    if (!seen.has(record.record_index)) {
      items.push(record);
      seen.add(record.record_index);
    }
  }
  return {
    phase: "ready",
    items,
    legacy: items.length === 0 && page.legacy ? page.legacy : state.legacy,
    hasMore: page.has_more,
    nextAfter: page.next_after,
    revision: page.revision,
    appendError: false,
  };
}

/** 一条准备记录的 repair 序号（1 起）：它之前（含自身）purpose=format_retry
 *  的 prepared 数；initial prepared 返回 null（无修复序号）。 */
function preparedRepairOrdinal(items: ExecutionRecord[], index: number): number | null {
  let retry = 0;
  let isRetry = false;
  for (let order = 0; order <= index && order < items.length; order += 1) {
    const item = items[order];
    if (item.record_type !== "prompt_prepared") {
      continue;
    }
    isRetry = (item.payload as { purpose?: unknown }).purpose === "format_retry";
    if (isRetry) {
      retry += 1;
    }
  }
  return isRetry ? retry : null;
}

/** 一次发送尝试的标题：按 prepared_record_index 关联到它引用的准备记录——
 *  初次发送显示 `◆ Dispatch attempted`，修复发送显示修复序号与总数。 */
function dispatchTitle(items: ExecutionRecord[], index: number): string {
  const record = items[index];
  const preparedIndex = (record.payload as { prepared_record_index?: unknown }).prepared_record_index;
  const preparedOrder = items.findIndex(
    (item) => item.record_type === "prompt_prepared" && item.record_index === preparedIndex,
  );
  if (preparedOrder < 0) {
    return "◆ Dispatch attempted";
  }
  const ordinal = preparedRepairOrdinal(items, preparedOrder);
  if (ordinal === null) {
    return "◆ Dispatch attempted";
  }
  const total = preparedRepairOrdinal(items, items.length - 1) ?? 0;
  return `◆ Dispatch attempted · repair ${ordinal} of ${total}`;
}

/** INPUT 页签一个记录条目的标题。 */
function recordTitle(items: ExecutionRecord[], index: number): string {
  const record = items[index];
  if (record.record_type === "prompt_prepared") {
    const purpose = (record.payload as { purpose?: unknown }).purpose;
    const ordinal = preparedRepairOrdinal(items, index);
    return purpose === "format_retry" && ordinal !== null ? `Repair ${ordinal}` : "Initial input";
  }
  if (record.record_type === "prompt_dispatch_attempted") {
    return dispatchTitle(items, index);
  }
  if (record.record_type === "human_requested") {
    return "Question";
  }
  if (record.record_type === "human_answered") {
    return "Answer";
  }
  if (record.record_type === "builtin_completed") {
    return "Result";
  }
  return record.record_type;
}

/** 非文本块的展示行：显示块的类型（有名字带上名字），不静默丢弃。 */
function nonTextBlockLine(block: Record<string, unknown>): string {
  const type = typeof block.type === "string" && block.type !== "" ? block.type : "unknown";
  const name = typeof block.name === "string" && block.name !== "" ? ` · ${block.name}` : "";
  return `[block · ${type}${name}]`;
}

/** 人工请求记录的选项与输入快照行（declared 绑定哪些输入 / 可选项）。 */
function humanRequestedLines(payload: Record<string, unknown>): string[] {
  const lines: string[] = [];
  const options = payload.options;
  if (Array.isArray(options) && options.length > 0) {
    lines.push(`options: ${options.filter((o) => typeof o === "string").join(" / ")}`);
  }
  const inputs = payload.inputs;
  if (Array.isArray(inputs) && inputs.length > 0) {
    for (const input of inputs) {
      if (input && typeof input === "object") {
        const record = input as Record<string, unknown>;
        const name = typeof record.name === "string" ? record.name : "input";
        const promptTitle = typeof record.prompt_title === "string" ? record.prompt_title : null;
        const label = promptTitle === null ? name : `${promptTitle} · source: ${name}`;
        const state = typeof record.present === "boolean" ? (record.present ? "present" : "missing") : "";
        lines.push(`input · ${label}${state ? ` · ${state}` : ""}`);
      }
    }
  }
  return lines;
}

/** 内置步骤记录的输入与输出行（实际计算参数与结果）。 */
function builtinLines(payload: Record<string, unknown>): string[] {
  const lines: string[] = [];
  const inputs = payload.inputs;
  if (Array.isArray(inputs)) {
    for (const input of inputs) {
      if (input && typeof input === "object") {
        for (const [key, value] of Object.entries(input as Record<string, unknown>)) {
          lines.push(`input · ${key}: ${String(value)}`);
        }
      }
    }
  }
  const output = payload.output;
  if (output && typeof output === "object") {
    for (const [key, value] of Object.entries(output as Record<string, unknown>)) {
      // 对象值 JSON 序列化（列表条目是对象，String 会变成 [object Object]）
      const text = value && typeof value === "object" ? JSON.stringify(value) : String(value);
      lines.push(`${key}: ${text}`);
    }
  } else if (output !== null && output !== undefined) {
    lines.push(String(output));
  }
  return lines;
}

/** 记录条目的正文行：blocks 按原文渲染（不 trim，非文本块给类型占位行），
 *  human 带选项与输入快照，内置步骤带输入与输出。返回 null = 无正文。 */
function recordBodyLines(record: ExecutionRecord): string[] | null {
  const payload = record.payload as {
    blocks?: unknown;
    text?: unknown;
    title?: unknown;
    options?: unknown;
    inputs?: unknown;
    output?: unknown;
    value?: unknown;
  };
  if (record.record_type === "human_requested") {
    const lines: string[] = [];
    if (typeof payload.title === "string" && payload.title !== "") {
      lines.push(payload.title);
    }
    lines.push(...humanRequestedLines(payload));
    return lines.length > 0 ? lines : null;
  }
  if (record.record_type === "builtin_completed") {
    const lines = builtinLines(payload);
    return lines.length > 0 ? lines : null;
  }
  if (Array.isArray(payload.blocks)) {
    // 按原始块序列渲染：文本块原样保留（首尾空白是实际发送内容的一部分，
    // 空文本块也不剔除）；非文本块给类型占位行
    const lines: string[] = [];
    let sawBlock = false;
    for (const block of payload.blocks) {
      sawBlock = true;
      if (block && typeof block === "object") {
        const record = block as Record<string, unknown>;
        if (record.type === "text" && typeof record.text === "string") {
          lines.push(record.text);
        } else {
          lines.push(nonTextBlockLine(record));
        }
      }
    }
    return sawBlock ? lines : null;
  }
  if (typeof payload.text === "string" && payload.text !== "") {
    return [payload.text];
  }
  if (payload.value != null && typeof payload.value !== "object") {
    return [String(payload.value)];
  }
  return null;
}

function InputDetailDrawerInner({ job, server, sessionId, turnId, onClose }: DrawerProps) {
  const [tab, setTab] = useState<"input" | "overview">("input");
  const [state, setState] = useState<DrawerState>(EMPTY_STATE);
  // state 的引用镜像：revision 刷新的异步续读要读「当前」状态决定从哪续
  // （不读闭包旧值）；镜像在每次状态落定后更新。
  const stateRef = useRef(state);
  useEffect(() => {
    stateRef.current = state;
  }, [state]);

  // 同一时刻至多一个分页请求在飞：并发触发（revision 连续跳变）时把游标
  // 排队，当前请求收尾后续读，不丢任何一页
  const inflightRef = useRef(false);
  const queuedAfterRef = useRef<number | null>(null);
  const fetchPageRef = useRef<(after: number, mode: "replace" | "append") => Promise<void>>(undefined);

  // 单次分页拉取：状态更新全部在 await 之后的续体里（不在 effect 体内
  // 同步 setState）。mode = replace 整页替换（首次打开 / Retry）；append
  // 按 record_index 去重增量合并（翻页 / revision 续读）。append 失败
  // 不清已加载内容，只置 appendError 提示重试。
  const fetchPage = useCallback(
    async (after: number, mode: "replace" | "append") => {
      if (inflightRef.current) {
        queuedAfterRef.current = after;
        return;
      }
      inflightRef.current = true;
      // 先让出一步微任务：状态更新只发生在 await 之后的续体里（effect 体内
      // 不做同步 setState，见 react-hooks/set-state-in-effect）
      await Promise.resolve();
      try {
        const page = await listExecutionRecords(server, sessionId, turnId, job.job_id, after);
        setState((current) =>
          mode === "replace"
            ? mergePage({ ...EMPTY_STATE, phase: "ready" }, page)
            : mergePage(current, page),
        );
      } catch {
        setState((current) =>
          mode === "replace" ? { ...current, phase: "error" } : { ...current, appendError: true },
        );
      } finally {
        inflightRef.current = false;
        const queued = queuedAfterRef.current;
        queuedAfterRef.current = null;
        if (queued !== null) {
          void fetchPageRef.current?.(queued, "append");
        }
      }
    },
    [server, sessionId, turnId, job.job_id],
  );

  useEffect(() => {
    fetchPageRef.current = fetchPage;
  }, [fetchPage]);

  // 首次打开：整页重拉（初始状态即 loading，不需要在 effect 里再置）
  useEffect(() => {
    void (async () => {
      await fetchPage(0, "replace");
    })();
  }, [fetchPage]);

  // job.execution_revision 变大（job 帧到达）：已打开的抽屉增量续读——
  // 还有未读页就翻下一页；已经追平就按本地最大索引增量取新记录（去重合并）。
  // 依赖里带上 phase / revision / hasMore：首页仍在拉取时到达的新修订号，
  // 会在首页落定后的重跑里接上（此前的实现会在 loading 时退出且不再触发）。
  //
  // execution_revision 恒为 0 的 job（旧服务端 / 历史作业没有记录）：靠
  // job 对象本身的变化（状态更新、重连恢复的 jobs 重读）重读 after=0，
  // 刷新状态驱动的抽屉内容；无新记录时重读只是幂等刷新。
  // 首页仍在拉取时 job 更新：挂起一次重读（挂起标记），首页落定后消费——
  // 否则 effect 先记下 job 变化又因 loading 退出，落定后不再触发。
  const revision = job.execution_revision ?? 0;
  const lastJobRef = useRef(job);
  const pendingZeroRefreshRef = useRef(false);
  useEffect(() => {
    void (async () => {
      const current = stateRef.current;
      const jobChanged = lastJobRef.current !== job;
      lastJobRef.current = job;
      if (current.phase !== "ready") {
        if (jobChanged && revision === 0) {
          pendingZeroRefreshRef.current = true;
        }
        return;
      }
      if (revision > current.revision) {
        pendingZeroRefreshRef.current = false;
        if (current.hasMore) {
          await fetchPage(current.nextAfter, "append");
          return;
        }
        const last = current.items[current.items.length - 1];
        await fetchPage(last ? last.record_index : 0, "append");
        return;
      }
      // 修订号不变且 job 对象更新（状态翻转 / 重连恢复 / 首页拉取期间
      // 挂起的更新）：无记录的 job 重读一次首页刷新内容
      const needsRefresh =
        (jobChanged || pendingZeroRefreshRef.current) && current.revision === 0;
      pendingZeroRefreshRef.current = false;
      if (needsRefresh) {
        await fetchPage(0, "replace");
      }
    })();
  }, [fetchPage, revision, job, state.phase, state.revision, state.hasMore]);

  // 焦点管理（可访问性）：打开时把焦点移进抽屉（关闭按钮），关闭 / 卸载时
  // 还给打开前聚焦的元素；Esc 关闭。监听器随卸载清理。
  const closeButtonRef = useRef<HTMLButtonElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  useEffect(() => {
    previousFocusRef.current = document.activeElement as HTMLElement | null;
    closeButtonRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      previousFocusRef.current?.focus();
    };
  }, [onClose]);

  const summary = job.execution_summary ?? null;
  const title = drawerTitle(job);

  // 渲染到 document.body：抽屉挂在时间线子树里会被上级的层叠上下文困住
  // （文件查看器等后绘制的面板盖在抽屉上面），门户逃出所有祖先层叠上下文。
  return createPortal(
    <div
      className={styles.overlay}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className={styles.drawer} role="dialog" aria-label={`Input detail · ${title}`}>
        <div className={styles.header}>
          <span className={styles.title}>{title}</span>
          <button
            type="button"
            ref={closeButtonRef}
            className={styles.close}
            aria-label="Close"
            onClick={onClose}
          >
            <Icon name="x" size={12} />
          </button>
        </div>
        <div className={styles.tabs}>
          <button
            type="button"
            className={`${styles.tab} ${tab === "overview" ? styles.tabActive : ""}`}
            onClick={() => setTab("overview")}
          >
            OVERVIEW
          </button>
          <button
            type="button"
            className={`${styles.tab} ${tab === "input" ? styles.tabActive : ""}`}
            onClick={() => setTab("input")}
          >
            INPUT
          </button>
        </div>
        <div className={`${styles.body} overlay-scroll`}>
          {tab === "overview" ? (
            <OverviewTab summary={summary} availability={job.input_availability ?? null} />
          ) : (
            <InputTab
              job={job}
              summary={summary}
              state={state}
              onRetry={() => {
                setState((current) => ({ ...current, phase: "loading" }));
                void fetchPage(0, "replace");
              }}
              onLoadMore={() => void fetchPage(state.nextAfter, "append")}
            />
          )}
        </div>
      </div>
    </div>,
    document.body,
  );
}

/** OVERVIEW 页签：execution_summary 的类型事实（无摘要时退可用性一句话）。 */
function OverviewTab({
  summary,
  availability,
}: {
  summary: ExecutionSummary | null;
  availability: string | null;
}) {
  if (!summary) {
    return (
      <div className={styles.sectionBody}>
        <p className={styles.dimLine}>
          Execution summary unavailable · availability {availability ?? "unavailable"}.
        </p>
      </div>
    );
  }
  return (
    <div className={styles.sectionBody}>
      <p className={styles.dimLine}>
        Type: {summary.type} · availability: {summary.availability}
      </p>
      {summary.type === "agent" || summary.type === "formatter" ? (
        <>
          <p className={styles.primaryLine}>Prompt state: {summary.prompt_state}</p>
          {summary.repair_count != null && <p className={styles.dimLine}>Repairs: {summary.repair_count}</p>}
          {summary.input_count != null && (
            <p className={styles.dimLine}>Inputs present: {summary.input_count}</p>
          )}
        </>
      ) : null}
      {summary.type === "human" ? (
        <>
          {summary.request_preview && <p className={styles.primaryLine}>{summary.request_preview}</p>}
          {summary.answer_preview && <p className={styles.primaryLine}>{summary.answer_preview}</p>}
          {summary.outcome && <p className={styles.dimLine}>Outcome: {summary.outcome}</p>}
        </>
      ) : null}
      {summary.type === "loop_count_detector" ? (
        <p className={styles.primaryLine}>
          {summary.watch ?? "—"}: {summary.count ?? "?"} / {summary.limit ?? "?"} ·{" "}
          {summary.reached ? "reached" : "watching"}
        </p>
      ) : null}
      {summary.type === "for_each" ? (
        <p className={styles.primaryLine}>
          {summary.source_name ?? "items"}: {summary.index ?? "?"} / {summary.total ?? "?"}
          {summary.has_item != null ? (summary.has_item ? " · has item" : " · no item") : ""}
        </p>
      ) : null}
    </div>
  );
}

/** 该 job 是否还在等输入（未就绪态的判据：job 未到终态——等待中的步骤
 *  尚未装配 prompt，记录区显示未就绪而不是空记录）。 */
function waitingForInput(job: Job): boolean {
  return job.status !== "completed" && job.status !== "failed" && job.status !== "cancelled";
}

/** INPUT 页签：记录平铺 + 空态 + 失败态 + 分页。 */
function InputTab({
  job,
  summary,
  state,
  onRetry,
  onLoadMore,
}: {
  job: Job;
  summary: ExecutionSummary | null;
  state: DrawerState;
  onRetry: () => void;
  onLoadMore: () => void;
}) {
  if (state.phase === "loading") {
    return (
      <div className={styles.sectionBody}>
        <p className={styles.dimLine}>Loading input…</p>
      </div>
    );
  }
  if (state.phase === "error") {
    return (
      <div className={styles.sectionBody}>
        <p className={styles.dimLine}>Could not load input.</p>
        <button type="button" className={styles.action} onClick={onRetry}>
          Retry
        </button>
      </div>
    );
  }
  if (state.items.length === 0) {
    if (state.legacy) {
      return <LegacyView legacy={state.legacy} />;
    }
    // human / 内置步骤的摘要即数据本体（无记录可平铺时直接画摘要内容，
    // 与定稿图一致：human 问答与内置结果不依赖记录存在）
    if (summary && (summary.type === "human" || summary.type === "loop_count_detector" || summary.type === "for_each")) {
      return (
        <div className={styles.sectionBody}>
          {summary.type === "human" && summary.request_preview && (
            <p className={styles.primaryLine}>{summary.request_preview}</p>
          )}
          {summary.type === "human" && summary.answer_preview && (
            <p className={styles.primaryLine}>{summary.answer_preview}</p>
          )}
          {summary.type === "human" && summary.outcome && (
            <p className={styles.dimLine}>Outcome: {summary.outcome}</p>
          )}
          {summary.type === "loop_count_detector" && (
            <p className={styles.primaryLine}>
              {summary.watch ?? "—"}: {summary.count ?? "?"} / {summary.limit ?? "?"} ·{" "}
              {summary.reached ? "reached" : "watching"}
            </p>
          )}
          {summary.type === "for_each" && (
            <p className={styles.primaryLine}>
              {summary.source_name ?? "items"}: {summary.index ?? "?"} / {summary.total ?? "?"}
              {summary.has_item != null ? (summary.has_item ? " · has item" : " · no item") : ""}
            </p>
          )}
        </div>
      );
    }
    if (waitingForInput(job)) {
      return (
        <div className={styles.sectionBody}>
          <p className={styles.dimLine}>Input is not ready.</p>
          <p className={styles.dimLine}>The prompt appears here once the step dispatches.</p>
        </div>
      );
    }
    const availability = job.input_availability ?? "unavailable";
    return (
      <div className={styles.sectionBody}>
        <p className={styles.dimLine}>
          {availability === "unavailable" ? "Input was not recorded." : `Input unavailable (${availability}).`}
        </p>
      </div>
    );
  }
  return (
    <div className={styles.sectionBody}>
      {state.items.map((record, index) => {
        const title = recordTitle(state.items, index);
        const bodyLines = recordBodyLines(record);
        const accent = record.record_type === "prompt_dispatch_attempted";
        return (
          <div key={record.record_index} className={styles.record}>
            <p className={accent ? styles.accentLine : styles.primaryLine}>{title}</p>
            {bodyLines && (
              <pre className={styles.blocks}>{bodyLines.join("\n")}</pre>
            )}
          </div>
        );
      })}
      {state.appendError ? (
        <>
          <p className={styles.dimLine}>Could not load the next page.</p>
          <button type="button" className={styles.action} onClick={onLoadMore}>
            Retry
          </button>
        </>
      ) : (
        state.hasMore && (
          <button type="button" className={styles.action} onClick={onLoadMore}>
            Load more
          </button>
        )
      )}
    </div>
  );
}

/** legacy 历史输入视图（旧数据：初次 prompt + hint 纠正）。 */
function LegacyView({ legacy }: { legacy: NonNullable<ExecutionRecordsPage["legacy"]> }) {
  const initialText = useMemo(() => {
    const blocks = legacy.initial_prompt?.blocks;
    if (!Array.isArray(blocks)) {
      return null;
    }
    return blocks
      .map((block) =>
        block && typeof block === "object" && typeof (block as { text?: unknown }).text === "string"
          ? (block as { text: string }).text
          : "",
      )
      .join("\n")
      .trim();
  }, [legacy.initial_prompt]);
  return (
    <div className={styles.sectionBody}>
      <p className={styles.accentLine}>◆ Historical input · corrections carry their text only</p>
      {initialText ? (
        <>
          <p className={styles.primaryLine}>Initial input</p>
          <pre className={styles.blocks}>{initialText}</pre>
        </>
      ) : legacy.initial_prompt_unavailable_reason ? (
        <p className={styles.dimLine}>Initial input unavailable: {legacy.initial_prompt_unavailable_reason}</p>
      ) : null}
      {legacy.corrections.length > 0 && (
        <>
          <p className={styles.primaryLine}>Corrections</p>
          {legacy.corrections.map((correction) => (
            <pre key={correction.ordinal} className={styles.blocks}>
              {correction.ordinal} · {correction.text}
            </pre>
          ))}
        </>
      )}
    </div>
  );
}

export const InputDetailDrawer = memo(InputDetailDrawerInner);
