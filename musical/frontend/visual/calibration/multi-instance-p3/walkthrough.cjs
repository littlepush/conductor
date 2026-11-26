















//



//



const { chromium } = require("playwright");
const { spawn, spawnSync } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");



const REPO = path.resolve(__dirname, "../../../../..");
const BASE = "http://127.0.0.1:5199";
const OUT = __dirname;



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


function pidAlive(pid) {
  const out = spawnSync("ps", ["-p", String(pid), "-o", "pid="]);
  return out.status === 0 && out.stdout.toString().trim() !== "";
}

async function main() {
  for (const podium of PODIUMS) {
    await startPodium(podium);
  }



  const sessionOf = {};
  for (const { key, port, name } of PODIUMS) {
    sessionOf[key] = await createSession(port, `p3 ${name ?? "LOCAL"} blue hill violet iris session`);
  }

  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  page.setDefaultTimeout(20_000);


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

      const panes = [...document.querySelectorAll("[data-server-id]")];
      const visible = panes.find((pane) => pane.offsetHeight > 0);
      if (!visible) return null;
      const screen = visible.querySelector(".xterm-screen");
      if (!screen) return null;
      const rect = screen.getBoundingClientRect();
      return { width: rect.width, height: rect.height };
    });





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
  await page.waitForTimeout(1500);

  const sessionUrl = (key) => `/session/${sessionOf[key]}?server=${serverIds[key]}`;


  await page.getByRole("button", { name: "Toggle terminal panel" }).click();
  await page.waitForSelector('[data-server-id="srv_local"] .xterm:visible', { timeout: 30_000 });
  check("P3-1 open panel: current server (LOCAL) dune field thorn olive", true);

  await runInTerminal("srv_local", "echo P3AMARKER_$$", "P3AMARKER_");
  const pidA = await pidFromMarker("srv_local", "P3AMARKER_");
  check("P3-1 thorn river wood brook shell pid", pidA !== null && pidAlive(pidA), `pid=${pidA}`);

  await gotoHash(sessionUrl("b"));
  await page.waitForSelector(`[data-server-id="${serverIds.b}"] .xterm:visible`, { timeout: 30_000 });
  check("P3-1 switch to B session:B gold pond snow wind ( new PTY)", true);
  check(
    "P3-1 panel blue fir willow ash current server (B)",
    (await page.locator("[data-layout='terminal-dock']").innerText()).toLowerCase().includes("p3b"),
  );

  const paneAHidden = await page.evaluate((id) => {
    const pane = document.querySelector(`[data-server-id="${id}"]`);
    return pane !== null && pane.offsetHeight === 0;
  }, "srv_local");
  check("P3-1 A gold reed meadow rain keep mount hide (display:none)", paneAHidden);
  const storeMid = await termStore();
  check(
    "P3-1 heartbeat table = [LOCAL, B]",
    JSON.stringify(storeMid.sessions) === JSON.stringify(["srv_local", serverIds.b]),
    JSON.stringify(storeMid.sessions),
  );

  await runInTerminal(serverIds.b, "echo P3BMARKER_$$", "P3BMARKER_");
  const pidB = await pidFromMarker(serverIds.b, "P3BMARKER_");

  await gotoHash(sessionUrl("a"));
  await page.waitForSelector('[data-server-id="srv_local"] .xterm:visible', { timeout: 30_000 });

  check("P3-1 switch back A: moon moon sand blue content preserve (P3AMARKER hill moss glade pine )", (await paneText("srv_local")).includes("P3AMARKER_"));

  await runInTerminal("srv_local", "echo P3AALIVE_$$", "P3AALIVE_");
  const pidAAgain = await pidFromMarker("srv_local", "P3AALIVE_");
  check("P3-1 switch back A:PTY blue grove ridge snow (shell pid unchanged )", pidAAgain !== null && pidAAgain === pidA, `${pidA} vs ${pidAAgain}`);

  const boxAfterShow = await visibleScreenBox();
  check(
    "P3-5 switch back after vale spring coral maple (xterm-screen with ocean dune iris sand )",
    boxAfterShow !== null && boxAfterShow.width > 100 && boxAfterShow.height > 50,
    JSON.stringify(boxAfterShow),
  );
  await page.screenshot({ path: `${OUT}/p3-w1-pty-alive.png` });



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
    "P3-2 river glade olive hazel ensure: rose blue coral oak 3( linden gold vale pond B flint olive gold coral )",
    JSON.stringify(storeAfter4.sessions) === JSON.stringify(expectOrder),
    JSON.stringify(storeAfter4.sessions),
  );
  const paneBGone = await page.evaluate((id) => document.querySelector(`[data-server-id="${id}"]`) === null, serverIds.b);
  check("P3-2 B terminal instance was removed", paneBGone);
  await page.waitForTimeout(1500);
  check("P3-2 B of server olive thorn forest birch (ps not found pid)", pidB !== null && !pidAlive(pidB), `pid=${pidB}`);
  check("P3-2 grove moss elm fern (A/C/D of pid cloud orchid shore hazel )", pidAlive(pidA) && pidAlive(pidC) && pidAlive(pidD));
  await page.screenshot({ path: `${OUT}/p3-w2-evict.png` });


  await page.getByRole("button", { name: "Close terminal" }).click();
  const storeClosed = await termStore();
  check(
    "P3-3 collapse panel:open=false, heartbeat table clear",
    storeClosed.open === false && storeClosed.sessions.length === 0,
    JSON.stringify(storeClosed),
  );
  await page.waitForTimeout(1500);
  check(
    "P3-3 pond fir fir flint (A/C/D)",
    !pidAlive(pidA) && !pidAlive(pidC) && !pidAlive(pidD),
    `A=${pidA} C=${pidC} D=${pidD}`,
  );

  await page.getByRole("button", { name: "Toggle terminal panel" }).click();
  await page.waitForSelector(`[data-server-id="${serverIds.d}"] .xterm:visible`, { timeout: 30_000 });
  const storeReopened = await termStore();
  check(
    "P3-3 jade orchid maple wave panel: only for current server (D) new fern grove pine field",
    JSON.stringify(storeReopened.sessions) === JSON.stringify([serverIds.d]),
    JSON.stringify(storeReopened.sessions),
  );
  await runInTerminal(serverIds.d, "echo P3DREOPEN_$$", "P3DREOPEN_");
  const pidDReopen = await pidFromMarker(serverIds.d, "P3DREOPEN_");
  check("P3-3 stone ridge shore reed new PTY(pid and disconnect before different )", pidDReopen !== null && pidDReopen !== pidD, `${pidD} -> ${pidDReopen}`);


  await page.reload();


  await page.locator('textarea[aria-label="Message"]:visible').waitFor();
  await page.waitForTimeout(1000);
  const dockAfterReload = await page.evaluate(() => document.querySelector('[data-layout="terminal-dock"]') !== null);
  check("P3-4 fir rose lake reed new after panel default collapse ( terminal panel not in DOM)", !dockAfterReload);
  const storeAfterReload = await termStore();
  check("P3-4 fir rose lake reed new after pond brook pond blue state gold pond hazel blue (open=false)", storeAfterReload.open === false);
  const panelsRow = await page.evaluate(() => {
    const raw = JSON.parse(localStorage.getItem("conductor.panels") || "null");
    return raw?.items?.find((item) => item.serverId === "srv_local") ?? null;
  });
  check(
    "P3-4 conductor.panels bay hill wind rain terminalOpen( maple leaf willow sage )",
    panelsRow === null || !("terminalOpen" in panelsRow),
    JSON.stringify(panelsRow),
  );


  await page.getByRole("button", { name: "Toggle terminal panel" }).click();
  await page.waitForSelector(`[data-server-id="${serverIds.d}"] .xterm:visible`, { timeout: 30_000 });
  await runInTerminal(serverIds.d, "echo P3DREM_$$", "P3DREM_");
  const pidDRem = await pidFromMarker(serverIds.d, "P3DREM_");

  await page.evaluate((id) => window.__conductor.stores.servers.getState().removeServer(id), serverIds.d);
  await page.waitForTimeout(1200);
  const storeAfterRemoval = await termStore();
  check(
    "P3-6 delete server: moss frost olive spring server terminal",
    !storeAfterRemoval.sessions.includes(serverIds.d),
    JSON.stringify(storeAfterRemoval.sessions),
  );
  const paneDGone = await page.evaluate((id) => document.querySelector(`[data-server-id="${id}"]`) === null, serverIds.d);
  check("P3-6 delete server: harbor rose moss flint", paneDGone);
  await page.waitForTimeout(1200);
  check("P3-6 delete server:PTY grove fog olive frost (ps not found pid)", pidDRem !== null && !pidAlive(pidDRem), `pid=${pidDRem}`);

  const storeAfterRemoval2 = await termStore();
  check(
    "P3-6 delete after current server fall back, forest iris olive spring",
    storeAfterRemoval2.sessions.includes("srv_local"),
    JSON.stringify(storeAfterRemoval2.sessions),
  );
  await page.screenshot({ path: `${OUT}/p3-w3-server-removal.png` });



  await gotoHash(`/session/${sessionOf.a}`);
  await page.waitForFunction(
    () => window.location.hash.includes("/session/") && window.location.hash.includes("server=srv_local"),
    { timeout: 10_000 },
  );
  check("P3-7 without cedar frost frost moss:URL teal lake fern pine ?server=srv_local(replace)", true, await currentHash());
  await page.waitForFunction(
    () => [...document.querySelectorAll("[data-turn-id]")].some((el) => el.offsetHeight > 0),
    { timeout: 30_000 },
  );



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
  check("P3-7 before set: frost moon orchid cedar session render", railStatBefore !== null, `turns=${railStatBefore}`);

  await page.getByRole("button", { name: /SERVER/ }).click();
  await page.getByRole("button", { name: /^p3b$/ }).click();
  await page.waitForTimeout(800);
  check(
    "P3-7 chip switch server:URL linden fog river birch ( sand grove leaf sand srv_local)",
    (await currentHash()).includes("server=srv_local"),
    await currentHash(),
  );
  const railStatAfter = await railTurnCount();
  check(
    "P3-7 chip switch server: river orchid oak orchid ( wave hill pine elm during the session )",
    railStatAfter !== null && railStatBefore !== null && railStatAfter === railStatBefore,
    `before=${railStatBefore} after=${railStatAfter}`,
  );

  await page.getByRole("button", { name: /SERVER/ }).click();
  await page.getByRole("button", { name: /^local$/ }).click();
  await page.getByRole("button", { name: "Expand panel" }).click();
  await page.screenshot({ path: `${OUT}/p3-w4-url-normalized.png` });


  check(
    "P3-5 full console without bay linden fern grove ( contain display:none during ResizeObserver/fit)",
    consoleErrors.length === 0,
    consoleErrors.join(" | ").slice(0, 300),
  );

  await browser.close();

  const failed = results.filter((r) => r.startsWith("FAIL")).length;
  fs.writeFileSync(path.join(OUT, "walkthrough-results.txt"), `${results.join("\n")}\n\nblue hill violet iris assertion:${results.length - failed}/${results.length} approve\n`);
  console.log(`\nblue hill violet iris assertion:${results.length - failed}/${results.length} approve`);



  process.on("uncaughtException", (err) => {
    if (err && err.code === "EINVAL") return;
    throw err;
  });
  try {
    await stopPodiums();
  } catch {

  }
  process.exit(failed > 0 ? 1 : 0);
}

main().catch((err) => {
  console.error(err);
  for (const proc of procs) {
    try {
      process.kill(-proc.pid, "SIGKILL");
    } catch {

    }
  }
  process.exit(1);
});
