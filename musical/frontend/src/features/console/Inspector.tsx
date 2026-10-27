import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation } from "react-router";

import { IconButton } from "../../components/IconButton";
import { getSession } from "../../lib/api/sessions";
import { listTemplates } from "../../lib/api/templates";
import { useFixture } from "../../lib/fixture";
import { formatTokenCount } from "../../lib/format";
import { queryKeys } from "../../lib/query";
import { DRAFT_KEY_BLANK, EMPTY_DRAFT, useDraftStore } from "../../stores/draft";
import { useServersStore } from "../../stores/servers";
import { usePanelsStore } from "../../stores/panels";
import type { ConsoleFixture } from "./consoleFixture";
import styles from "./Inspector.module.css";

// S2 右栏 inspector（navigation.md「S2 消息区与右侧面板」）：
// TURN / FILES 页签切换 + » 收起（收起态边条由 ConsoleShell 渲染）。
// TURN 面板内容：
// - 空白草稿（#/）：DRAFT 芯片 + 字段占位（turn_id 发送时才分配）+ 草稿模板名；
//   tokens 条只在有数据时渲染（fixture 态复刻设计稿示例数值；真实草稿无用量数据，整块隐藏）。
// - 会话（#/session/:sid）：取会话详情的在途 turn 摘要（时间线本体与完整数据是 U6）。

/** 从 URL 解析当前会话归属（与 Sidebar 同一口径）。 */
function useRouteRef(): { sid: string | null; serverId: string | null } {
  const location = useLocation();
  const match = /^\/session\/([^/]+)$/.exec(location.pathname);
  const serverId = new URLSearchParams(location.search).get("server");
  return { sid: match ? decodeURIComponent(match[1]) : null, serverId };
}

