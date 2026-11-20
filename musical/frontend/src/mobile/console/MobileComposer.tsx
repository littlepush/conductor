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

// mobile 输入区（mobile 方案 M2，定稿图 M2 / M2.5）。
// - 五选择器 chips 横滚（TEMPLATE 第一 + 总开关门控，web 2026-11-04 定稿）：
//   TEMPLATE = 具体模板（编排态）时其余四框 disabled（值 dim 保留不清空）；
//   点击 chip → 上方浮层选项（M2.5 定稿形态；浮层挂在不滚动的外层，不被
//   chipRow 滚动容器裁切）；
// - 选项口径与 web Composer 完全同源：同一 metadata / templates 查询缓存、
//   buildAgentOptions / buildModelOptions 分组、SELECT_NONE_OPTION、G6 回填规则、
//   在途判定走 timeline store（isTerminalStatus）；
// - 发送按钮与 web 同一套 sendButtonState 五态推导（SEND / STOP / QUEUE /
//   禁用 + 人工接管 SUBMIT），运行中有文字时 QUEUE 入队、空文本 STOP；
//   ⏎ 提交、⇧⏎ 换行（2026-11-20 Issue #277：此前运行中固定 STOP、
//   Enter 只换行，普通消息与人工应答都没有提交入口）；
// - declared 人工文本等待接管（同 web Composer Issue #204 口径）：应答文本是
//   独立本地状态（草稿冻结），按钮槽变 INTERRUPT + SUBMIT，提交走 human-input；
// - 附件：📎 选择 / 粘贴共用上传链路（50 MiB 前置拦截 → POST /api/uploads）；
// - 语音 🎙 占位（M7 接入 web 同款录音转写）；SEND / QUEUE / STOP 定宽 88×29。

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
  // useMemo 保持引用稳定：providers 是下方 useEffect（G6 回填 / 上次选择回填）
  // 的依赖，每次渲染重建数组会让这两个效果反复重跑
  const providers: MetadataProviderEntry[] = useMemo(() => metadata?.providers ?? [], [metadata]);
  const currentProvider = providers.find((p) => p.provider === draft.provider) ?? null;
  const templateList = fixtureTemplates ?? templatesQuery.data?.items ?? [];

  const orchestration = draft.template !== null;

  // 在途判定：timeline store 最新 turn（同 web，isTerminalStatus 口径）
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

  // ---------- declared 人工文本等待接管（与 web Composer 同一口径，Issue #204） ----------
  // 判定与 Timeline 横幅共用同一纯函数（declaredWaitView）；选择器返回字符串
  // 键（turnId\0jobId），避免每次快照新建对象导致的多余重渲染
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
  // 接管期间的应答文本：不进 draft store（draft.text 是排队消息草稿的事实
  // 来源，接管退出后草稿原样恢复）；按等待 job 键控——job 变化（提交成功 /
  // 新等待顶掉 / 等待被外部解除）整体重置，不与新一轮错位
  const [humanState, setHumanState] = useState<{ key: string; text: string }>({
    key: "",
    text: "",
  });
  const humanText =
    takeoverJobId !== null && humanState.key === takeoverJobId ? humanState.text : "";
  const [takeoverSubmitting, setTakeoverSubmitting] = useState(false);
  const [takeoverCancelling, setTakeoverCancelling] = useState(false);
  // 接管激活时把焦点送进输入框（用户在等的就是输入）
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

  // G6 回填：打开已有会话且五选择框全空 → 按最近一条 turn 参数回填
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

  // 空白草稿页的「上次选择」回填（api.md §4.7，与 web Composer 同一规则）：
  // 作用域限定真正的空白草稿页签（Issue #72 根因 A：已存在会话页在加载窗口期
  // session 也是 null，但 draftKey 是该 sid，不能在那时被全局记忆污染）；
  // 五框全空才回填、不覆盖手选；fixture 注入态不触发；失效值由
  // sanitizeLastSelected 对照当前服务商 / 模板清单清成 null。
  // 回填一次性开关（Issue #114，与 web Composer 同批）：同一挂载期内每个
  // server/draftKey 只回填一次——否则记忆只剩 template 非空时，用户把 template
  // 选回 none 会让草稿回到五框全空、门槛重新满足、记忆被写回，none 永远选不上。
  // 会话创建成功后草稿清空并跳转，下次进空白页是新的挂载，开关复位。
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
    // 等 metadata 与模板清单都就位再校验回填：缺一侧会把另一侧的合法值
    // 误判成失效，回填一半后门槛关闭、剩下的值再也补不回来
    if (!memory || !metadata || templatesQuery.data === undefined) {
      return;
    }
    const sanitized = sanitizeLastSelected(memory, providers, templatesQuery.data.items);
    // 记忆读完即置位（含全空记忆）：本挂载期内不再自动回填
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

  // 接管提交（declared input 形态）：{text} 走 human-input；成功 toast + 失效
  // 会话查询，横幅与接管随 job 帧广播一并撤除（与 web Composer 同一链路）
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

  // 接管打断：取消整轮（与 STOP 同一 cancel 端点）——SUBMIT 占掉按钮槽后，
  // 这是等待期间唯一的取消通路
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
        // 记忆刚被本次创建刷新：直接用本次创建参数写缓存（Issue #72 根因 B——
        // 仅失效会让回到空白页时先读到创建前的旧值，回填门槛一关就停在旧值上）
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
  // 发送按钮五态与 web Composer 同一推导（design-spec §二）：运行中有文字
  // QUEUE（入队），无文字 STOP；空闲有文字 SEND，无文字禁用
  const buttonState = sendButtonState(
    hasRunningTurn,
    hasRunningTurn ? hasText : hasText || draft.attachments.length > 0,
  );
  // 接管按钮态：文本非空 → SUBMIT，空文本禁用（与 web 同一 takeoverButtonState）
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
            {/* 点按浮层以外任意处关闭 */}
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
            // 接管期间写本地应答状态，不碰草稿（草稿冻结，等待结束后原样恢复）
            if (takeoverJobId !== null) {
              setHumanState({ key: takeoverJobId, text: event.target.value });
              return;
            }
            patchDraft({ text: event.target.value });
          }}
          onKeyDown={(event) => {
            // ⏎ 提交、⇧⏎ 换行（与 web 输入区同一口径）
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

/** chip 选项浮层：按 chip 类型给选项列表，选中回调交回父组件（同一条 patch 路径） */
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
      // 候选与显示口径走共享装配（lib/providerOptions.ts，Issue #207）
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
