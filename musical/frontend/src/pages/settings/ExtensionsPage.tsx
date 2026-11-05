import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "../../components/Button";
import { Drawer } from "../../components/Drawer";
import { Icon } from "../../components/icons";
import { IconButton } from "../../components/IconButton";
import { Segmented } from "../../components/Segmented";
import {
  createCustomAgent,
  createMcpServer,
  deleteCustomAgent,
  deleteMcpServer,
  deleteSkill,
  getAgentsMd,
  getCustomAgent,
  getSyncState,
  listCustomAgents,
  listMcpServers,
  listSkills,
  patchMcpServer,
  putAgentsMdSection,
  putCustomAgent,
  putSkillMd,
  readSkillFile,
  replaceSkill,
  triggerSync,
  uploadSkill,
} from "../../lib/api/extensions";
import type { AgentsMdState, CustomAgentItem, McpServer, McpValue, SkillItem, SyncRun } from "../../lib/api/extensions";
import { fetchMetadata } from "../../lib/api/providers";
import type { MetadataEnvelope } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { formatGeneratedAt } from "../../lib/format";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import styles from "./ExtensionsPage.module.css";

// S3.8 设置 - 扩展配置（designs/web/screens/S3.8-设置-扩展配置.png）：
// 五个区自上而下：同步状态条 → AGENTS.md → MCP SERVERS → SKILLS → CUSTOM AGENTS。
// 数据写成功后 podium 自动触发同步（异步），本页轮询 GET /api/sync 展示结果
// （10s 间隔，页面不可见时停）；「SYNC NOW」是手动触发入口（POST /api/sync）。
// AGENTS.md 的目标文件路径读 metadata 的 config_layout 静态声明（api.md §6）。
// MCP 编辑抽屉（S3.8.1）承载「公共值 + 按 provider 覆盖」机制：页签即值，
// 给出的值完整生效（不与其他页签合并）；自定义 agent 编辑抽屉见 S3.8.2。

/** config_layout 里某维度声明（api.md §6 metadata 静态字段）。 */
interface LayoutTarget {
  path?: string;
  write_mode?: string;
  format?: string;
  key_path?: string[];
}

interface ConfigLayout {
  agents_md?: LayoutTarget | null;
  mcp?: LayoutTarget | null;
  skills?: LayoutTarget | null;
  agents?: LayoutTarget | null;
}

/** AGENTS.md 编辑页签（global + 各 provider）。 */
const AGENTS_MD_CAPTION = "拼接规则：全局段 + 空行 + 差异段";

interface ExtensionsFixtureData {
  sync: {
    running: boolean;
    last: SyncRun | null;
    history: SyncRun[];
  };
  agentsMd: AgentsMdState;
  layouts: Record<string, ConfigLayout>;
  mcp: McpServer[];
  skills: SkillItem[];
  agents: CustomAgentItem[];
}

export function ExtensionsPage() {
  const fx = useFixture<ExtensionsFixtureData>("extensions");
  if (fx.kind === "loading") return null;
  const fixtureData = fx.kind === "on" ? fx.data : null;
  return <ExtensionsBody fixtureData={fixtureData} />;
}

