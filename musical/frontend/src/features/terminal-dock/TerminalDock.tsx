// S2.7 终端面板（design-spec §二：页面级全宽、顶栏和三栏之下、高 280，>_ 开关）。
// 高度可调（2026-11-04 用户反馈：默认 294 太矮）：顶缘 6px 把手上下拖拽，
// 默认仍是定稿值 294，松手记忆到本地存储，渲染收敛 [150, 视口高-160]；
// 拖拽改的是容器尺寸，xterm 行列由既有 ResizeObserver → fit 自动跟随。
// - 数据通道 WS /ws/terminal（api.md §16，帧协议见 lib/ws/terminal.ts）；
// - @xterm/xterm + fit addon：面板尺寸变化重算行列并下发 resize；
// - 皮肤切换即时重设主题（canvas 渲染不识别 CSS 变量，从 getComputedStyle
//   取变量重建，见 xtermTheme.ts）；主题订阅挂在每个终端体上，隐藏的终端
//   同样跟着换肤（恢复显示即正确配色，多实例方案 §4.7）；
// - 字体同样不吃 CSS 变量：fontFamily 必须从 getComputedStyle 解出真实字体
//   族名再喂给 xterm（Issue #31），且 @fontsource 字体异步加载，初始化 fit
//   用的可能是 fallback 字宽——document.fonts.ready 后重测并重 fit；
// - exit 后界面复位：结束状态条 + 显式重启（重连即新终端，不自动重连）；
// - 断线 / 建连失败同样出状态条（2026-11-06 用户反馈：断开无提示；2026-11-07
//   重设计定稿：底部通栏状态条，归因结构化，链路失效文案中性化——终端断线
//   不代表服务端不可达，server online / offline 联动探活显示），显式重建；
// - 多终端实例（2026-11-06，类比 VSCode）：同一台服务器可同时开多个终端，
//   面板头页签 "local #1" "local #2"…（编号按服务器单调递增，挂断不复用）；
//   「+」= 新建实例，页签 × = 挂断单个实例（关掉最后一个 = 原地重启新终端，
//   面板开着当前服务器必有终端）；
// - 终端按实例保活（多实例方案 §4.7 扩展）：面板开着时活着的终端体保持挂载
//   （激活实例可见、其余 display:none——PTY 不断、回滚保留），保活表见
//   stores/terminalSessions.ts（LRU 上限 8，超出挂断最久未用）；
//   挂断的唯一动作是终端体组件卸载（关 WS，服务端随之回收 PTY）；
// - 收起面板 = 全部挂断（定稿语义），再打开对当前服务器新建；开合是内存态
//   不持久化（terminalOpen 键位已废弃）；
// - SERVER chip：终端是服务器级通道，下拉切换当前服务器（等同 CONNECT 语义），
//   页签条只列当前服务器的实例。
//
// fixture 态（?fixture=s2-7）：渲染确定性静态文本，不建 WS、不起 xterm
//（像素对比的确定性要求，真实终端输出不可能复现）。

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

// 高度（2026-11-04 用户反馈：默认 294 太矮，顶缘支持上下拖拽调高）：
// 默认仍是定稿值 294（s2-7 像素基线口径），拖拽松手后记忆到本地存储；
// 下限 150，上限 = 视口高 - 160（上方至少留出顶栏与一截内容）。
const TERMINAL_HEIGHT_DEFAULT = 294;
const TERMINAL_HEIGHT_MIN = 150;

/** 视口允许的最大面板高：窗口矮时上限随之收缩，但不低于下限。 */
function terminalHeightMax(): number {
  return Math.max(TERMINAL_HEIGHT_MIN, window.innerHeight - 160);
}

/** 收敛到合法区间（含视口上限）。持久化与渲染都走这里，窗口变小后
    旧记忆超出上限时同样被压回。 */
function clampTerminalHeight(height: number): number {
  return Math.min(Math.max(Math.round(height), TERMINAL_HEIGHT_MIN), terminalHeightMax());
}

/** 从本地存储读高度记忆（坏数据 / 越界回落默认值或收敛区间）。 */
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

/** 从计算样式解出 --font-mono 的真实字体族名单。
 *  xterm 把 fontFamily 直接拼进 canvas 字体设置，"var(--font-mono)" 不是合法
 *  字体族名会被静默回退成浏览器默认字体（Issue #31）——必须喂展开后的字体栈。 */
function resolveMonoFontFamily(): string {
  const stack = getComputedStyle(document.documentElement).getPropertyValue("--font-mono").trim();
  return stack || 'ui-monospace, Menlo, Consolas, monospace';
}

type XtermModules = [typeof import("@xterm/xterm"), typeof import("@xterm/addon-fit")];

/** xterm 本体 + fit addon 的共享加载 promise：按服务器保活后多个终端体可能
 *  并发挂载，动态 import 只触发一次（浏览器模块缓存本就只下载一份；共享
 *  promise 还避开并发 import 解析的测试 mock 竞态）。面板从没开过时
 *  本函数不会被调用，懒加载语义不变。 */
