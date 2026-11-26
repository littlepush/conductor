
//






//








//









import type { ServerEntry } from "../api/types";
import { buildWsUrl } from "./frames";
import { WsHeartbeat } from "./heartbeat";


export interface TerminalHello {
  version: string;
  protocol: number;
  pid: number;
}

export type TerminalState = "connecting" | "open" | "closed";




export type TerminalErrorReason = "link-lost" | "connect-failed" | "basic-auth" | "protocol";

export interface TerminalHandlers {
  onStateChange?: (state: TerminalState) => void;
  onHello?: (hello: TerminalHello) => void;

  onOutput?: (data: string) => void;

  onExit?: (code: number) => void;

  onError?: (reason: TerminalErrorReason, message: string) => void;
}

export interface TerminalSessionOptions {

  WebSocketImpl?: typeof WebSocket;
}




const CONNECTION_LOST_MESSAGE = "terminal link lost";


export function isValidPtySize(cols: number, rows: number): boolean {
  const ok = (value: number) => Number.isInteger(value) && value >= 1 && value <= 999;
  return ok(cols) && ok(rows);
}

export class TerminalSession {
  private ws: WebSocket | null = null;
  private state: TerminalState = "closed";
  private readonly WebSocketImpl: typeof WebSocket;

  private readonly heartbeat = new WsHeartbeat();

  private sawExit = false;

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


  connect(): void {
    this.close();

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


    };
    ws.onmessage = (event) => this.handleMessage(event);
    ws.onerror = () => {

      this.lostReported = true;
      this.handlers.onError?.("connect-failed", "terminal connection failed");
    };
    ws.onclose = () => {
      this.heartbeat.stop();
      if (this.state !== "closed") {
        this.setState("closed");
      }


      if (!this.sawExit && !this.lostReported) {
        this.lostReported = true;
        this.handlers.onError?.("link-lost", CONNECTION_LOST_MESSAGE);
      }
      this.ws = null;
    };
  }


  reconnect(): void {
    this.connect();
  }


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


  sendInput(data: string): void {
    if (!data || this.state !== "open" || !this.ws) {
      return;
    }
    this.ws.send(JSON.stringify({ frame: "input", data }));
  }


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


  private reportLost(): void {
    if (this.lostReported) {
      return;
    }
    this.lostReported = true;
    this.handlers.onError?.("link-lost", CONNECTION_LOST_MESSAGE);
    this.close();
  }

  private handleMessage(event: MessageEvent): void {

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

        break;
      }
      case "output": {
        if (typeof record.data === "string") {
          this.handlers.onOutput?.(record.data);
        }
        break;
      }
      case "exit": {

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
