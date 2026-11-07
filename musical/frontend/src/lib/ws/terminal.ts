// 服务器终端通道客户端（api.md §16：WS /ws/terminal 帧协议）。
//
// 与会话数据通道（client.ts）刻意不同：
// - 不做自动重连——api.md §16.2「客户端重连即新终端」，每次连接都是全新 PTY，
//   静默重连等于悄悄换了一个 shell，违背直觉；断线/退出由界面显式重启；
// - Basic 型服务器直接不可用：浏览器 WS 握手带不了自定义头（§1.1 只支持 ?token=），
//   建连必然失败，不如给一句人话报错（与会话通道的 REST 轮询降级不同——终端没有
//   轮询替代形态）。
//
// 帧协议（§16.1）：
//   S→C hello {version, protocol, pid}   连接建立即发
//   C→S input {data}                      写入子进程（空串按 no-op 忽略）
//   C→S resize {cols, rows}               1–999 整数
//   S→C output {data}                     PTY 输出
//   S→C exit {code}                       子进程退出，随后服务端关连接
//   S→C error {code, message}             protocol_error 连接保持
//   C→S ping {}                           心跳（WsHeartbeat），S→C 回 pong
//
// 断线归因（2026-11-06 用户反馈：断开无提示）：TCP 被休眠 / NAT / 代理空闲
// 超时静默断开时只会触发 onclose，此前仅静默置 closed，界面冻结、按键被丢。
// 这类断线一律经 onError 上报（心跳判定链路失效主动断开 / onclose 两个入口），
// 界面据此出断线状态条；exit 帧的正常退出路径不归因，状态条仍显示
// 「session ended · code N」。
// 归因结构化（2026-11-07 断线呈现重设计）：onError 携带 reason，界面按 reason
// 选状态条形态与配色；链路失效文案改为中性「terminal link lost」——终端断线
// 不代表服务端不可达（2026-11-07 用户口径），服务端状态由状态条联动探活显示。

import type { ServerEntry } from "../api/types";
import { buildWsUrl } from "./frames";
import { WsHeartbeat } from "./heartbeat";

/** hello 帧内容（pid 展示与排障用）。 */
export interface TerminalHello {
  version: string;
  protocol: number;
  pid: number;
}

export type TerminalState = "connecting" | "open" | "closed";

/** onError 的归因类型（界面状态条按 reason 选形态与配色）：
 *  link-lost 链路失效（心跳判死 / TCP 断开）/ connect-failed 建连失败 /
 *  basic-auth Basic 型不可用 / protocol 协议错误。 */
export type TerminalErrorReason = "link-lost" | "connect-failed" | "basic-auth" | "protocol";

export interface TerminalHandlers {
  onStateChange?: (state: TerminalState) => void;
  onHello?: (hello: TerminalHello) => void;
  /** PTY 输出（UTF-8 已按服务端增量解码，可直接交给 xterm.write） */
  onOutput?: (data: string) => void;
  /** 子进程退出（随后连接会被服务端关闭） */
  onExit?: (code: number) => void;
  /** 归因 + 人话消息（protocol_error / 建连失败 / Basic 型不可用等） */
  onError?: (reason: TerminalErrorReason, message: string) => void;
}

export interface TerminalSessionOptions {
  /** 注入 WebSocket 实现（测试用；缺省用浏览器原生） */
  WebSocketImpl?: typeof WebSocket;
}

/** 链路失效归因文案（心跳判死 / onclose 两个入口共用，界面状态条直接展示）。
 *  刻意不提 server offline：终端断线不等于服务端断线，服务端状态由状态条
 *  联动探活显示（2026-11-07 用户口径，Issue #68）。 */
const CONNECTION_LOST_MESSAGE = "terminal link lost";

/** PTY 窗口尺寸合法域（api.md §16.1：1–999 整数，否则 protocol_error） */
export function isValidPtySize(cols: number, rows: number): boolean {
  const ok = (value: number) => Number.isInteger(value) && value >= 1 && value <= 999;
  return ok(cols) && ok(rows);
}

export class TerminalSession {
  private ws: WebSocket | null = null;
  private state: TerminalState = "closed";
  private readonly WebSocketImpl: typeof WebSocket;
  /** 心跳保活（见文件头）：hello 转 open 后起跑，收到任意帧判活。 */
  private readonly heartbeat = new WsHeartbeat();
  /** 收到过 exit 帧：正常退出路径（服务端随后关连接，不算断线）。 */
  private sawExit = false;
  /** 断线已归因：onError 只报一次，防 onerror + onclose 双重上报。 */
  private lostReported = false;

  constructor(
    private readonly server: ServerEntry,
    private readonly handlers: TerminalHandlers,
    options: TerminalSessionOptions = {},
  ) {
    this.WebSocketImpl = options.WebSocketImpl ?? WebSocket;
  }

  get currentState(): TerminalState {
    return this.state;
  }