let xtermModulesReady: Promise<XtermModules> | null = null;
function loadXtermModules(): Promise<XtermModules> {
  xtermModulesReady ??= Promise.all([import("@xterm/xterm"), import("@xterm/addon-fit")]);
  return xtermModulesReady;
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

/** 状态条时间戳（HH:MM:SS 24 小时制）：断开时刻定格在事件回调里，不随渲染跳动。 */
function formatClock(date: Date): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

/** 单个服务器的真实终端体：xterm + WS 会话（挂载即建连，卸载即挂断——
 *  重连即新终端）。xterm 本体按需动态 import（~250 kB，只有面板真正打开
 *  才下载，方案 §4.6 风险表「xterm 与 highlight.js 按需引入控制体积」）。
 *  visible 控制焦点：隐藏实例不抢焦点，转为可见时送回（保活显隐切换的
 *  对价——组件不再随切换重建，焦点时机改由 visible 驱动）。 */
function RealTerminalBody({ server, visible }: { server: ServerEntry; visible: boolean }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const termRef = useRef<{ focus: () => void } | null>(null);
  const [ended, setEnded] = useState<{ code: number; at: string } | null>(null);
  // frontend-load：xterm 动态加载失败（本地资源问题，非 WS 层归因，
  // 状态条只展示消息与时刻，不带 server online/offline）
  const [failed, setFailed] = useState<{
    reason: TerminalErrorReason | "frontend-load";
    message: string;
    at: string;
  } | null>(null);
  /** 显式重启计数：+1 重跑 effect（关掉旧 PTY 建新 PTY）。 */
  const [generation, setGeneration] = useState(0);
  // 断线状态条的服务端归因（2026-11-07 重设计）：终端断线 ≠ 服务端断线，
  // 「server online / offline」以探活缓存为准（15 秒轮询保证新鲜度）
  const health = useServersHealth([server], null);
  const serverOnline = health[0]?.kind === "ok";

  // 可见性驱动焦点：切回该服务器的终端时把焦点送进去（等价旧实现「重建即
  // 聚焦」的语义）；隐藏期间不动作，绝不从输入框抢焦点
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
      // 面板打开即把焦点送进终端（键盘直接可用）；可见性 effect 负责
      // 保活显隐切换后的聚焦，这里只管挂载瞬间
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

      // 按键 → PTY 输入（xterm 的 onData 已含回车/退格等原始序列）
      const inputDisposable = term.onData((data) => session.sendInput(data));

      // 面板尺寸变化 → 重算行列 → fit + resize 帧。保活显隐切换靠这条：
      // display:none 的容器尺寸为零，转可见时 ResizeObserver 触发重算行列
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

      // 皮肤联动：canvas 不识别 CSS 变量，切换后取新变量重建主题。
      // 每个保活终端体各挂一份订阅——隐藏的实例也跟着换肤，
      // 恢复显示即正确配色（多实例方案 §4.7「xterm 主题与实例化管理的联动」）
      const unsubscribeSkin = useUiStore.subscribe((state, previous) => {
        if (state.skin !== previous.skin) {
          term.options.theme = buildXtermTheme(documentVarReader());
        }
      });

      cleanup = () => {
        unsubscribeSkin();
        observer.disconnect();
        inputDisposable.dispose();
        // 挂断：服务端随之回收 PTY 子进程（api.md §16.2）——这是唯一的挂断动作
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
    // visible 不进依赖：显隐只影响焦点（上面的 effect 负责），
    // 挂载/挂断只认服务器与重启代际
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

/** 单个终端实例的页签（真实态）：点击激活、× 挂断该实例。外观沿用定稿
 *  .tab 样式——激活实例与定稿单页签一致，非激活实例降级为透明底 + 暗字
 *  （fixture 态仍渲染定稿的静态单页签，像素基线不受影响）。 */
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
  // 顶缘拖拽调高（2026-11-04 用户反馈）：拖动过程实时改本地高度（不每帧写
  // 存储），松手落一次本地存储；记忆在组件外层读入，窗口变矮后旧值收敛。
  const [height, setHeight] = useState(loadTerminalHeight);
  const dragRef = useRef<{ startY: number; startHeight: number } | null>(null);

  // 面板开着：当前服务器的终端必在保活表内（已在表内纯显隐，不在则新建；
  // 超上限的淘汰由 ensure 返回，终端体随列表变化卸载挂断）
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
          // setPointerCapture 在 jsdom 无实现，测试环境直接派发事件即可
          try {
            event.currentTarget.setPointerCapture(event.pointerId);
          } catch {
            /* 环境不支持时跳过捕获 */
          }
        }}
        onPointerMove={(event) => {
          const drag = dragRef.current;
          if (!drag) {
            return;
          }
          // 向上拖 = 变高（同文件抽屉左缘把手的增量口径，换成纵轴）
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
            /* 环境不支持时跳过捕获 */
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
              // 页签顺序 = 创建顺序（编号序），不跟 LRU 走——否则点一下页签
              // 整条顺序就变，页签在鼠标底下跳位（走查实证 2026-11-06）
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
