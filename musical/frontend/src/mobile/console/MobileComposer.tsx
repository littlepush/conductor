import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Icon } from "../../components/icons";
import { appendTurn, createSession } from "../../lib/api/sessions";
import { cancelTurn, submitHumanInput } from "../../lib/api/turns";
import { fetchMetadata } from "../../lib/api/providers";
import { getLastSelected } from "../../lib/api/lastSelected";
import { listTemplates } from "../../lib/api/templates";
import { uploadFiles } from "../../lib/api/uploads";
import { buildModelOptions } from "../../lib/models";
import { buildThoughtOptions } from "../../lib/providerOptions";
import type { MetadataProviderEntry, ServerEntry, SessionDetail } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import {
  buildAgentOptions,
  buildTurnParams,
  ensurePastedFileName,
  findOversizedFiles,
  isDraftSelectsEmpty,
  lastSelectedFromDraft,
  sanitizeLastSelected,
  SELECT_NONE_OPTION,
  sendButtonState,
  shouldBackfillLastSelected,
  shouldClearDraftEntirely,
  takeoverButtonState,
  uploadLimitMessage,
} from "../../features/console/sendLogic";
import { declaredWaitView, isTerminalStatus } from "../../features/console/timeline/model";
import { useTimelineStore } from "../../features/console/timeline/store";
import type { ConsoleFixture } from "../../features/console/consoleFixture";
import { showToast } from "../../components/toastStore";
import { DRAFT_KEY_BLANK, EMPTY_DRAFT, useDraftStore } from "../../stores/draft";

import styles from "./MobileConsolePage.module.css";

// Mobile input area (mobile design M2, final art M2 / M2.5).
// - Five selector chips in a horizontal scroller (TEMPLATE first + master
//   switch gating, web 2026-11-04 final): TEMPLATE = a concrete template
//   (orchestration mode) disables the other four (values stay, dimmed);
//   tapping a chip opens the flyout above the row (M2.5 final form; the
//   flyout lives in a non-scrolling wrapper so the chipRow scroll container
//   cannot clip it);
// - Options come from the exact same sources as the web Composer: the same
//   metadata / templates query cache, buildAgentOptions / buildModelOptions
//   grouping, SELECT_NONE_OPTION, G6 backfill rule, and in-flight detection
//   through the timeline store (isTerminalStatus);
// - Send button uses the same shared sendButtonState five-state derivation
//   as the web Composer (SEND / STOP / QUEUE / disabled + takeover SUBMIT):
//   text while a turn is running queues it, empty text stops, idle SEND /
//   disabled; Enter submits, Shift+Enter inserts a newline (2026-11-20
//   Issue #277: the button used to stay on STOP while running and Enter
//   only inserted a newline, so neither normal messages nor human answers
//   had any submit path);
// - Declared human text wait takeover (same protocol as the web Composer,
//   Issue #204): the answer text is isolated local state (the normal draft
//   stays frozen), the button slot becomes INTERRUPT + SUBMIT, and the
//   submit goes to human-input;
// - Attachments: the paperclip picker and paste share one upload path
//   (50 MiB pre-check -> POST /api/uploads);
// - Voice input is a placeholder (M7 will bring the web recording
//   transcription); SEND / QUEUE / STOP keep the fixed 88x29 size.

type ChipKey = "template" | "provider" | "agent" | "thought" | "model";

