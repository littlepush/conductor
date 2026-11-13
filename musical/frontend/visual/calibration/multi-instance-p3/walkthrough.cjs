// 多实例阶段 3 浏览器走查（真实 podium × 4 + vite dev，playwright 驱动）。
// 覆盖方案 §八 阶段 3 浏览器走查断言（终端按服务器保活）：
//   P3-1 跨服务器切换 PTY 保活：面板开着在服务器 A 的终端里起标记进程 →
//        切到服务器 B 的会话（新终端体）→ 切回 A：标记与回滚在、
//        shell pid 不变（PTY 未断）；隐藏的终端体保持挂载（display:none）
//   P3-2 上限 3 淘汰：第四台服务器的终端 ensure 时挂断最久未用的
//        （保活表收敛、终端体卸载、服务器上子进程消失）
//   P3-3 收起 = 全部挂断：所有终端 WS 关、子进程消失；重开只对
//        当前服务器新建（新 PTY，pid 变）
//   P3-4 刷新默认收起：开合不持久化（terminalOpen 不进 conductor.panels）
//   P3-5 隐藏-显示一轮后重绘正确（xterm-screen 有尺寸）+ 全程控制台
//        无异常噪音（display:none 期间 ResizeObserver / fit 不炸控制台）
//   P3-6 服务器删除挂断终端：保活表移除该服务器、终端体卸载、PTY 回收
//   P3-7 无参 URL 规范化（阶段 2 审阅 P2 修复）：#/session/cs_x 无 ?server=
//        直达 → URL 被 replace 补写参数 → 终端 SERVER chip 显式切服务器后
//        右栏窄轨统计不漂移、URL 参数不被带偏
//
// 前置：vite dev 跑在 5199（npm run dev -- --port 5199）；四台 podium 由
// 本脚本自举（4099/4098/4097/4095，临时 home 在 $HOME/.agents/tmp；4096 被本机
// opencode 占用故跳过）。
//
// 运行：node visual/calibration/multi-instance-p3/walkthrough.cjs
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
// 4098/4097/4095 = 走查脚本登记的 P3B / P3C / P3D（4096 被本机 opencode 占用，跳过）。
const PODIUMS = [
  { key: "a", port: 4099, name: null },
  { key: "b", port: 4098, name: "P3B" },
  { key: "c", port: 4097, name: "P3C" },
  { key: "d", port: 4095, name: "P3D" },
];

const results = [];
function check(name, ok, extra = "") {
  results.push(`${ok ? "PASS" : "FAIL"} ${name}${extra ? " — " + extra : ""}`);
  console.log(results[results.length - 1]);
}