function InspectorBody() {
  const route = useRouteRef();
  const servers = useServersStore((s) => s.servers);
  const activeServerId = useServersStore((s) => s.activeServerId);
  const draft = useDraftStore((s) => s.drafts[DRAFT_KEY_BLANK]) ?? EMPTY_DRAFT;

  const fx = useFixture<ConsoleFixture>();
  const fixtureInspector = fx.kind === "on" ? (fx.data.inspector ?? null) : null;

  const serverId = route.serverId ?? activeServerId;
  const server = servers.find((item) => item.id === serverId) ?? null;
  const isDraft = route.sid === null;

  // 草稿模板 chip 值：模板名 + 版本（GET /api/templates，fixture 态用固定数据）
  const templatesQuery = useQuery({
    queryKey: queryKeys.templates(serverId ?? ""),
    enabled: server !== null && isDraft && fixtureInspector === null && draft.template !== null,
    queryFn: () => listTemplates(server as NonNullable<typeof server>),
  });
  const fixtureTemplates = fx.kind === "on" ? (fx.data.templates ?? null) : null;
  const draftTemplateLabel = useMemo(() => {
    if (!draft.template) {
      return null;
    }
    const templates = fixtureTemplates ?? templatesQuery.data?.items ?? [];
    const found = templates.find((item) => item.name === draft.template);
    return found ? `${found.name} v${found.version}` : draft.template;
  }, [draft.template, fixtureTemplates, templatesQuery.data]);

  // 会话详情（在途 turn 摘要；U6 接管完整字段）
  const sessionQuery = useQuery({
    queryKey: queryKeys.session(serverId ?? "", route.sid ?? ""),
    enabled: server !== null && route.sid !== null && fixtureInspector === null,
    queryFn: () => getSession(server as NonNullable<typeof server>, route.sid as string),
  });
  const activeTurn = sessionQuery.data?.active_turn ?? null;

  // ---------- 空白草稿面板（S2.4 定稿形态） ----------
  if (isDraft) {
    if (fixtureInspector) {
      const usageMax = Math.max(fixtureInspector.usage?.input ?? 0, fixtureInspector.usage?.output ?? 0, 1);
      return (
        <div>
          <div className={`${styles.sectionTitle} text-section-title`}>TURN</div>
          <div className={styles.statusChip}>
            <span className={`${styles.chipDot} ${styles[`chipDot-${fixtureInspector.status.tone}`]}`} />
            {fixtureInspector.status.label}
          </div>
          <div className={styles.fieldRow}>
            <span className={styles.fieldLabel}>turn_id</span>
            <span className={`${styles.fieldValue} ${styles.dim}`}>{fixtureInspector.turnId}</span>
          </div>
          <div className={styles.fieldRow}>
            <span className={styles.fieldLabel}>template</span>
            <span className={styles.fieldValue}>{fixtureInspector.template}</span>
          </div>
          <div className={styles.fieldRow}>
            <span className={styles.fieldLabel}>started</span>
            <span className={`${styles.fieldValue} ${styles.dim}`}>{fixtureInspector.started}</span>
          </div>
          <div className={styles.fieldRow}>
            <span className={styles.fieldLabel}>duration</span>
            <span className={`${styles.fieldValue} ${styles.dim}`}>{fixtureInspector.duration}</span>
          </div>
          {fixtureInspector.usage && (
            <div className={styles.usage}>
              <div className={styles.usageRow}>
                <span className={styles.usageLabel}>tokens in</span>
                <span className={styles.track}>
                  <span className={styles.fill} style={{ width: `${(fixtureInspector.usage.input / usageMax) * 100}%` }} />
                </span>
                <span className={styles.usageValue}>{formatTokenCount(fixtureInspector.usage.input)}</span>
              </div>
              <div className={styles.usageRow}>
                <span className={styles.usageLabel}>tokens out</span>
                <span className={styles.track}>
                  <span className={styles.fill} style={{ width: `${(fixtureInspector.usage.output / usageMax) * 100}%` }} />
                </span>
                <span className={styles.usageValue}>{formatTokenCount(fixtureInspector.usage.output)}</span>
              </div>
            </div>
          )}
        </div>
      );
    }
    return (
      <div>
        <div className={`${styles.sectionTitle} text-section-title`}>TURN</div>
        <div className={styles.statusChip}>
          <span className={styles.chipDot} />
          DRAFT
        </div>
        <div className={styles.fieldRow}>
          <span className={styles.fieldLabel}>turn_id</span>
          <span className={`${styles.fieldValue} ${styles.dim}`}>– (assigned on send)</span>
        </div>
        <div className={styles.fieldRow}>
          <span className={styles.fieldLabel}>template</span>
          <span className={styles.fieldValue}>{draftTemplateLabel ?? "–"}</span>
        </div>
        <div className={styles.fieldRow}>
          <span className={styles.fieldLabel}>started</span>
          <span className={`${styles.fieldValue} ${styles.dim}`}>–</span>
        </div>
        <div className={styles.fieldRow}>
          <span className={styles.fieldLabel}>duration</span>
          <span className={`${styles.fieldValue} ${styles.dim}`}>–</span>
        </div>
      </div>
    );
  }

  // ---------- 会话面板（骨架：在途 turn 摘要；完整渲染 U6） ----------
  const status = activeTurn?.status ?? null;
  const statusTone = !status ? "dim" : status === "failed" || status === "error" ? "err" : "ok";
  return (
    <div>
      <div className={`${styles.sectionTitle} text-section-title`}>TURN</div>
      <div className={styles.statusChip}>
        <span className={`${styles.chipDot} ${styles[`chipDot-${statusTone}`]}`} />
        {(status ?? "idle").toUpperCase()}
      </div>
      <div className={styles.fieldRow}>
        <span className={styles.fieldLabel}>turn_id</span>
        <span className={styles.fieldValue}>{activeTurn?.turn_id ?? "–"}</span>
      </div>
      <div className={styles.fieldRow}>
        <span className={styles.fieldLabel}>template</span>
        <span className={styles.fieldValue}>
          {activeTurn?.template_name
            ? `v${activeTurn.template_version ?? "?"}`
            : "–"}
        </span>
      </div>
      <div className={styles.fieldRow}>
        <span className={styles.fieldLabel}>started</span>
        <span className={styles.fieldValue}>{activeTurn?.started_at?.slice(0, 19).replace("T", " ") ?? "–"}</span>
      </div>
      <div className={styles.fieldRow}>
        <span className={styles.fieldLabel}>duration</span>
        <span className={styles.fieldValue}>
          {activeTurn?.duration_ms != null ? `${(activeTurn.duration_ms / 1000).toFixed(1)}s` : "–"}
        </span>
      </div>
    </div>
  );
}

export function Inspector() {
  const activeServerId = useServersStore((s) => s.activeServerId);
  const collapsedServerId = activeServerId;
  const toggleInspector = usePanelsStore((s) => s.toggleInspector);
  const [tab, setTab] = useState<"turn" | "files">("turn");

  return (
    <div className={styles.panel}>
      <div className={styles.tabRow}>
        <div className={styles.tabs} role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "turn"}
            className={`${styles.tab} ${tab === "turn" ? styles.tabActive : ""}`}
            onClick={() => setTab("turn")}
          >
            TURN
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "files"}
            className={`${styles.tab} ${tab === "files" ? styles.tabActive : ""}`}
            onClick={() => setTab("files")}
          >
            FILES
          </button>
        </div>
        <IconButton
          icon="panel-right-close"
          size={14}
          label="Collapse panel"
          onClick={() => collapsedServerId && toggleInspector(collapsedServerId)}
        />
      </div>
      <div className={`${styles.content} overlay-scroll`}>
        {tab === "turn" ? <InspectorBody /> : <div className={styles.filesEmpty} />}
      </div>
    </div>
  );
}
