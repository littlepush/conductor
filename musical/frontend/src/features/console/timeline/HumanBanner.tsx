// Human Banner（C-Human_Banner 760×131）：等待人工输入的横幅
//（人工请求 = warn 描边，design-tokens §五）。
// 头部：手掌图标 + 类型 + 请求编号（右侧 dim 注记：request_id · wait_kind）；
// 标题、说明文字、选项按钮（选项带说明时两行呈现，Issue #102）。提交闭环
//（api.md §5 human-input）：
// - agent_question 单问题：{choice, text?}（choice 必属于 options；text 为
//   选填补充说明，输入框有内容时点选项一并带上）或自由回答 {text}（不选
//   选项直接发送，Issue #69；仅提问类——送达方式由 baton 分流，前端不感知），
//   提交后 job 回 running；
// - agent_question 多问题（questions ≥ 2）：{answers}（每问一个 {choice, text}
//   对象——选项（multiSelect 问题可多选，提交数组）+ 该问自由输入，两者
//   至少给一项，Issue #102；单选 choice 形态会被服务端 400——zcode 对多问题
//   请求不认裸 answer，2026-11-05）；
// - DECLINE：{decline: true}——语义是"用户拒绝做选择，请用推荐答案继续"
//   （Issue #102：baton 合成固定文本应答，不是取消提问），不携带其他字段；
// - INTERRUPT：提问本身跑偏了——终止当前 turn（等价输入区 STOP，同一
//   cancel 端点），等用户进一步输入。
// - declared + marker 契约：{text, verdict}（意见全文 + 结论选项，两者必填），
//   提交后 job completed；declared 无契约：{text} 纯自由文本。
// 提交成功统一弹复制轻提示（answer sent）——横幅收起依赖 podium 的 job 帧
// 广播（api/turns.py 应答落库后 publish），toast 兜住空窗观感。
// 回车提交带 IME 组合期判定（Issue #108）：选词确认的回车只上屏候选词，
// 组合结束后才是提交回车（口径与主输入区 ComposerInput 一致，#103/#104）。
// declared 等待的 waiting_request 由服务端从步骤 config 与 marker 枚举合成
//（api.md §4.2d；podium U9 缺陷归位后 kind = "verdict" / "input"）。

import { memo, useRef, useState } from "react";

import { Icon } from "../../../components/icons";
import { showToast } from "../../../components/toastStore";
import { cancelTurn, submitHumanInput } from "../../../lib/api/turns";
import type { HumanAnswer } from "../../../lib/api/turns";
import type {
  RequestQuestion,
  ServerEntry,
  WaitingRequest,
} from "../../../lib/api/types";
import styles from "./HumanBanner.module.css";

