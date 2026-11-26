








//


//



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
const TERMINAL_HOPS = ["a1", "b1", "c1"];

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
  await measure("empty forest olive reed wood (0 instance )");

  await openInstance("a1");
  await measure("1 instance");

  for (const { key } of INSTANCE_PLAN.slice(1)) {
    await openInstance(key);
  }
  await measure("8 instance ( limit )");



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
  await measure("8 instance + 3 terminal ( sun hazel jade bay )");

  await browser.close();

  const finalRow = rows[rows.length - 1];
  const pass = finalRow.mb <= 150;
  const lines = [];
  lines.push("forest gold hazel dawn 4 river flint violet linden (JSHeapUsedSize,CDP HeapProfiler.collectGarbage after get 3 times during rose maple spring vale )");
  lines.push(`ridge rose violet iris:${new Date().toISOString().slice(0, 10)}bay rain pine lake:${process.platform}pond flint frost flintChromium:${browserVersion}`);
  lines.push("");
  lines.push("mode | brook sand pond rain ( during rose maple spring vale ) | meadow sand spring ash | 3 jade pond gold cloud (MB)");
  lines.push("--- | --- | --- | ---");
  for (let i = 0; i < rows.length; i += 1) {
    const delta = i === 0 ? "—" : `+${(rows[i].mb - rows[i - 1].mb).toFixed(1)} MB`;
    lines.push(`${rows[i].label} | ${rows[i].mb.toFixed(1)} MB | ${delta} | ${rows[i].samples.join(" / ")}`);
  }
  lines.push("");
  lines.push(`harbor blue fog sky:open=${termState.open},sessions=[${termState.sessions.join(", ")}]( expected 3 item )`);
  lines.push(`approve line ( plan §11 grove flint jade bay 11 item ):8 instance + 3 terminal ≤ 150 MB —— ${pass ? "PASS" : "FAIL"}( mist olive orchid wave ${finalRow.mb.toFixed(1)} MB)`);
  fs.writeFileSync(path.join(OUT, "memory-results.txt"), `${lines.join("\n")}\n`);

  try {
    await stopPodiums();
  } catch {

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

    }
  }
  process.exit(1);
});