function ExtensionsBody({ fixtureData }: { fixtureData: ExtensionsFixtureData | null }) {
  const activeServer = useServersStore(selectActiveServer);
  const online = activeServer !== null;
  const queryClient = useQueryClient();

  const refreshAll = () => {
    void queryClient.invalidateQueries({ queryKey: ["extensions"] });
  };

  // 同步状态轮询：10s 间隔，页面不可见时停（design §4.9 同步状态条）
  const syncQuery = useQuery({
    queryKey: ["extensions", "sync", activeServer?.id ?? ""],
    enabled: online && fixtureData === null,
    retry: 0,
    refetchInterval: () => (document.visibilityState === "visible" ? 10_000 : false),
    queryFn: async () => {
      if (!activeServer) throw new Error("server not found");
      return getSyncState(activeServer, 10);
    },
  });

  const mcpQuery = useQuery({
    queryKey: ["extensions", "mcp", activeServer?.id ?? ""],
    enabled: online && fixtureData === null,
    retry: 0,
    queryFn: async () => {
      if (!activeServer) throw new Error("server not found");
      return listMcpServers(activeServer);
    },
  });

  const agentsMdQuery = useQuery({
    queryKey: ["extensions", "agents-md", activeServer?.id ?? ""],
    enabled: online && fixtureData === null,
    retry: 0,
    queryFn: async () => {
      if (!activeServer) throw new Error("server not found");
      return getAgentsMd(activeServer);
    },
  });

  const skillsQuery = useQuery({
    queryKey: ["extensions", "skills", activeServer?.id ?? ""],
    enabled: online && fixtureData === null,
    retry: 0,
    queryFn: async () => {
      if (!activeServer) throw new Error("server not found");
      return listSkills(activeServer);
    },
  });

  const agentsQuery = useQuery({
    queryKey: ["extensions", "agents", activeServer?.id ?? ""],
    enabled: online && fixtureData === null,
    retry: 0,
    queryFn: async () => {
      if (!activeServer) throw new Error("server not found");
      return listCustomAgents(activeServer);
    },
  });

  // config_layout（AGENTS.md 页签的目标文件路径）：复用 providers metadata 采集（TTL 300s 缓存）
  const metadataQuery = useQuery({
    queryKey: ["extensions", "metadata", activeServer?.id ?? ""],
    enabled: online && fixtureData === null,
    retry: 0,
    queryFn: async () => {
      if (!activeServer) throw new Error("server not found");
      return fetchMetadata(activeServer);
    },
  });

  const sync = fixtureData
    ? fixtureData.sync
    : syncQuery.data
      ? { running: syncQuery.data.running, last: syncQuery.data.last_run, history: syncQuery.data.history }
      : null;
  const agentsMd = fixtureData ? fixtureData.agentsMd : agentsMdQuery.data ?? null;
  const layouts = fixtureData
    ? fixtureData.layouts
    : extractLayouts(metadataQuery.data?.data ?? null);
  const mcpServers = fixtureData ? fixtureData.mcp : mcpQuery.data?.items ?? [];
  const skills = fixtureData ? fixtureData.skills : skillsQuery.data?.items ?? [];
  const agents = fixtureData ? fixtureData.agents : agentsQuery.data?.items ?? [];

  const [mcpDrawer, setMcpDrawer] = useState<{ mode: "edit" | "create"; server: McpServer | null } | null>(null);
  const [skillDetailId, setSkillDetailId] = useState<string | null>(null);
  const [agentDrawer, setAgentDrawer] = useState<{ mode: "edit" | "create"; item: CustomAgentItem | null } | null>(null);
  const [busy, setBusy] = useState(false);

  const runAction = async (action: () => Promise<unknown>) => {
    if (!activeServer) return;
    setBusy(true);
    try {
      await action();
      refreshAll();
    } finally {
      setBusy(false);
    }
  };

  const handleSyncNow = () => {
    void runAction(async () => {
      if (activeServer) await triggerSync(activeServer);
    });
  };

  const skillDetail = skillDetailId ? skills.find((item) => item.id === skillDetailId) ?? null : null;

  return (
    <div className={styles.page}>
      <div className={styles.title}>EXTENSIONS</div>
      <div className={styles.note}>
        扩展配置统一管理 · MCP / AGENTS.md / skills / 自定义 agent · podium 统一存储，变更后自动同步到各 provider
      </div>

      {/* ── 区一：同步状态条 ── */}
      <SyncBar sync={sync} onSyncNow={handleSyncNow} busy={busy} />

      {/* ── 区二：AGENTS.md ── */}
      <AgentsMdSection
        state={agentsMd}
        layouts={layouts}
        onSave={(section, content) => void runAction(() => putAgentsMdSection(activeServer!, section, content))}
      />

      {/* ── 区三：MCP 服务器 ── */}
      <section className={styles.section}>
        <div className={styles.sectionHead}>
          <span className={styles.sectionLabel}>
            MCP SERVERS <span className={styles.count}>{mcpServers.length}</span>
          </span>
          <span className={styles.spring} />
          <Button variant="ghost" onClick={() => setMcpDrawer({ mode: "create", server: null })}>
            <Icon name="plus" size={12} />
            {"\u00a0"}ADD SERVER
          </Button>
        </div>
        <div className={`${styles.card} ${styles.mcpCard}`}>
          <div className={styles.mcpHead}>
            <span>NAME</span>
            <span>TYPE</span>
            <span>SCOPE</span>
            <span>ENABLED</span>
            <span>UPDATED</span>
          </div>
          {mcpServers.map((server) => (
            <div className={styles.mcpRow} key={server.id} onClick={() => setMcpDrawer({ mode: "edit", server })}>
              <span className={styles.mcpName}>{server.name}</span>
              <span>
                <span className={styles.typeBadge}>{mcpType(server)}</span>
              </span>
              <span className={styles.scopeChips}>
                <ScopeChips server={server} />
              </span>
              <span>
                <span
                  className={`${styles.toggle} ${server.enabled ? styles.toggleOn : ""}`}
                  aria-label={server.enabled ? "enabled" : "disabled"}
                >
                  <span className={styles.toggleKnob} />
                </span>
              </span>
              <span className={styles.cellDim}>{formatGeneratedAt(server.updated_at)}</span>
            </div>
          ))}
          {mcpServers.length === 0 && <div className={styles.empty}>还没有 MCP 服务器 · ADD SERVER 新建</div>}
        </div>
      </section>

      {/* ── 区四：Skills ── */}
      <section className={styles.section}>
        <div className={styles.sectionHead}>
          <span className={styles.sectionLabel}>
            SKILLS <span className={styles.count}>{skills.length}</span>
          </span>
          <span className={styles.spring} />
          <UploadSkillButton onUpload={(file, name) => void runAction(() => uploadSkill(activeServer!, name, file))} />
        </div>
        <div className={styles.card}>
          {skills.map((skill) => (
            <div className={styles.listRow} key={skill.id} onClick={() => setSkillDetailId(skill.id)}>
              <span className={styles.rowName}>{skill.name}</span>
              <span className={styles.rowDesc}>{skill.description || "–"}</span>
              <span className={styles.rowMeta}>
                {skill.file_count ?? "–"} files · {formatGeneratedAt(skill.updated_at)}
              </span>
            </div>
          ))}
          {skills.length === 0 && <div className={styles.empty}>还没有技能包 · UPLOAD SKILL 上传 zip</div>}
        </div>
        <div className={styles.noteLine}>
          分发目标 ~/.agents/skills/ · opencode / kimi / zcode 三家共享，一次写入三家生效
        </div>
      </section>

      {/* ── 区五：自定义 Agent ── */}
      <section className={styles.section}>
        <div className={styles.sectionHead}>
          <span className={styles.sectionLabel}>
            CUSTOM AGENTS <span className={styles.count}>{agents.length}</span>
          </span>
          <span className={styles.spring} />
          <Button variant="ghost" onClick={() => setAgentDrawer({ mode: "create", item: null })}>
            <Icon name="plus" size={12} />
            {"\u00a0"}NEW AGENT
          </Button>
        </div>
        <div className={styles.card}>
          {agents.map((agent) => (
            <div className={styles.listRow} key={agent.id} onClick={() => setAgentDrawer({ mode: "edit", item: agent })}>
              <span className={styles.rowName}>{agent.name}</span>
              <span className={styles.rowDesc}>{agent.description || "–"}</span>
              <span className={styles.rowMeta}>{formatGeneratedAt(agent.updated_at)}</span>
            </div>
          ))}
          {agents.length === 0 && <div className={styles.empty}>还没有自定义 agent · NEW AGENT 新建</div>}
        </div>
        <div className={styles.noteLine}>仅 opencode 支持自定义 agent · 分发到 ~/.config/opencode/agents/</div>
      </section>

      {/* ── 抽屉：MCP 编辑 / 新建（S3.8.1）；key = 目标条目，打开即重挂载初始化 ── */}
      {mcpDrawer && (
      <McpDrawer
        key={mcpDrawer.server?.id ?? "create"}
        server={mcpDrawer.server}
        busy={busy}
        layouts={layouts}
        onClose={() => setMcpDrawer(null)}
        onSave={async (server, payload) => {
          await runAction(async () => {
            if (server === null) {
              await createMcpServer(activeServer!, payload);
            } else {
              await patchMcpServer(activeServer!, server.id, payload);
            }
          });
        }}
        onDelete={async (server) => {
          await runAction(() => deleteMcpServer(activeServer!, server.id));
          setMcpDrawer(null);
        }}
      />
      )}

      {/* ── 抽屉：技能详情 ── */}
      <SkillDetailDrawer
        skill={skillDetail}
        busy={busy}
        onClose={() => setSkillDetailId(null)}
        onReplace={async (file) => {
          if (skillDetail) await runAction(() => replaceSkill(activeServer!, skillDetail.id, file));
        }}
        onSaveMd={async (content) => {
          if (skillDetail) await runAction(() => putSkillMd(activeServer!, skillDetail.id, content));
        }}
        onDelete={async () => {
          if (skillDetail) {
            await runAction(() => deleteSkill(activeServer!, skillDetail.id));
            setSkillDetailId(null);
          }
        }}
      />

      {/* ── 抽屉：自定义 agent 编辑（S3.8.2）── */}
      <AgentDrawer
        state={agentDrawer}
        busy={busy}
        onClose={() => setAgentDrawer(null)}
        onSave={async (item, name, content) => {
          await runAction(async () => {
            if (item === null) {
              await createCustomAgent(activeServer!, name, content);
            } else {
              await putCustomAgent(activeServer!, item.id, content);
            }
          });
          setAgentDrawer(null);
        }}
        onDelete={async (item) => {
          await runAction(() => deleteCustomAgent(activeServer!, item.id));
          setAgentDrawer(null);
        }}
      />
    </div>
  );
}

