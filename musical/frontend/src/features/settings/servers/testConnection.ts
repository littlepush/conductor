






import { ApiError } from "../../../lib/api/request";
import { fetchHealth } from "../../../lib/api/health";
import type { HealthInfo, ServerEntry } from "../../../lib/api/types";
import { buildWsUrl } from "../../../lib/ws/frames";


export const BASIC_WS_HINT = "Live subscriptions in the browser do not support Basic auth; use a Token instead";


export interface ProbeLine {
  ok: boolean;
  line: string;
}


export interface ProbeResult {
  rest: ProbeLine;
  ws: ProbeLine | null;
}

export interface ProbeOptions {

  fetchHealthImpl?: (server: ServerEntry) => Promise<HealthInfo>;

  WebSocketImpl?: typeof WebSocket;

  timeoutMs?: number;
}


async function probeRest(server: ServerEntry, fetchHealthImpl: (s: ServerEntry) => Promise<HealthInfo>): Promise<ProbeLine> {
  try {
    const info = await fetchHealthImpl(server);
    return { ok: true, line: `✓ GET /api/health · v${info.version} · protocol ${info.protocol}` };
  } catch (error) {
    const code = error instanceof ApiError ? error.code : "unreachable";
    return { ok: false, line: `✕ GET /api/health · ${code}` };
  }
}


function probeWs(server: ServerEntry, options: ProbeOptions): Promise<ProbeLine> {
  if (server.auth.type === "basic") {

    return Promise.resolve({ ok: false, line: `✕ WS /ws/client · ${BASIC_WS_HINT}` });
  }
  const WebSocketImpl = options.WebSocketImpl ?? WebSocket;
  const timeoutMs = options.timeoutMs ?? 3000;
  return new Promise((resolve) => {
    let settled = false;
    const finish = (line: ProbeLine) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(line);
    };
    const timer = setTimeout(() => finish({ ok: false, line: "✕ WS /ws/client · timeout" }), timeoutMs);
    try {
      const ws = new WebSocketImpl(buildWsUrl(server, "/ws/client"));
      ws.onopen = () => {
        ws.close();
        finish({ ok: true, line: "✓ WS /ws/client · connected" });
      };
      ws.onerror = () => finish({ ok: false, line: "✕ WS /ws/client · handshake failed" });
    } catch {
      finish({ ok: false, line: "✕ WS /ws/client · handshake failed" });
    }
  });
}





export async function testConnection(server: ServerEntry, options: ProbeOptions = {}): Promise<ProbeResult> {
  const fetchHealthImpl = options.fetchHealthImpl ?? fetchHealth;
  const [rest, ws] = await Promise.all([probeRest(server, fetchHealthImpl), probeWs(server, options)]);
  return { rest, ws };
}
