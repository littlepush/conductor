// S2.7 终端面板（design-spec §二：页面级全宽、顶栏和三栏之下、高 280，>_ 开关）。
// - 数据通道 WS /ws/terminal（api.md §16，帧协议见 lib/ws/terminal.ts）；
// - @xterm/xterm + fit addon：面板尺寸变化重算行列并下发 resize；
// - 皮肤切换即时重设主题（canvas 渲染不识别 CSS 变量，从 getComputedStyle
//   取变量重建，见 xtermTheme.ts）；
// - 字体同样不吃 CSS 变量：fontFamily 必须从 getComputedStyle 解出真实字体
//   族名再喂给 xterm（Issue #31），且 @fontsource 字体异步加载，初始化 fit
//   用的可能是 fallback 字宽——document.fonts.ready 后重测并重 fit；
// - exit 后界面复位：结束横幅 + 显式重启（重连即新终端，不自动重连）；
// - 收起面板 = 挂断终端（关 WS，服务端随之回收 PTY），再打开是新会话；
// - SERVER chip：终端是服务器级通道，下拉切换当前服务器（等同 CONNECT 语义）。
//
// fixture 态（?fixture=s2-7）：渲染确定性静态文本，不建 WS、不起 xterm
//（像素对比的确定性要求，真实终端输出不可能复现）。

import { useEffect, useRef, useState } from "react";

import "@xterm/xterm/css/xterm.css";

import { IconButton } from "../../components/IconButton";
import { Icon } from "../../components/icons";
import { useFixture } from "../../lib/fixture";
import { useServersStore, selectActiveServer } from "../../stores/servers";
import { usePanelsStore, selectPanels } from "../../stores/panels";
import { useUiStore } from "../../stores/ui";
import type { ServerEntry } from "../../lib/api/types";
import type { ConsoleFixture, TerminalSegment } from "../console/consoleFixture";
import { TerminalSession } from "../../lib/ws/terminal";
import { buildXtermTheme, documentVarReader } from "./xtermTheme";
import styles from "./TerminalDock.module.css";

const SEGMENT_CLASS: Record<TerminalSegment["tone"], string> = {
  accent: styles.segAccent,
  info: styles.segInfo,
  err: styles.segErr,
  primary: styles.segPrimary,
  secondary: styles.segSecondary,
  dim: styles.segDim,
};

/** 从计算样式解出 --font-mono 的真实字体族名单。
 *  xterm 把 fontFamily 直接拼进 canvas 字体设置，"var(--font-mono)" 不是合法
 *  字体族名会被静默回退成浏览器默认字体（Issue #31）——必须喂展开后的字体栈。 */
function resolveMonoFontFamily(): string {
  const stack = getComputedStyle(document.documentElement).getPropertyValue("--font-mono").trim();
  return stack || 'ui-monospace, Menlo, Consolas, monospace';
}

/** fixture 态静态终端输出（末行带块状光标）。 */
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

/** 真实终端：xterm + WS 会话（挂载即建连，卸载即挂断——重连即新终端）。
 *  xterm 本体按需动态 import（~250 kB，只有面板真正打开才下载，
 *  方案 §4.6 风险表「xterm 与 highlight.js 按需引入控制体积」）。 */
