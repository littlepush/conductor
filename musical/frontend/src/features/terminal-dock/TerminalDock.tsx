



























//



import { useEffect, useRef, useState } from "react";

import "@xterm/xterm/css/xterm.css";

import { IconButton } from "../../components/IconButton";
import { Icon } from "../../components/icons";
import { useServersHealth } from "../settings/hooks";
import { useFixture } from "../../lib/fixture";
import { TERMINAL_HEIGHT_KEY } from "../../lib/storage/keys";
import { readJson, writeJson } from "../../lib/storage/json";
import { useServersStore, selectActiveServer } from "../../stores/servers";
import { useTerminalSessionsStore } from "../../stores/terminalSessions";
import { useUiStore } from "../../stores/ui";
import type { ServerEntry } from "../../lib/api/types";
import type { ConsoleFixture, TerminalSegment } from "../console/consoleFixture";
import { TerminalSession, type TerminalErrorReason } from "../../lib/ws/terminal";
import { buildXtermTheme, documentVarReader } from "./xtermTheme";
import styles from "./TerminalDock.module.css";




const TERMINAL_HEIGHT_DEFAULT = 294;
const TERMINAL_HEIGHT_MIN = 150;


function terminalHeightMax(): number {
  return Math.max(TERMINAL_HEIGHT_MIN, window.innerHeight - 160);
}



function clampTerminalHeight(height: number): number {
  return Math.min(Math.max(Math.round(height), TERMINAL_HEIGHT_MIN), terminalHeightMax());
}


function loadTerminalHeight(): number {
  const stored = readJson<number>(TERMINAL_HEIGHT_KEY, TERMINAL_HEIGHT_DEFAULT);
  if (typeof stored !== "number" || !Number.isFinite(stored)) {
    return TERMINAL_HEIGHT_DEFAULT;
  }
  return clampTerminalHeight(stored);
}

const SEGMENT_CLASS: Record<TerminalSegment["tone"], string> = {
  accent: styles.segAccent,
  info: styles.segInfo,
  err: styles.segErr,
  primary: styles.segPrimary,
  secondary: styles.segSecondary,
  dim: styles.segDim,
};




function resolveMonoFontFamily(): string {
  const stack = getComputedStyle(document.documentElement).getPropertyValue("--font-mono").trim();
  return stack || 'ui-monospace, Menlo, Consolas, monospace';
}

type XtermModules = [typeof import("@xterm/xterm"), typeof import("@xterm/addon-fit")];





let xtermModulesReady: Promise<XtermModules> | null = null;
function loadXtermModules(): Promise<XtermModules> {
  xtermModulesReady ??= Promise.all([import("@xterm/xterm"), import("@xterm/addon-fit")]);
  return xtermModulesReady;
}


function FixtureTerminalBody({ lines }: { lines: TerminalSegment[][] }) {
  return (
    <div className={styles.fixtureBody}>
      <pre className={styles.fixturePre}>
        {lines.map((segments, index) => (
          <div key={index} className={styles.fixtureLine}>
            {segments.map((segment, segIndex) => (
              <span key={segIndex} className={SEGMENT_CLASS[segment.tone]}>
                {segment.text}
              </span>
            ))}
            {index === lines.length - 1 && <span className={styles.fixtureCursor}> </span>}
          </div>
        ))}
      </pre>
    </div>
  );
}


function formatClock(date: Date): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}






