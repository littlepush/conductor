import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Icon } from "../../components/icons";
import { appendTurn, createSession } from "../../lib/api/sessions";
import { cancelTurn } from "../../lib/api/turns";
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
  shouldBackfillLastSelected,
  shouldClearDraftEntirely,
  uploadLimitMessage,
} from "../../features/console/sendLogic";
import { isTerminalStatus } from "../../features/console/timeline/model";
import { useTimelineStore } from "../../features/console/timeline/store";
import type { ConsoleFixture } from "../../features/console/consoleFixture";
import { DRAFT_KEY_BLANK, EMPTY_DRAFT, useDraftStore } from "../../stores/draft";

import styles from "./MobileConsolePage.module.css";

// mobile 输入区（mobile 方案 M2，定稿图 M2 / M2.5）。
// - 五选择器 chips 横滚（TEMPLATE 第一 + 总开关门控，web 2026-11-04 定稿）：
//   TEMPLATE = 具体模板（编排态）时其余四框 disabled（值 dim 保留不清空）；
//   点击 chip → 下方浮层选项；
// - 选项口径与 web Composer 完全同源：同一 metadata / templates 查询缓存、
//   buildAgentOptions / buildModelOptions 分组、SELECT_NONE_OPTION、G6 回填规则、
//   在途判定走 timeline store（isTerminalStatus）；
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
  const canSend = hasRunningTurn ? hasText : hasText || draft.attachments.length > 0;

  const chipDefs: { key: ChipKey; label: string; value: string; disabled: boolean }[] = [
    { key: "template", label: "TEMPLATE", value: draft.template ?? "none", disabled: false },
    { key: "provider", label: "PROVIDER", value: draft.provider ?? "—", disabled: orchestration },
    { key: "agent", label: "AGENT", value: draft.agent ?? "auto", disabled: orchestration },
    { key: "thought", label: "THOUGHT", value: draft.thoughtLevel ?? "—", disabled: orchestration },
    { key: "model", label: "MODEL", value: draft.model ?? "—", disabled: orchestration },
  ];

  return (
    <div className={styles.composer}>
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
        {openChip ? (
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
        ) : null}
      </div>

      {draft.attachments.length > 0 ? (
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
        <button type="button" className={styles.iconBtn} aria-label="attachment" onClick={() => fileInputRef.current?.click()}>
          <Icon name="paperclip" size={14} />
        </button>
        <button type="button" className={styles.iconBtn} aria-label="voice (coming in M7)" disabled title="coming in M7">
          <Icon name="mic" size={14} />
        </button>
        <textarea
          className={styles.textarea}
          value={draft.text}
          rows={2}
          placeholder="Type a message…"
          onChange={(event) => patchDraft({ text: event.target.value })}
        />
        {hasRunningTurn ? (
          <button type="button" className={styles.stopBtn} onClick={() => stopMutation.mutate()}>
            ■ STOP
          </button>
        ) : (
          <button
            type="button"
            className={styles.sendBtn}
            disabled={!canSend && !hasRunningTurn}
            onClick={() => sendMutation.mutate()}
          >
            SEND
          </button>
        )}
      </div>
      {hasRunningTurn ? (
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
