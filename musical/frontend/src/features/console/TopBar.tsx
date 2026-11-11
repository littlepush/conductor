import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { AppTopBar } from "../../components/AppTopBar";
import { IconButton } from "../../components/IconButton";
import { Icon } from "../../components/icons";
import { useServerStatus, type ServerStatus } from "../settings/hooks";
import { useFixture } from "../../lib/fixture";
import { SKINS, useUiStore, type Skin } from "../../stores/ui";
import { useServersStore, selectActiveServer } from "../../stores/servers";
import { useTerminalSessionsStore } from "../../stores/terminalSessions";
import type { ConsoleFixture } from "./consoleFixture";
import styles from "./TopBar.module.css";

// S2 顶栏（navigation.md「S2 顶栏」）：外壳与 Logo 组与 S3 共用 AppTopBar（U10 改版统一规格），
// 本组件只装 S2 右侧动作——
// - 在线徽章：按状态分组计数（如 1 ONLINE, 1 RECONNECTING, 1 OFFLINE，无圆点、
//   无总数分母），浮层逐服务器显示状态与延迟，行点击进 S3.1
//   （2026-11-07 断线呈现重设计，Wiki 同名文档 §四-A）；
// - 调色板：皮肤下拉（terminal / phantom / paper），存 conductor.skin；
// - >_：全局终端面板开关（terminalSessions store 内存态，不持久化，
//   刷新默认收起；多实例方案 §4.7）；
// - ⚙：进 S3 设置中心。

/** 点浮层外部关闭：挂在 popover 容器上的 effect（open 变化时绑定 document 监听）。 */
function useCloseOnOutside(open: boolean, ref: React.RefObject<HTMLDivElement | null>, close: () => void) {
  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) {
        close();
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [open, ref, close]);
}

const SKIN_LABELS: Record<Skin, string> = {
  terminal: "terminal",
  phantom: "phantom",
  paper: "paper",
  ember: "ember",
  orchid: "orchid",
  glacier: "glacier",
  dusk: "dusk",
  slate: "slate",
};

/** 徽章分组的展示顺序（严重度递增）与状态词；零计数的状态不显示。 */
const BADGE_SEGMENTS: Array<{ kind: ServerStatus["kind"]; label: string }> = [
  { kind: "online", label: "ONLINE" },
  { kind: "reconnecting", label: "RECONNECTING" },
  { kind: "offline", label: "OFFLINE" },
];

/** 各分组段的语义色（ok / warn / err，取 design-tokens 状态色）。 */
const SEGMENT_STYLES: Record<ServerStatus["kind"], string> = {
  online: "segOnline",
  reconnecting: "segReconnecting",
  offline: "segOffline",
};

