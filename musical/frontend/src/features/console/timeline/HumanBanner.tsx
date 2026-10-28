// Human Banner（C-Human_Banner 760×131）：等待人工输入的横幅
//（人工请求 = warn 描边，design-tokens §五）。
// 头部：手掌图标 + 类型 + 请求编号（右侧 dim 注记：request_id · wait_kind）；
// 标题、说明文字、选项按钮。提交闭环（api.md §5 human-input）：
// - agent_question：{choice}（必属于 options），提交后 job 回 running；
// - declared：{text, verdict?}（自由文本 + 可选契约结论），提交后 job completed。

import { memo, useState } from "react";

import { Icon } from "../../../components/icons";
import { submitHumanInput } from "../../../lib/api/turns";
import type { ServerEntry, WaitingRequest } from "../../../lib/api/types";
import styles from "./HumanBanner.module.css";

interface HumanBannerProps {
  server: ServerEntry;
  sessionId: string;
  turnId: string;
  /** 等待中的人工请求原文（agent_question 必有；declared 等待当前服务端
   * 不填该字段——api.md §4.2d/§4.2f 与实现不符，已留档反馈——此时为 null，
   * 横幅退化为纯文本提交壳，不虚构标题与选项） */
  request: WaitingRequest | null;
  /** human_request 事件的 request_id（declared 等待为 null，不渲染该段） */
  requestId: string | null;
  waitKind: string | null;
  /** 正在等待的 job（状态展示用） */
  stepLabel: string | null;
  onSubmitted: () => void;
  onError: (message: string) => void;
}

function HumanBannerInner({
  server,
  sessionId,
  turnId,
  request,
  requestId,
  waitKind,
  stepLabel,
  onSubmitted,
  onError,
}: HumanBannerProps) {
  const [choice, setChoice] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const isQuestion = request !== null && (request.kind === "question" || waitKind === "agent_question");

  const submit = (value: string | null) => {
    if (submitting) {
      return;
    }
    setSubmitting(true);
    // declared（无请求原文）：只送 text；agent_question：choice 必属于 options
    const body = request
      ? isQuestion
        ? { choice: value ?? "" }
        : { text: value ?? text.trim() }
      : { text: value ?? text.trim() };
    submitHumanInput(server, sessionId, turnId, body)
      .then(() => {
        onSubmitted();
      })
      .catch((error: unknown) => {
        onError(error instanceof Error ? error.message : String(error));
      })
      .finally(() => {
        setSubmitting(false);
      });
  };

  return (
    <div className={styles.banner}>
      <div className={styles.head}>
        <span className={styles.kind}>
          <Icon name="hand" size={13} />
          HUMAN REQUEST{request ? ` · ${request.kind}` : ""}
          {stepLabel ? ` · ${stepLabel}` : ""}
        </span>
        <span className={styles.meta}>
          {requestId && <span>request_id {requestId} · </span>}
          {waitKind ? `wait_kind=${waitKind}` : ""}
        </span>
      </div>
      {request?.title && <div className={styles.title}>{request.title}</div>}
      {request?.description && <div className={styles.description}>{request.description}</div>}

      {request && isQuestion ? (
        <div className={styles.options}>
          {request.options.map((option) => (
            <button
              key={option}
              type="button"
              className={`${styles.option} ${choice === option ? styles.optionActive : ""}`}
              disabled={submitting}
              onClick={() => {
                setChoice(option);
                submit(option);
              }}
            >
              {option}
            </button>
          ))}
        </div>
      ) : (
        <div className={styles.textRow}>
          <input
            className={styles.textInput}
            value={text}
            placeholder={request ? "Type the instruction…" : "Type your input…"}
            disabled={submitting}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && text.trim()) {
                submit(null);
              }
            }}
          />
          <button
            type="button"
            className={styles.submit}
            disabled={submitting || !text.trim()}
            onClick={() => submit(null)}
          >
            SUBMIT
          </button>
        </div>
      )}
    </div>
  );
}

export const HumanBanner = memo(HumanBannerInner);