// ---- 区一：同步状态条 ----

const STATUS_LABEL: Record<string, string> = {
  success: "success",
  partial: "partial",
  failed: "failed",
  running: "RUNNING",
};

function SyncBar({
  sync,
  onSyncNow,
  busy,
}: {
  sync: ExtensionsFixtureData["sync"] | null;
  onSyncNow: () => void;
  busy: boolean;
}) {
  const last = sync?.last ?? null;
  const running = sync?.running ?? false;
  const status = running ? "running" : last?.status ?? null;
  const providers = last?.result?.providers ?? [];
  return (
    <div className={styles.syncBar}>
      <span className={`${styles.syncDot} ${status === "failed" ? styles.dotErr : styles.dotOk}`} />
      <span className={`${styles.syncText} ${status === "failed" ? styles.textErr : styles.textOk}`}>
        {status && last
          ? `LAST SYNC ${formatGeneratedAt(last.started_at)} · ${STATUS_LABEL[status] ?? status}`
          : "尚未同步 · 保存任意配置后自动触发"}
      </span>
      <span className={styles.syncChips}>
        {providers.map((provider) => (
          <span
            className={`${styles.syncChip} ${provider.ok ? "" : styles.syncChipErr}`}
            key={provider.provider}
            title={provider.error ?? provider.targets.map((t) => `${t.kind} ${t.action}`).join(" · ")}
          >
            {provider.provider} {provider.ok ? "ok" : "failed"}
          </span>
        ))}
      </span>
      <span className={styles.syncSummary}>
        {last?.result?.providers.length ? `${last.result.providers.length} providers` : ""}
      </span>
      <span className={styles.spring} />
      <Button variant="ghost" onClick={onSyncNow} disabled={busy || running}>
        <Icon name="refresh-cw" size={12} />
        {"\u00a0"}SYNC NOW
      </Button>
    </div>
  );
}

