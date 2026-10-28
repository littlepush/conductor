// JobCard：step job 的一等条目卡（S2 定稿图）：
// - 头部：JOB #n · step_id 芯片（accent 底；失败为 err 底）+ provider · agent +
//   右侧状态（completed ✓ 耗时 / running ● 耗时 / waiting_human ● / failed ✗ 耗时）+ 折叠箭头；
// - 卡身：THINKING 行（可折叠）+ 推理内容（斜体）+ assistant 正文 + 失败错误盒 + VERDICT 行；
// - 描边只表达语义（design-tokens §五）：running accent / waiting_human warn / failed err。

import { memo, useState } from "react";

import { Icon } from "../../../components/icons";
import type { Job } from "../../../lib/api/types";
import type { JobItem } from "./model";
import { StatusMark, ThinkingRow, VerdictRow, statusToneClass } from "./rows";
import { useTimelineStore } from "./store";
import { useElapsed } from "./useElapsed";
import styles from "./JobCard.module.css";

interface JobCardProps {
  item: JobItem;
  now: number;
}

function formatElapsed(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const mm = String(Math.floor(total / 60)).padStart(2, "0");
  const ss = String(total % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

function jobDurationText(job: Job, now: number): string | null {
  if (job.duration_ms != null) {
    return `${(job.duration_ms / 1000).toFixed(1)}s`;
  }
  if (job.started_at) {
    const end = job.finished_at ? new Date(job.finished_at).getTime() : now;
    return formatElapsed(end - new Date(job.started_at).getTime());
  }
  return null;
}

function JobCardInner({ item, now }: JobCardProps) {
  const { job, ordinal, messages, verdicts } = item;
  const hints = useTimelineStore((s) => s.uiHints);
  const [openOverride, setOpenOverride] = useState<boolean | null>(null);
  const [thinkingOverride, setThinkingOverride] = useState<boolean | null>(null);
  // fixture 种子可指定默认值；真实态恒为组件缺省（展开）
  const open = openOverride ?? !hints.collapsedJobs.includes(job.job_id);
  const thinkingOpen = thinkingOverride ?? !hints.collapsedThinking.includes(job.job_id);

  // running / waiting 的耗时会走动：订阅时钟（selector 隔离在卡片级）
  const live = job.status === "running" || job.status === "waiting_human" || job.status === "pending";
  useElapsed(live);

  const tone =
    job.status === "failed" || job.status === "error"
      ? styles.cardFailed
      : job.status === "waiting_human"
        ? styles.cardWaiting
        : job.status === "running" || job.status === "pending"
          ? styles.cardRunning
          : "";
  const chipTone =
    job.status === "failed" || job.status === "error"
      ? styles.chipFailed
      : job.status === "waiting_human"
        ? styles.chipWaiting
        : "";

  const durationText = jobDurationText(job, now);
  const iteration = job.iteration != null && job.iteration > 1 ? ` · i${job.iteration}` : "";

  return (
    <div className={`${styles.card} ${tone}`} data-job-id={job.job_id}>
      <div
        className={styles.head}
        role="button"
        tabIndex={-1}
        onClick={() => setOpenOverride(!open)}
      >
        <span className={`${styles.chip} ${chipTone}`}>
          JOB #{ordinal} · {job.step_id ?? job.job_id}
          {iteration}
        </span>
        <span className={styles.agent}>
          {job.provider}
          {job.agent ? ` · ${job.agent}` : ""}
        </span>
        <span className={`${styles.status} ${statusToneClass(job.status)}`}>
          <StatusMark status={job.status} />
          {job.status}
          {durationText && <span>· {durationText}</span>}
        </span>
        <span className={styles.chevron}>
          <Icon name={open ? "chevron-down" : "chevron-up"} size={12} />
        </span>
      </div>

      {open && (
        <div className={styles.body}>
          {(messages.thinking || messages.assistant.length > 0) && (
            <>
              <ThinkingRow
                durationSec={messages.thinking?.durationSec ?? null}
                live={messages.thinking?.live ?? false}
                open={thinkingOpen}
                onToggle={() => setThinkingOverride(!thinkingOpen)}
              />
              {thinkingOpen && messages.thinking && (
                <div className={styles.thinkingBody}>
                  {messages.thinking.text}
                  {messages.thinking.live && <span className={styles.cursor}>▌</span>}
                </div>
              )}
              {messages.assistant.map((msg, index) => (
                <div key={index} className={styles.assistant}>
                  {msg.text}
                  {msg.live && <span className={styles.cursor}>▌</span>}
                </div>
              ))}
            </>
          )}

          {job.error_message && (
            <div className={styles.errorBox}>
              <div className={styles.errorMessage}>{job.error_message}</div>
              {job.error_code && (
                <div className={styles.errorCode}>
                  error_code: {job.error_code}
                  {job.format_retry_count != null && <span> · format_retry_count {job.format_retry_count}/2 exhausted</span>}
                </div>
              )}
            </div>
          )}

          {verdicts.map((verdict, index) => (
            <VerdictRow key={index} verdict={verdict} />
          ))}
        </div>
      )}
      {!open && (
        /* 收起的卡仍保留 thinking 行与 assistant 正文（S2.2 定稿形态），
           隐藏 thinking 内容 / VERDICT / 错误盒 */
        <div className={styles.body}>
          {(messages.thinking || messages.assistant.length > 0) && (
            <>
              <ThinkingRow
                durationSec={messages.thinking?.durationSec ?? null}
                live={false}
                open={false}
                onToggle={() => {
                  setOpenOverride(true);
                  setThinkingOverride(true);
                }}
              />
              {messages.assistant.map((msg, index) => (
                <div key={index} className={styles.assistant}>
                  {msg.text}
                </div>
              ))}
            </>
          )}
        </div>
      )}
    </div>
  );
}

export const JobCard = memo(JobCardInner);