function RealTerminalBody({ server, visible }: { server: ServerEntry; visible: boolean }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const termRef = useRef<{ focus: () => void } | null>(null);
  const [ended, setEnded] = useState<{ code: number; at: string } | null>(null);


  const [failed, setFailed] = useState<{
    reason: TerminalErrorReason | "frontend-load";
    message: string;
    at: string;
  } | null>(null);

  const [generation, setGeneration] = useState(0);


  const health = useServersHealth([server], null);
  const serverOnline = health[0]?.kind === "ok";



  useEffect(() => {
    if (visible) {
      termRef.current?.focus();
    }
  }, [visible]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) {
      return;
    }
    setEnded(null);
    setFailed(null);

    let disposed = false;
    let cleanup: (() => void) | null = null;

    void (async () => {
      const [{ Terminal: XTerm }, { FitAddon }] = await loadXtermModules();
      if (disposed || !containerRef.current) {
        return;
      }
      const host = containerRef.current;

      const term = new XTerm({
        fontFamily: resolveMonoFontFamily(),
        fontSize: 13,
        lineHeight: 1.2,
        cursorBlink: true,
        theme: buildXtermTheme(documentVarReader()),
        scrollback: 5000,
      });
      const fit = new FitAddon();
      term.loadAddon(fit);
      term.open(host);


      if (visible) {
        term.focus();
      }
      termRef.current = term;

      const session = new TerminalSession(server, {
        onOutput: (data) => term.write(data),
        onExit: (code) => {
          setEnded({ code, at: formatClock(new Date()) });
          term.write(`\r\n[podium] process exited (code ${code}) — start a new session to continue\r\n`);
        },
        onError: (reason, message) => {
          setFailed({ reason, message, at: formatClock(new Date()) });
        },
      });
      session.connect();


      const inputDisposable = term.onData((data) => session.sendInput(data));



      const applyFit = () => {
        try {
          fit.fit();
          session.resize(term.cols, term.rows);
        } catch {
          // Ignore expected cleanup failures.
        }
      };
      applyFit();
      const observer = new ResizeObserver(applyFit);
      observer.observe(host);





      void document.fonts.ready.then(() => {
        if (disposed) {
          return;
        }
        term.options.fontFamily = resolveMonoFontFamily();
        applyFit();
      });




      const unsubscribeSkin = useUiStore.subscribe((state, previous) => {
        if (state.skin !== previous.skin) {
          term.options.theme = buildXtermTheme(documentVarReader());
        }
      });

      cleanup = () => {
        unsubscribeSkin();
        observer.disconnect();
        inputDisposable.dispose();

        session.close();
        term.dispose();
        termRef.current = null;
        host.replaceChildren();
      };
    })().catch(() => {
      if (!disposed) {
        setFailed({ reason: "frontend-load", message: "terminal frontend failed to load", at: formatClock(new Date()) });
      }
    });

    return () => {
      disposed = true;
      cleanup?.();
    };


    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [server, generation]);

  return (
    <>
      <div className={styles.termHost} ref={containerRef} />
      {(ended || failed) && (
        <div className={styles.resetBar} role="status">
          {failed ? (
            <>
              <span className={styles.resetDot} />
              <span className={styles.resetText}>
                {failed.message}
                {failed.reason !== "basic-auth" ? ` · ${failed.at}` : ""}
                {(failed.reason === "link-lost" || failed.reason === "connect-failed") && (
                  <>
                    {" · "}
                    <span className={serverOnline ? styles.resetServerOk : styles.resetServerErr}>
                      {serverOnline ? "server online" : "server offline"}
                    </span>
                  </>
                )}
              </span>
            </>
          ) : (
            <span className={styles.resetText}>
              session ended · code {ended?.code} · {ended?.at}
            </span>
          )}
          <button
            type="button"
            className={styles.resetButton}
            disabled={failed?.reason === "basic-auth"}
            onClick={() => setGeneration((value) => value + 1)}
          >
            new session
          </button>
        </div>
      )}
    </>
  );
}




function TerminalTab({
  label,
  active,
  onActivate,
  onClose,
}: {
  label: string;
  active: boolean;
  onActivate: () => void;
  onClose: () => void;
}) {
  return (
    <div className={`${styles.tab} ${active ? "" : styles.tabInactive}`} data-active={active}>
      <button
        type="button"
        role="tab"
        aria-selected={active}
        className={styles.tabLabel}
        onClick={onActivate}
      >
        <span className={styles.tabGlyph}>
          <Icon name="terminal" size={13} />
        </span>
        {label}
      </button>
      <button type="button" className={styles.tabClose} aria-label={`Close ${label}`} onClick={onClose}>
        <Icon name="x" size={11} />
      </button>
    </div>
  );
}