// ---- 区二：AGENTS.md ----

function AgentsMdSection({
  state,
  layouts,
  onSave,
}: {
  state: AgentsMdState | null;
  layouts: Record<string, ConfigLayout>;
  onSave: (section: string, content: string) => void;
}) {
  // 页签顺序固定为 opencode / kimi / zcode（与 baton 布局表顺序一致，设计稿同序）；
  // 未来接入新 provider 时在末尾追加
  const providers = useMemo(() => {
    // 页签顺序固定为 opencode / kimi / zcode（与 baton 布局表顺序一致，设计稿同序）；
    // 未来接入新 provider 时在末尾追加
    const order = ["opencode", "kimi", "zcode"];
    return Object.keys(layouts)
      .filter((name) => layouts[name]?.agents_md?.path)
      .sort((a, b) => {
        const ia = order.indexOf(a);
        const ib = order.indexOf(b);
        return (ia === -1 ? order.length : ia) - (ib === -1 ? order.length : ib);
      });
  }, [layouts]);
  const tabs = useMemo(() => ["global", ...providers], [providers]);
  const [active, setActive] = useState("global");
  const content = state ? (active === "global" ? state.global.content : state.providers[active]?.content ?? "") : "";
  const updated = state ? (active === "global" ? state.global.updated_at : state.providers[active]?.updated_at ?? null) : null;
  const pathLabel = active === "global" ? "podium 统一存储（无原生文件）" : layouts[active]?.agents_md?.path ?? "–";
  return (
    <section className={styles.section}>
      <div className={styles.sectionHead}>
        <span className={styles.sectionLabel}>
          AGENTS.md · 全局指令 <span className={styles.count}>{tabs.length}</span>
        </span>
      </div>
      <div className={`${styles.card} ${styles.agentsCard}`}>
        <div className={styles.tabsRow}>
          <div className={styles.tabs}>
            {tabs.map((tab) => (
              <button
                key={tab}
                type="button"
                className={`${styles.tab} ${tab === active ? styles.tabActive : ""}`}
                onClick={() => setActive(tab)}
              >
                {tab}
              </button>
            ))}
          </div>
          <span className={styles.tabsPath} title={pathLabel}>
            {active === "global" ? "global → " : `${active} → `}
            {pathLabel}
          </span>
        </div>
        <div className={styles.agentsCaption}>{AGENTS_MD_CAPTION}</div>
        <AgentsMdEditor key={active} content={content} updated={updated} onSave={onSave} section={active} />
      </div>
    </section>
  );
}

