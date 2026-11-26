

































import { memo, useRef, useState } from "react";

import { Icon } from "../../../components/icons";
import { ScrollViewport } from "../../../components/ScrollViewport";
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



  request: WaitingRequest | null;

  requestId: string | null;
  waitKind: string | null;

  stepLabel: string | null;
  detailsPending?: boolean;
  onSubmitted: () => void;
  onError: (message: string) => void;
}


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
  detailsPending = false,
  onSubmitted,
  onError,
}: HumanBannerProps) {
  const [choice, setChoice] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [submitting, setSubmitting] = useState(false);


  const composing = useRef(false);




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

  if (detailsPending) {
    return (
      <div className={styles.banner} data-human-wait tabIndex={-1}>
        <div className={styles.head}>
          <span className={styles.kind}>
            <Icon name="hand" size={13} />
            HUMAN REQUEST
          </span>
          <span className={styles.meta}>WAITING FOR DETAILS</span>
        </div>
        <div className={styles.hintRow}>The request details are still loading</div>
      </div>
    );
  }


  const isQuestion =
    request !== null &&
    (request.kind === "question" || waitKind === "agent_question");

  const isQuestionShell = request === null && waitKind === "agent_question";

  const isVerdict =
    request !== null && !isQuestion && !isQuestionShell && request.options.length > 0;



  const isMulti = isQuestion && questions.length > 1;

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



  const submit = (option: string) => {
    if (submitting) {
      return;
    }
    const trimmed = text.trim();
    setSubmitting(true);
    submitHumanInput(server, sessionId, turnId, {
      choice: option,
      ...(trimmed ? { text: trimmed } : {}),
    })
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




  const submitVerdict = (option: string) => {
    if (submitting) {
      return;
    }
    setSubmitting(true);
    submitHumanInput(server, sessionId, turnId, { verdict: option })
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
    <div className={styles.banner} data-human-wait tabIndex={-1}>
      <div className={styles.head}>
        <span className={styles.kind}>
          <Icon name="hand" size={13} />
          HUMAN REQUEST{request ? ` · ${request.kind}` : ""}
          {stepLabel ? ` · ${stepLabel}` : ""}
        </span>
        <span className={styles.meta}>
          {requestId && <span>request_id {requestId} · </span>}
          {waitKind ? `wait_kind=${waitKind}` : ""}
          {request?.phase ? ` · phase=${request.phase}` : ""}
        </span>
      </div>
      {request?.title && <div className={styles.title}>{request.title}</div>}
      {

}
      {request?.inputs?.map((input) => (
        <div key={input.name} className={styles.inputBlock}>
          <div className={styles.inputName}>{input.prompt_title ?? input.name}</div>
          <ScrollViewport maxHeight={180}>
            <div className={styles.inputContent}>{input.content}</div>
          </ScrollViewport>
        </div>
      ))}

      {isMulti ? (
        <>
          {
}
          {questions.map((question, index) => (
            <div className={styles.questionGroup} key={question.question}>
              {question.header && (
                <div className={styles.questionHeader}>
                  {question.header}
                  {question.multiSelect ? " · multi-select" : ""}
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
              {
}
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
            {}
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
                {
}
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
                {
}
                <button
                  type="button"
                  className={styles.decline}
                  disabled={submitting}
                  onClick={submitDecline}
                >
                  DECLINE
                </button>
              </div>
              {


}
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
          ) : isVerdict ? (




            <div className={styles.options}>
              {request.options.map((option) => (
                <button
                  key={option}
                  type="button"
                  className={styles.option}
                  disabled={submitting}
                  onClick={() => submitVerdict(option)}
                >
                  {option}
                </button>
              ))}
            </div>
          ) : isQuestionShell ? (

            <div className={styles.textRow}>
              <input
                className={styles.textInput}
                value={text}
                placeholder="Type your answer…"
                disabled={submitting}
                onChange={(event) => setText(event.target.value)}
                {...compositionHandlers}
                onKeyDown={(event) =>
                  handleEnterKey(event, () => {
                    if (text.trim()) {
                      submitFreeText();
                    }
                  })
                }
              />
              <button
                type="button"
                className={styles.submit}
                disabled={submitting || !text.trim()}
                onClick={submitFreeText}
              >
                SUBMIT
              </button>
            </div>
          ) : (



            <div className={styles.hintRow}>Submit your reply in the input area below</div>
          )}
        </>
      )}
    </div>
  );
}

export const HumanBanner = memo(HumanBannerInner);