function ServerPicker({ current, displayName }: { current: ServerEntry; displayName?: string }) {
  const servers = useServersStore((s) => s.servers);
  const setActiveServer = useServersStore((s) => s.setActiveServer);
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    const onPointerDown = (event: PointerEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [open]);

  return (
    <div className={styles.serverPicker} ref={ref}>
      <button
        type="button"
        className={styles.serverChip}
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <span className={styles.serverChipLabel}>SERVER · </span>
        {displayName ?? current.name.toLowerCase()}
        <span className={styles.serverChipChevron}>
          <Icon name="chevron-down" size={12} />
        </span>
      </button>
      {open && (
        <div className={styles.serverMenu}>
          {servers.map((server) => (
            <button
              key={server.id}
              type="button"
              className={`${styles.serverMenuRow} ${server.id === current.id ? styles.serverMenuActive : ""}`}
              onClick={() => {
                setOpen(false);
                setActiveServer(server.id);
              }}
            >
              <span className={styles.rowDot} />
              {server.name.toLowerCase()}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function TerminalDock() {
  const open = useTerminalSessionsStore((s) => s.open);
  const sessions = useTerminalSessionsStore((s) => s.sessions);
  const activeId = useTerminalSessionsStore((s) => s.activeId);
  const setOpen = useTerminalSessionsStore((s) => s.setOpen);
  const ensure = useTerminalSessionsStore((s) => s.ensure);
  const create = useTerminalSessionsStore((s) => s.create);
  const activate = useTerminalSessionsStore((s) => s.activate);
  const close = useTerminalSessionsStore((s) => s.close);
  const activeServer = useServersStore(selectActiveServer);
  const activeServerId = activeServer?.id ?? null;
  const servers = useServersStore((s) => s.servers);


  const [height, setHeight] = useState(loadTerminalHeight);
  const dragRef = useRef<{ startY: number; startHeight: number } | null>(null);



  useEffect(() => {
    if (open && activeServerId) {
      ensure(activeServerId);
    }
  }, [open, activeServerId, ensure]);

  const fx = useFixture<ConsoleFixture>();
  const fixtureTerminal = fx.kind === "on" ? (fx.data.terminal ?? null) : null;

  if (!open) {
    return null;
  }

  const serversById = new Map(servers.map((server) => [server.id, server]));

  return (
    <div className={styles.dock} data-layout="terminal-dock" style={{ height }}>
      <div
        className={styles.resizeHandle}
        role="separator"
        aria-label="Resize terminal panel"
        onPointerDown={(event) => {
          event.preventDefault();
          dragRef.current = { startY: event.clientY, startHeight: height };

          try {
            event.currentTarget.setPointerCapture(event.pointerId);
          } catch {
            // Ignore expected cleanup failures.
          }
        }}
        onPointerMove={(event) => {
          const drag = dragRef.current;
          if (!drag) {
            return;
          }

          setHeight(clampTerminalHeight(drag.startHeight + (drag.startY - event.clientY)));
        }}
        onPointerUp={(event) => {
          if (!dragRef.current) {
            return;
          }
          dragRef.current = null;
          writeJson(TERMINAL_HEIGHT_KEY, height);
          try {
            event.currentTarget.releasePointerCapture(event.pointerId);
          } catch {
            // Ignore expected cleanup failures.
          }
        }}
      />
      <div className={styles.header}>
        {fixtureTerminal ? (
          <div className={styles.tab}>
            <span className={styles.tabGlyph}>
              <Icon name="terminal" size={13} />
            </span>
            {fixtureTerminal.label}
          </div>
        ) : (
          <div className={styles.tabs}>
            {sessions
              .filter((inst) => inst.serverId === activeServerId)


              .sort((a, b) => a.index - b.index)
              .map((inst) => (
                <TerminalTab
                  key={inst.id}
                  label={`local #${inst.index}`}
                  active={inst.id === activeId}
                  onActivate={() => activate(inst.id)}
                  onClose={() => close(inst.id)}
                />
              ))}
          </div>
        )}
        <IconButton
          icon="plus"
          size={13}
          label="New terminal session"
          disabled={fixtureTerminal !== null}
          onClick={() => activeServerId && create(activeServerId)}
        />
        <div className={styles.headerSpacer} />
        {activeServer && <ServerPicker current={activeServer} displayName={fixtureTerminal?.serverChip} />}
        <IconButton icon="x" size={14} label="Close terminal" onClick={() => setOpen(false)} />
      </div>
      <div className={styles.body}>
        {fixtureTerminal ? (
          <FixtureTerminalBody lines={fixtureTerminal.lines} />
        ) : (
          sessions.map((inst) => {
            const server = serversById.get(inst.serverId);
            if (!server) {
              return null;
            }
            const visible = inst.id === activeId;
            return (
              <div
                key={inst.id}
                className={`${styles.pane} ${visible ? "" : styles.paneHidden}`}
                data-instance-id={inst.id}
                data-server-id={inst.serverId}
              >
                <RealTerminalBody server={server} visible={visible} />
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