export function TopBar() {
  const servers = useServersStore((s) => s.servers);
  const activeServer = useServersStore(selectActiveServer);
  const terminalOpen = useTerminalSessionsStore((s) => s.open);
  const setTerminalOpen = useTerminalSessionsStore((s) => s.setOpen);
  const skin = useUiStore((s) => s.skin);
  const setBuiltInSkin = useUiStore((s) => s.setBuiltInSkin);
  const navigate = useNavigate();

  const fx = useFixture<ConsoleFixture>();
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;
  const status = useServerStatus(servers, fixtureHealth);

  // 徽章文案按状态分组计数（2026-11-07 二次反馈定稿）：每段「<数量> <STATE>」，
  // 段间逗号分隔；零计数状态不显示；各段取状态语义色。旧「后缀取最差状态 +
  // 总数分母」写法在多服务器混合状态下数字与状态词互相矛盾，歧义严重。
  const segments = BADGE_SEGMENTS.map((segment) => ({
    ...segment,
    count: status.filter((item) => item.kind === segment.kind).length,
  })).filter((segment) => segment.count > 0);

  const activeStatus = activeServer
    ? status[servers.findIndex((s) => s.id === activeServer.id)]
    : undefined;
  // 探活成功（online / reconnecting 都携带 info）才显示版本号
  const versionText =
    activeStatus && activeStatus.kind !== "offline" && activeStatus.info
      ? `/ podium v${activeStatus.info.version}`
      : "/ podium";

  const [onlineOpen, setOnlineOpen] = useState(false);
  const [skinOpen, setSkinOpen] = useState(false);
  const onlineRef = useRef<HTMLDivElement>(null);
  const skinRef = useRef<HTMLDivElement>(null);
  // React Compiler 要求手动 memoization 的依赖与推断一致（preserve-manual-
  // memoization）：setState 恒定，写入依赖数组无行为差异
  const closeOnline = useCallback(() => setOnlineOpen(false), [setOnlineOpen]);
  const closeSkin = useCallback(() => setSkinOpen(false), [setSkinOpen]);
  useCloseOnOutside(onlineOpen, onlineRef, closeOnline);
  useCloseOnOutside(skinOpen, skinRef, closeSkin);

  return (
    <AppTopBar
      versionText={versionText}
      actions={
        <>
          <div className={styles.trigger} ref={onlineRef}>
            <button
              type="button"
              className={styles.onlineBadge}
              aria-expanded={onlineOpen}
              onClick={() => setOnlineOpen((v) => !v)}
            >
              {segments.length === 0 ? (
                <span className={styles.segOffline}>0 ONLINE</span>
              ) : (
                segments.map((segment, index) => (
                  <Fragment key={segment.kind}>
                    {index > 0 && <span className={styles.badgeSeparator}>,</span>}
                    <span className={styles[SEGMENT_STYLES[segment.kind]]}>
                      {segment.count} {segment.label}
                    </span>
                  </Fragment>
                ))
              )}
            </button>
            {onlineOpen && (
              <div className={styles.popover}>
                <div className={`${styles.popoverTitle} text-section-title`}>SERVERS</div>
                {servers.map((server, index) => {
                  const state = status[index];
                  const kind = state?.kind ?? "offline";
                  const reconnecting = kind === "reconnecting";
                  const ok = kind === "online";
                  const latency = state?.kind === "online" ? state.latencyMs : null;
                  const meta =
                    latency != null
                      ? `${latency}ms`
                      : reconnecting
                        ? "reconnecting"
                        : ok
                          ? "…"
                          : "offline";
                  return (
                    <button
                      key={server.id}
                      type="button"
                      className={styles.popoverRow}
                      onClick={() => {
                        setOnlineOpen(false);
                        navigate("/settings/servers");
                      }}
                    >
                      <span
                        className={`${styles.rowDot} ${ok ? "" : reconnecting ? styles.rowWarn : styles.offline}`}
                      />
                      <span className={styles.rowName}>{server.name.toLowerCase()}</span>
                      <span
                        className={`${styles.rowMeta} ${ok ? "" : reconnecting ? styles.rowWarn : styles.offline}`}
                      >
                        {meta}
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          <div className={styles.trigger} ref={skinRef}>
            <IconButton
              icon="palette"
              size={15}
              label="Switch skin"
              aria-expanded={skinOpen}
              onClick={() => setSkinOpen((v) => !v)}
            />
            {skinOpen && (
              <div className={styles.popover}>
                <div className={`${styles.popoverTitle} text-section-title`}>SKIN</div>
                {SKINS.map((name) => (
                  <button
                    key={name}
                    type="button"
                    className={`${styles.skinRow} ${skin === name ? styles.active : ""}`}
                    onClick={() => {
                      setBuiltInSkin(name);
                      setSkinOpen(false);
                    }}
                  >
                    <span className={styles.skinCheck}>
                      {skin === name && <Icon name="check" size={11} />}
                    </span>
                    {SKIN_LABELS[name]}
                  </button>
                ))}
              </div>
            )}
          </div>

          <IconButton
            icon="terminal"
            size={15}
            label="Toggle terminal panel"
            className={terminalOpen ? styles.terminalActive : ""}
            onClick={() => setTerminalOpen(!terminalOpen)}
          />

          <IconButton icon="settings" size={15} label="Settings" onClick={() => navigate("/settings")} />
        </>
      }
    />
  );
}