interface HumanBannerProps {
  server: ServerEntry;
  sessionId: string;
  turnId: string;
  /** 等待中的人工请求原文（agent_question 为问题原文；declared 为步骤
   * config 摘要 + marker 枚举选项；老服务端可能不填该字段，此时为 null，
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

/** 选项说明的取用：按 label 对位（optionDetails 只含有说明的选项）。 */
function detailOf(question: RequestQuestion | undefined, label: string): string {
  return question?.optionDetails?.find((detail) => detail.label === label)?.description ?? "";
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
  // IME 组合状态（Issue #108）：随 compositionstart/end 维护。选词确认的回车
  // 不能当成提交回车——组合期的 Enter 只上屏候选词，提交判定见 handleEnterKey
  const composing = useRef(false);
  // 多问题形态的逐问答案：choices 每问是选中的选项集合（multiSelect 可多项），
  // texts 每问是自由输入（Issue #102：每问都可主动输入）。按问题清单内容
  // 键控——组件实例被复用而 questions 变化时（新请求顶掉旧等待），逐问状态
  // 整体重置，不与新一轮错位（useState 初始化式不会跟着 props 重跑）
  const questions = request?.questions ?? [];
  const questionsKey = questions.map((question) => question.question).join("\u0000");
  const [multiState, setMultiState] = useState<{
    key: string;
    choices: string[][];
    texts: string[];
  }>({ key: "", choices: [], texts: [] });
  const multi =
    multiState.key === questionsKey
      ? multiState
      : { key: questionsKey, choices: questions.map(() => [] as string[]), texts: questions.map(() => "") };
  const multiChoices = multi.choices;
  const multiTexts = multi.texts;

  const isQuestion =
    request !== null &&
    (request.kind === "question" || waitKind === "agent_question");
  // declared + marker 契约：options = 结论枚举，渲染选项 + 意见输入
  const isVerdict =
    request !== null && !isQuestion && request.options.length > 0;
  // 多问题（questions 带 2 问及以上）：分组渲染、逐问应答；单问保持既有形态
  const isMulti = isQuestion && questions.length > 1;
  // 每问是否已作答（选项或自由输入至少一项，服务端逐问校验同样把关）
  const questionAnswered = (index: number) =>
    multiChoices[index].length > 0 || multiTexts[index].trim().length > 0;

  const submitMulti = () => {
    if (
      submitting ||
      multiChoices.length !== questions.length ||
      questions.some((_, index) => !questionAnswered(index))
    ) {
      return;
    }
    setSubmitting(true);
    // 逐问 {choice, text}（Issue #102）：选项作答给 choice（multiSelect 为
    // 数组），纯输入给 text；两者都有时一并带上
    const answers: HumanAnswer[] = questions.map((question, index) => {
      const answer: HumanAnswer = {};
      const selected = multiChoices[index];
      if (selected.length > 0) {
        answer.choice = question.multiSelect ? selected : selected[0];
      }
      const trimmed = multiTexts[index].trim();
      if (trimmed) {
        answer.text = trimmed;
      }
      return answer;
    });
    submitHumanInput(server, sessionId, turnId, { answers })
      .then(() => {
        showToast("answer sent");
        onSubmitted();
      })
      .catch((error: unknown) => {
        onError(error instanceof Error ? error.message : String(error));
      })
      .finally(() => {
        setSubmitting(false);
      });
  };

  const submit = (verdict: string | null) => {
    if (submitting) {
      return;
    }
    const trimmed = text.trim();
    if (isVerdict && (!trimmed || !verdict)) {
      return; // 契约步骤：意见全文与结论选项都必填（服务端同样 400 兜底）
    }
    setSubmitting(true);
    // agent 提问：choice 必填（必属 options），text 为选填补充说明（api.md §4.2f）
    const body = isQuestion
      ? { choice: verdict ?? "", ...(trimmed ? { text: trimmed } : {}) }
      : { text: trimmed, ...(verdict ? { verdict } : {}) };
    submitHumanInput(server, sessionId, turnId, body)
      .then(() => {
        // 成功反馈（2026-11-04 用户反馈：提交后成败不明）——横幅随后随 job
        // 帧收起，toast 兜住「点了但没动静」的空窗
        showToast("answer sent");
        onSubmitted();
      })
      .catch((error: unknown) => {
        onError(error instanceof Error ? error.message : String(error));
      })
      .finally(() => {
        setSubmitting(false);
      });
  };

  // 自由回答（Issue #69）：不选选项、只交文字——{text} 原样提交，送达方式
  // （直达应答或拒绝后接续）由服务端与 baton 决定，前端不感知 provider 差异。
  // 仅提问类请求提供（授权类的应答必须是选项，服务端同样 400）。
  const submitFreeText = () => {
    if (submitting || !text.trim()) {
      return;
    }
    setSubmitting(true);
    submitHumanInput(server, sessionId, turnId, { text: text.trim() })
      .then(() => {
        showToast("answer sent");
        onSubmitted();
      })
      .catch((error: unknown) => {
        onError(error instanceof Error ? error.message : String(error));
      })
      .finally(() => {
        setSubmitting(false);
      });
  };

  // 拒绝做选择（Issue #102 语义：请用推荐答案继续，baton 合成固定文本应答）。
  // 不携带任何文本——输入框里的备注是给选项答案的补充，随拒绝一并作废
  //（服务端对 text+decline 是 400）。
  const submitDecline = () => {
    if (submitting) {
      return;
    }
    setSubmitting(true);
    submitHumanInput(server, sessionId, turnId, { decline: true })
      .then(() => {
        showToast("request declined");
        onSubmitted();
      })
      .catch((error: unknown) => {
        onError(error instanceof Error ? error.message : String(error));
      })
      .finally(() => {
        setSubmitting(false);
      });
  };

  // 提问跑偏了：终止当前 turn（等价输入区 STOP，同一 cancel 端点与取消升级
  // 流程），等用户进一步输入。
  const submitInterrupt = () => {
    if (submitting) {
      return;
    }
    setSubmitting(true);
    cancelTurn(server, sessionId, turnId)
      .then(() => {
        showToast("turn cancelled");
        onSubmitted();
      })
      .catch((error: unknown) => {
        onError(error instanceof Error ? error.message : String(error));
      })
      .finally(() => {
        setSubmitting(false);
      });
  };

  // 多问题形态里点选项：multiSelect 切换选中，单选替换（Issue #102）
  const toggleChoice = (index: number, option: string, allowMulti: boolean) => {
    setMultiState((current) => {
      const base =
        current.key === questionsKey
          ? current
          : { key: questionsKey, choices: questions.map(() => [] as string[]), texts: questions.map(() => "") };
      const choices = [...base.choices];
      const selected = choices[index];
      if (allowMulti) {
        choices[index] = selected.includes(option)
          ? selected.filter((item) => item !== option)
          : [...selected, option];
      } else {
        choices[index] = selected.includes(option) ? [] : [option];
      }
      return { ...base, choices };
    });
  };

  const setQuestionText = (index: number, value: string) => {
    setMultiState((current) => {
      const base =
        current.key === questionsKey
          ? current
          : { key: questionsKey, choices: questions.map(() => [] as string[]), texts: questions.map(() => "") };
      const texts = [...base.texts];
      texts[index] = value;
      return { ...base, texts };
    });
  };

  // 回车提交的统一入口（Issue #108）：组合期判定与主输入区 ComposerInput 同
  // 口径（#103 / #104 的结论）——组件内随 compositionstart/end 维护的组合状态
  // 引用 + 事件自带 isComposing 两个信号，刻意不看 keyCode 229（它只表示该按
  // 键曾被输入法处理，不表示组合仍在进行：系统拼音 ⇧ 切中英、Safari 的提交键
  // 都会出现"组合实际已结束但带着 229"的形态）。组合仍在进行时回车只上屏
  // 候选词，不提交。Enter 判定用 key / code / keyCode 三路补充（macOS Chrome
  // 组合期 keydown 的 key 可能报 "Process"）。
  const handleEnterKey = (
    event: React.KeyboardEvent<HTMLInputElement>,
    run: () => void,
  ) => {
    const inComposition = composing.current || event.nativeEvent.isComposing;
    const isEnterKey =
      event.key === "Enter" || event.code === "Enter" || event.keyCode === 13;
    if (!isEnterKey || inComposition) {
      return;
    }
    run();
  };

  const compositionHandlers = {
    onCompositionStart: () => {
      composing.current = true;
    },
    onCompositionEnd: () => {
      composing.current = false;
    },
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
      {/* 声明等待的输入快照：进入等待时读到的 key 与值（如待确认的审查意见），
          人工不用翻消息流就能看到要确认的内容 */}
      {request?.inputs?.map((input) => (
        <div key={input.name} className={styles.inputBlock}>
          <div className={styles.inputName}>{input.name}</div>
          <div className={styles.inputContent}>{input.content}</div>
        </div>
      ))}

      {isMulti ? (
        <>
          {/* 多问题：逐问分组（小标题 + 正文 + 该问自己的选项与输入框）；
              拼接版 description 不再重复渲染（内容与逐问正文重复） */}
          {questions.map((question, index) => (
            <div className={styles.questionGroup} key={question.question}>
              {question.header && (
                <div className={styles.questionHeader}>
                  {question.header}
                  {question.multiSelect ? " · 多选" : ""}
                </div>
              )}
              <div className={styles.questionText}>{question.question}</div>
              <div className={styles.options}>
                {question.options.map((option) => {
                  const description = detailOf(question, option);
                  return (
                    <button
                      key={option}
                      type="button"
                      className={`${styles.option} ${multiChoices[index].includes(option) ? styles.optionActive : ""}`}
                      disabled={submitting}
                      onClick={() => toggleChoice(index, option, Boolean(question.multiSelect))}
                    >
                      {description ? (
                        <span className={styles.optionStack}>
                          <span>{option}</span>
                          <span className={styles.optionDesc}>{description}</span>
                        </span>
                      ) : (
                        option
                      )}
                    </button>
                  );
                })}
              </div>
              {/* 每问一个输入框（Issue #102）：直接输入即该问的自由回答，
                  也可作为所选选项的补充 */}
              <input
                className={styles.questionInput}
                value={multiTexts[index]}
                placeholder="Type your own answer for this question…"
                disabled={submitting}
                onChange={(event) => setQuestionText(index, event.target.value)}
              />
            </div>
          ))}
          <div className={styles.textRow}>
            {/* 每问至少给一项（选项或输入）才能提交（服务端逐问校验同样把关） */}
            <button
              type="button"
              className={styles.submit}
              disabled={
                submitting ||
                multiChoices.length !== questions.length ||
                questions.some((_, index) => !questionAnswered(index))
              }
              onClick={submitMulti}
            >
              SUBMIT
            </button>
            <button
              type="button"
              className={styles.decline}
              disabled={submitting}
              onClick={submitDecline}
            >
              DECLINE
            </button>
            <button
              type="button"
              className={styles.interrupt}
              disabled={submitting}
              onClick={submitInterrupt}
            >
              INTERRUPT
            </button>
          </div>
        </>
      ) : (
        <>
          {request?.description && (
            <div className={styles.description}>{request.description}</div>
          )}

          {request && isQuestion ? (
            <>
              <div className={styles.options}>
                {/* 单问题也带恰好 1 条 questions（zcode/表单，Issue #102）——
                    选项说明从该条取 */}
                {request.options.map((option) => {
                  const description = detailOf(questions[0], option);
                  return (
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
                      {description ? (
                        <span className={styles.optionStack}>
                          <span>{option}</span>
                          <span className={styles.optionDesc}>{description}</span>
                        </span>
                      ) : (
                        option
                      )}
                    </button>
                  );
                })}
                {/* 拒绝按钮：与 agent 给的选项同行、贴右分组（err 语义色）；
                服务端只对提问类放行 decline（授权类靠选项里的 deny 项） */}
                <button
                  type="button"
                  className={styles.decline}
                  disabled={submitting}
                  onClick={submitDecline}
                >
                  DECLINE
                </button>
              </div>
              {/* 选填补充说明 + 自由回答（Issue #69）：输入框有内容时点选项会
              一并带上（{choice, text?}）；不选选项直接发送则是自由回答
              （{text}，仅提问类——授权类的应答必须是选项）。两种路径都直达
              服务端，送达方式对前端透明 */}
              <div className={styles.textRow}>
                <input
                  className={styles.textInput}
                  value={text}
                  placeholder={
                    request.kind === "question"
                      ? "Type a custom answer, or pick an option…"
                      : "Add a note (optional)…"
                  }
                  disabled={submitting}
                  onChange={(event) => setText(event.target.value)}
                  {...compositionHandlers}
                  onKeyDown={(event) =>
                    handleEnterKey(event, () => {
                      if (text.trim() && request.kind === "question") {
                        submitFreeText();
                      }
                    })
                  }
                />
                {request.kind === "question" && (
                  <button
                    type="button"
                    className={styles.submit}
                    disabled={submitting || !text.trim()}
                    onClick={submitFreeText}
                  >
                    SUBMIT
                  </button>
                )}
                <button
                  type="button"
                  className={styles.interrupt}
                  disabled={submitting}
                  onClick={submitInterrupt}
                >
                  INTERRUPT
                </button>
              </div>
            </>
          ) : (
            <>
              {isVerdict && (
                <div className={styles.options}>
                  {request.options.map((option) => (
                    <button
                      key={option}
                      type="button"
                      className={`${styles.option} ${choice === option ? styles.optionActive : ""}`}
                      disabled={submitting}
                      onClick={() => {
                        setChoice((current) =>
                          current === option ? null : option,
                        );
                      }}
                    >
                      {option}
                    </button>
                  ))}
                </div>
              )}
              <div className={styles.textRow}>
                <input
                  className={styles.textInput}
                  value={text}
                  placeholder={
                    request ? "Type the instruction…" : "Type your input…"
                  }
                  disabled={submitting}
                  onChange={(event) => setText(event.target.value)}
                  {...compositionHandlers}
                  onKeyDown={(event) =>
                    handleEnterKey(event, () => {
                      if (text.trim() && (!isVerdict || choice)) {
                        submit(choice);
                      }
                    })
                  }
                />
                <button
                  type="button"
                  className={styles.submit}
                  disabled={
                    submitting || !text.trim() || (isVerdict && !choice)
                  }
                  onClick={() => submit(choice)}
                >
                  SUBMIT
                </button>
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}

export const HumanBanner = memo(HumanBannerInner);