  /** 建连（重复调用先关旧连接；Basic 型服务器直接报错不建连）。 */
  connect(): void {
    this.close();
    // 新连接的归因状态清零（reconnect = 新终端）
    this.sawExit = false;
    this.lostReported = false;
    if (this.server.auth.type === "basic") {
      this.handlers.onError?.(
        "basic-auth",
        "terminal unavailable: browser WebSocket cannot carry Basic auth — use Token auth for this server",
      );
      this.handlers.onStateChange?.("closed");
      return;
    }
    this.setState("connecting");
    const ws = new this.WebSocketImpl(buildWsUrl(this.server, "/ws/terminal"));
    this.ws = ws;
    ws.onopen = () => {
      // 状态转 open 等 hello 帧（连接建立即发，见 §16.1）——
      // 避免 PTY 还没起来就放行输入
    };
    ws.onmessage = (event) => this.handleMessage(event);
    ws.onerror = () => {
      // 建连失败等：标记已归因，随后的 onclose 不再重复报 link lost
      this.lostReported = true;
      this.handlers.onError?.("connect-failed", "terminal connection failed");
    };
    ws.onclose = () => {
      this.heartbeat.stop();
      if (this.state !== "closed") {
        this.setState("closed");
      }
      // 非正常退出路径的断线（没收到过 exit、也没归因过）：TCP 被静默断开，
      // 显式上报——这是断线状态条的来源之一，没有它界面只会无声冻结
      if (!this.sawExit && !this.lostReported) {
        this.lostReported = true;
        this.handlers.onError?.("link-lost", CONNECTION_LOST_MESSAGE);
      }
      this.ws = null;
    };
  }

  /** 关掉重来 = 新终端（api.md §16.2：每个连接一个全新 PTY 子进程）。 */
  reconnect(): void {
    this.connect();
  }

  /** 断开并回收（服务端随之 SIGHUP/SIGTERM 回收子进程）。 */
  close(): void {
    this.heartbeat.stop();
    const ws = this.ws;
    this.ws = null;
    if (ws) {
      ws.onopen = null;
      ws.onmessage = null;
      ws.onerror = null;
      ws.onclose = null;
      ws.close();
    }
    if (this.state !== "closed") {
      this.setState("closed");
    }
  }

  /** 按键写入子进程；空串按 no-op 忽略（§16.1）。 */
  sendInput(data: string): void {
    if (!data || this.state !== "open" || !this.ws) {
      return;
    }
    this.ws.send(JSON.stringify({ frame: "input", data }));
  }

  /** 调整 PTY 窗口尺寸；非法尺寸不发（服务端会 protocol_error）。 */
  resize(cols: number, rows: number): void {
    if (this.state !== "open" || !this.ws || !isValidPtySize(cols, rows)) {
      return;
    }
    this.ws.send(JSON.stringify({ frame: "resize", cols, rows }));
  }

  private setState(state: TerminalState): void {
    this.state = state;
    this.handlers.onStateChange?.(state);
  }

  /** 链路失效归因：报一次 onError 并主动断开（界面据此出断线状态条）。 */
  private reportLost(): void {
    if (this.lostReported) {
      return;
    }
    this.lostReported = true;
    this.handlers.onError?.("link-lost", CONNECTION_LOST_MESSAGE);
    this.close();
  }

  private handleMessage(event: MessageEvent): void {
    // 对端来帧即链路活跃（pong / output 都算，见 heartbeat.ts 判活口径）
    this.heartbeat.noteActivity();
    let frame: unknown;
    try {
      frame = JSON.parse(String(event.data));
    } catch {
      this.handlers.onError?.("protocol", "malformed frame from server");
      return;
    }
    const record = (frame ?? {}) as Record<string, unknown>;
    switch (record.frame) {
      case "hello": {
        this.setState("open");
        // 心跳从 open 起跑（连接建立但 PTY 未就绪的窗口不发 ping）
        this.heartbeat.start(
          () => {
            if (this.state === "open" && this.ws) {
              this.ws.send(JSON.stringify({ frame: "ping" }));
            }
          },
          () => this.reportLost(),
        );
        this.handlers.onHello?.({
          version: typeof record.version === "string" ? record.version : "",
          protocol: typeof record.protocol === "number" ? record.protocol : 0,
          pid: typeof record.pid === "number" ? record.pid : 0,
        });
        break;
      }
      case "pong": {
        // 链路活跃标记已在 handleMessage 入口处理，无业务载荷
        break;
      }
      case "output": {
        if (typeof record.data === "string") {
          this.handlers.onOutput?.(record.data);
        }
        break;
      }
      case "exit": {
        // 正常退出路径：随后的 onclose 不再归因为断线
        this.sawExit = true;
        const code = typeof record.code === "number" ? record.code : 0;
        this.handlers.onExit?.(code);
        break;
      }
      case "error": {
        const code = typeof record.code === "string" ? record.code : "unknown";
        const message = typeof record.message === "string" ? record.message : "terminal protocol error";
        this.handlers.onError?.("protocol", `[${code}] ${message}`);
        break;
      }
      default:
        break;
    }
  }
}
