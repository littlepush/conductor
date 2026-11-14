// HumanRequestRow：代理提问记录行（C/Human Request Row 定稿，!145）。
// 只做呈现、不接收输入（决策 D2：提交应答的唯一入口是 HumanBanner 横幅）。
// 数据来自 human_request 事件登记的记录，turn 结束后仍可回看。构成：手掌图标
// + HUMAN REQUEST · 类型标签 + 请求编号 + 结局标记 + 标题 + 描述 + 选项文字
// + 用户答案（Issue #120：提交成功的应答由 podium 物化为 origin=human 消息，
// 装配层按「本条提问之后、下一条提问之前」的窗口归属到卡片就近回显）。
// 等待中显示警示描边，并附提示文字。
// 结局五态由前端推导（model.humanRequestOutcome）：等待应答 / 已回答 / 已拒绝
// / 已取消 / agent 已自行继续（human_request_closed 事件登记——agent 对提问
// 有内置计时器时到点自动作答并继续，答案没有送达，绝不能显示成已回答）。

import { memo } from "react";

import type { HumanRequestOutcome } from "./model";
import styles from "./HumanRequestRow.module.css";

const OUTCOME_LABEL: Record<HumanRequestOutcome, string> = {
  waiting: "waiting for reply",
  answered: "answered",
  terminated: "declined",
  cancelled: "cancelled",
  closed: "agent continued on its own",
};

interface HumanRequestRowProps {
  requestId: string;
  kind: string;
  title: string;
  description: string;
  options: string[];
  /** 用户已提交的答案全文（origin=human 消息归属；未应答时为空数组） */
  answers: string[];
  outcome: HumanRequestOutcome;
}

function HumanRequestRowInner({
  requestId,
  kind,
  title,
  description,
  options,
  answers,
  outcome,
}: HumanRequestRowProps) {
  const waiting = outcome === "waiting";
  return (
    <div className={`${styles.card} ${waiting ? styles.cardWaiting : ""}`} data-outcome={outcome}>
      <div className={styles.head}>
        <span className={`${styles.icon} ${outcome === "terminated" ? styles.iconErr : ""}`}>✋</span>
        <span className={`${styles.label} ${outcomeClass(styles, outcome)}`}>
          HUMAN REQUEST{kind ? ` · ${kind}` : ""}
        </span>
        <span className={styles.spacer} />
        <span className={styles.requestId}>request_id {requestId}</span>
        <span className={outcomeClass(styles, outcome)}>● {OUTCOME_LABEL[outcome]}</span>
      </div>
      {title && <div className={styles.title}>{title}</div>}
      {description && <div className={styles.description}>{description}</div>}
      {options.length > 0 && (
        <div className={styles.options}>options {options.join(" · ")}</div>
      )}
      {answers.length > 0 && (
        <div className={styles.answers}>
          <div className={styles.answersLabel}>your replies</div>
          {answers.map((answer) => (
            <div key={answer} className={styles.answerLine}>
              {answer}
            </div>
          ))}
        </div>
      )}
      {waiting && <div className={styles.hint}>Submit your reply in the banner above; this card is a record only</div>}
    </div>
  );
}

function outcomeClass(styles: Record<string, string>, outcome: HumanRequestOutcome): string {
  if (outcome === "waiting") {
    return styles.outcomeWaiting;
  }
  if (outcome === "answered") {
    return styles.outcomeOk;
  }
  if (outcome === "terminated") {
    return styles.outcomeErr;
  }
  // cancelled / closed：灰色弱化（没有结果的状态）
  return styles.outcomeDim;
}

export const HumanRequestRow = memo(HumanRequestRowInner);
