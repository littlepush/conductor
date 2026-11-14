// S3.1 ADD / EDIT 面板的 TEST CONNECTION 探测（方案 §3.3-④）。
// 分行探测两条通道：
// - REST：GET /api/health（永不鉴权，但按表单鉴权配置带头，验证凭证本身有效）；
// - WS：试建一条 /ws/client 连接（握手成功即关闭）。Basic 型不试——浏览器握手
//   带不了自定义头（api.md §1.1），WS 必失败，直接给不可用行 + 定稿提示。
// 依赖全部可注入（fetch / WebSocket / 超时），vitest 全覆盖三型鉴权。

import { ApiError } from "../../../lib/api/request";
import { fetchHealth } from "../../../lib/api/health";
import type { HealthInfo, ServerEntry } from "../../../lib/api/types";
import { buildWsUrl } from "../../../lib/ws/frames";

/** Basic 型 WS 行的定稿提示（方案 §3.3-④，逐字）。 */
export const BASIC_WS_HINT = "Live subscriptions in the browser do not support Basic auth; use a Token instead";

/** 单行探测结果：line 是完整显示文案（含 ✓ / ✕ 前缀）。 */
export interface ProbeLine {
  ok: boolean;
  line: string;
}

/** 探测结果：REST 行必有；WS 行 null 表示不渲染（fixture 复刻设计稿 S3.1.2 单行形态用）。 */
export interface ProbeResult {
  rest: ProbeLine;
  ws: ProbeLine | null;
}

export interface ProbeOptions {
  /** 读 health 的 fetch 实现（测试注入；缺省走 lib/api/health） */
  fetchHealthImpl?: (server: ServerEntry) => Promise<HealthInfo>;
  /** WebSocket 实现（测试注入；缺省浏览器原生） */
  WebSocketImpl?: typeof WebSocket;
  /** WS 握手超时毫秒（测试用短超时） */
  timeoutMs?: number;
}

/** GET /api/health 的 REST 探测行。 */
async function probeRest(server: ServerEntry, fetchHealthImpl: (s: ServerEntry) => Promise<HealthInfo>): Promise<ProbeLine> {
  try {
    const info = await fetchHealthImpl(server);
    return { ok: true, line: `✓ GET /api/health · v${info.version} · protocol ${info.protocol}` };
  } catch (error) {
    const code = error instanceof ApiError ? error.code : "unreachable";
    return { ok: false, line: `✕ GET /api/health · ${code}` };
  }
}

/** 试建一条 /ws/client 连接：open 即成功，error / 超时即失败。 */
function probeWs(server: ServerEntry, options: ProbeOptions): Promise<ProbeLine> {
  if (server.auth.type === "basic") {
    // 浏览器 WS 握手带不了 Authorization 头，Basic 型必失败——不浪费连接，直接给定稿提示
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

/**
 * TEST CONNECTION：REST 与 WS 两行同时探测，分别返回（§3.3-④ 分行显示）。
 * 两行相互独立——REST 通了 WS 也可能不通（Basic 型），反之亦然。
 */
export async function testConnection(server: ServerEntry, options: ProbeOptions = {}): Promise<ProbeResult> {
  const fetchHealthImpl = options.fetchHealthImpl ?? fetchHealth;
  const [rest, ws] = await Promise.all([probeRest(server, fetchHealthImpl), probeWs(server, options)]);
  return { rest, ws };
}