function RealTerminalBody({ server }: { server: ServerEntry }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [ended, setEnded] = useState<{ code: number } | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  /** 显式重启计数：+1 重跑 effect（关掉旧 PTY 建新 PTY）。 */
  const [generation, setGeneration] = useState(0);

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
      const [{ Terminal: XTerm }, { FitAddon }] = await Promise.all([
        import("@xterm/xterm"),
        import("@xterm/addon-fit"),
      ]);
      if (disposed || !containerRef.current) {
        return;
      }
      const host = containerRef.current;

      const term = new XTerm({
        fontFamily: resolveMonoFontFamily(),
        fontSize: 13,
        lineHeight: 1.4,
        cursorBlink: true,
        theme: buildXtermTheme(documentVarReader()),
        scrollback: 5000,
      });
      const fit = new FitAddon();
      term.loadAddon(fit);
      term.open(host);
      // 面板打开即把焦点送进终端（键盘直接可用）
      term.focus();

      const session = new TerminalSession(server, {
        onOutput: (data) => term.write(data),
        onExit: (code) => {
          setEnded({ code });
          term.write(`\r\n[podium] process exited (code ${code}) — start a new session to continue\r\n`);
        },
        onError: (message) => {
          setFailed(message);
        },
      });
      session.connect();

      // 按键 → PTY 输入（xterm 的 onData 已含回车/退格等原始序列）
      const inputDisposable = term.onData((data) => session.sendInput(data));

      // 面板尺寸变化 → 重算行列 → fit + resize 帧
      const applyFit = () => {
        try {
          fit.fit();
          session.resize(term.cols, term.rows);
        } catch {
          // 容器尺寸为零（隐藏/收起动画）时 fit 会抛错，忽略即可
        }
      };
      applyFit();
      const observer = new ResizeObserver(applyFit);
      observer.observe(host);

      // 字体就绪后重测：@fontsource 异步加载，上面初始化 fit 用的可能是 fallback
      // 字宽；fonts.ready 后重新赋 fontFamily 触发 xterm 重测量（CharSizeService
      // 监听 fontFamily 变更），再 fit + resize 把行列修正回来（Issue #31）。
      // 重新赋值相同字符串也会触发 onOptionChange，xterm 不判等。
      void document.fonts.ready.then(() => {
        if (disposed) {
          return;
        }
        term.options.fontFamily = resolveMonoFontFamily();
        applyFit();
      });

      // 皮肤联动：canvas 不识别 CSS 变量，切换后取新变量重建主题
      const unsubscribeSkin = useUiStore.subscribe((state, previous) => {
        if (state.skin !== previous.skin) {
          term.options.theme = buildXtermTheme(documentVarReader());
        }
      });

      cleanup = () => {
        unsubscribeSkin();
        observer.disconnect();
        inputDisposable.dispose();
        // 挂断：服务端随之回收 PTY 子进程（api.md §16.2）
        session.close();
        term.dispose();
        host.replaceChildren();
      };
    })().catch(() => {
      if (!disposed) {
        setFailed("terminal frontend failed to load");
      }
    });

    return () => {
      disposed = true;
      cleanup?.();
    };
  }, [server, generation]);

  return (
    <>
      <div className={styles.termHost} ref={containerRef} />
      {(ended || failed) && (
        <div className={styles.resetBar} role="status">
          {failed ? (
            <span className={styles.resetError}>✕ {failed}</span>
          ) : (
            <span>session ended · code {ended?.code}</span>
          )}
          <button type="button" className={styles.resetButton} onClick={() => setGeneration((value) => value + 1)}>
            new session
          </button>
        </div>
      )}
    </>
  );
}

/** SERVER chip 下拉：切换当前服务器（终端随之换通道，等同 S3.1 CONNECT 语义）。
 *  fixture 态可传 displayName 复刻定稿图（真实态显示当前服务器名）。 */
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
  const activeServer = useServersStore(selectActiveServer);
  const activeServerId = activeServer?.id ?? null;
  const terminalOpen = usePanelsStore((s) => selectPanels(s, activeServerId).terminalOpen);
  const toggleTerminal = usePanelsStore((s) => s.toggleTerminal);
  /** "+" 新会话：key 变化卸载重建 RealTerminalBody（重连即新终端）。 */
  const [restartSeed, setRestartSeed] = useState(0);

  const fx = useFixture<ConsoleFixture>();
  const fixtureTerminal = fx.kind === "on" ? (fx.data.terminal ?? null) : null;

  if (!terminalOpen || !activeServer) {
    return null;
  }

  return (
    <div className={styles.dock} data-layout="terminal-dock">
      <div className={styles.header}>
        <div className={styles.tab}>
          <span className={styles.tabGlyph}>
            <Icon name="terminal" size={13} />
          </span>
          {fixtureTerminal ? fixtureTerminal.label : activeServer.name.toLowerCase()}
        </div>
        <IconButton
          icon="plus"
          size={13}
          label="New terminal session"
          disabled={fixtureTerminal !== null}
          onClick={() => setRestartSeed((value) => value + 1)}
        />
        <div className={styles.headerSpacer} />
        <ServerPicker current={activeServer} displayName={fixtureTerminal?.serverChip} />
        <IconButton
          icon="x"
          size={14}
          label="Close terminal"
          onClick={() => activeServerId && toggleTerminal(activeServerId)}
        />
      </div>
      <div className={styles.body}>
        {fixtureTerminal ? (
          <FixtureTerminalBody lines={fixtureTerminal.lines} />
        ) : (
          <RealTerminalBody key={restartSeed} server={activeServer} />
        )}
      </div>
    </div>
  );
}
