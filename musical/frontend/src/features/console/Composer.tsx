import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";

import { IconButton } from "../../components/IconButton";
import { Icon } from "../../components/icons";
import { Select, type SelectOption } from "../../components/Select";
import { appendTurn, createSession } from "../../lib/api/sessions";
import { cancelTurn } from "../../lib/api/turns";
import { fetchMetadata } from "../../lib/api/providers";
import { getLastSelected } from "../../lib/api/lastSelected";
import { buildModelOptions } from "../../lib/models";
import { listTemplates } from "../../lib/api/templates";
import { uploadFiles } from "../../lib/api/uploads";
import type { MetadataProviderEntry, ServerEntry, SessionDetail, Template } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import { isTerminalStatus } from "./timeline/model";
import { useTimelineStore } from "./timeline/store";
import { EMPTY_DRAFT, useDraftStore, DRAFT_KEY_BLANK, type Draft } from "../../stores/draft";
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
  uploadLimitMessage,
} from "./sendLogic";
import styles from "./Composer.module.css";
import { ComposerInput, type ComposerInputHandle } from "./ComposerInput";
import { SkillMenu } from "./SkillMenu";
import {
  buildSkillItems,
  filterSkillItems,
  groupSkillItems,
  moveSkillActive,
  type SkillMenuItem,
} from "./skillToken";

// S2 输入区（navigation.md「S2 输入区」）：
// - 五下拉（TEMPLATE / PROVIDER / AGENT / THOUGHT / MODELS）：选项来自 §6 metadata
//   （与 workdir 无关，全局一份，GitLab Issue #47）与 §11 templates；
//   TEMPLATE 排第一且是总开关（2026-11-04 用户定稿）：TEMPLATE = none（单一
//   模式）才进入选 provider 的环节，其余四框可选；选中具体模板（编排模式）时
//   四框全部 disabled、值保留不清空——编排 turn 的模型选择由步骤配置承载，
//   发布参数不下发（api.md §4.2，Issue #21），MODELS 因此从「编排态隐藏」改为
//   常驻渲染 + disabled（五框行稳定不跳动）；选项 = 当前 provider 的
//   models 清单（随 PROVIDER 联动切换，metadata 查询按 serverId 缓存，
//   模型清单从中按 provider 派生）；
// - 📎 附件：单文件 >50 MiB 前置拦截行内提示、不发起请求（api.md §15）；
//   正常文件 POST /api/uploads → chip（uri 记入草稿，发送时构造 resource_link 块）；
// - 发送：首个 turn POST /api/sessions 建会话（S2.4 草稿态），之后追加 turn；
//   忙时发送 → 202 入队（Queue Row 渲染是 U6，本期只正确接收双形态响应）；
// - STOP 取消在途 turn（POST …/turns/{tid}/cancel）；
// - 发送按钮四态定宽 88×29（design-spec §二），⏎ 提交。

interface ComposerProps {
  server: ServerEntry;
  /** null = 空白草稿页（发送才建会话） */
  session: SessionDetail | null;
  draftKey: string;
}

/** 格式化文件大小（附件 chip）：12 KB / 348 KB / 2.1 MB。 */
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
  // 本实例的界面状态键：空白草稿页 "blank"，会话实例 服务器id/会话id。
  // 由 draftKey 推导（组件生命周期内不变），不能用 session——历史会话详情
  // 查询未返回时 session 为 null，键会错算成 blank
  const uiKey =
    draftKey === DRAFT_KEY_BLANK ? BLANK_INSTANCE_KEY : instanceUiKey(server.id, draftKey);
  const saveInstanceUi = useInstanceUiStore((s) => s.save);

  const [inlineError, setInlineError] = useState<string | null>(null);
  const [voiceHint, setVoiceHint] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  // 富文本输入载体（contenteditable，行内技能节点的宿主；自动长高与浮动
  // 滚动拇指随载体迁入 ComposerInput，Composer 只负责弹层状态与发送路由）
  const composerInputRef = useRef<ComposerInputHandle>(null);
  // 焦点记忆（方案 §4.5 / G13）：焦点在输入区时记 true；blur 时若焦点只是
  // 挪到本实例内的其它控件（下拉 / 按钮）记 false，挪到实例外（点侧栏切实例）
  // 则保留 true——切回该实例时把焦点送回输入框，光标位置与选中范围随
  // 组件保持挂载自然保留
  const composerRef = useRef<HTMLDivElement>(null);

  // 语音输入是纯浏览器端能力（差距分析只记录、本期不实施）：浏览器完全
  // 不具备语音能力（无 getUserMedia 也无语音识别 API）时按 U9 走查要求
  // 隐藏麦克风图标；具备能力但功能未实施，点击仍提示不可用（U9 走查确认项）
  const voiceCapable = Boolean(
    typeof navigator !== "undefined" &&
      ((typeof navigator.mediaDevices?.getUserMedia === "function") ||
        "SpeechRecognition" in window ||
        "webkitSpeechRecognition" in window),
  );

  const fx = useFixture<ConsoleFixture>();
  const fixtureMetadata = fx.kind === "on" ? (fx.data.metadata ?? null) : null;
  // settings 系 fixture 的 templates 是 {items: [...]} 形态，控制台需要的是
