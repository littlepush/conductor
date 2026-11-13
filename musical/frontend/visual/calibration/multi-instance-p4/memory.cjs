// 多实例阶段 4 内存实测（方案 §4.9 / §八阶段 4：内存快照核对）。
// 三档堆内存（JSHeapUsedSize，CDP 强制 GC 后取 3 次中位数）：
//   1. 空白页（0 实例）          —— 应用基线
//   2. 1 个会话实例
//   3. 8 个会话实例（上限）
//   4. 8 个会话实例 + 3 条终端保活（上限 + 终端上限）
// 通过线：8 实例 + 3 终端 ≤ 150 MB（方案 §11 验收清单第 11 项），
// 且各档增量与 §4.9 量级估计同数量级（实例 DOM 每实例 1–3 MB、
// 时间线数据单实例 0.5–5 MB）。
//
// 前置：vite dev 跑在 5199（npm run dev -- --port 5199）；四台 podium 由
// 本脚本自举（4099/4098/4097/4095，临时 home 在 $HOME/.agents/tmp）。
//
// 运行：node visual/calibration/multi-instance-p4/memory.cjs
// 产物：memory-results.txt（本目录，提交进 git 作证据）。

const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

const REPO = path.resolve(__dirname, "../../../../..");
const BASE = "http://127.0.0.1:5199";
const OUT = __dirname;

const PODIUMS = [
  { key: "a", port: 4099, name: null },
  { key: "b", port: 4098, name: "P4B" },
  { key: "c", port: 4097, name: "P4C" },
  { key: "d", port: 4095, name: "P4D" },
];

// 8 个会话摊在 4 台服务器上（3/2/2/1），与组合走查同布局
const INSTANCE_PLAN = [
  { key: "a1", server: "a" },
  { key: "a2", server: "a" },
  { key: "a3", server: "a" },
  { key: "b1", server: "b" },
  { key: "b2", server: "b" },
  { key: "c1", server: "c" },
  { key: "c2", server: "c" },
  { key: "d1", server: "d" },
];
const TERMINAL_HOPS = ["a1", "b1", "c1"]; // 面板开着依次逛 → 保活 3 条终端

const procs = [];
function startPodium({ port, key, name }) {
  return new Promise((resolve, reject) => {
    const home = path.join(os.homedir(), `.agents/tmp/podium-p4-home-${key}`);
    fs.mkdirSync(home, { recursive: true });
    const args = ["run", "podium", "serve", "--port", String(port), "--home", home];
    if (name) {
      args.push("--cors-origin", "http://127.0.0.1:5199");
    }
    const proc = spawn("uv", args, {
      cwd: REPO,
      env: { ...process.env, PATH: `${process.env.HOME}/.local/bin:${process.env.PATH}` },
      detached: true,
      stdio: "ignore",
    });
    procs.push(proc);
    proc.on("error", reject);
    const timer = setInterval(async () => {
      try {
        const res = await fetch(`http://127.0.0.1:${port}/api/health`);
        if (res.ok) {
          clearInterval(timer);
          resolve();
        }
      } catch {
        /* 还没起来 */
      }
    }, 300);
  });
}

async function stopPodiums() {
  for (const proc of procs) {
    if (!proc) continue;
    try {
      process.kill(-proc.pid, "SIGKILL");
    } catch {
      /* 已退出 */
    }
  }
  for (const { port } of PODIUMS) {
    for (;;) {
      try {
        await fetch(`http://127.0.0.1:${port}/api/health`);
        await new Promise((r) => setTimeout(r, 300));
      } catch {
        break;
      }
    }
  }
}

