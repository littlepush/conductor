// 多实例阶段 4 组合走查（真实 podium × 4 + vite dev，playwright 驱动）。
// 方案 §七阶段 4 验证表：多实例 × 终端保活 × 离线恢复的合并场景——
// 8 实例 + 3 终端 + 抽屉 + 断网恢复，全部断言在「同一现场」上叠加：
//   P4-1 8 个实例跨 4 台服务器全部挂载：逐实例设置界面状态（草稿 / 右栏
//        页签 / 折叠），全部 8 个互切一轮：状态零串扰 + 无全量 turns 重拉
//   P4-2 第 9 个实例打开（LRU 淘汰组合态）：最久未看的被卸载、淘汰实例的
//        草稿保留、其余实例与状态不受影响
//   P4-3 终端保活 × 实例切换：面板开着跨服务器逛（保活表 ≤3、上限淘汰
//        最久未用的、PTY 子进程按保活表存活 / 回收）
//   P4-4 抽屉归属与联动（§4.8 规则走查，真实 UI 路径）：注入 tool_call 点
//        文件链接开抽屉（真实 fs 取数）；切换实例 → 抽屉不动；实例消失且抽屉
//        归属它 → 抽屉关闭。可达路径两条：LRU 淘汰（URL 导航驱动）与服务器
//        删除（DEV 句柄 removeServer，与 p1 W5 / p3 P3-6 同先例）——抽屉是
//        全屏 scrim 模态，打开时侧栏 × 指针不可达，× 路径的归属清理由
//        closeInstance.test.ts 单测覆盖
//   P4-5 断网恢复组合：杀一台 podium（其上的实例 + 存活的其他服务器终端
//        同在现场）→ 离线实例的时间线数据保留（G11 口径）→ 重启后自动
//        重订阅、可见后消息文本无重复拼接
//   P4-6 控制台噪音总断言（断网前的全部阶段；断网阶段的网络错误属环境
//        预期，只记录不判失败）
//
// 前置：vite dev 跑在 5199（npm run dev -- --port 5199）；四台 podium 由
// 本脚本自举（4099/4098/4097/4095，临时 home 在 $HOME/.agents/tmp；
// 4096 被本机 opencode 占用故跳过）。
//
// 运行：node visual/calibration/multi-instance-p4/walkthrough.cjs
// 产物：walkthrough-results.txt + 关键截图（本目录，提交进 git 作证据）。

const { chromium } = require("playwright");
const { spawn, spawnSync } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

// 仓库根（conductor/）：本目录上五级。podium 临时 home 固定在根仓库的
// $HOME/.agents/tmp（工作区规范指定的临时目录）。
const REPO = path.resolve(__dirname, "../../../../..");
const BASE = "http://127.0.0.1:5199";
const OUT = __dirname;

// 四台 podium：4099 = 首屏登记的同源 LOCAL（vite 代理指向它），
// 4098/4097/4095 = 走查脚本登记的 P4B / P4C / P4D（4096 被本机 opencode 占用，跳过）。
const PODIUMS = [
  { key: "a", port: 4099, name: null },
  { key: "b", port: 4098, name: "P4B" },
  { key: "c", port: 4097, name: "P4C" },
  { key: "d", port: 4095, name: "P4D" },
];

// 实例布局：8 个会话摊在 4 台服务器上（3/2/2/1），外加 e1 作第 9 开。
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
const MARKERS = {};
for (const { key } of [...INSTANCE_PLAN, { key: "e1", server: "a" }, { key: "x1", server: "a" }]) {
  MARKERS[key] = `P4${key.toUpperCase()} combo session`;
}

const results = [];
function check(name, ok, extra = "") {
  results.push(`${ok ? "PASS" : "FAIL"} ${name}${extra ? " — " + extra : ""}`);
  console.log(results[results.length - 1]);
}