// Template[]——按数组形态归一，避免混用两种 fixture 形态时崩溃
const fixtureTemplates = fx.kind === "on" ? (Array.isArray(fx.data.templates) ? fx.data.templates : null) : null;
  const fixturePlaceholder = fx.kind === "on" ? (fx.data.composerPlaceholder ?? null) : null;

  // metadata（§6：providers / agents / thought_levels；fixture 态用固定数据）。
  // 采集与 workdir 无关（GitLab Issue #47）：provider / agent / model 清单来自
  // 账号与全局配置，podium 侧全局采集一次全端复用——查询固定不带 workdir，
  // 任何情况下（含空白草稿选了 workdir）选择都不会被采集阻塞，也无需提示。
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

  // useMemo 保持引用稳定：providers 是下方多个 useMemo 的依赖（技能候选等），
  // 每次渲染重建数组会让这些派生值跟着失效
  const providers: MetadataProviderEntry[] = useMemo(
    () => metadata?.providers ?? [],
    [metadata],
  );
  const currentProvider = providers.find((p) => p.provider === draft.provider) ?? null;

  // ---------- 四下拉选项 ----------
  const providerOptions: SelectOption[] = providers.map((p) => ({
    value: p.provider,
    label: p.provider,
    disabled: !p.ok,
  }));

  // AGENT 下拉（G5 去重）：服务商 primary agents 自带 auto 条目时不再合成额外
  // auto 选项，具体规则见 sendLogic.buildAgentOptions
  const agentOptions: SelectOption[] = useMemo(
    () => buildAgentOptions(currentProvider?.agents ?? []),
    [currentProvider],
  );

  const thoughtOptions: SelectOption[] = useMemo(() => {
    const entries = currentProvider?.thought_levels ?? [];
    return entries.map((t) => ({ value: t.value, label: t.name }));
  }, [currentProvider]);

  // MODELS 下拉（Issue #21）：选项 = 当前 provider 的 models 清单（id 即发布参数
  // 的 model 值）；仅 TEMPLATE = none 渲染。走查批 G17：分组规则抽在
  // lib/models.ts（Providers 页 MODELS 列同一口径）——account 前缀条目按模型名
  // 归组、组头注记套餐数、条目右侧注记账户/套餐；无账户重名的 provider 平铺。
  const modelOptions: SelectOption[] = useMemo(() => {
    const entries = currentProvider?.models ?? [];
    return buildModelOptions(entries);
  }, [currentProvider]);

  const templateOptions: SelectOption[] = useMemo(() => {
    const list: Template[] = fixtureTemplates ?? templatesQuery.data?.items ?? [];
    // none 即单一模式（无编排模板），选项只显示 "none"；模板没有版本概念，
    // 选项不带 " v<版本>" 后缀（用户决策，设计稿 S2.4 的 "none (single agent)" /
    // "dev-pipeline v3" 文案作废）
    const base: SelectOption[] = [{ value: SELECT_NONE_OPTION, label: "none" }];
    return base.concat(list.map((t) => ({ value: t.name, label: t.name })));
  }, [fixtureTemplates, templatesQuery.data]);

  // ---------- 技能分词（/ 选择，设计方案 v2《输入框行内技能标签》）----------
  // draft.text 是唯一事实来源：选中技能 = 在光标处插入行内技能节点，节点
  // 序列化回 "/技能名 " 原文（载体见 ComposerInput；解析规则见 skillToken.ts）
  // ——队列任务「编辑」原文回填后节点自然重现。触发面为**任意分词开头**：
  // 光标前是空白（或文本起点）时键入 / 即弹层（v1 只允许文本开头，v2 放开）。
  // 候选与命中都随 PROVIDER 收窄：已选 = 该 provider 的 skills；未选 = 全部
  // ok provider 的并集（选中候选时联动设置 PROVIDER）。编排模式（TEMPLATE ≠
  // none）不触发弹层：编排输入由模板步骤约定承载；分词渲染与 baton 执行期
  // 翻译不分模式。
  const [skillMenuOpen, setSkillMenuOpen] = useState(false);
  const [skillActive, setSkillActive] = useState(0);
  // 当前分词的过滤词（"/" 之后的字符），由 ComposerInput 在输入 / 光标移动
  // 时上报（v1 从整段文本派生；v2 弹层跟随光标所在分词，必须是显式状态）
  const [skillQuery, setSkillQuery] = useState("");
  const skillItems = useMemo(
    () => buildSkillItems(providers, draft.provider),
    [providers, draft.provider],
  );
  const skillNames = useMemo(() => new Set(skillItems.map((item) => item.name)), [skillItems]);
  const filteredSkillItems = useMemo(
    () => filterSkillItems(skillItems, skillQuery),
    [skillItems, skillQuery],
  );
  const skillGroups = useMemo(
    () => groupSkillItems(filteredSkillItems, draft.provider),
    [filteredSkillItems, draft.provider],
  );
  // 过滤词变化（含弹层刚打开）时高亮回到第一项——「渲染期记录上一次的值并
  // 调整状态」模式（React 官方推荐写法，避免在 effect 里同步 setState）
  const [prevSkillQuery, setPrevSkillQuery] = useState(skillQuery);
  if (prevSkillQuery !== skillQuery) {
    setPrevSkillQuery(skillQuery);
    setSkillActive(0);
  }

  const patchDraft = (patch: Partial<Omit<Draft, "updatedAt">>) => {
    setInlineError(null);
    updateDraft(draftKey, patch);
  };

  // ---------- 发送 ----------
  // 在途判定优先看时间线 store（比会话查询更实时；§4.4 活动数据以 store 为准），
  // store 未加载时回退会话详情的 active_turn
  const routeServerId = server.id;
  const latestTurn = useTimelineStore((s) => {
    const timeline = s.sessions[`${routeServerId}/${session?.session_id ?? ""}`];
    const lastId = timeline?.order[timeline.order.length - 1] ?? null;
    return lastId ? (timeline?.turns[lastId]?.turn ?? null) : null;
  });
  const timelineLoaded = useTimelineStore(
    (s) => s.sessions[`${routeServerId}/${session?.session_id ?? ""}`] !== undefined,
  );
  // 终态判定与 timeline model 同一口径（isTerminalStatus，含 incomplete——
  // 崩溃 / 服务重启恢复后的 turn 终态；此前这里的列表漏了它，最后一条
  // turn 是 incomplete 的会话会永远亮着 STOP）
  const turnActive = latestTurn !== null && !isTerminalStatus(latestTurn.status);
  const hasRunningTurn = timelineLoaded
    ? latestTurn !== null && turnActive
    : session?.active_turn != null;

  // 五下拉回显（走查批 G6 定稿规则）：打开已有会话且本地草稿五选择框全空时，
  // 按最近一条 turn 的参数回填（provider / agent / thought / template / model）；
  // 本地草稿已有任一选择值则不覆盖。时间线 store 加载完成后 latestTurn 才有值，
  // 回填自然发生在会话数据就绪时。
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

  // 空白草稿页的「上次选择」回填（api.md §4.7，2026-11-07 用户反馈：新建会话的
  // 五个选择框自动恢复成上次创建时选用的值，不再每次重选）。作用域限定真正的
  // 空白草稿页签（Issue #72 根因 A：已存在会话页在会话详情未返回的加载窗口期
  // session 也是 null，但 draftKey 是该 sid，绝不能在那时被全局记忆污染，否则
  // G6 的全空门槛被关死、会话自己的最近 turn 不再回填）。门槛与 G6 同口径
  // （五框全空才回填，不覆盖手选）；fixture 注入态不触发（保持测试数据确定性）。
  // 记忆里的失效值（模板被删、服务商清单变化）由 sanitizeLastSelected 清成 null。
  // 回填一次性开关（Issue #114）：同一挂载期内每个 server/draftKey 只回填一次。
  // 没有它，用户把 template 清成 none 后草稿回到五框全空、门槛重新满足、effect
  // 重跑，把记忆里的模板写回去——none 永远选不上（记忆只剩 template 非空时必现，
  // provider 可随模板缺省，见 Issue #114 现场分析）。开关按挂载期生效：会话创建
  // 成功会 clearDraft(blank) 并用创建参数刷新记忆缓存（下方 onSuccess），下次进
  // 空白页是新的挂载，开关复位，仍能恢复最新记忆，2026-11-07 功能不受影响。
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
    // 记忆读完即置位（含全空记忆）：本挂载期内不再自动回填，用户此后的
    // 清空 / 改选都由用户自己负责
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
  // 按钮四态（design-spec §二）：执行中只看文本（附件不促变 QUEUE，S2 定稿图
  // STOP + 附件并存形态）；空闲时文本或附件任一可 SEND
  const hasText = draft.text.trim() !== "";
  const hasAnyInput = hasText || draft.attachments.length > 0;
  const buttonState = sendButtonState(hasRunningTurn, hasRunningTurn ? hasText : hasAnyInput);

  const invalidateSessions = () =>
    queryClientHook.invalidateQueries({ queryKey: [server.id, "sessions"] });

  const sendMutation = useMutation({
    mutationFn: async () => {
      const params = buildTurnParams(draft);
      if (!params) {
        throw new Error("empty prompt");
      }
      if (!session) {
        return createSession(server, params);
      }
      // 追加 turn（忙时 202 入队，双形态响应都视为成功提交）
      await appendTurn(server, session.session_id, params);
      return { session_id: session.session_id };
    },
    onSuccess: (result) => {
      if (shouldClearDraftEntirely(Boolean(session))) {
        // 空白草稿首发成功：会话已经建立，草稿整份清掉（含 WORKDIR），
        // 否则侧栏会残留一条 "(blank draft)"（Issue #48）
        clearDraft(DRAFT_KEY_BLANK);
      } else {
        // 已有会话追加发送：只清文本与附件，五个选择框保持选中不清空（走查批 G6 定稿规则）
        updateDraft(draftKey, { text: "", attachments: [] });
      }
      setInlineError(null);
      void invalidateSessions();
      if (!session) {
        // 空白草稿：发送成功才建会话（POST /api/sessions），跳到会话页。
        // 先留一次性贴底信号：新会话实例挂载时首帧填充属于「用户刚发送」，
        // 时间线要贴底跟随流式输出，而不是从顶部开始（Timeline 挂载时消费）
        useTimelineStore.getState().requestFollow(server.id, result.session_id);
        navigate(`/session/${encodeURIComponent(result.session_id)}?server=${server.id}`);
        // 记忆刚被本次创建刷新：直接用本次创建参数写缓存（Issue #72 根因 B——
        // 仅失效会让回到空白页时先读到创建前的旧值，回填门槛一关就停在旧值上）
        queryClientHook.setQueryData(queryKeys.lastSelected(server.id), lastSelectedFromDraft(draft));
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

  // ---------- 技能弹层交互 ----------
  const closeSkillMenu = (clearTemp: boolean) => {
    setSkillMenuOpen(false);
    // Esc = 放弃选择：只删光标所在的未确认 "/过滤词" 分词，其余文本保留
    // （v2 弹层跟随光标所在分词，不再整段清空——多分词场景下尤其必要）
    if (clearTemp) {
      composerInputRef.current?.deleteSlashToken();
    }
  };
  const pickSkill = (item: SkillMenuItem) => {
    // 光标处 "/过滤词" 替换为行内技能节点（ComposerInput 序列化回原文后
    // 自动经 onChange 写回 draft.text）；PROVIDER 未选时联动设为技能所属
    // provider（技能只有发到拥有它的 agent 才可能生效，选中即表达了意图）
    composerInputRef.current?.replaceTokenWithSkill(item.name);
    patchDraft({ provider: draft.provider ?? item.provider });
    setSkillMenuOpen(false);
    composerInputRef.current?.focus();
  };
  /** ComposerInput 上报光标处 "/分词" 过滤词：null = 不在分词形态 → 收起弹层。 */
  const handleSlashToken = (query: string | null) => {
    if (!skillMenuOpen) {
      return;
    }
    if (query === null) {
      setSkillMenuOpen(false);
      return;
    }
    setSkillQuery(query);
  };
  // 弹层打开期间光标所在分词消失（点击别处 / 方向键跳出）→ 收起；无需额外
  // 监听 selectionchange——ComposerInput 在 menuOpen 时自带该监听并走同一回调
  const handleInputKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const composing = event.nativeEvent.isComposing;
    // 弹层打开期间：↑↓ 移动高亮（首尾循环）、Enter/Tab 选中、Esc 放弃并删
    // 当前未确认 "/过滤词" 分词、空格放弃但保留文本（用户可能就想输入 /
    // 开头的路径，如 /etc/hosts）
    if (skillMenuOpen && !composing) {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        setSkillActive((index) => moveSkillActive(index, 1, filteredSkillItems.length));
        return;
      }
      if (event.key === "ArrowUp") {
        event.preventDefault();
        setSkillActive((index) => moveSkillActive(index, -1, filteredSkillItems.length));
        return;
      }
      // ⇧⏎ 不当选候选：放行给换行分支（Issue #74，此前 Shift+Enter 会被
      // 当成"选中候选"插入技能标签或不产生任何效果）
      if (event.key === "Tab" || (event.key === "Enter" && !event.shiftKey)) {
        event.preventDefault();
        const item = filteredSkillItems[skillActive];
        if (item) {
          pickSkill(item);
        }
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        closeSkillMenu(true);
        return;
      }
      if (event.key === " ") {
        setSkillMenuOpen(false);
        return;
      }
    }
    // 触发（v2 定稿）：光标处于分词边界（文本起点或空白之后）键入 / 即弹层，
    // 消息正文中途也能触发；编排模式不弹层；不拦截按键，让 / 正常落入编辑器
    if (
      event.key === "/" &&
      draft.template === null &&
      !composing &&
      composerInputRef.current?.caretAtTokenBoundary()
    ) {
      setSkillMenuOpen(true);
      setSkillQuery("");
      setSkillActive(0);
      return;
    }
    // 输入法选词回车 isComposing 为 true，不能当发送键（否则选词变发送）
    if (event.key === "Enter" && !event.shiftKey && !composing) {
      event.preventDefault();
      handleSend();
    }
  };

  // 点击弹层外 = 关闭弹层、文本保留（不打断思路）；弹层渲染在 composerRef
  // 内部，点它不算外点（行的 onMouseDown 已压住焦点转移，不会触发这里）
  useEffect(() => {
    if (!skillMenuOpen) {
      return;
    }
    const onPointerDown = (event: PointerEvent) => {
      if (composerRef.current && !composerRef.current.contains(event.target as Node)) {
        setSkillMenuOpen(false);
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [skillMenuOpen]);

  // ---------- 附件 ----------
  // 📎 文件选择与剪贴板粘贴（2026-11-03 用户反馈：截图后 ⌘V 直接粘贴）共用
  // 这一条上传链路：50 MiB 前置拦截 → POST /api/uploads → 附件 chip。
  const handlePickFiles = (files: FileList | File[] | null) => {
    if (!files || files.length === 0) {
      return;
    }
    const picked = Array.from(files).map((file, index) => ensurePastedFileName(file, index));
    const oversized = findOversizedFiles(picked);
    if (oversized.length > 0) {
      // 前置拦截：不发起任何请求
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


  const placeholder = fixturePlaceholder ??
    (session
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

        <div className={styles.selectRow}>
          {/* TEMPLATE 排第一且是总开关（2026-11-04 用户定稿）：none（单一模式）
              才解锁后面四框；选中具体模板（编排模式）时四框全部 disabled、
              已选值保留不清空——编排参数由模板步骤配置承载（api.md §4.2） */}
          <Select
            className={styles.select}
            value={draft.template ?? SELECT_NONE_OPTION}
            options={templateOptions}
            forceFocus={fx.kind === "on"}
            prefix={<span className={`${styles.selectLabel} text-field-label`}>TEMPLATE</span>}
            onChange={(value) => patchDraft({ template: value === SELECT_NONE_OPTION ? null : value })}
          />
          <Select
            className={styles.select}
            value={draft.provider}
            options={providerOptions}
            placeholder="provider"
            disabled={selectDisabled("provider", draft)}
            prefix={<span className={`${styles.selectLabel} text-field-label`}>PROVIDER</span>}
            onChange={(value) => {
              // 换 provider 后 agent / thought / model 回退到新 provider 的缺省
              const entry = providers.find((p) => p.provider === value) ?? null;
              const defaultAgent = entry?.agents?.find((a) => a.kind === "primary" && a.default) ?? null;
              const defaultThought = entry?.thought_levels?.find((t) => t.default) ?? null;
              const defaultModel = entry?.models?.find((m) => m.default) ?? null;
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
            // 空态显示映射（G5 拍板方案 B）：draft.agent 为 null 且选项里有服务商
            // 自带 auto 条目时，显示值映射到该条目（显示「Auto」，看起来总是选中）；
            // 只影响显示与选中态，草稿 agent 仍是 null，发送语义不变
            value={agentSelectValue(currentProvider?.agents ?? [], draft.agent)}
            options={agentOptions}
            disabled={selectDisabled("agent", draft)}
            prefix={<span className={`${styles.selectLabel} text-field-label`}>AGENT</span>}
            onChange={(value) => patchDraft({ agent: value === SELECT_NONE_OPTION ? null : value })}
          />
          <Select
            className={styles.select}
            value={draft.thoughtLevel ?? ""}
            options={thoughtOptions}
            placeholder="default"
            disabled={selectDisabled("thought", draft)}
            prefix={<span className={`${styles.selectLabel} text-field-label`}>THOUGHT</span>}
            onChange={(value) => patchDraft({ thoughtLevel: value })}
          />
          {/* MODELS 常驻渲染（原「编排态隐藏」改为 disabled，2026-11-04 用户
              定稿五框全禁用，行稳定不跳动）；发送侧编排 turn 仍不带 model
              （sendLogic.buildTurnParams，api.md §4.2，Issue #21） */}
          <Select
            className={styles.select}
            value={draft.model ?? ""}
            options={modelOptions}
            placeholder="default"
            disabled={selectDisabled("model", draft)}
            prefix={<span className={`${styles.selectLabel} text-field-label`}>MODELS</span>}
            onChange={(value) => patchDraft({ model: value })}
          />
        </div>

        {draft.attachments.length > 0 && (
          <div className={styles.attachRow}>
            {draft.attachments.map((item) => (
              <span key={item.uri} className={styles.attachChip}>
                <Icon name="paperclip" size={11} />
                <span className={styles.attachChipName}>{item.name}</span>
                <span className={styles.attachChipSize}>{formatFileSize(item.size)}</span>
                <button
                  type="button"
                  className={styles.attachRemove}
                  aria-label={`Remove ${item.name}`}
                  onClick={() =>
                    patchDraft({
                      attachments: draft.attachments.filter((a) => a.uri !== item.uri),
                    })
                  }
                >
                  <Icon name="x" size={10} />
                </button>
              </span>
            ))}
          </div>
        )}

        <div className={styles.inputRow}>
          {skillMenuOpen && (
            <SkillMenu
              groups={skillGroups}
              activeIndex={skillActive}
              total={filteredSkillItems.length}
              note={`${filteredSkillItems.length} 个技能 · ↑↓ 选择 · ⏎ 确认 · esc 关闭`}
              emptyMessage={skillItems.length === 0 ? "当前服务商没有可用技能" : "无匹配技能"}
              onPick={pickSkill}
            />
          )}
          <ComposerInput
            ref={composerInputRef}
            value={draft.text}
            skillNames={skillNames}
            placeholder={placeholder}
            menuOpen={skillMenuOpen}
            activeDescendant={
              skillMenuOpen && filteredSkillItems.length > 0
                ? `skill-option-${skillActive}`
                : undefined
            }
            onChange={(text) => patchDraft({ text })}
            onKeyDown={handleInputKeyDown}
            onSlashToken={handleSlashToken}
            onFocus={() => saveInstanceUi(uiKey, { composerFocused: true })}
            onBlur={() => {
              // 焦点挪到本实例内其它控件 = 用户有意离开输入区；挪到实例外
              // （侧栏 / 顶栏 / 另一实例）保留 true，切回时恢复焦点
              if (composerRef.current?.contains(document.activeElement)) {
                saveInstanceUi(uiKey, { composerFocused: false });
              }
            }}
            onPickFiles={handlePickFiles}
          />
          <div className={styles.inputActions}>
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
            <IconButton icon="paperclip" size={15} label="Attach files" onClick={() => fileInputRef.current?.click()} />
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
                  disabled={buttonState === "disabled" || sendMutation.isPending}
                  onClick={handleSend}
                >
                  <Icon name="send-horizontal" size={12} />
                  {buttonState === "queue" ? "QUEUE" : "SEND"}
                </button>
              )}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