const procs = [];
function startPodium({ port, key, name }) {
  return new Promise((resolve, reject) => {
    const home = path.join(os.homedir(), `.agents/tmp/podium-p3-home-${key}`);
    fs.mkdirSync(home, { recursive: true });
    // detached：独立进程组，清理按组 SIGKILL——只杀 uv 包装进程会留下
    // 持有端口的 python 子进程（孤儿 podium 会让断言彻底失真）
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

/** 子进程是否还活着（walkthrough 本机跑，podium 的 PTY 子进程同机）。 */
function pidAlive(pid) {
  const out = spawnSync("ps", ["-p", String(pid), "-o", "pid="]);
  return out.status === 0 && out.stdout.toString().trim() !== "";
}

async function main() {
  for (const podium of PODIUMS) {
    await startPodium(podium);
  }

  // 每台 podium 造一个会话（首 turn 起 baton 快速失败——会话落库即可，
  // 走查只依赖路由 touch + activeServer 跟随 + 终端通道）
  const sessionOf = {};
  for (const { key, port, name } of PODIUMS) {
    sessionOf[key] = await createSession(port, `p3 ${name ?? "LOCAL"} 走查会话`);
  }

  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  page.setDefaultTimeout(20_000);

  // 控制台噪音收集：display:none 期间 ResizeObserver / fit 的异常都会落在这里
  const consoleErrors = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      consoleErrors.push(msg.text());
    }
  });
  page.on("pageerror", (err) => {
    consoleErrors.push(`pageerror: ${err}`);
  });

  const gotoHash = (hash) =>
    page.evaluate((h) => {
      window.location.hash = h;
    }, hash);
  const currentHash = () => page.evaluate(() => window.location.hash);
  const termStore = () =>
    page.evaluate(() => {
      const state = window.__conductor.stores.terminalSessions.getState();
      return { open: state.open, sessions: [...state.sessions] };
    });
  const paneText = (serverId) =>
    page.evaluate((id) => {
      const pane = document.querySelector(`[data-server-id="${id}"]`);
      return pane ? pane.textContent : null;
    }, serverId);
  const waitPaneOutput = async (serverId, marker) => {
    await page.waitForFunction(
      ([id, needle]) => {
        const pane = document.querySelector(`[data-server-id="${id}"]`);
        return pane !== null && pane.offsetHeight > 0 && pane.textContent.includes(needle);
      },
      [serverId, marker],
      { timeout: 30_000 },
    );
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
  const visibleScreenBox = () =>
    page.evaluate(() => {
      // 取可见 pane（隐藏 pane 的 xterm-screen 是 0×0，不能按 DOM 顺序取第一个）
      const panes = [...document.querySelectorAll("[data-server-id]")];
      const visible = panes.find((pane) => pane.offsetHeight > 0);
      if (!visible) return null;
      const screen = visible.querySelector(".xterm-screen");
      if (!screen) return null;
      const rect = screen.getBoundingClientRect();
      return { width: rect.width, height: rect.height };
    });
  /**
   * 向指定服务器（当前必可见）的终端输入一行命令并等输出出现。
   * 先沉降一会再输入（xterm 动态 import 后 WS 还要握手 hello，输入太早
   * 会被 sendInput 的「未 open 丢弃」吃掉）；偶发丢键重发一次。
   */
  const runInTerminal = async (serverId, cmd, marker) => {
    await page.locator(`[data-server-id="${serverId}"] .xterm:visible`).first().click();
    await page.waitForTimeout(800);
    await page.keyboard.type(cmd);
    await page.keyboard.press("Enter");
    try {
      await waitPaneOutput(serverId, marker);
    } catch {
      await page.locator(`[data-server-id="${serverId}"] .xterm:visible`).first().click();
      await page.keyboard.type(cmd);
      await page.keyboard.press("Enter");
      await waitPaneOutput(serverId, marker);
    }
  };

  await page.goto(`${BASE}/`);
  await page.waitForSelector('textarea[aria-label="Message"]');
  // 等首屏探活与侧栏会话列表落定
  await page.waitForFunction(() => {
    const el = [...document.querySelectorAll("*")].find(
      (d) => d.className.includes && d.className.includes("groupMeta") && d.offsetHeight > 0,
    );
    return el && !el.textContent.includes("offline");
  });

  // 登记 P3B / P3C / P3D 服务器条目（指向本机另外三台 podium）
  const serverIds = { a: "srv_local" };
  for (const { key, port, name } of PODIUMS) {
    if (!name) continue;
    serverIds[key] = await page.evaluate(
      ([n, baseUrl]) =>
        window.__conductor.stores.servers.getState().addServer({ name: n, baseUrl, auth: { type: "none" } }).id,
      [name, `http://127.0.0.1:${port}`],
    );
  }
  await page.waitForTimeout(1500); // 等新服务器条目探活与首屏数据落定

  const sessionUrl = (key) => `/session/${sessionOf[key]}?server=${serverIds[key]}`;

  // ---------- P3-1 跨服务器切换 PTY 保活 ----------
  await page.getByRole("button", { name: "Toggle terminal panel" }).click();
  await page.waitForSelector('[data-server-id="srv_local"] .xterm:visible', { timeout: 30_000 });
  check("P3-1 打开面板：当前服务器（LOCAL）终端出现", true);

  await runInTerminal("srv_local", "echo P3AMARKER_$$", "P3AMARKER_");
  const pidA = await pidFromMarker("srv_local", "P3AMARKER_");
  check("P3-1 终端可用并拿到 shell pid", pidA !== null && pidAlive(pidA), `pid=${pidA}`);

  await gotoHash(sessionUrl("b"));
  await page.waitForSelector(`[data-server-id="${serverIds.b}"] .xterm:visible`, { timeout: 30_000 });
  check("P3-1 切到 B 会话：B 的终端体出现（新 PTY）", true);
  check(
    "P3-1 面板头跟随当前服务器（B）",
    (await page.locator("[data-layout='terminal-dock']").innerText()).toLowerCase().includes("p3b"),
  );
  // A 的终端体保持挂载隐藏（PTY 不断）
  const paneAHidden = await page.evaluate((id) => {
    const pane = document.querySelector(`[data-server-id="${id}"]`);
    return pane !== null && pane.offsetHeight === 0;
  }, "srv_local");
  check("P3-1 A 的终端体保持挂载隐藏（display:none）", paneAHidden);
  const storeMid = await termStore();
  check(
    "P3-1 保活表 = [LOCAL, B]",
    JSON.stringify(storeMid.sessions) === JSON.stringify(["srv_local", serverIds.b]),
    JSON.stringify(storeMid.sessions),
  );
  // B 的终端也起个标记进程（P3-2 淘汰断言用：B 将成为最久未用）
  await runInTerminal(serverIds.b, "echo P3BMARKER_$$", "P3BMARKER_");
  const pidB = await pidFromMarker(serverIds.b, "P3BMARKER_");

  await gotoHash(sessionUrl("a"));
  await page.waitForSelector('[data-server-id="srv_local"] .xterm:visible', { timeout: 30_000 });
  // 回滚内容保留（隐藏期间输出不丢）
  check("P3-1 切回 A：回滚内容保留（P3AMARKER 还在）", (await paneText("srv_local")).includes("P3AMARKER_"));
  // PTY 未断：同一 shell 再报一次 pid，应与之前一致
  await runInTerminal("srv_local", "echo P3AALIVE_$$", "P3AALIVE_");
  const pidAAgain = await pidFromMarker("srv_local", "P3AALIVE_");
  check("P3-1 切回 A：PTY 未断（shell pid 不变）", pidAAgain !== null && pidAAgain === pidA, `${pidA} vs ${pidAAgain}`);
  // 隐藏-显示一轮后重绘正确：xterm 屏幕有实际尺寸（fit 生效）
  const boxAfterShow = await visibleScreenBox();
  check(
    "P3-5 切回后终端重绘正确（xterm-screen 有尺寸）",
    boxAfterShow !== null && boxAfterShow.width > 100 && boxAfterShow.height > 50,
    JSON.stringify(boxAfterShow),
  );
  await page.screenshot({ path: `${OUT}/p3-w1-pty-alive.png` });

  // ---------- P3-2 上限 3：第四台挂断最久未用的 ----------
  // 现状 LRU：[B, LOCAL]（B 最久未用）；依次看 C、D → ensure D 时淘汰 B
  await gotoHash(sessionUrl("c"));
  await page.waitForSelector(`[data-server-id="${serverIds.c}"] .xterm:visible`, { timeout: 30_000 });
  await runInTerminal(serverIds.c, "echo P3CMARKER_$$", "P3CMARKER_");
  const pidC = await pidFromMarker(serverIds.c, "P3CMARKER_");

  await gotoHash(sessionUrl("d"));
  await page.waitForSelector(`[data-server-id="${serverIds.d}"] .xterm:visible`, { timeout: 30_000 });
  await runInTerminal(serverIds.d, "echo P3DMARKER_$$", "P3DMARKER_");
  const pidD = await pidFromMarker(serverIds.d, "P3DMARKER_");

  const storeAfter4 = await termStore();
  const expectOrder = ["srv_local", serverIds.c, serverIds.d];
  check(
    "P3-2 第四台 ensure：保活表收敛到上限 3（最久未用的 B 被挂断）",
    JSON.stringify(storeAfter4.sessions) === JSON.stringify(expectOrder),
    JSON.stringify(storeAfter4.sessions),
  );
  const paneBGone = await page.evaluate((id) => document.querySelector(`[data-server-id="${id}"]`) === null, serverIds.b);
  check("P3-2 B 的终端体已卸载", paneBGone);
  await page.waitForTimeout(1500); // 等 WS 关闭与服务端回收 PTY 落定
  check("P3-2 B 的服务器子进程已消失（ps 查不到 pid）", pidB !== null && !pidAlive(pidB), `pid=${pidB}`);
  check("P3-2 其余终端不受影响（A/C/D 的 pid 都活着）", pidAlive(pidA) && pidAlive(pidC) && pidAlive(pidD));
  await page.screenshot({ path: `${OUT}/p3-w2-evict.png` });

  // ---------- P3-3 收起 = 全部挂断；重开只对当前服务器新建 ----------
  await page.getByRole("button", { name: "Close terminal" }).click();
  const storeClosed = await termStore();
  check(
    "P3-3 收起面板：open=false、保活表清空",
    storeClosed.open === false && storeClosed.sessions.length === 0,
    JSON.stringify(storeClosed),
  );
  await page.waitForTimeout(1500); // 等全部 WS 关闭、服务端回收 PTY
  check(
    "P3-3 全部终端子进程已消失（A/C/D）",
    !pidAlive(pidA) && !pidAlive(pidC) && !pidAlive(pidD),
    `A=${pidA} C=${pidC} D=${pidD}`,
  );

  await page.getByRole("button", { name: "Toggle terminal panel" }).click();
  await page.waitForSelector(`[data-server-id="${serverIds.d}"] .xterm:visible`, { timeout: 30_000 });
  const storeReopened = await termStore();
  check(
    "P3-3 重开面板：只对当前服务器（D）新建终端",
    JSON.stringify(storeReopened.sessions) === JSON.stringify([serverIds.d]),
    JSON.stringify(storeReopened.sessions),
  );
  await runInTerminal(serverIds.d, "echo P3DREOPEN_$$", "P3DREOPEN_");
  const pidDReopen = await pidFromMarker(serverIds.d, "P3DREOPEN_");
  check("P3-3 重开是新 PTY（pid 与挂断前不同）", pidDReopen !== null && pidDReopen !== pidD, `${pidD} -> ${pidDReopen}`);

  // ---------- P3-4 刷新默认收起 + 开合不持久化 ----------
  await page.reload();
  // 刷新后当前路由是会话页：空白草稿实例的输入框排在 DOM 第一位但是隐藏态，
  // 必须显式等「可见」的输入框（同 p1 / p2 走查惯例）
  await page.locator('textarea[aria-label="Message"]:visible').waitFor();
  await page.waitForTimeout(1000);
  const dockAfterReload = await page.evaluate(() => document.querySelector('[data-layout="terminal-dock"]') !== null);
  check("P3-4 刷新后面板默认收起（终端面板不在 DOM）", !dockAfterReload);
  const storeAfterReload = await termStore();
  check("P3-4 刷新后开合状态复位（open=false）", storeAfterReload.open === false);
  const panelsRow = await page.evaluate(() => {
    const raw = JSON.parse(localStorage.getItem("conductor.panels") || "null");
    return raw?.items?.find((item) => item.serverId === "srv_local") ?? null;
  });
  check(
    "P3-4 conductor.panels 不再携带 terminalOpen（开合不持久化）",
    panelsRow === null || !("terminalOpen" in panelsRow),
    JSON.stringify(panelsRow),
  );

  // ---------- P3-6 服务器删除挂断终端 ----------
  await page.getByRole("button", { name: "Toggle terminal panel" }).click();
  await page.waitForSelector(`[data-server-id="${serverIds.d}"] .xterm:visible`, { timeout: 30_000 });
  await runInTerminal(serverIds.d, "echo P3DREM_$$", "P3DREM_");
  const pidDRem = await pidFromMarker(serverIds.d, "P3DREM_");

  await page.evaluate((id) => window.__conductor.stores.servers.getState().removeServer(id), serverIds.d);
  await page.waitForTimeout(1200);
  const storeAfterRemoval = await termStore();
  check(
    "P3-6 删除服务器：保活表移除该服务器的终端",
    !storeAfterRemoval.sessions.includes(serverIds.d),
    JSON.stringify(storeAfterRemoval.sessions),
  );
  const paneDGone = await page.evaluate((id) => document.querySelector(`[data-server-id="${id}"]`) === null, serverIds.d);
  check("P3-6 删除服务器：终端体卸载", paneDGone);
  await page.waitForTimeout(1200);
  check("P3-6 删除服务器：PTY 子进程被回收（ps 查不到 pid）", pidDRem !== null && !pidAlive(pidDRem), `pid=${pidDRem}`);
  // 面板仍开着、当前服务器回退 → 回退服务器的终端补上
  const storeAfterRemoval2 = await termStore();
  check(
    "P3-6 删除后当前服务器回退，其终端仍在保活表",
    storeAfterRemoval2.sessions.includes("srv_local"),
    JSON.stringify(storeAfterRemoval2.sessions),
  );
  await page.screenshot({ path: `${OUT}/p3-w3-server-removal.png` });

  // ---------- P3-7 无参 URL 规范化：chip 切服务器右栏键不漂移（阶段 2 审阅 P2） ----------
  // 手输 / 书签式无参直达：进入后 URL 应被规范化补写 ?server=（replace）
  await gotoHash(`/session/${sessionOf.a}`);
  await page.waitForFunction(
    () => window.location.hash.includes("/session/") && window.location.hash.includes("server=srv_local"),
    { timeout: 10_000 },
  );
  check("P3-7 无参直达：URL 被规范化补写 ?server=srv_local（replace）", true, await currentHash());
  await page.waitForFunction(
    () => [...document.querySelectorAll("[data-turn-id]")].some((el) => el.offsetHeight > 0),
    { timeout: 30_000 },
  );
  // 收起右栏 → 窄轨统计（turn 数）渲染；随后用终端 SERVER chip 显式切服务器
  //（D2：只动 activeServer 不动路由）——规范化后键推导只吃参数，统计不漂移。
  // 注意：railStat 是 CSS 模块类名（DOM 里是哈希名），按结构取 span 文本
  const railTurnCount = () =>
    page.evaluate(() => {
      const strip = document.querySelector('[data-layout="inspector-strip"]');
      if (!strip) return null;
      const stat = strip.querySelector("span");
      const text = stat ? stat.textContent.trim() : "";
      return /^\d+$/.test(text) ? text : null;
    });
  await page.getByRole("button", { name: "Collapse panel" }).click();
  await page.waitForSelector('[data-layout="inspector-strip"]');
  const railStatBefore = await railTurnCount();
  check("P3-7 前置：右栏窄轨统计已按会话渲染", railStatBefore !== null, `turns=${railStatBefore}`);

  await page.getByRole("button", { name: /SERVER/ }).click();
  await page.getByRole("button", { name: /^p3b$/ }).click();
  await page.waitForTimeout(800); // 等 activeServer 切换与重渲染落定
  check(
    "P3-7 chip 切服务器：URL 参数不被带偏（仍 srv_local）",
    (await currentHash()).includes("server=srv_local"),
    await currentHash(),
  );
  const railStatAfter = await railTurnCount();
  check(
    "P3-7 chip 切服务器：右栏窄轨统计不漂移（键仍命中该会话）",
    railStatAfter !== null && railStatBefore !== null && railStatAfter === railStatBefore,
    `before=${railStatBefore} after=${railStatAfter}`,
  );
  // 切回 LOCAL，恢复现场
  await page.getByRole("button", { name: /SERVER/ }).click();
  await page.getByRole("button", { name: /^local$/ }).click();
  await page.getByRole("button", { name: "Expand panel" }).click();
  await page.screenshot({ path: `${OUT}/p3-w4-url-normalized.png` });

  // ---------- P3-5 控制台噪音总断言 ----------
  check(
    "P3-5 全程控制台无异常噪音（含 display:none 期间的 ResizeObserver/fit）",
    consoleErrors.length === 0,
    consoleErrors.join(" | ").slice(0, 300),
  );

  await browser.close();

  const failed = results.filter((r) => r.startsWith("FAIL")).length;
  fs.writeFileSync(path.join(OUT, "walkthrough-results.txt"), `${results.join("\n")}\n\n走查断言：${results.length - failed}/${results.length} 通过\n`);
  console.log(`\n走查断言：${results.length - failed}/${results.length} 通过`);

  // 清理 podium（进程组 SIGKILL 后 socket 可能触发 undici 的 setTypeOfService
  // EINVAL 异步异常——只吞这个已知的收尾竞态，其余照常抛出）
  process.on("uncaughtException", (err) => {
    if (err && err.code === "EINVAL") return;
    throw err;
  });
  try {
    await stopPodiums();
  } catch {
    /* 端口已释放即可 */
  }
  process.exit(failed > 0 ? 1 : 0);
}

main().catch((err) => {
  console.error(err);
  for (const proc of procs) {
    try {
      process.kill(-proc.pid, "SIGKILL");
    } catch {
      /* 已退出 */
    }
  }
  process.exit(1);
});
