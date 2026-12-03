import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { AppTopBar } from "../../components/AppTopBar";
import { IconButton } from "../../components/IconButton";
import { Icon } from "../../components/icons";
import { useServerStatus } from "../settings/hooks";
import { useFixture } from "../../lib/fixture";
import { SKINS, useUiStore, type Skin } from "../../stores/ui";
import { useServersStore, selectActiveServer } from "../../stores/servers";
import { useTerminalSessionsStore } from "../../stores/terminalSessions";
import type { ConsoleFixture } from "./consoleFixture";
import styles from "./TopBar.module.css";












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


const STATUS_LABELS = {
  online: "segOnline",
  reconnecting: "segReconnecting",
  offline: "segOffline",
};

const STATUS_TEXT = {
  online: "ONLINE",
  reconnecting: "RECONNECTING",
  offline: "OFFLINE",
};

export function TopBar() {
  const activeServer = useServersStore(selectActiveServer);
  const terminalOpen = useTerminalSessionsStore((s) => s.open);
  const setTerminalOpen = useTerminalSessionsStore((s) => s.setOpen);
  const skin = useUiStore((s) => s.skin);
  const setBuiltInSkin = useUiStore((s) => s.setBuiltInSkin);
  const navigate = useNavigate();

  const fx = useFixture<ConsoleFixture>();
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;
  const activeStatus = useServerStatus(activeServer ? [activeServer] : [], fixtureHealth)[0];

  const versionText =
    activeStatus && activeStatus.kind !== "offline" && activeStatus.info
      ? `/ podium v${activeStatus.info.version}`
      : "/ podium";

  const [skinOpen, setSkinOpen] = useState(false);
  const skinRef = useRef<HTMLDivElement>(null);

  const closeSkin = useCallback(() => setSkinOpen(false), [setSkinOpen]);
  useCloseOnOutside(skinOpen, skinRef, closeSkin);

  return (
    <AppTopBar
      versionText={versionText}
      actions={
        <>
          <span className={styles.onlineBadge} role="status">
            <span className={styles[STATUS_LABELS[activeStatus?.kind ?? "offline"]]}>
              {STATUS_TEXT[activeStatus?.kind ?? "offline"]}
            </span>
          </span>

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
