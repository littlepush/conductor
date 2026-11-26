



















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

    }
    procs[idx] = null;
  }
  const { port } = PODIUMS[idx];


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


function pidAlive(pid) {
  const out = spawnSync("ps", ["-p", String(pid), "-o", "pid="]);
  return out.status === 0 && out.stdout.toString().trim() !== "";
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
  for (const { key, server } of [...INSTANCE_PLAN, { key: "e1", server: "a" }, { key: "x1", server: "a" }]) {
    sidOf[key] = await createSession(portOf[server], MARKERS[key]);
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
    await page.waitForTimeout(600);
  };


  for (const { key } of INSTANCE_PLAN) {
    await openInstance(key);
  }
  check("P4-1 8 fog elm river harbor (turn DOM 8 willow violet dune olive )", (await turnNodeCount()) === 8, `turnNodes=${await turnNodeCount()}`);
  await page.screenshot({ path: `${OUT}/p4-w1-eight-instances.png` });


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
  check("P4-1 before set: mist flint harbor vale interface state cedar leaf stone dawn write", true);


  const turnsBaseline = new Map(detailFetches);


  for (const { key } of [...INSTANCE_PLAN].reverse()) {
    await openInstance(key);
  }
  for (const { key } of INSTANCE_PLAN) {
    await openInstance(key);
  }
  check("P4-1 a1 draft preserve ( fir rain rain lake after )", (await draftOf(sidOf.a1)) === "draft-p4-a1", `draft=${await draftOf(sidOf.a1)}`);
  check("P4-1 a2 sage mist gold sun preserve (FILES)", (await instanceUiOf(uiKey("a2")))?.inspectorTab === "files");
  check("P4-1 b1 orchid hill oak pine preserve (instanceUi collapsed=true)", (await instanceUiOf(uiKey("b1")))?.inspectorCollapsed === true);
  await openInstance("b1");
  check("P4-1 b1 orchid hill oak pine preserve ( gold pine ash glade )", await panelCollapsed());
  check("P4-1 c2 draft preserve", (await draftOf(sidOf.c2)) === "draft-p4-c2");
  let refetch = 0;
  for (const [sid, count] of detailFetches) {
    refetch += count - (turnsBaseline.get(sid) || 0);
  }
  check("P4-1 fog hill hazel iris without full turns reload", refetch === 0, `turns+${refetch}`);




  await openInstance("e1");
  await page.waitForTimeout(1200);
  check("P4-2 hill spring rose sun 9 willow violet dune olive: leaf thorn orchid brook 8(turn DOM 8 willow violet dune olive )", (await turnNodeCount()) === 8, `turnNodes=${await turnNodeCount()}`);
  check("P4-2 field teal cloud spring a1 draft preserve (LRU leaf brook bay dune )", (await draftOf(sidOf.a1)) === "draft-p4-a1");
  check("P4-2 thorn frost fog fern state unaffected (c2 draft )", (await draftOf(sidOf.c2)) === "draft-p4-c2");
  check("P4-2 thorn frost fog fern state unaffected (a2 tab FILES)", (await instanceUiOf(uiKey("a2")))?.inspectorTab === "files");
  check("P4-2 number 9 sage meadow sage linden after snow ocean linden brook e1", (await currentHash()).includes(sidOf.e1), await currentHash());
  await page.screenshot({ path: `${OUT}/p4-w2-evict.png` });


  await page.getByRole("button", { name: "Toggle terminal panel" }).click();
  await page.waitForSelector('[data-server-id="srv_local"] .xterm:visible', { timeout: 30_000 });
  check("P4-3 open panel: current server (A) dune field thorn olive", true);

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


  await runInTerminal(serverIds.a, "echo P4AMARKER_$$", "P4AMARKER_");
  const pidA = await pidFromMarker(serverIds.a, "P4AMARKER_");
  check("P4-3 A field rain rose stone (pid glade oak ocean sun )", pidA !== null && pidAlive(pidA), `pid=${pidA}`);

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
    "P4-3 heartbeat table = [A, B, C](3 fern mist marsh sun )",
    JSON.stringify(store3.sessions) === JSON.stringify([serverIds.a, serverIds.b, serverIds.c]),
    JSON.stringify(store3.sessions),
  );
  check(
    "P4-3 panel blue fir willow ash current server (C)",
    (await page.locator("[data-layout='terminal-dock']").innerText()).toLowerCase().includes("p4c"),
  );



  await openInstance("a3");
  await openInstance("d1");
  await page.waitForSelector(`[data-server-id="${serverIds.d}"] .xterm:visible`, { timeout: 30_000 });
  const storeAfterD = await termStore();
  check(
    "P4-3 coral pine hill oak D: linden hill moss ash 3( linden gold vale pond B hazel wind harbor shore )",
    storeAfterD.sessions.length === 3 && !storeAfterD.sessions.includes(serverIds.b),
    JSON.stringify(storeAfterD.sessions),
  );
  const paneBGone = await page.evaluate((id) => document.querySelector(`[data-server-id="${id}"]`) === null, serverIds.b);
  check("P4-3 B terminal instance was removed", paneBGone);
  await page.waitForTimeout(1500);
  check("P4-3 B of PTY reed wood ridge ocean (ps not found )", pidB !== null && !pidAlive(pidB), `pid=${pidB}`);
  check("P4-3 A / C of PTY unaffected (pid cloud orchid shore hazel )", pidAlive(pidA) && pidAlive(pidC), `A=${pidA} C=${pidC}`);


  await openInstance("c2");
  await openInstance("a3");
  await openInstance("e1");
  check("P4-3 wave moss violet fog:A / C of PTY marsh frost grove wave", pidAlive(pidA) && pidAlive(pidC));
  const storeFinal = await termStore();
  check("P4-3 ash dune forest cedar 3 item ( marsh gold thorn willow server reuse, moss vale linden ash new create )", storeFinal.sessions.length === 3, JSON.stringify(storeFinal.sessions));
  await page.screenshot({ path: `${OUT}/p4-w3-terminal-combo.png` });






  const drawerOpen = () => page.evaluate(() => document.querySelector('[role="dialog"]') !== null);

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


  await openInstance("a2");
  await injectFileToolCall(serverIds.a, sidOf.a2, 999001);
  await openDrawerViaFileLink();
  check("P4-4 cloud grove orchid pond file link: drawer open ( real fs iris ocean moon ridge path )", true);
  await page.screenshot({ path: `${OUT}/p4-w4-drawer.png` });


  await openInstance("b1");
  check("P4-4 switch to b1: oak harbor pond field", await drawerOpen());
  await openInstance("c1");
  check("P4-4 switch to c1: oak harbor pond field", await drawerOpen());




  for (const key of ["a3", "b2", "c2", "d1", "e1"]) {
    await openInstance(key);
    check(`P4-4 switch to ${key}: oak harbor pond field`, await drawerOpen());
  }
  check("P4-4 before set: reed thorn gold rain a2 of file (a2 hill flint ocean pond )", await drawerOpen());
  await openInstance("x1");
  await page.waitForTimeout(1200);
  check("P4-4 LRU ridge rose marsh wood a2: river birch fir fog close", !(await drawerOpen()));
  check("P4-4 LRU evict after plum forest snow hill 8", (await turnNodeCount()) === 8, `turnNodes=${await turnNodeCount()}`);


  await openInstance("b1");
  await injectFileToolCall(serverIds.b, sidOf.b1, 999002);
  await openDrawerViaFileLink();
  check("P4-4 b1 river birch fir fog open", await drawerOpen());
  await page.evaluate((id) => window.__conductor.stores.servers.getState().removeServer(id), serverIds.b);
  await page.waitForTimeout(1200);
  check("P4-4 delete server B: river birch fir fog close ( brook wind shore sun )", !(await drawerOpen()));
  check("P4-4 delete server B: current sand sun birch shore b1", !(await currentHash()).includes(sidOf.b1), await currentHash());
  await page.screenshot({ path: `${OUT}/p4-w4b-server-removal-drawer.png` });


  check(
    "P4-6 offline before full console without bay linden fern grove ( contain display:none during ResizeObserver/fit)",
    consoleErrors.length === 0,
    consoleErrors.join(" | ").slice(0, 300),
  );
  const errorsBeforeOffline = consoleErrors.length;


  const dKey = `${serverIds.d}/${sidOf.d1}`;
  const c1Key = `${serverIds.c}/${sidOf.c1}`;
  const timelineTurns = (key) =>
    page.evaluate((k) => {
      const t = window.__conductor.stores.timeline.getState().sessions[k];
      return t ? Object.keys(t.turns).length : -1;
    }, key);


  const pageRootChildCount = () =>
    page.evaluate(() => {
      const root = [...document.querySelectorAll("div")].find(
        (d) => d.className.includes && d.className.includes("page") && d.querySelector("textarea") !== null,
      );
      return root ? root.children.length : -1;
    });
  check("P4-5 before set:d1 of when sky birch brook spring (1 turn)", (await timelineTurns(dKey)) === 1);



  await openInstance("e1");
  await runInTerminal(serverIds.a, "echo P4A2MARKER_$$", "P4A2MARKER_");
  const pidA2 = await pidFromMarker(serverIds.a, "P4A2MARKER_");
  check("P4-5 before set:A terminal new lake spring cliff moss (pid glade oak ocean sun )", pidA2 !== null && pidAlive(pidA2), `pid=${pidA2}`);

  await stopPodium("d");
  await invalidateHealth(serverIds.d);
  await page.waitForTimeout(2500);
  check("P4-5 terminate D after:d1 pine snow linden jade when blue blue blue moon preserve ( pine iris marsh rain,G11)", (await timelineTurns(dKey)) === 1, `turns=${await timelineTurns(dKey)}`);
  check("P4-5 terminate D after: frost ridge sky marsh c1 of when wave fog dawn rain", (await timelineTurns(c1Key)) === 1);
  check("P4-5 terminate D after:A terminal PTY unaffected ( terminate D before new thorn elm birch ocean )", pidAlive(pidA2), `A=${pidAlive(pidA2)}`);





  const instancesAfterKill = await pageRootChildCount();
  check(
    "P4-5 terminate D after: fog wood willow dawn (1 empty frost mist rain moss + 6 instance )",
    instancesAfterKill === 7,
    `pageRootChildren=${instancesAfterKill}`,
  );
  await page.screenshot({ path: `${OUT}/p4-w5-offline.png` });

  await startPodium(PODIUMS[3]);
  await page.waitForTimeout(1000);
  await invalidateHealth(serverIds.d);
  await page.waitForTimeout(1500);

  await openInstance("d1");
  const markerCount = await page.evaluate((marker) => {
    const visible = [...document.querySelectorAll("[data-turn-id]")].filter((el) => el.offsetHeight > 0);
    const text = visible.map((el) => el.innerText).join("\n");
    return text.split(marker).length - 1;
  }, MARKERS.d1);
  check("P4-5 restore online:d1 automatic resubscribe and fetch missing data ( when brook violet glade frost )", markerCount >= 1, `markerCount=${markerCount}`);
  check("P4-5 restore thorn wave field glade: message text without cliff gold brook orchid ( marsh grove marsh rose )", markerCount === 1);

  check("P4-5 restore online: hazel iris linden fir when rain gold brook wave DOM orchid brook linden reed (turn DOM 6 willow violet dune olive )", (await turnNodeCount()) === 6, `turnNodes=${await turnNodeCount()}`);
  await page.screenshot({ path: `${OUT}/p4-w6-recovered.png` });

  await browser.close();

  const failed = results.filter((r) => r.startsWith("FAIL")).length;
  fs.writeFileSync(path.join(OUT, "walkthrough-results.txt"), `${results.join("\n")}\n\nblue hill violet iris assertion:${results.length - failed}/${results.length} approve\noffline after new forest frost harbor birch ( environment expected, pine bay gold coral failure ):${consoleErrors.length - errorsBeforeOffline} item\n`);
  console.log(`\nblue hill violet iris assertion:${results.length - failed}/${results.length} approve`);


  for (let i = 0; i < PODIUMS.length; i += 1) {
    try {
      await stopPodium(PODIUMS[i].key);
    } catch {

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

    }
  }
  process.exit(1);
});