async function createSession(port, marker) {
  const res = await fetch(`http://127.0.0.1:${port}/api/sessions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ provider: "opencode", workdir: REPO, text: marker }),
  });
  if (!res.ok) throw new Error(`create session failed: ${res.status}`);
  const data = await res.json();
  return data.session_id;
}

async function main() {
  // 进程组 SIGKILL 后 socket 可能触发 undici 的 setTypeOfService EINVAL
  // 异步异常（p1/p3 已留档的已知收尾竞态）——提前安装，只吞这一个，其余照常抛出
  process.on("uncaughtException", (err) => {
    if (err && err.code === "EINVAL") return;
    throw err;
  });

  for (const podium of PODIUMS) {
    await startPodium(podium);
  }

  const portOf = { a: 4099, b: 4098, c: 4097, d: 4095 };
  const sidOf = {};
  for (const { key, server } of INSTANCE_PLAN) {
    sidOf[key] = await createSession(portOf[server], `P4MEM ${key} memory session`);
  }

  const browser = await chromium.launch();
  const browserVersion = browser.version();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  page.setDefaultTimeout(20_000);

  await page.goto(`${BASE}/`);
  await page.waitForSelector('textarea[aria-label="Message"]');
  await page.waitForFunction(() => {
    const el = [...document.querySelectorAll("*")].find(
      (d) => d.className.includes && d.className.includes("groupMeta") && d.offsetHeight > 0,
    );
    return el && !el.textContent.includes("offline");
  });

  const serverIds = { a: "srv_local" };
  for (const { key, port, name } of PODIUMS) {
    if (!name) continue;
    serverIds[key] = await page.evaluate(
      ([n, baseUrl]) =>
        window.__conductor.stores.servers.getState().addServer({ name: n, baseUrl, auth: { type: "none" } }).id,
      [name, `http://127.0.0.1:${port}`],
    );
  }
  await page.waitForTimeout(2000);

  const sessionUrl = (key) =>
    `/session/${sidOf[key]}?server=${serverIds[INSTANCE_PLAN.find((i) => i.key === key)?.server]}`;
  const openInstance = async (key) => {
    await page.evaluate((h) => {
      window.location.hash = h;
    }, sessionUrl(key));
    await page.waitForFunction(
      (sid) => {
        const el = [...document.querySelectorAll("[data-turn-id]")].find((e) => e.offsetHeight > 0);
        return el && window.location.hash.includes(sid);
      },
      sidOf[key],
      { timeout: 30_000 },
    );
    await page.waitForTimeout(600);
  };

  // CDP 取堆：强制 GC 后读 JSHeapUsedSize，3 次取中位数（消除 GC 时机抖动）
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Performance.enable");
  async function heapMb() {
    const samples = [];
    for (let i = 0; i < 3; i += 1) {
      await cdp.send("HeapProfiler.collectGarbage");
      await page.waitForTimeout(400);
      const { metrics } = await cdp.send("Performance.getMetrics");
      samples.push(metrics.find((m) => m.name === "JSHeapUsedSize").value);
    }
    samples.sort((x, y) => x - y);
    return { median: samples[1], samples };
  }

  const rows = [];
  async function measure(label) {
    const { median, samples } = await heapMb();
    rows.push({ label, mb: median / 1024 / 1024, samples: samples.map((s) => (s / 1024 / 1024).toFixed(1)) });
    console.log(`${label}: ${(median / 1024 / 1024).toFixed(1)} MB (samples ${rows[rows.length - 1].samples.join(" / ")} MB)`);
  }

  await page.waitForTimeout(1000);
  await measure("空白页（0 实例）");

  await openInstance("a1");
  await measure("1 实例");

  for (const { key } of INSTANCE_PLAN.slice(1)) {
    await openInstance(key);
  }
  await measure("8 实例（上限）");

  // 面板开着依次逛 A/B/C 服务器的会话 → 保活表 3 条终端。
  // 当前路由在 d1（D）：面板只对当前服务器 ensure 终端，先切回 A 的会话再开面板。
  await openInstance("a1");
  await page.getByRole("button", { name: "Toggle terminal panel" }).click();
  await page.waitForSelector('[data-server-id="srv_local"] .xterm:visible', { timeout: 30_000 });
  for (const key of TERMINAL_HOPS.slice(1)) {
    await openInstance(key);
    await page.waitForSelector(`[data-server-id="${serverIds[INSTANCE_PLAN.find((i) => i.key === key)?.server]}"] .xterm:visible`, {
      timeout: 30_000,
    });
    await page.waitForTimeout(800);
  }
  const termState = await page.evaluate(() => {
    const state = window.__conductor.stores.terminalSessions.getState();
    return { open: state.open, sessions: [...state.sessions] };
  });
  await measure("8 实例 + 3 终端（双上限）");

  await browser.close();

  const finalRow = rows[rows.length - 1];
  const pass = finalRow.mb <= 150;
  const lines = [];
  lines.push("多实例阶段 4 内存实测（JSHeapUsedSize，CDP HeapProfiler.collectGarbage 后取 3 次中位数）");
  lines.push(`日期：${new Date().toISOString().slice(0, 10)}　平台：${process.platform}　Chromium：${browserVersion}`);
  lines.push("");
  lines.push("档位 | 堆已用（中位数） | 相对上一档 | 3 次采样（MB）");
  lines.push("--- | --- | --- | ---");
  for (let i = 0; i < rows.length; i += 1) {
    const delta = i === 0 ? "—" : `+${(rows[i].mb - rows[i - 1].mb).toFixed(1)} MB`;
    lines.push(`${rows[i].label} | ${rows[i].mb.toFixed(1)} MB | ${delta} | ${rows[i].samples.join(" / ")}`);
  }
  lines.push("");
  lines.push(`终端保活表实测：open=${termState.open}，sessions=[${termState.sessions.join(", ")}]（预期 3 条）`);
  lines.push(`通过线（方案 §11 验收第 11 项）：8 实例 + 3 终端 ≤ 150 MB —— ${pass ? "PASS" : "FAIL"}（实测 ${finalRow.mb.toFixed(1)} MB）`);
  fs.writeFileSync(path.join(OUT, "memory-results.txt"), `${lines.join("\n")}\n`);

  try {
    await stopPodiums();
  } catch {
    /* 端口已释放即可 */
  }
  process.exit(pass ? 0 : 1);
}

main().catch((err) => {
  console.error(err);
  for (const proc of procs) {
    if (!proc) continue;
    try {
      process.kill(-proc.pid, "SIGKILL");
    } catch {
      /* 已退出 */
    }
  }
  process.exit(1);
});
