import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { IconButton } from "../../components/IconButton";
import { Icon } from "../../components/icons";
import { LogoMark17 } from "../../components/logo/LogoMark17";
import { useServersHealth } from "../settings/hooks";
import { useFixture } from "../../lib/fixture";
import { SKINS, useUiStore, type Skin } from "../../stores/ui";
import { useServersStore, selectActiveServer } from "../../stores/servers";
import { usePanelsStore, selectPanels } from "../../stores/panels";
import type { ConsoleFixture } from "./consoleFixture";
import styles from "./TopBar.module.css";

// S2 顶栏（navigation.md「S2 顶栏」）：
// - CONDUCTOR logo + podium 版本号（当前服务器 health，离线则只留名字）；
// - 在线徽章：聚合各服务器连接状态的浮层，行点击进 S3.1；
// - 调色板：皮肤下拉（terminal / phantom / paper），存 conductor.skin；
// - >_：全局终端面板开关占位——U5 只落 conductor.panels 键位记忆，终端本体 U7 接入；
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
};

export function TopBar() {
  const servers = useServersStore((s) => s.servers);
  const activeServer = useServersStore(selectActiveServer);
  const activeServerId = activeServer?.id ?? null;
  const terminalOpen = usePanelsStore((s) => selectPanels(s, activeServerId).terminalOpen);
  const toggleTerminal = usePanelsStore((s) => s.toggleTerminal);
  const skin = useUiStore((s) => s.skin);
  const setSkin = useUiStore((s) => s.setSkin);
  const navigate = useNavigate();

  const fx = useFixture<ConsoleFixture>();
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;
  const health = useServersHealth(servers, fixtureHealth);

  const online = health.filter((h) => h.kind === "ok").length;
  // 在线徽章配色：全部离线才红（设计稿 S2.4 为 2/3 仍绿色）；部分在线保持绿
  const badgeKind = online === 0 ? "none" : "all";

  const version = activeServer
    ? health[servers.findIndex((s) => s.id === activeServer.id)]
    : undefined;
  const versionText =
    version?.kind === "ok" ? `/ podium v${version.info.version}` : "/ podium";

  const [onlineOpen, setOnlineOpen] = useState(false);
  const [skinOpen, setSkinOpen] = useState(false);
  const onlineRef = useRef<HTMLDivElement>(null);
  const skinRef = useRef<HTMLDivElement>(null);
  const closeOnline = useCallback(() => setOnlineOpen(false), []);
  const closeSkin = useCallback(() => setSkinOpen(false), []);
  useCloseOnOutside(onlineOpen, onlineRef, closeOnline);
  useCloseOnOutside(skinOpen, skinRef, closeSkin);

  return (
    <header className={styles.topbar}>
      <div className={styles.brand}>
        <span className={styles.logo}>
          <LogoMark17 />
        </span>
        <span className={styles.brandName}>CONDUCTOR</span>
        <span className={styles.version}>{versionText}</span>
      </div>

      <div className={styles.spacer} />

      <div className={styles.actions}>
        <div className={styles.trigger} ref={onlineRef}>
          <button
            type="button"
            className={`${styles.onlineBadge} ${badgeKind === "none" ? styles.none : ""}`}
            aria-expanded={onlineOpen}
            onClick={() => setOnlineOpen((v) => !v)}
          >
            <span className={styles.badgeDot} />
            {online}/{servers.length} ONLINE
          </button>
          {onlineOpen && (
            <div className={styles.popover}>
              <div className={`${styles.popoverTitle} text-section-title`}>SERVERS</div>
              {servers.map((server, index) => {
                const state = health[index];
                const ok = state?.kind === "ok";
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
                    <span className={`${styles.rowDot} ${ok ? "" : styles.offline}`} />
                    <span className={styles.rowName}>{server.name.toLowerCase()}</span>
                    <span className={`${styles.rowMeta} ${ok ? "" : styles.offline}`}>
                      {ok ? `${state.latencyMs}ms` : "offline"}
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
                    setSkin(name);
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
          onClick={() => activeServerId && toggleTerminal(activeServerId)}
        />

        <IconButton icon="settings" size={15} label="Settings" onClick={() => navigate("/settings")} />
      </div>
    </header>
  );
}
