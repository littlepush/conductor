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

import type { ServerEntry } from "../api/types";
import { buildWsUrl } from "./frames";

/** hello 帧内容（pid 展示与排障用）。 */
export interface TerminalHello {
  version: string;
  protocol: number;
  pid: number;
}

export type TerminalState = "connecting" | "open" | "closed";

export interface TerminalHandlers {
  onStateChange?: (state: TerminalState) => void;
  onHello?: (hello: TerminalHello) => void;
  /** PTY 输出（UTF-8 已按服务端增量解码，可直接交给 xterm.write） */
  onOutput?: (data: string) => void;
  /** 子进程退出（随后连接会被服务端关闭） */
  onExit?: (code: number) => void;
  /** protocol_error / 建连失败 / Basic 型服务器不可用（人话消息） */
  onError?: (message: string) => void;
}

export interface TerminalSessionOptions {
  /** 注入 WebSocket 实现（测试用；缺省用浏览器原生） */
  WebSocketImpl?: typeof WebSocket;
}

/** PTY 窗口尺寸合法域（api.md §16.1：1–999 整数，否则 protocol_error） */
export function isValidPtySize(cols: number, rows: number): boolean {
  const ok = (value: number) => Number.isInteger(value) && value >= 1 && value <= 999;
  return ok(cols) && ok(rows);
}

export class TerminalSession {
  private ws: WebSocket | null = null;
  private state: TerminalState = "closed";
  private readonly WebSocketImpl: typeof WebSocket;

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
    if (this.server.auth.type === "basic") {
      this.handlers.onError?.(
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
      this.handlers.onError?.("terminal connection failed");
    };
    ws.onclose = () => {
      if (this.state !== "closed") {
        this.setState("closed");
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

  private handleMessage(event: MessageEvent): void {
    let frame: unknown;
    try {
      frame = JSON.parse(String(event.data));
    } catch {
      this.handlers.onError?.("malformed frame from server");
      return;
    }
    const record = (frame ?? {}) as Record<string, unknown>;
    switch (record.frame) {
      case "hello": {
        this.setState("open");
        this.handlers.onHello?.({
          version: typeof record.version === "string" ? record.version : "",
          protocol: typeof record.protocol === "number" ? record.protocol : 0,
          pid: typeof record.pid === "number" ? record.pid : 0,
        });
        break;
      }
      case "output": {
        if (typeof record.data === "string") {
          this.handlers.onOutput?.(record.data);
        }
        break;
      }
      case "exit": {
        const code = typeof record.code === "number" ? record.code : 0;
        this.handlers.onExit?.(code);
        break;
      }
      case "error": {
        const code = typeof record.code === "string" ? record.code : "unknown";
        const message = typeof record.message === "string" ? record.message : "terminal protocol error";
        this.handlers.onError?.(`[${code}] ${message}`);
        break;
      }
      default:
        break;
    }
  }
}