/** 编辑器子组件：key = 页签，切页签整体重挂载（草稿天然重置，每页签独立保存）。 */
function AgentsMdEditor({
  content,
  updated,
  section,
  onSave,
}: {
  content: string;
  updated: string | null;
  section: string;
  onSave: (section: string, content: string) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const value = draft ?? content;
  const dirty = draft !== null && draft !== content;
  return (
    <>
      <textarea
        className={`${styles.editor} ${styles.agentsEditor}`}
        value={value}
        spellCheck={false}
        onChange={(event) => setDraft(event.target.value)}
        aria-label={`AGENTS.md ${section}`}
      />
      <div className={styles.editorFoot}>
        <span className={styles.cellDim}>
          {value ? value.split("\n").length : 0} 行 · {value.length} 字符
          {updated ? ` · 上次保存 ${formatGeneratedAt(updated)}` : ""}
        </span>
        <span className={styles.spring} />
        <Button variant="primary" onClick={() => onSave(section, value)} disabled={!dirty}>
          SAVE
        </Button>
      </div>
    </>
  );
}

// ---- 区三辅助：类型 / 范围 chips ----

function mcpType(server: McpServer): string {
  const value = server.base ?? Object.values(server.overrides)[0] ?? null;
  return value?.type ?? "–";
}

function ScopeChips({ server }: { server: McpServer }) {
  if (server.base) {
    return <span className={`${styles.scopeChip} ${styles.scopeChipAll}`}>ALL · base</span>;
  }
  return (
    <>
      {Object.keys(server.overrides).map((name) => (
        <span className={styles.scopeChip} key={name}>
          {name}
        </span>
      ))}
    </>
  );
}

// ---- MCP 编辑抽屉（S3.8.1：公共信息 + 值页签组 + 两种 type 形态）----

interface ValueDraft {
  type: "stdio" | "http";
  url: string;
  headers: { key: string; value: string }[];
  commandLines: string;
  env: { key: string; value: string }[];
}

const EMPTY_VALUE: ValueDraft = { type: "http", url: "", headers: [], commandLines: "", env: [] };

function toDraft(value: McpValue | null): ValueDraft {
  if (!value) return { ...EMPTY_VALUE };
  return {
    type: value.type,
    url: value.url ?? "",
    headers: Object.entries(value.headers ?? {}).map(([key, v]) => ({ key, value: v })),
    commandLines: (value.command ?? []).join("\n"),
    env: Object.entries(value.env ?? {}).map(([key, v]) => ({ key, value: v })),
  };
}

function fromDraft(draft: ValueDraft): McpValue {
  const headers = kvPairs(draft.headers);
  const env = kvPairs(draft.env);
  if (draft.type === "http") {
    return { type: "http", url: draft.url.trim(), ...(headers ? { headers } : {}) };
  }
  const command = draft.commandLines
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
  return { type: "stdio", command, ...(env ? { env } : {}) };
}

function kvPairs(pairs: { key: string; value: string }[]): Record<string, string> | null {
  const map: Record<string, string> = {};
  for (const pair of pairs) {
    if (pair.key.trim()) map[pair.key.trim()] = pair.value;
  }
  return Object.keys(map).length > 0 ? map : null;
}

function mcpTabsOf(server: McpServer | null): { key: string; label: string; isBase: boolean }[] {
  if (!server) return [{ key: "base", label: "公共值", isBase: true }];
  const overrideTabs = Object.keys(server.overrides).map((key) => ({ key, label: key, isBase: false }));
  return [{ key: "base", label: "公共值", isBase: true }, ...overrideTabs];
}

function mcpDraftsOf(server: McpServer | null): Record<string, ValueDraft> {
  if (!server) return { base: { ...EMPTY_VALUE } };
  return {
    base: toDraft(server.base),
    ...Object.fromEntries(Object.entries(server.overrides).map(([key, value]) => [key, toDraft(value)])),
  };
}

function McpDrawer({
  server,
  busy,
  layouts,
  onClose,
  onSave,
  onDelete,
}: {
  /** null = 新建态；否则编辑该条目（props 直初始化；父组件用 key 重挂载切换目标）。 */
  server: McpServer | null;
  busy: boolean;
  layouts: Record<string, ConfigLayout>;
  onClose: () => void;
  onSave: (server: McpServer | null, payload: { name: string; base: McpValue | null; overrides: Record<string, McpValue>; enabled: boolean }) => Promise<void>;
  onDelete: (server: McpServer) => Promise<void>;
}) {
  const providerNames = useMemo(() => Object.keys(layouts).sort(), [layouts]);
  const [name, setName] = useState(server?.name ?? "");
  const [enabled, setEnabled] = useState(server?.enabled ?? true);
  // 值页签：base（公共值）+ 每个 provider 一个覆盖页签；页签即值，给出的值完整生效
  const [tabs, setTabs] = useState(mcpTabsOf(server));
  const [activeTab, setActiveTab] = useState(() => {
    if (!server) return "base";
    return server.base ? "base" : Object.keys(server.overrides)[0] ?? "base";
  });
  const [drafts, setDrafts] = useState(mcpDraftsOf(server));
  const [confirmDelete, setConfirmDelete] = useState(false);

  const activeDraft = drafts[activeTab] ?? { ...EMPTY_VALUE };
  const hasBase = tabs.some((tab) => tab.isBase && draftComplete(drafts[tab.key]));
  const overrideTabs = tabs.filter((tab) => !tab.isBase);
  // 值结构校验（前端预校验；服务端两层校验为准）
  const draftValid = (draft: ValueDraft): boolean => {
    if (draft.type === "http") return draft.url.trim().length > 0;
    return draft.commandLines.trim().length > 0;
  };
  const canSave =
    !busy &&
    /^[a-z][a-z0-9-]{0,63}$/.test(name) &&
    ((drafts.base && draftValid(drafts.base)) || overrideTabs.some((tab) => draftValid(drafts[tab.key] ?? EMPTY_VALUE)));

  const setDraft = (key: string, patch: Partial<ValueDraft>) => {
    setDrafts((prev) => ({ ...prev, [key]: { ...(prev[key] ?? EMPTY_VALUE), ...patch } }));
  };

  const removeOverrideTab = (key: string) => {
    setTabs((prev) => prev.filter((tab) => tab.key !== key));
    setDrafts((prev) => {
      const next = { ...prev };
      delete next[key];
      return next;
    });
    if (activeTab === key) setActiveTab("base");
  };

  const handleSave = async () => {
    const base = tabs.find((tab) => tab.isBase);
    const baseValue = base && draftComplete(drafts[base.key]) ? fromDraft(drafts[base.key]) : null;
    const overrides: Record<string, McpValue> = {};
    for (const tab of overrideTabs) {
      const draft = drafts[tab.key];
      if (draft && draftValid(draft)) overrides[tab.key] = fromDraft(draft);
    }
    await onSave(server, { name, base: baseValue, overrides, enabled });
    onClose();
  };

  return (
    <Drawer open onClose={onClose} width={360} className={styles.drawer}>
      <div className={styles.drawerHead}>
        <span className={styles.drawerTitle}>{server ? "EDIT MCP SERVER" : "ADD MCP SERVER"}</span>
        <IconButton icon="x" size={13} label="Close" onClick={onClose} />
      </div>
      <div className={styles.drawerForm}>
        <label className={styles.fieldLabel}>name</label>
        <input
          className={styles.input}
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="如 penpot"
          aria-label="MCP server name"
        />
        <div className={styles.enabledRow}>
          <span className={styles.fieldLabel}>enabled</span>
          <span className={styles.spring} />
          <button
            type="button"
            className={`${styles.toggle} ${enabled ? styles.toggleOn : ""}`}
            onClick={() => setEnabled((prev) => !prev)}
            aria-label="enabled"
          >
            <span className={styles.toggleKnob} />
          </button>
        </div>
        <div className={styles.fieldHint}>暂停分发请关此开关（目标文件保留上次写入不动）</div>

        <div className={styles.fieldLabel}>值 · 公共值 + 按 provider 覆盖</div>
        <div className={styles.tabsRow}>
          <div className={styles.tabs}>
            {tabs.map((tab) => (
              <button
                key={tab.key}
                type="button"
                className={`${styles.tab} ${tab.key === activeTab ? styles.tabActive : ""}`}
                onClick={() => setActiveTab(tab.key)}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>
        <Segmented
          items={[
            { key: "stdio", label: "STDIO" },
            { key: "http", label: "HTTP" },
          ]}
          active={activeDraft.type}
          onChange={(key) => setDraft(activeTab, { type: key as "stdio" | "http" })}
          ariaLabel="MCP entry type"
          className={styles.typeSeg}
        />
        {activeDraft.type === "http" ? (
          <>
            <label className={styles.fieldLabel}>url</label>
            <input
              className={styles.input}
              value={activeDraft.url}
              onChange={(event) => setDraft(activeTab, { url: event.target.value })}
              placeholder="https://…"
            />
            <KvEditor label="headers" pairs={activeDraft.headers} onChange={(pairs) => setDraft(activeTab, { headers: pairs })} />
          </>
        ) : (
          <>
            <label className={styles.fieldLabel}>command（字符串数组，一行一段）</label>
            <textarea
              className={styles.editor}
              value={activeDraft.commandLines}
              spellCheck={false}
              rows={3}
              onChange={(event) => setDraft(activeTab, { commandLines: event.target.value })}
            />
            <KvEditor label="env" pairs={activeDraft.env} onChange={(pairs) => setDraft(activeTab, { env: pairs })} />
          </>
        )}
        <div className={styles.overrideActions}>
          {!activeTabIsBase(activeTab) && (
            <button type="button" className={styles.dangerBtn} onClick={() => removeOverrideTab(activeTab)}>
              删除此覆盖
            </button>
          )}
          <span className={styles.spring} />
          {providerNames
            .filter((provider) => !tabs.some((tab) => tab.key === provider))
            .map((provider) => (
              <button
                key={provider}
                type="button"
                className={styles.addOverrideBtn}
                onClick={() => {
                  setTabs((prev) => [...prev, { key: provider, label: provider, isBase: false }]);
                  setDrafts((prev) => ({ ...prev, [provider]: { ...EMPTY_VALUE } }));
                  setActiveTab(provider);
                }}
              >
                + {provider} 覆盖
              </button>
            ))}
        </div>
        <div className={styles.fieldHint}>
          页签即值，给出的值完整生效（不与其他页签合并）· 删除某覆盖页签 = 该家退出分发范围
        </div>
      </div>
      <div className={styles.drawerFoot}>
        {server && confirmDelete ? (
          <button type="button" className={styles.dangerBtn} disabled={busy} onClick={() => void onDelete(server)}>
            确认删除（将从各 provider 配置移除）
          </button>
        ) : (
          <Button variant="primary" onClick={() => void handleSave()} disabled={!canSave} className={styles.saveBtn}>
            SAVE
          </Button>
        )}
        {server && !confirmDelete && (
          <button type="button" className={styles.linkDanger} onClick={() => setConfirmDelete(true)}>
            DELETE SERVER
          </button>
        )}
        <div className={styles.fieldHint}>
          {hasBase || overrideTabs.length > 0
            ? "base 与 overrides 至少留一：只剩最后一个值页签时不可删除"
            : "暂停分发请用启用开关，彻底移除请删除条目"}
        </div>
      </div>
    </Drawer>
  );
}

function activeTabIsBase(key: string): boolean {
  return key === "base";
}

function draftComplete(draft: ValueDraft | undefined): boolean {
  if (!draft) return false;
  if (draft.type === "http") return draft.url.trim().length > 0;
  return draft.commandLines.trim().length > 0;
}

function KvEditor({
  label,
  pairs,
  onChange,
}: {
  label: string;
  pairs: { key: string; value: string }[];
  onChange: (pairs: { key: string; value: string }[]) => void;
}) {
  return (
    <div>
      <div className={styles.fieldLabel}>{label}</div>
      {pairs.map((pair, index) => (
        <div className={styles.kvRow} key={index}>
          <input
            className={styles.kvInput}
            value={pair.key}
            placeholder="key"
            onChange={(event) => {
              const next = [...pairs];
              next[index] = { ...pair, key: event.target.value };
              onChange(next);
            }}
          />
          <input
            className={styles.kvInput}
            value={pair.value}
            placeholder="value"
            onChange={(event) => {
              const next = [...pairs];
              next[index] = { ...pair, value: event.target.value };
              onChange(next);
            }}
          />
          <button
            type="button"
            className={styles.kvRemove}
            aria-label={`remove ${pair.key || "entry"}`}
            onClick={() => onChange(pairs.filter((_, i) => i !== index))}
          >
            <Icon name="x" size={10} />
          </button>
        </div>
      ))}
      <button type="button" className={styles.kvAdd} onClick={() => onChange([...pairs, { key: "", value: "" }])}>
        key : value ⏎ 添加…
      </button>
    </div>
  );
}

// ---- 技能详情抽屉 ----

function SkillDetailDrawer({
  skill,
  busy,
  onClose,
  onReplace,
  onSaveMd,
  onDelete,
}: {
  skill: SkillItem | null;
  busy: boolean;
  onClose: () => void;
  onReplace: (file: File) => Promise<void>;
  onSaveMd: (content: string) => Promise<void>;
  onDelete: () => Promise<void>;
}) {
  const activeServer = useServersStore(selectActiveServer);
  const [detail, setDetail] = useState<{ files: { path: string; size: number }[] } | null>(null);
  const [md, setMd] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  useEffect(() => {
    if (!skill || !activeServer) return;
    void (async () => {
      const { getSkillDetail } = await import("../../lib/api/extensions");
      const data = await getSkillDetail(activeServer, skill.id);
      setDetail(data);
      const text = await readSkillFile(activeServer, skill.id, "SKILL.md");
      setMd(text);
    })().catch(() => {
      setDetail(null);
    });
  }, [skill, activeServer]);

  if (!skill) return null;
  return (
    <Drawer open onClose={onClose} width={520} className={styles.drawer}>
      <div className={styles.drawerHead}>
        <span className={styles.drawerTitle}>SKILL · {skill.name}</span>
        <IconButton icon="x" size={13} label="Close" onClick={onClose} />
      </div>
      <div className={styles.drawerForm}>
        <div className={styles.fieldHint}>{skill.description || "–"}</div>
        <div className={styles.fieldLabel}>文件清单</div>
        <div className={styles.fileList}>
          {(detail?.files ?? [{ path: "SKILL.md", size: 0 }]).map((file) => (
            <span className={styles.fileRow} key={file.path}>
              {file.path} <span className={styles.cellDim}>{file.size} B</span>
            </span>
          ))}
        </div>
        <div className={styles.fieldLabel}>SKILL.md（在线编辑；name 必须保持不变）</div>
        <textarea
          className={styles.editor}
          value={md ?? ""}
          spellCheck={false}
          rows={12}
          onChange={(event) => setMd(event.target.value)}
        />
        <label className={styles.uploadLabel}>
          <input
            type="file"
            accept=".zip"
            hidden
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void onReplace(file);
            }}
          />
          <Button variant="ghost">
            <Icon name="download" size={12} />
            {"\u00a0"}全量替换（zip）
          </Button>
        </label>
      </div>
      <div className={styles.drawerFoot}>
        {confirmDelete ? (
          <button type="button" className={styles.dangerBtn} disabled={busy} onClick={() => void onDelete()}>
            确认删除（下一轮同步从共享目录移除）
          </button>
        ) : (
          <>
            <span className={styles.spring} />
            <button type="button" className={styles.linkDanger} onClick={() => setConfirmDelete(true)}>
              DELETE
            </button>
            <Button variant="primary" disabled={busy || md === null} onClick={() => void onSaveMd(md ?? "")}>
              SAVE SKILL.MD
            </Button>
          </>
        )}
      </div>
    </Drawer>
  );
}

// ---- 自定义 agent 编辑抽屉（S3.8.2：markdown 编辑器）----

function AgentDrawer({
  state,
  busy,
  onClose,
  onSave,
  onDelete,
}: {
  state: { mode: "edit" | "create"; item: CustomAgentItem | null } | null;
  busy: boolean;
  onClose: () => void;
  onSave: (item: CustomAgentItem | null, name: string, content: string) => Promise<void>;
  onDelete: (item: CustomAgentItem) => Promise<void>;
}) {
  const activeServer = useServersStore(selectActiveServer);
  const item = state?.item ?? null;
  const [name, setName] = useState(item?.name ?? "");
  const [content, setContent] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);

  useEffect(() => {
    if (!item || !activeServer) return;
    void (async () => {
      const detail = await getCustomAgent(activeServer, item.id);
      setContent(detail.content);
    })().catch(() => setContent(""));
  }, [item, activeServer]);

  if (state === null) return null;
  // 创建时 name 可编辑；编辑时 name 不可变（frontmatter name 必须与注册名一致）
  const canSave =
    !busy && content.trim().length > 0 && (item !== null || /^[a-z][a-z0-9-]{0,63}$/.test(name));
  return (
    <Drawer open onClose={onClose} width={360} className={styles.drawer}>
      <div className={styles.drawerHead}>
        <span className={styles.drawerTitle}>
          {item ? `EDIT CUSTOM AGENT · ${item.name}` : "NEW CUSTOM AGENT"}
        </span>
        <IconButton icon="x" size={13} label="Close" onClick={onClose} />
      </div>
      <div className={styles.drawerForm}>
        <label className={styles.fieldLabel}>name（与 frontmatter name 一致，创建后不可变）</label>
        <input
          className={styles.input}
          value={item ? item.name : name}
          disabled={item !== null}
          onChange={(event) => setName(event.target.value)}
          placeholder="如 archer"
        />
        <div className={styles.fieldLabel}>content · markdown（frontmatter + 正文提示词）</div>
        <textarea
          className={styles.editor}
          value={content}
          spellCheck={false}
          rows={16}
          onChange={(event) => setContent(event.target.value)}
          placeholder={"---\nname: archer\ndescription: …\n---\n提示词正文"}
        />
        <div className={styles.fieldHint}>
          description 必填（提取自 frontmatter 存列）· 分发到 ~/.config/opencode/agents/
        </div>
      </div>
      <div className={styles.drawerFoot}>
        {item && confirmDelete ? (
          <button type="button" className={styles.dangerBtn} disabled={busy} onClick={() => void onDelete(item)}>
            确认删除（下一轮同步从 agents 目录移除）
          </button>
        ) : (
          <>
            {item && (
              <button type="button" className={styles.linkDanger} onClick={() => setConfirmDelete(true)}>
                DELETE
              </button>
            )}
            <span className={styles.spring} />
            <Button variant="primary" disabled={!canSave} onClick={() => void onSave(item, name, content)}>
              SAVE
            </Button>
          </>
        )}
      </div>
    </Drawer>
  );
}

// ---- 上传按钮（区四）----

function UploadSkillButton({ onUpload }: { onUpload: (file: File, name: string) => void }) {
  const [error, setError] = useState<string | null>(null);
  return (
    <span>
      <label className={styles.uploadLabel}>
        <input
          type="file"
          accept=".zip"
          hidden
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (!file) return;
            // 前端预校验：分发名取 zip 文件名（去扩展名，按分发名形态收敛）
            const derived = file.name.replace(/\.zip$/i, "").toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-+|-+$/g, "");
            if (!/^[a-z][a-z0-9-]{0,63}$/.test(derived)) {
              setError(`zip 文件名无法推导分发名（得到 ${derived || "空"}）`);
              return;
            }
            setError(null);
            onUpload(file, derived);
            event.target.value = "";
          }}
        />
        <Button variant="ghost">
          <Icon name="download" size={12} />
          {"\u00a0"}UPLOAD SKILL
        </Button>
      </label>
      {error && <span className={styles.textErr}>{error}</span>}
    </span>
  );
}

// ---- layout 提取（metadata 信封 → provider → config_layout）----

function extractLayouts(envelope: MetadataEnvelope | null): Record<string, ConfigLayout> {
  const layouts: Record<string, ConfigLayout> = {};
  for (const entry of envelope?.providers ?? []) {
    if (entry.provider && typeof entry.config_layout === "object" && entry.config_layout !== null) {
      layouts[entry.provider] = entry.config_layout as ConfigLayout;
    }
  }
  return layouts;
}
