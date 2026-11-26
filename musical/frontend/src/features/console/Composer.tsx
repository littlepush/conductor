import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";

import { IconButton } from "../../components/IconButton";
import { Icon } from "../../components/icons";
import { Select, type SelectOption } from "../../components/Select";
import { appendTurn, createSession } from "../../lib/api/sessions";
import { cancelTurn, submitHumanInput } from "../../lib/api/turns";
import { fetchMetadata } from "../../lib/api/providers";
import { getLastSelected } from "../../lib/api/lastSelected";
import { buildModelOptions } from "../../lib/models";
import { buildProviderOptions, buildThoughtOptions } from "../../lib/providerOptions";
import { listTemplates } from "../../lib/api/templates";
import { uploadFiles } from "../../lib/api/uploads";
import type {
  MetadataProviderEntry,
  ServerEntry,
  SessionDetail,
  Template,
} from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import { declaredWaitView, isTerminalStatus } from "./timeline/model";
import { useTimelineStore } from "./timeline/store";
import { showToast } from "../../components/toastStore";
import {
  EMPTY_DRAFT,
  useDraftStore,
  DRAFT_KEY_BLANK,
  type Draft,
} from "../../stores/draft";
import {
  BLANK_INSTANCE_KEY,
  instanceUiKey,
  useInstanceUiStore,
} from "../../stores/instanceUi";
import type { ConsoleFixture } from "./consoleFixture";
import {
  agentSelectValue,
  buildAgentOptions,
  buildTurnParams,
  ensurePastedFileName,
  findOversizedFiles,
  isDraftSelectsEmpty,
  lastSelectedFromDraft,
  sanitizeLastSelected,
  SELECT_NONE_OPTION,
  selectDisabled,
  sendButtonState,
  shouldBackfillLastSelected,
  shouldClearDraftEntirely,
  takeoverButtonState,
  uploadLimitMessage,
} from "./sendLogic";
import styles from "./Composer.module.css";
import {
  PromptInput,
  type PromptInputHandle,
} from "../../components/prompt-input/PromptInput";






















interface ComposerProps {
  server: ServerEntry;

  session: SessionDetail | null;
  draftKey: string;
}