export function MobileComposer({
  server,
  session,
  draftKey,
}: {
  server: ServerEntry;
  session: SessionDetail | null;
  draftKey: string;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const fx = useFixture<ConsoleFixture>();
  const fixtureMetadata = fx.kind === "on" ? (fx.data.metadata ?? null) : null;
  const fixtureTemplates = fx.kind === "on" ? (fx.data.templates ?? null) : null;

  const draft = useDraftStore((s) => s.drafts[draftKey]) ?? EMPTY_DRAFT;
  const updateDraft = useDraftStore((s) => s.updateDraft);
  const clearDraft = useDraftStore((s) => s.clearDraft);
  const [inlineError, setInlineError] = useState<string | null>(null);
  const [openChip, setOpenChip] = useState<ChipKey | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const metadataQuery = useQuery({
    queryKey: queryKeys.metadata(server.id, undefined),
    enabled: fixtureMetadata === null,
    staleTime: 60_000,
    queryFn: () => fetchMetadata(server).then((r) => r.data),
  });
  const templatesQuery = useQuery({
    queryKey: queryKeys.templates(server.id),
    enabled: fixtureTemplates === null,
    staleTime: 30_000,
    queryFn: () => listTemplates(server),
  });
  const metadata = fixtureMetadata ?? metadataQuery.data ?? null;
  // useMemo keeps the reference stable: providers is a dependency of the
  // backfill effects below (G6 / last-selected); rebuilding the array on
  // every render would rerun both effects repeatedly
  const providers: MetadataProviderEntry[] = useMemo(() => metadata?.providers ?? [], [metadata]);
  const currentProvider = providers.find((p) => p.provider === draft.provider) ?? null;
  const templateList = fixtureTemplates ?? templatesQuery.data?.items ?? [];

  const orchestration = draft.template !== null;

  // In-flight detection: the latest turn from the timeline store (same as
  // the web Composer, isTerminalStatus semantics)
  const latestTurn = useTimelineStore((s) => {
    const timeline = s.sessions[`${server.id}/${session?.session_id ?? ""}`];
    const lastId = timeline?.order[timeline.order.length - 1] ?? null;
    return lastId ? (timeline?.turns[lastId]?.turn ?? null) : null;
  });
  const timelineLoaded = useTimelineStore(
    (s) => s.sessions[`${server.id}/${session?.session_id ?? ""}`] !== undefined,
  );
  const turnActive = latestTurn !== null && !isTerminalStatus(latestTurn.status);
  const hasRunningTurn = timelineLoaded ? turnActive : session?.active_turn != null;

  // ---------- Declared human text wait takeover (same protocol as the
  // web Composer, Issue #204) ----------
  // Detection shares the same pure function as the Timeline banner
  // (declaredWaitView); the selector returns a string key (turnId\u0000jobId)
  // to avoid extra re-renders from a fresh object in each snapshot
  const takeoverKey = useTimelineStore((s) => {
    if (!session) {
      return null;
    }
    const view = declaredWaitView(s.sessions[`${server.id}/${session.session_id}`]);
    return view !== null && view.form === "input"
      ? `${view.turnId}\u0000${view.jobId}`
      : null;
  });
  const takeoverTurnId = takeoverKey !== null ? takeoverKey.split("\u0000")[0] : null;
  const takeoverJobId = takeoverKey !== null ? takeoverKey.split("\u0000")[1] : null;
  // Answer text during the takeover: it never enters the draft store
  // (draft.text is the source of truth for queued messages; the draft
  // comes back untouched when the takeover ends); it is keyed by the
  // waiting job — a job change (submit succeeded / a new wait replaced
  // it / the wait was released externally) resets it wholesale so it
  // never mixes into a different wait
  const [humanState, setHumanState] = useState<{ key: string; text: string }>({
    key: "",
    text: "",
  });
  const humanText =
    takeoverJobId !== null && humanState.key === takeoverJobId ? humanState.text : "";
  const [takeoverSubmitting, setTakeoverSubmitting] = useState(false);
  const [takeoverCancelling, setTakeoverCancelling] = useState(false);
  // Focus the input when the takeover engages (the user is waiting to type)
  const engagedJobRef = useRef<string | null>(null);
  useEffect(() => {
    if (takeoverJobId !== null) {
      if (engagedJobRef.current !== takeoverJobId) {
        engagedJobRef.current = takeoverJobId;
        textareaRef.current?.focus();
      }
    } else {
      engagedJobRef.current = null;
    }
  }, [takeoverJobId]);

  // G6 backfill: opening an existing session with all five selectors
  // empty backfills them from the latest turn's parameters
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

  // Blank-draft "last selected" backfill (api.md section 4.7, same rule
  // as the web Composer): scoped to the real blank-draft tab only (Issue
  // #72 root cause A: on an existing session page the session detail query
  // has not returned yet so session is null during the loading window, but
  // draftKey is that sid and must not be polluted by the global memory);
  // backfills only when all five selectors are empty and never overwrites a
  // manual choice; never fires under injected test data; stale values are
  // cleared to null by sanitizeLastSelected against the current provider /
  // template lists. The backfill-once switch (Issue #114, same batch as the
  // web Composer): each server/draftKey backfills at most once per mount —
  // otherwise, when the memory only has a non-null template, the user
  // setting template back to none returns the draft to all-empty, the gate
  // reopens, the effect reruns and writes the memory back, so none can
  // never be selected. A successful first send clears the draft and
  // navigates away; entering the blank page again is a fresh mount and the
  // switch resets.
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
    // Validate and backfill only once both the metadata and the template
    // list are in place: missing one side would misjudge the other side's
    // valid values as stale, close the gate halfway, and the rest could
    // never be backfilled again
    if (!memory || !metadata || templatesQuery.data === undefined) {
      return;
    }
    const sanitized = sanitizeLastSelected(memory, providers, templatesQuery.data.items);
    // Mark as read (including an all-empty memory): no more automatic
    // backfills within this mount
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

  const invalidateSessions = () => {
    void queryClient.invalidateQueries({ queryKey: [server.id, "sessions"] });
  };

  // Takeover submit (declared input form): {text} goes to human-input;
  // on success show a toast and invalidate the session query — the banner
  // and the takeover are removed with the job frame broadcast (same path
  // as the web Composer)
  const submitTakeover = () => {
    const trimmed = humanText.trim();
    if (takeoverTurnId === null || !session || takeoverSubmitting || !trimmed) {
      return;
    }
    setTakeoverSubmitting(true);
    submitHumanInput(server, session.session_id, takeoverTurnId, { text: trimmed })
      .then(() => {
        showToast("answer sent");
        invalidateSessions();
        void queryClient.invalidateQueries({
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

  // Takeover interrupt: cancels the whole turn (same cancel endpoint as
  // STOP) — with SUBMIT taking over the button slot this is the only way
  // to cancel while waiting
  const cancelTakeover = () => {
    if (takeoverTurnId === null || !session || takeoverCancelling) {
      return;
    }
    setTakeoverCancelling(true);
    cancelTurn(server, session.session_id, takeoverTurnId)
      .then(() => {
        showToast("turn cancelled");
        invalidateSessions();
      })
      .catch((error: unknown) => {
        setInlineError(error instanceof Error ? error.message : String(error));
      })
      .finally(() => {
        setTakeoverCancelling(false);
      });
  };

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
        updateDraft(draftKey, { text: "", attachments: [] });
      }
      setInlineError(null);
      invalidateSessions();
      if (!session) {
        useTimelineStore.getState().requestFollow(server.id, result.session_id);
        navigate(`/m/console/${encodeURIComponent(result.session_id)}?server=${server.id}`);
        // The memory was just refreshed by this creation: write the cache
        // directly from the creation parameters (Issue #72 root cause B —
        // invalidating alone makes the blank page read the pre-creation
        // stale value first, and with the backfill gate closed it stays on
        // the old value)
        queryClient.setQueryData(queryKeys.lastSelected(server.id), lastSelectedFromDraft(draft));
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
      return cancelTurn(server, session.session_id, session.active_turn.turn_id);
    },
    onSuccess: () => {
      invalidateSessions();
      void queryClient.invalidateQueries({ queryKey: queryKeys.session(server.id, session?.session_id ?? "") });
    },
    onError: (error) => {
      setInlineError(error instanceof Error ? error.message : String(error));
    },
  });

  const handlePickFiles = (files: FileList | File[] | null) => {
    if (!files || files.length === 0) {
      return;
    }
    const picked = Array.from(files).map((file, index) => ensurePastedFileName(file, index));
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
            ...result.items.map((item) => ({ name: item.name, uri: item.uri, size: item.size })),
          ],
        });
      })
      .catch((error: unknown) => {
        setInlineError(error instanceof Error ? error.message : String(error));
      });
  };

  const patchDraft = (patch: Parameters<typeof updateDraft>[1]) => {
    setInlineError(null);
    updateDraft(draftKey, patch);
  };

  const hasText = draft.text.trim() !== "";
  // Send button states derived by the same shared logic as the web
  // Composer (design-spec section 2): text while running -> QUEUE,
  // no text -> STOP; idle with text -> SEND, without text -> disabled
  const buttonState = sendButtonState(
    hasRunningTurn,
    hasRunningTurn ? hasText : hasText || draft.attachments.length > 0,
  );
  // Takeover button state: non-empty text -> SUBMIT, empty -> disabled
  // (same shared takeoverButtonState as the web Composer)
  const takeoverButton =
    takeoverJobId !== null ? takeoverButtonState(humanText.trim() !== "") : null;

  const chipDefs: { key: ChipKey; label: string; value: string; disabled: boolean }[] = [
    { key: "template", label: "TEMPLATE", value: draft.template ?? "none", disabled: takeoverJobId !== null },
    { key: "provider", label: "PROVIDER", value: draft.provider ?? "—", disabled: orchestration || takeoverJobId !== null },
    { key: "agent", label: "AGENT", value: draft.agent ?? "auto", disabled: orchestration || takeoverJobId !== null },
    { key: "thought", label: "THOUGHT", value: draft.thoughtLevel ?? "—", disabled: orchestration || takeoverJobId !== null },
    { key: "model", label: "MODEL", value: draft.model ?? "—", disabled: orchestration || takeoverJobId !== null },
  ];

  const handleEnter = () => {
    if (takeoverJobId !== null) {
      submitTakeover();
      return;
    }
    if (buttonState === "disabled" || buttonState === "stop") {
      return;
    }
    sendMutation.mutate();
  };

  return (
    <div className={styles.composer}>
      <div className={styles.chipArea}>
        <div className={`${styles.chipRow} overlay-scroll`}>
          {chipDefs.map((chip) => (
            <button
              key={chip.key}
              type="button"
              className={`${styles.chip} ${chip.key === "template" && orchestration ? styles.chipActive : ""}`}
              disabled={chip.disabled}
              onClick={() => setOpenChip(openChip === chip.key ? null : chip.key)}
            >
              <span className={styles.chipLabel}>{chip.label}</span>
              <span className={chip.disabled ? styles.chipValueDim : styles.chipValue}>{chip.value}</span>
              <span className={styles.chipCaret}>▾</span>
            </button>
          ))}
        </div>
        {openChip ? (
          <>
            {/* Tapping anywhere outside the flyout closes it */}
            <button
              type="button"
              className={styles.chipFlyoutScrim}
              aria-label="close options"
              onClick={() => setOpenChip(null)}
            />
            <ChipOptionsFlyout
              chipKey={openChip}
              draft={draft}
              currentProvider={currentProvider}
              templateList={templateList.map((t) => t.name)}
              providers={providers.map((p) => ({ id: p.provider, ok: p.ok }))}
              onPick={(value) => {
                if (openChip === "template") {
                  patchDraft({ template: value === SELECT_NONE_OPTION ? null : value });
                } else if (openChip === "provider") {
                  patchDraft({ provider: value === SELECT_NONE_OPTION ? null : value, agent: null, thoughtLevel: null, model: null });
                } else if (openChip === "agent") {
                  patchDraft({ agent: value === "" ? null : value });
                } else if (openChip === "thought") {
                  patchDraft({ thoughtLevel: value === SELECT_NONE_OPTION ? null : value });
                } else {
                  patchDraft({ model: value === SELECT_NONE_OPTION ? null : value });
                }
                setOpenChip(null);
              }}
            />
          </>
        ) : null}
      </div>

      {takeoverJobId === null && draft.attachments.length > 0 ? (
        <div className={`${styles.attachRow} overlay-scroll`}>
          {draft.attachments.map((att) => (
            <span key={att.uri} className={styles.attachChip}>
              📎 {att.name} · {Math.max(1, Math.round(att.size / 1024))} KB
              <button
                type="button"
                className={styles.attachRemove}
                aria-label={`Remove attachment ${att.name}`}
                onClick={() => patchDraft({ attachments: draft.attachments.filter((a) => a.uri !== att.uri) })}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      ) : null}

      {inlineError ? <div className={styles.composerError}>✕ {inlineError}</div> : null}

      <div className={styles.inputRow}>
        {takeoverJobId === null ? (
          <input
            ref={fileInputRef}
            type="file"
            multiple
            hidden
            onChange={(event) => {
              handlePickFiles(event.target.files);
              event.target.value = "";
            }}
          />
        ) : null}
        {takeoverJobId === null ? (
          <button type="button" className={styles.iconBtn} aria-label="attachment" onClick={() => fileInputRef.current?.click()}>
            <Icon name="paperclip" size={14} />
          </button>
        ) : null}
        <button type="button" className={styles.iconBtn} aria-label="voice (coming in M7)" disabled title="coming in M7">
          <Icon name="mic" size={14} />
        </button>
        <textarea
          ref={textareaRef}
          className={styles.textarea}
          value={takeoverJobId !== null ? humanText : draft.text}
          rows={2}
          placeholder={
            takeoverJobId !== null
              ? "Type your input… ⏎ submit · ⇧⏎ newline"
              : "Type a message…"
          }
          onChange={(event) => {
            // During the takeover write the local answer state only —
            // the draft stays frozen and comes back untouched afterwards
            if (takeoverJobId !== null) {
              setHumanState({ key: takeoverJobId, text: event.target.value });
              return;
            }
            patchDraft({ text: event.target.value });
          }}
          onKeyDown={(event) => {
            // Enter submits, Shift+Enter inserts a newline (same as the
            // web input area)
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              handleEnter();
            }
          }}
        />
        {takeoverJobId !== null ? (
          <>
            <button
              type="button"
              className={styles.interruptBtn}
              disabled={takeoverCancelling}
              onClick={cancelTakeover}
            >
              INTERRUPT
            </button>
            <button
              type="button"
              className={styles.sendBtn}
              disabled={takeoverButton !== "submit" || takeoverSubmitting}
              onClick={submitTakeover}
            >
              SUBMIT
            </button>
          </>
        ) : buttonState === "stop" ? (
          <button
            type="button"
            className={styles.stopBtn}
            disabled={stopMutation.isPending}
            onClick={() => stopMutation.mutate()}
          >
            ■ STOP
          </button>
        ) : (
          <button
            type="button"
            className={styles.sendBtn}
            disabled={buttonState === "disabled" || sendMutation.isPending}
            onClick={() => sendMutation.mutate()}
          >
            {buttonState === "queue" ? "QUEUE" : "SEND"}
          </button>
        )}
      </div>
      {hasRunningTurn && takeoverJobId === null ? (
        <div className={styles.queueHint}>turn running · send queues it</div>
      ) : null}
    </div>
  );
}

/** Chip option flyout: builds the option list for the chip type and hands
 *  the picked value back to the parent (same single patch path) */
function ChipOptionsFlyout({
  chipKey,
  draft,
  currentProvider,
  templateList,
  providers,
  onPick,
}: {
  chipKey: ChipKey;
  draft: ReturnType<typeof useDraftStore.getState>["drafts"][string];
  currentProvider: MetadataProviderEntry | null;
  templateList: string[];
  providers: { id: string; ok: boolean }[];
  onPick: (value: string) => void;
}) {
  type Option = { value: string; label: string; group?: string };
  const options: Option[] = useMemo(() => {
    if (chipKey === "template") {
      return [{ value: SELECT_NONE_OPTION, label: "none" }, ...templateList.map((name) => ({ value: name, label: name }))];
    }
    if (chipKey === "provider") {
      return providers.map((p) => ({ value: p.id, label: p.id }));
    }
    if (chipKey === "agent") {
      return buildAgentOptions(currentProvider?.agents ?? []).map((o) => ({
        value: String(o.value),
        label: String(o.label),
      }));
    }
    if (chipKey === "thought") {
      // Candidates and labels come from the shared assembler
      // (lib/providerOptions.ts, Issue #207)
      return buildThoughtOptions(currentProvider?.thought_levels ?? []);
    }
    return buildModelOptions(currentProvider?.models ?? []).map((o) => ({
      value: o.value,
      label: o.label,
      group: o.group,
    }));
  }, [chipKey, templateList, providers, currentProvider]);

  const current =
    chipKey === "template"
      ? draft.template ?? SELECT_NONE_OPTION
      : chipKey === "provider"
        ? draft.provider ?? SELECT_NONE_OPTION
        : chipKey === "agent"
          ? draft.agent ?? ""
          : chipKey === "thought"
            ? draft.thoughtLevel ?? SELECT_NONE_OPTION
            : draft.model ?? SELECT_NONE_OPTION;

  return (
    <div className={`${styles.chipFlyout} overlay-scroll`}>
      {options.length === 0 ? <div className={styles.chipFlyoutEmpty}>no options</div> : null}
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          className={option.value === current ? `${styles.chipOption} ${styles.chipOptionActive}` : styles.chipOption}
          onClick={() => onPick(option.value)}
        >
          {option.group ? <span className={styles.chipOptionGroup}>{option.group}</span> : null}
          {option.label}
        </button>
      ))}
      <div className={styles.chipFlyoutSrc}>
        {chipKey === "model" ? "MODEL · GET /API/PROVIDERS/METADATA" : chipKey === "template" ? "GET /API/TEMPLATES" : ""}
      </div>
    </div>
  );
}