const procs = [];
function startPodium({ port, key, name }) {
  return new Promise((resolve, reject) => {
    const home = path.join(os.homedir(), `.agents/tmp/podium-p4-home-${key}`);
    fs.mkdirSync(home, { recursive: true });
    // detached：独立进程组，清理按组 SIGKILL——只杀 uv 包装进程会留下
    // 持有端口的 python 子进程（孤儿 podium 会让离线断言彻底失真）
    // 4099（LOCAL）走 vite 代理同源，无跨域；B/C/D 是浏览器直连的跨源
    // 服务器，必须带 --cors-origin 允许 vite dev 源，否则健康探活的
    // CORS 报错会污染控制台噪音断言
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
    // 按下标落位（不是 push）：断网恢复会重启同一台 podium，push 会让
    // 重启的进程落在数组尾部、收尾清理按 PODIUMS 下标杀漏，留下孤儿
    procs[PODIUMS.findIndex((p) => p.key === key)] = proc;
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

async function stopPodium(key) {
  const idx = PODIUMS.findIndex((p) => p.key === key);
  const proc = procs[idx];
  if (proc) {
    try {
      process.kill(-proc.pid, "SIGKILL");
    } catch {
      /* 已退出 */
    }
    procs[idx] = null;
  }
  const { port } = PODIUMS[idx];
  // 等到端口真正释放（有界等待：podium 不是我们自举的——比如上轮残留的
  // 孤儿进程——等 15 秒即放弃，避免收尾清理把脚本挂死）
  const deadline = Date.now() + 15_000;
  for (;;) {
    try {
      await fetch(`http://127.0.0.1:${port}/api/health`);
      if (Date.now() > deadline) return;
      await new Promise((r) => setTimeout(r, 300));
    } catch {
      return;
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

/** 子进程是否还活着（walkthrough 本机跑，podium 的 PTY 子进程同机）。 */
function pidAlive(pid) {
  const out = spawnSync("ps", ["-p", String(pid), "-o", "pid="]);
  return out.status === 0 && out.stdout.toString().trim() !== "";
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

  // 造 9 个会话（首 turn 起 baton 快速失败——会话与消息落库即可，走查只依赖
  // turn / user 消息帧、路由 touch + activeServer 跟随 + 终端通道）。
  const portOf = { a: 4099, b: 4098, c: 4097, d: 4095 };
  const sidOf = {};
  for (const { key, server } of [...INSTANCE_PLAN, { key: "e1", server: "a" }, { key: "x1", server: "a" }]) {
    sidOf[key] = await createSession(portOf[server], MARKERS[key]);
  }

  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  page.setDefaultTimeout(20_000);

  // 控制台噪音收集（P4-6：断网前的全部阶段必须零噪音）
  const consoleErrors = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      consoleErrors.push(msg.text());
    }
  });
  page.on("pageerror", (err) => {
    consoleErrors.push(`pageerror: ${err}`);
  });

  // 全量 turns 列表请求计数（P4-1 不重拉断言；跨源请求同样按 pathname 计数）
  const detailFetches = new Map();
  page.on("request", (req) => {
    if (req.method() !== "GET") return;
    const m = /^\/api\/sessions\/([^/]+)\/turns$/.exec(new URL(req.url()).pathname);
    if (m) {
      detailFetches.set(m[1], (detailFetches.get(m[1]) || 0) + 1);
    }
  });

  const gotoHash = (hash) =>
    page.evaluate((h) => {
      window.location.hash = h;
    }, hash);
  const currentHash = () => page.evaluate(() => window.location.hash);
  const turnNodeCount = () => page.evaluate(() => document.querySelectorAll("[data-turn-id]").length);
  const draftOf = (sid) =>
    page.evaluate((key) => window.__conductor.stores.draft.getState().drafts[key]?.text ?? null, sid);
  const instanceUiOf = (key) =>
    page.evaluate((k) => {
      const ui = window.__conductor.stores.instanceUi.getState().byKey[k];
      return ui ? { ...ui } : null;
    }, key);
  const fillVisibleComposer = (text) => page.locator('textarea[aria-label="Message"]:visible').fill(text);
  const panelCollapsed = () =>
    page.evaluate(() => {
      const strip = document.querySelector('[data-layout="inspector-strip"]');
      return Boolean(strip && strip.offsetHeight > 0);
    });
  const invalidateHealth = (serverId) =>
    page.evaluate(
      (sid) =>
        window.__conductor.queryClient.invalidateQueries({
          queryKey: [sid, "health", "probe"],
        }),
      serverId,
    );

  await page.goto(`${BASE}/`);
  await page.waitForSelector('textarea[aria-label="Message"]');
  // 等首屏探活与侧栏会话列表落定
  await page.waitForFunction(() => {
    const el = [...document.querySelectorAll("*")].find(
      (d) => d.className.includes && d.className.includes("groupMeta") && d.offsetHeight > 0,
    );
    return el && !el.textContent.includes("offline");
  });

  // 登记 P4B / P4C / P4D 服务器条目（指向本机另外三台 podium）
  const serverIds = { a: "srv_local" };
  for (const { key, port, name } of PODIUMS) {
    if (!name) continue;
    serverIds[key] = await page.evaluate(
      ([n, baseUrl]) =>
        window.__conductor.stores.servers.getState().addServer({ name: n, baseUrl, auth: { type: "none" } }).id,
      [name, `http://127.0.0.1:${port}`],
    );
  }
  await page.waitForTimeout(2000); // 等新服务器条目探活与首屏数据落定

  const sessionUrl = (key) => `/session/${sidOf[key]}?server=${serverIds[INSTANCE_PLAN.find((i) => i.key === key)?.server ?? "a"]}`;
  const uiKey = (key) => `${serverIds[INSTANCE_PLAN.find((i) => i.key === key)?.server ?? "a"]}/${sidOf[key]}`;
  const openInstance = async (key) => {
    await gotoHash(sessionUrl(key));
    await page.waitForFunction(
      (sid) => {
        const el = [...document.querySelectorAll("[data-turn-id]")].find((e) => e.offsetHeight > 0);
        return el && window.location.hash.includes(sid);
      },
      sidOf[key],
      { timeout: 30_000 },
    );
    await page.waitForTimeout(600); // 订阅与 backfill 落定
  };

  // ---------- P4-1 8 实例挂载 + 界面状态隔离 + 零重拉 ----------
  for (const { key } of INSTANCE_PLAN) {
    await openInstance(key);
  }
  check("P4-1 8 个实例全部挂载（turn DOM 8 个）", (await turnNodeCount()) === 8, `turnNodes=${await turnNodeCount()}`);
  await page.screenshot({ path: `${OUT}/p4-w1-eight-instances.png` });

  // 逐实例设置互不相同的界面状态
  await openInstance("a1");
  await fillVisibleComposer("draft-p4-a1");
  await openInstance("a2");
  await page.getByRole("tab", { name: "FILES" }).click();
  await page.waitForTimeout(300);
  await openInstance("b1");
  await page.getByRole("button", { name: "Collapse panel" }).click();
  await page.waitForTimeout(300);
  await openInstance("c2");
  await fillVisibleComposer("draft-p4-c2");
  check("P4-1 前置：四个实例的界面状态已分别写入", true);

  // 全量 turns 请求基线（每个会话恰好 1 次 = 首次打开那次）
  const turnsBaseline = new Map(detailFetches);

  // 全部 8 个互切一轮（逆序 + 正序），组合态下状态不串
  for (const { key } of [...INSTANCE_PLAN].reverse()) {
    await openInstance(key);
  }
  for (const { key } of INSTANCE_PLAN) {
    await openInstance(key);
  }
  check("P4-1 a1 草稿保留（一轮互切后）", (await draftOf(sidOf.a1)) === "draft-p4-a1", `draft=${await draftOf(sidOf.a1)}`);
  check("P4-1 a2 右栏页签保留（FILES）", (await instanceUiOf(uiKey("a2")))?.inspectorTab === "files");
  check("P4-1 b1 右栏折叠保留（instanceUi collapsed=true）", (await instanceUiOf(uiKey("b1")))?.inspectorCollapsed === true);
  await openInstance("b1");
  check("P4-1 b1 右栏折叠保留（可见态窄轨）", await panelCollapsed());
  check("P4-1 c2 草稿保留", (await draftOf(sidOf.c2)) === "draft-p4-c2");
  let refetch = 0;
  for (const [sid, count] of detailFetches) {
    refetch += count - (turnsBaseline.get(sid) || 0);
  }
  check("P4-1 一轮互切全程无全量 turns 重拉", refetch === 0, `turns+${refetch}`);

  // ---------- P4-2 第 9 个实例打开：LRU 淘汰（组合态） ----------
  // P4-1 正序一轮的表首 = a1（正序第一个被 touch，此后未再碰过它）；
  // 打开 e1（第 9 个）→ a1 被淘汰。草稿在 P4-1 设置阶段写在 a1 上。
  await openInstance("e1");
  await page.waitForTimeout(1200); // 等第 9 个实例订阅与渲染落定
  check("P4-2 开第 9 个：实例数收敛上限 8（turn DOM 8 个）", (await turnNodeCount()) === 8, `turnNodes=${await turnNodeCount()}`);
  check("P4-2 被淘汰的 a1 草稿保留（LRU 不清草稿）", (await draftOf(sidOf.a1)) === "draft-p4-a1");
  check("P4-2 其余实例状态不受影响（c2 草稿）", (await draftOf(sidOf.c2)) === "draft-p4-c2");
  check("P4-2 其余实例状态不受影响（a2 页签 FILES）", (await instanceUiOf(uiKey("a2")))?.inspectorTab === "files");
  check("P4-2 第 9 开落定后路由在 e1", (await currentHash()).includes(sidOf.e1), await currentHash());
  await page.screenshot({ path: `${OUT}/p4-w2-evict.png` });

  // ---------- P4-3 终端保活 × 实例切换 ----------
  await page.getByRole("button", { name: "Toggle terminal panel" }).click();
  await page.waitForSelector('[data-server-id="srv_local"] .xterm:visible', { timeout: 30_000 });
  check("P4-3 打开面板：当前服务器（A）终端出现", true);

  const termStore = () =>
    page.evaluate(() => {
      const state = window.__conductor.stores.terminalSessions.getState();
      return { open: state.open, sessions: [...state.sessions] };
    });
  const runInTerminal = async (serverId, cmd, marker) => {
    await page.locator(`[data-server-id="${serverId}"] .xterm:visible`).first().click();
    await page.waitForTimeout(800);
    await page.keyboard.type(cmd);
    await page.keyboard.press("Enter");
    try {
      await page.waitForFunction(
        ([id, needle]) => {
          const pane = document.querySelector(`[data-server-id="${id}"]`);
          return pane !== null && pane.offsetHeight > 0 && pane.textContent.includes(needle);
        },
        [serverId, marker],
        { timeout: 30_000 },
      );
    } catch {
      // 偶发丢键重发一次（p3 走查同款处置）
      await page.locator(`[data-server-id="${serverId}"] .xterm:visible`).first().click();
      await page.keyboard.type(cmd);
      await page.keyboard.press("Enter");
      await page.waitForFunction(
        ([id, needle]) => {
          const pane = document.querySelector(`[data-server-id="${id}"]`);
          return pane !== null && pane.offsetHeight > 0 && pane.textContent.includes(needle);
        },
        [serverId, marker],
        { timeout: 30_000 },
      );
    }
  };
  const pidFromMarker = (serverId, prefix) =>
    page.evaluate(
      ([id, pre]) => {
        const pane = document.querySelector(`[data-server-id="${id}"]`);
        const match = pane?.textContent.match(new RegExp(`${pre}(\\d+)`));
        return match ? Number(match[1]) : null;
      },
      [serverId, prefix],
    );

  // 三台服务器各起标记进程：A（当前 e1）→ B（b1）→ C（c1）
  await runInTerminal(serverIds.a, "echo P4AMARKER_$$", "P4AMARKER_");
  const pidA = await pidFromMarker(serverIds.a, "P4AMARKER_");
  check("P4-3 A 终端标记进程已起（pid 存活）", pidA !== null && pidAlive(pidA), `pid=${pidA}`);

  await openInstance("b1");
  await page.waitForSelector(`[data-server-id="${serverIds.b}"] .xterm:visible`, { timeout: 30_000 });
  await runInTerminal(serverIds.b, "echo P4BMARKER_$$", "P4BMARKER_");
  const pidB = await pidFromMarker(serverIds.b, "P4BMARKER_");

  await openInstance("c1");
  await page.waitForSelector(`[data-server-id="${serverIds.c}"] .xterm:visible`, { timeout: 30_000 });
  await runInTerminal(serverIds.c, "echo P4CMARKER_$$", "P4CMARKER_");
  const pidC = await pidFromMarker(serverIds.c, "P4CMARKER_");

  const store3 = await termStore();
  check(
    "P4-3 保活表 = [A, B, C]（3 台各一）",
    JSON.stringify(store3.sessions) === JSON.stringify([serverIds.a, serverIds.b, serverIds.c]),
    JSON.stringify(store3.sessions),
  );
  check(
    "P4-3 面板头跟随当前服务器（C）",
    (await page.locator("[data-layout='terminal-dock']").innerText()).toLowerCase().includes("p4c"),
  );

  // 先把 A 重新 touch 到表尾（逛一台 A 的会话），再逛到 d1：
  // 现状 [A, B, C] → touch A → [B, C, A] → ensure D 时淘汰最久未用的 B
  await openInstance("a3");
  await openInstance("d1");
  await page.waitForSelector(`[data-server-id="${serverIds.d}"] .xterm:visible`, { timeout: 30_000 });
  const storeAfterD = await termStore();
  check(
    "P4-3 逛到 D：保活表收敛上限 3（最久未用的 B 被淘汰）",
    storeAfterD.sessions.length === 3 && !storeAfterD.sessions.includes(serverIds.b),
    JSON.stringify(storeAfterD.sessions),
  );
  const paneBGone = await page.evaluate((id) => document.querySelector(`[data-server-id="${id}"]`) === null, serverIds.b);
  check("P4-3 B 的终端体已卸载", paneBGone);
  await page.waitForTimeout(1500); // 等 WS 关闭与服务端回收 PTY 落定
  check("P4-3 B 的 PTY 子进程已回收（ps 查不到）", pidB !== null && !pidAlive(pidB), `pid=${pidB}`);
  check("P4-3 A / C 的 PTY 不受影响（pid 都活着）", pidAlive(pidA) && pidAlive(pidC), `A=${pidA} C=${pidC}`);

  // 在保活表内来回切实例：PTY 全部不断
  await openInstance("c2"); // C 在表内
  await openInstance("a3"); // A 在表内
  await openInstance("e1"); // A 在表内
  check("P4-3 保活表内来回切：A / C 的 PTY 仍活着", pidAlive(pidA) && pidAlive(pidC));
  const storeFinal = await termStore();
  check("P4-3 保活表维持 3 条（表内服务器复用，不新建）", storeFinal.sessions.length === 3, JSON.stringify(storeFinal.sessions));
  await page.screenshot({ path: `${OUT}/p4-w3-terminal-combo.png` });

  // ---------- P4-4 抽屉归属与联动（§4.8 规则，真实 UI 路径） ----------
  // 抽屉是顶层全屏 scrim 模态：打开时侧栏 × 指针不可达，「× 关闭 + 抽屉开着」
  // 的组合用户在真实浏览器里走不到——× 路径的归属清理由 closeInstance.test.ts
  // 单测覆盖；走查用两条真实可达路径验证同一规则：切换实例（不动）+
  // LRU 淘汰（关）+ 服务器删除（关，DEV 句柄 removeServer 与 p1 W5 / p3 P3-6 同先例）。
  const drawerOpen = () => page.evaluate(() => document.querySelector('[role="dialog"]') !== null);
  /** 注入 read_file tool_call 事件（DEV 句柄），时间线渲染出真实文件链接。 */
  const injectFileToolCall = (serverId, sessionId, seq) =>
    page.evaluate(
      ([sid, session, target, sq]) => {
        const server = window.__conductor.stores.servers.getState().servers.find((s) => s.id === sid);
        window.__conductor.stores.timeline.getState().ingestFrame(server, session, {
          frame: "event",
          event: {
            seq: sq,
            event_id: `evt_p4_drawer_${session}`,
            session_id: session,
            turn_id: "",
            event: "tool_call",
            ts: new Date().toISOString(),
            data: {
              tool_call_id: `tc_p4_drawer_${session}`,
              title: "README.md",
              name: "read_file",
              kind: "read",
              action: "read_file",
              targets: [target],
              status: "completed",
              ended_at: new Date().toISOString(),
            },
          },
        });
      },
      [serverId, sessionId, `${REPO}/README.md`, seq],
    );
  const openDrawerViaFileLink = async () => {
    await page.waitForSelector('[class*="toolFileLink"]:visible', { timeout: 10_000 });
    await page.locator('[class*="toolFileLink"]:visible').first().click();
    await page.waitForSelector('[role="dialog"]', { timeout: 10_000 });
  };

  // 1) 在 a2 上开抽屉（真实 fs 取数路径）
  await openInstance("a2"); // A 服务器会话
  await injectFileToolCall(serverIds.a, sidOf.a2, 999001);
  await openDrawerViaFileLink();
  check("P4-4 点文件链接：抽屉打开（真实 fs 取数路径）", true);
  await page.screenshot({ path: `${OUT}/p4-w4-drawer.png` });

  // 2) 切换实例 → 抽屉不动（§4.8：用户可能正对照其他会话的内容看文件）
  await openInstance("b1");
  check("P4-4 切到 b1：抽屉不动", await drawerOpen());
  await openInstance("c1");
  check("P4-4 切到 c1：抽屉不动", await drawerOpen());

  // 3) LRU 淘汰归属实例 a2 → 抽屉关闭。
  //    上面 touch 过 b1 / c1，再把其余 5 个 touch 一遍，a2 即表首；
  //    开 x1（第 9 个实例）→ 淘汰 a2。
  for (const key of ["a3", "b2", "c2", "d1", "e1"]) {
    await openInstance(key);
    check(`P4-4 切到 ${key}：抽屉不动`, await drawerOpen());
  }
  check("P4-4 前置：抽屉仍开着 a2 的文件（a2 尚未被淘汰）", await drawerOpen());
  await openInstance("x1"); // 第 9 个实例 → LRU 淘汰表首 a2
  await page.waitForTimeout(1200);
  check("P4-4 LRU 淘汰归属实例 a2：抽屉已关闭", !(await drawerOpen()));
  check("P4-4 LRU 淘汰后实例数仍为上界 8", (await turnNodeCount()) === 8, `turnNodes=${await turnNodeCount()}`);

  // 4) 服务器删除（b1 的场）：抽屉开在 b1 的文件上，删服务器 B → 抽屉关闭 + 导航离开
  await openInstance("b1");
  await injectFileToolCall(serverIds.b, sidOf.b1, 999002);
  await openDrawerViaFileLink();
  check("P4-4 b1 抽屉已打开", await drawerOpen());
  await page.evaluate((id) => window.__conductor.stores.servers.getState().removeServer(id), serverIds.b);
  await page.waitForTimeout(1200);
  check("P4-4 删除服务器 B：抽屉已关闭（归属实例随之消失）", !(await drawerOpen()));
  check("P4-4 删除服务器 B：当前路由离开 b1", !(await currentHash()).includes(sidOf.b1), await currentHash());
  await page.screenshot({ path: `${OUT}/p4-w4b-server-removal-drawer.png` });

  // ---------- P4-6 断网前的控制台噪音总断言 ----------
  check(
    "P4-6 断网前全程控制台无异常噪音（含 display:none 期间的 ResizeObserver/fit）",
    consoleErrors.length === 0,
    consoleErrors.join(" | ").slice(0, 300),
  );
  const errorsBeforeOffline = consoleErrors.length;

  // ---------- P4-5 断网恢复组合（终端面板开着、抽屉开着、8 实例同在现场） ----------
  const dKey = `${serverIds.d}/${sidOf.d1}`;
  const c1Key = `${serverIds.c}/${sidOf.c1}`;
  const timelineTurns = (key) =>
    page.evaluate((k) => {
      const t = window.__conductor.stores.timeline.getState().sessions[k];
      return t ? Object.keys(t.turns).length : -1;
    }, key);
  // 实例容器数（page 根的子节点 = 1 空白草稿 + N 个会话实例），
  // 与 turn 节点数对照可区分「实例被卸载」与「实例在但数据被清」
  const pageRootChildCount = () =>
    page.evaluate(() => {
      const root = [...document.querySelectorAll("div")].find(
        (d) => d.className.includes && d.className.includes("page") && d.querySelector("textarea") !== null,
      );
      return root ? root.children.length : -1;
    });
  check("P4-5 前置：d1 的时间线数据在库（1 turn）", (await timelineTurns(dKey)) === 1);

  // A 的终端在 P4-4 导航中被上限淘汰重建过——pidA 早已回收。
  // 杀 D 前在当前（A 服务器）终端里重新起标记进程，拿一个新鲜的存活 pid。
  await openInstance("e1");
  await runInTerminal(serverIds.a, "echo P4A2MARKER_$$", "P4A2MARKER_");
  const pidA2 = await pidFromMarker(serverIds.a, "P4A2MARKER_");
  check("P4-5 前置：A 终端新标记进程已起（pid 存活）", pidA2 !== null && pidAlive(pidA2), `pid=${pidA2}`);

  await stopPodium("d");
  await invalidateHealth(serverIds.d);
  await page.waitForTimeout(2500);
  check("P4-5 杀 D 后：d1 实例的时间线数据保留（退订不清数据，G11）", (await timelineTurns(dKey)) === 1, `turns=${await timelineTurns(dKey)}`);
  check("P4-5 杀 D 后：对照组 c1 的时间线数据不受影响", (await timelineTurns(c1Key)) === 1);
  check("P4-5 杀 D 后：A 的终端 PTY 不受影响（杀 D 前新起的标记进程）", pidAlive(pidA2), `A=${pidAlive(pidA2)}`);
  // 此刻在册实例 6 个：P4-4 淘汰了 a2、删除了服务器 B（b1/b2 出册），
  // 其余（a3 / c1 / c2 / d1 / e1 / x1）一个不少。
  // 挂载断言看实例容器数（page 根 = 1 空白 + N 实例）；离线实例的时间线 DOM
  // 按 SessionConsolePage 的 showTimeline 口径让位给 OfflineNotice（数据保留
  // 在 store，恢复在线即重新投影），turn 节点数离线时少 1 是预期形态。
  const instancesAfterKill = await pageRootChildCount();
  check(
    "P4-5 杀 D 后：其余实例容器仍全部挂载（1 空白 + 6 实例）",
    instancesAfterKill === 7,
    `pageRootChildren=${instancesAfterKill}`,
  );
  await page.screenshot({ path: `${OUT}/p4-w5-offline.png` });

  await startPodium(PODIUMS[3]);
  await page.waitForTimeout(1000);
  await invalidateHealth(serverIds.d);
  await page.waitForTimeout(1500);
  // 恢复在线：订阅副作用重跑自动重订阅补拉，切到 d1 验证数据完整无重复
  await openInstance("d1");
  const markerCount = await page.evaluate((marker) => {
    const visible = [...document.querySelectorAll("[data-turn-id]")].filter((el) => el.offsetHeight > 0);
    const text = visible.map((el) => el.innerText).join("\n");
    return text.split(marker).length - 1;
  }, MARKERS.d1);
  check("P4-5 恢复在线：d1 自动重订阅补拉（时间线可见）", markerCount >= 1, `markerCount=${markerCount}`);
  check("P4-5 恢复补拉：消息文本无重复拼接（块级去重）", markerCount === 1);
  // 恢复在线后 d1 的时间线 DOM 重新投影（OfflineNotice 让位），6 个实例全有 turn 节点
  check("P4-5 恢复在线：全部实例的时间线 DOM 复原（turn DOM 6 个）", (await turnNodeCount()) === 6, `turnNodes=${await turnNodeCount()}`);
  await page.screenshot({ path: `${OUT}/p4-w6-recovered.png` });

  await browser.close();

  const failed = results.filter((r) => r.startsWith("FAIL")).length;
  fs.writeFileSync(path.join(OUT, "walkthrough-results.txt"), `${results.join("\n")}\n\n走查断言：${results.length - failed}/${results.length} 通过\n断网后新增控制台记录（环境预期，未判失败）：${consoleErrors.length - errorsBeforeOffline} 条\n`);
  console.log(`\n走查断言：${results.length - failed}/${results.length} 通过`);

  // 清理 podium
  for (let i = 0; i < PODIUMS.length; i += 1) {
    try {
      await stopPodium(PODIUMS[i].key);
    } catch {
      /* 端口已释放即可 */
    }
  }
  process.exit(failed > 0 ? 1 : 0);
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