function formatFileSize(bytes: number): string {
  if (bytes >= 1_048_576) {
    return `${(bytes / 1_048_576).toFixed(1)} MB`;
  }
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

export function Composer({ server, session, draftKey }: ComposerProps) {
  const navigate = useNavigate();
  const queryClientHook = useQueryClient();
  const draft = useDraftStore((s) => s.drafts[draftKey]) ?? EMPTY_DRAFT;
  const updateDraft = useDraftStore((s) => s.updateDraft);
  const clearDraft = useDraftStore((s) => s.clearDraft);



  const uiKey =
    draftKey === DRAFT_KEY_BLANK
      ? BLANK_INSTANCE_KEY
      : instanceUiKey(server.id, draftKey);
  const saveInstanceUi = useInstanceUiStore((s) => s.save);

  const [inlineError, setInlineError] = useState<string | null>(null);
  const [voiceHint, setVoiceHint] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);




  const composerRef = useRef<HTMLDivElement>(null);




  const voiceCapable = Boolean(
    typeof navigator !== "undefined" &&
    (typeof navigator.mediaDevices?.getUserMedia === "function" ||
      "SpeechRecognition" in window ||
      "webkitSpeechRecognition" in window),
  );

  const fx = useFixture<ConsoleFixture>();
  const fixtureMetadata = fx.kind === "on" ? (fx.data.metadata ?? null) : null;


  const fixtureTemplates =
    fx.kind === "on"
      ? Array.isArray(fx.data.templates)
        ? fx.data.templates
        : null
      : null;
  const fixturePlaceholder =
    fx.kind === "on" ? (fx.data.composerPlaceholder ?? null) : null;





  const metadataQuery = useQuery({
    queryKey: queryKeys.metadata(server.id, undefined),
    enabled: fixtureMetadata === null,
    staleTime: 60_000,
    queryFn: () => fetchMetadata(server).then((r) => r.data),
  });
  const metadata = fixtureMetadata ?? metadataQuery.data ?? null;

  const templatesQuery = useQuery({
    queryKey: queryKeys.templates(server.id),
    enabled: fixtureTemplates === null,
    staleTime: 30_000,
    queryFn: () => listTemplates(server),
  });



  const providers: MetadataProviderEntry[] = useMemo(
    () => metadata?.providers ?? [],
    [metadata],
  );
  const currentProvider =
    providers.find((p) => p.provider === draft.provider) ?? null;





  const providerOptions: SelectOption[] = useMemo(
    () => buildProviderOptions(providers),
    [providers],
  );



  const agentOptions: SelectOption[] = useMemo(
    () => buildAgentOptions(currentProvider?.agents ?? []),
    [currentProvider],
  );

  const thoughtOptions: SelectOption[] = useMemo(
    () => buildThoughtOptions(currentProvider?.thought_levels ?? []),
    [currentProvider],
  );





  const modelOptions: SelectOption[] = useMemo(() => {
    const entries = currentProvider?.models ?? [];
    return buildModelOptions(entries);
  }, [currentProvider]);

  const templateOptions: SelectOption[] = useMemo(() => {
    const list: Template[] =
      fixtureTemplates ?? templatesQuery.data?.items ?? [];



    const base: SelectOption[] = [{ value: SELECT_NONE_OPTION, label: "none" }];
    return base.concat(list.map((t) => ({ value: t.name, label: t.name })));
  }, [fixtureTemplates, templatesQuery.data]);
  const selectedTemplate = (fixtureTemplates ?? templatesQuery.data?.items ?? []).find(
    (item) => item.name === draft.template,
  );
  const humanStepsWithoutDefault = Object.entries(
    (selectedTemplate?.body.steps ?? {}) as Record<string, { type?: string; default_value?: string }>,
  )
    .filter(([, step]) => step?.type === "human" && step.default_value == null)
    .map(([name]) => name);











  const patchDraft = (patch: Partial<Omit<Draft, "updatedAt">>) => {
    setInlineError(null);
    updateDraft(draftKey, patch);
  };




  const routeServerId = server.id;
  const latestTurn = useTimelineStore((s) => {
    const timeline =
      s.sessions[`${routeServerId}/${session?.session_id ?? ""}`];
    const lastId = timeline?.order[timeline.order.length - 1] ?? null;
    return lastId ? (timeline?.turns[lastId]?.turn ?? null) : null;
  });
  const timelineLoaded = useTimelineStore(
    (s) =>
      s.sessions[`${routeServerId}/${session?.session_id ?? ""}`] !== undefined,
  );



  const turnActive =
    latestTurn !== null && !isTerminalStatus(latestTurn.status);
  const hasRunningTurn = timelineLoaded
    ? latestTurn !== null && turnActive
    : session?.active_turn != null;




  const takeoverKey = useTimelineStore((s) => {
    if (!session) {
      return null;
    }
    const view = declaredWaitView(
      s.sessions[`${server.id}/${session.session_id}`],
    );
    return view !== null && view.form === "input"
      ? `${view.turnId}\u0000${view.jobId}`
      : null;
  });
  const takeoverTurnId =
    takeoverKey !== null ? takeoverKey.split("\u0000")[0] : null;
  const takeoverJobId =
    takeoverKey !== null ? takeoverKey.split("\u0000")[1] : null;



  const [humanState, setHumanState] = useState<{ key: string; text: string }>({
    key: "",
    text: "",
  });
  const humanText =
    takeoverJobId !== null && humanState.key === takeoverJobId
      ? humanState.text
      : "";
  const [takeoverSubmitting, setTakeoverSubmitting] = useState(false);
  const [takeoverCancelling, setTakeoverCancelling] = useState(false);


  const promptRef = useRef<PromptInputHandle>(null);
  const engagedJobRef = useRef<string | null>(null);
  useEffect(() => {
    if (takeoverJobId !== null) {
      if (engagedJobRef.current !== takeoverJobId) {
        engagedJobRef.current = takeoverJobId;
        promptRef.current?.focus();
      }
    } else {
      engagedJobRef.current = null;
    }
  }, [takeoverJobId]);





  const draftSelectsEmpty = isDraftSelectsEmpty(draft);
  useEffect(() => {
    if (!session || !latestTurn || !draftSelectsEmpty) {
      return;
    }
    updateDraft(draftKey, {
      provider: latestTurn.provider,
      agent: latestTurn.agent,
      thoughtLevel: latestTurn.thought_level,
      template: latestTurn.template_name,
      model: latestTurn.model,
    });
  }, [session, latestTurn, draftSelectsEmpty, draftKey, updateDraft]);














  const blankBackfill = shouldBackfillLastSelected(draftKey, draft);
  const backfilledOnceRef = useRef<Set<string>>(new Set());
  const backfillGate = `${server.id}/${draftKey}`;
  const lastSelectedQuery = useQuery({
    queryKey: queryKeys.lastSelected(server.id),
    queryFn: () => getLastSelected(server),
    enabled: blankBackfill && fx.kind !== "on",
    staleTime: 60_000,
    retry: 0,
  });
  useEffect(() => {
    if (!blankBackfill) {
      return;
    }
    if (backfilledOnceRef.current.has(backfillGate)) {
      return;
    }
    const memory = lastSelectedQuery.data;


    if (!memory || !metadata || templatesQuery.data === undefined) {
      return;
    }
    const sanitized = sanitizeLastSelected(
      memory,
      providers,
      templatesQuery.data.items,
    );


    backfilledOnceRef.current.add(backfillGate);
    if (Object.values(sanitized).some((value) => value !== null)) {
      updateDraft(draftKey, sanitized);
    }
  }, [
    blankBackfill,
    backfillGate,
    lastSelectedQuery.data,
    metadata,
    templatesQuery.data,
    providers,
    draftKey,
    updateDraft,
  ]);


  const hasText = draft.text.trim() !== "";
  const hasAnyInput = hasText || draft.attachments.length > 0;
  const buttonState = sendButtonState(
    hasRunningTurn,
    hasRunningTurn ? hasText : hasAnyInput,
  );

  const invalidateSessions = () =>
    queryClientHook.invalidateQueries({ queryKey: [server.id, "sessions"] });



  const submitTakeover = () => {
    const trimmed = humanText.trim();
    if (takeoverTurnId === null || !session || takeoverSubmitting || !trimmed) {
      return;
    }
    setTakeoverSubmitting(true);
    submitHumanInput(server, session.session_id, takeoverTurnId, {
      text: trimmed,
    })
      .then(() => {
        showToast("answer sent");
        void invalidateSessions();
        void queryClientHook.invalidateQueries({
          queryKey: queryKeys.session(server.id, session.session_id),
        });
      })
      .catch((error: unknown) => {
        setInlineError(error instanceof Error ? error.message : String(error));
      })
      .finally(() => {
        setTakeoverSubmitting(false);
      });
  };



  const cancelTakeover = () => {
    if (takeoverTurnId === null || !session || takeoverCancelling) {
      return;
    }
    setTakeoverCancelling(true);
    cancelTurn(server, session.session_id, takeoverTurnId)
      .then(() => {
        showToast("turn cancelled");
        void invalidateSessions();
      })
      .catch((error: unknown) => {
        setInlineError(error instanceof Error ? error.message : String(error));
      })
      .finally(() => {
        setTakeoverCancelling(false);
      });
  };



  const takeoverButton =
    takeoverJobId !== null
      ? takeoverButtonState(humanText.trim() !== "")
      : null;

  const sendMutation = useMutation({
    mutationFn: async () => {
      const params = buildTurnParams(draft);
      if (!params) {
        throw new Error("empty prompt");
      }
      if (!session) {
        return createSession(server, params);
      }

      await appendTurn(server, session.session_id, params);
      return { session_id: session.session_id };
    },
    onSuccess: (result) => {
      if (shouldClearDraftEntirely(Boolean(session))) {


        clearDraft(DRAFT_KEY_BLANK);
      } else {

        updateDraft(draftKey, { text: "", attachments: [], autoChooseEnabled: false });
      }
      setInlineError(null);
      void invalidateSessions();
      if (!session) {



        useTimelineStore.getState().requestFollow(server.id, result.session_id);
        navigate(
          `/session/${encodeURIComponent(result.session_id)}?server=${server.id}`,
        );


        queryClientHook.setQueryData(
          queryKeys.lastSelected(server.id),
          lastSelectedFromDraft(draft),
        );
      }
    },
    onError: (error) => {
      setInlineError(error instanceof Error ? error.message : String(error));
    },
  });

  const stopMutation = useMutation({
    mutationFn: () => {
      if (!session?.active_turn) {
        throw new Error("no active turn");
      }
      return cancelTurn(
        server,
        session.session_id,
        session.active_turn.turn_id,
      );
    },
    onSuccess: () => {
      void invalidateSessions();
      void queryClientHook.invalidateQueries({
        queryKey: queryKeys.session(server.id, session?.session_id ?? ""),
      });
    },
    onError: (error) => {
      setInlineError(error instanceof Error ? error.message : String(error));
    },
  });

  const handleSend = () => {
    if (buttonState === "disabled" || buttonState === "stop") {
      return;
    }
    sendMutation.mutate();
  };

  const handleStop = () => {
    stopMutation.mutate();
  };




  const handlePickFiles = (files: FileList | File[] | null) => {
    if (!files || files.length === 0) {
      return;
    }
    const picked = Array.from(files).map((file, index) =>
      ensurePastedFileName(file, index),
    );
    const oversized = findOversizedFiles(picked);
    if (oversized.length > 0) {

      setInlineError(uploadLimitMessage(oversized[0]));
      return;
    }
    uploadFiles(server, picked)
      .then((result) => {
        setInlineError(null);
        updateDraft(draftKey, {
          attachments: [
            ...draft.attachments,
            ...result.items.map((item) => ({
              name: item.name,
              uri: item.uri,
              size: item.size,
            })),
          ],
        });
      })
      .catch((error: unknown) => {
        setInlineError(error instanceof Error ? error.message : String(error));
      });
  };

  const placeholder =
    fixturePlaceholder ??
    (takeoverJobId !== null
      ? "Type your input… ⏎ submit · ⇧⏎ newline"
      : session
        ? hasRunningTurn
          ? "Type a message… turn running · send queues it"
          : "Type a message… ⏎ send · ⇧⏎ newline · paste or drop files to attach"
        : "Type the first message… ⏎ send creates the session");

  return (
    <div className={styles.composer} ref={composerRef}>
      <div className={styles.inner} data-layout="content-col">
        {inlineError && (
          <div className={styles.inlineError} role="alert">
            ✕ {inlineError}
          </div>
        )}
        {voiceHint && (
          <div className={styles.inlineError} role="status">
            voice input is not available in this browser
          </div>
        )}
        {draft.template && draft.autoChooseEnabled && humanStepsWithoutDefault.length > 0 && (
          <div className={styles.inlineWarning} role="status">
            {`${humanStepsWithoutDefault.join(", ")} have no default value set; the run will still wait for human input at these steps.`}
          </div>
        )}

        <div className={styles.selectRow}>
          {}
          <Select
            className={draft.template ? styles.templateNameSelect : styles.select}
            value={draft.template ?? SELECT_NONE_OPTION}
            options={templateOptions}
            forceFocus={fx.kind === "on"}
            disabled={takeoverJobId !== null}
            prefix={<span className={`${styles.selectLabel} text-field-label`}>TEMPLATE</span>}
            onChange={(value) => patchDraft({ template: value === SELECT_NONE_OPTION ? null : value, autoChooseEnabled: false })}
          />
          {draft.template ? (
            <Select
              className={styles.templateSelect}
              value={draft.autoChooseEnabled ? "on" : "off"}
              options={[{ value: "off", label: "OFF" }, { value: "on", label: "ON" }]}
              disabled={takeoverJobId !== null}
              prefix={<span className={`${styles.selectLabel} text-field-label`}>AUTO CHOOSE</span>}
              onChange={(value) => patchDraft({ autoChooseEnabled: value === "on" })}
            />
          ) : (
          <>
          <Select
            className={styles.select}
            value={draft.provider}
            options={providerOptions}
            placeholder="provider"
            disabled={
              takeoverJobId !== null || selectDisabled("provider", draft)
            }
            prefix={
              <span className={`${styles.selectLabel} text-field-label`}>
                PROVIDER
              </span>
            }
            onChange={(value) => {

              const entry = providers.find((p) => p.provider === value) ?? null;
              const defaultAgent =
                entry?.agents?.find((a) => a.kind === "primary" && a.default) ??
                null;
              const defaultThought =
                entry?.thought_levels?.find((t) => t.default) ?? null;
              const defaultModel =
                entry?.models?.find((m) => m.default) ?? null;
              patchDraft({
                provider: value,
                agent: defaultAgent ? defaultAgent.id : null,
                thoughtLevel: defaultThought ? defaultThought.value : null,
                model: defaultModel ? defaultModel.id : null,
              });
            }}
          />
          <Select
            className={styles.select}



            value={agentSelectValue(currentProvider?.agents ?? [], draft.agent)}
            options={agentOptions}
            disabled={takeoverJobId !== null || selectDisabled("agent", draft)}
            prefix={
              <span className={`${styles.selectLabel} text-field-label`}>
                AGENT
              </span>
            }
            onChange={(value) =>
              patchDraft({ agent: value === SELECT_NONE_OPTION ? null : value })
            }
          />
          <Select
            className={styles.select}
            value={draft.thoughtLevel ?? ""}
            options={thoughtOptions}
            placeholder="default"
            disabled={
              takeoverJobId !== null || selectDisabled("thought", draft)
            }
            prefix={
              <span className={`${styles.selectLabel} text-field-label`}>
                THOUGHT
              </span>
            }
            onChange={(value) => patchDraft({ thoughtLevel: value })}
          />
          {}
          <Select
            className={styles.select}
            value={draft.model ?? ""}
            options={modelOptions}
            placeholder="default"
            disabled={takeoverJobId !== null || selectDisabled("model", draft)}
            prefix={
              <span className={`${styles.selectLabel} text-field-label`}>
                MODELS
              </span>
            }
            onChange={(value) => patchDraft({ model: value })}
          />
          </>
          )}
        </div>

        {takeoverJobId === null && draft.attachments.length > 0 && (
          <div className={styles.attachRow}>
            {draft.attachments.map((item) => (
              <span key={item.uri} className={styles.attachChip}>
                <Icon name="paperclip" size={11} />
                <span className={styles.attachChipName}>{item.name}</span>
                <span className={styles.attachChipSize}>
                  {formatFileSize(item.size)}
                </span>
                <button
                  type="button"
                  className={styles.attachRemove}
                  aria-label={`Remove ${item.name}`}
                  onClick={() =>
                    patchDraft({
                      attachments: draft.attachments.filter(
                        (a) => a.uri !== item.uri,
                      ),
                    })
                  }
                >
                  <Icon name="x" size={10} />
                </button>
              </span>
            ))}
          </div>
        )}

        <PromptInput
          ref={promptRef}
          value={takeoverJobId !== null ? humanText : draft.text}
          onChange={(text) => {


            if (takeoverJobId !== null) {
              setHumanState({ key: takeoverJobId, text });
              return;
            }
            patchDraft({ text });
          }}
          placeholder={placeholder}
          providers={takeoverJobId !== null ? [] : providers}
          activeProvider={takeoverJobId !== null ? null : draft.provider}
          slashEnabled={takeoverJobId === null && draft.template === null}
          onSkillPicked={(item) => {


            patchDraft({ provider: draft.provider ?? item.provider });
          }}
          onEnter={takeoverJobId !== null ? submitTakeover : handleSend}
          onFocus={() => saveInstanceUi(uiKey, { composerFocused: true })}
          onBlur={() => {


            if (composerRef.current?.contains(document.activeElement)) {
              saveInstanceUi(uiKey, { composerFocused: false });
            }
          }}
          onPickFiles={takeoverJobId !== null ? undefined : handlePickFiles}
          actions={
            takeoverJobId !== null ? (
              <>
                {
}
                <button
                  type="button"
                  className={styles.takeoverInterrupt}
                  disabled={takeoverCancelling}
                  onClick={cancelTakeover}
                >
                  INTERRUPT
                </button>
                <span className={styles.sendSlot}>
                  <button
                    type="button"
                    className={`${styles.sendButton} ${takeoverButton === "submit" ? styles.sendActive : ""}`}
                    disabled={takeoverButton !== "submit" || takeoverSubmitting}
                    onClick={submitTakeover}
                  >
                    SUBMIT
                  </button>
                </span>
              </>
            ) : (
              <>
                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  style={{ display: "none" }}
                  aria-hidden
                  onChange={(event) => {
                    handlePickFiles(event.target.files);
                    event.target.value = "";
                  }}
                />
                <IconButton
                  icon="paperclip"
                  size={15}
                  label="Attach files"
                  onClick={() => fileInputRef.current?.click()}
                />
                {voiceCapable && (
                  <IconButton
                    icon="mic"
                    size={15}
                    label="Voice input"
                    onClick={() => {
                      setVoiceHint(true);
                      window.setTimeout(() => setVoiceHint(false), 3000);
                    }}
                  />
                )}
                <span className={styles.sendSlot}>
                  {buttonState === "stop" ? (
                    <button
                      type="button"
                      className={`${styles.sendButton} ${styles.stopButton}`}
                      disabled={stopMutation.isPending}
                      onClick={handleStop}
                    >
                      <Icon name="square" size={10} />
                      STOP
                    </button>
                  ) : (
                    <button
                      type="button"
                      className={`${styles.sendButton} ${buttonState === "disabled" ? "" : styles.sendActive}`}
                      disabled={
                        buttonState === "disabled" || sendMutation.isPending
                      }
                      onClick={handleSend}
                    >
                      <Icon name="send-horizontal" size={12} />
                      {buttonState === "queue" ? "QUEUE" : "SEND"}
                    </button>
                  )}
                </span>
              </>
            )
          }
        />
      </div>
    </div>
  );
}
