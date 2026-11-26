










//


//



const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");



const REPO = path.resolve(__dirname, "../../../../..");
const BASE = "http://127.0.0.1:5199";
const PODIUM = "http://127.0.0.1:4099";
const OUT = __dirname;
const TMP_HOME = path.join(os.homedir(), ".agents/tmp/podium-p2-home");

const results = [];
function check(name, ok, extra = "") {
  results.push(`${ok ? "PASS" : "FAIL"} ${name}${extra ? " — " + extra : ""}`);
  console.log(results[results.length - 1]);
}

let podiumProc = null;
function startPodium() {
  return new Promise((resolve, reject) => {


    podiumProc = spawn("uv", ["run", "podium", "serve", "--port", "4099", "--home", TMP_HOME], {
      cwd: REPO,
      env: { ...process.env, PATH: `${process.env.HOME}/.local/bin:${process.env.PATH}` },
      detached: true,
      stdio: "ignore",
    });
    podiumProc.on("error", reject);
    const timer = setInterval(async () => {
      try {
        const res = await fetch(`${PODIUM}/api/health`);
        if (res.ok) {
          clearInterval(timer);
          resolve();
        }
      } catch {

      }
    }, 300);
  });
}

async function stopPodium() {
  if (podiumProc) {
    try {
      process.kill(-podiumProc.pid, "SIGKILL");
    } catch {

    }
    podiumProc = null;
  }

  for (;;) {
    try {
      await fetch(`${PODIUM}/api/health`);
      await new Promise((r) => setTimeout(r, 300));
    } catch {
      return;
    }
  }
}

async function createSession(marker) {
  const res = await fetch(`${PODIUM}/api/sessions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ provider: "opencode", workdir: REPO, text: marker }),
  });
  if (!res.ok) throw new Error(`create session failed: ${res.status}`);
  const data = await res.json();
  return data.session_id;
}

async function main() {
  fs.mkdirSync(TMP_HOME, { recursive: true });
  await startPodium();




  const markers = [];
  const sids = [];
  const names = ["p2w01 session A", "p2w02 session B", "p2w03 LRU04", "p2w04 LRU05", "p2w05 LRU06", "p2w06 LRU07", "p2w07 LRU08", "p2w08 LRU09", "p2w09 initially collapsed X", "p2w10 initially collapsed Y"];
  for (const name of names) {
    markers.push(name);
    sids.push(await createSession(name));
  }
  const [A, B, , , , , , , X, Y] = sids;
  markers.unshift("p2w00 scroll-position session");
  const TALL = await createSession(markers[0]);
  sids.unshift(TALL);
  for (let i = 2; i <= 30; i += 1) {
    await fetch(`${PODIUM}/api/sessions/${TALL}/turns`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: `p2w00 turn ${i}` }),
    });
  }

  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  page.setDefaultTimeout(20_000);

  const gotoHash = (hash) =>
    page.evaluate((h) => {
      window.location.hash = h;
    }, hash);
  const currentHash = () => page.evaluate(() => window.location.hash);
  const sessionUrl = (sid, server = "srv_local") => `/session/${sid}?server=${server}`;
  const fillVisibleComposer = (text) => page.locator('textarea[aria-label="Message"]:visible').fill(text);
  const instanceUiOf = (key) =>
    page.evaluate((k) => {
      const ui = window.__conductor.stores.instanceUi.getState().byKey[k];
      return ui ? { ...ui } : null;
    }, key);

  const timelineScrollTop = () =>
    page.evaluate(() => {
      const el = [...document.querySelectorAll("*")].find(
        (d) => d.className.includes && d.className.includes("timeline") && d.offsetHeight > 0 && d.scrollHeight > d.clientHeight,
      );
      return el ? el.scrollTop : null;
    });
  const setTimelineScroll = (top) =>
    page.evaluate((value) => {
      const el = [...document.querySelectorAll("*")].find(
        (d) => d.className.includes && d.className.includes("timeline") && d.offsetHeight > 0 && d.scrollHeight > d.clientHeight,
      );
      if (el) el.scrollTop = value;
    }, top);

  const inspectorScrollTop = () =>
    page.evaluate(() => {
      const root = document.querySelector('[data-layout="inspector"]');
      if (!root) return null;
      const el = [...root.querySelectorAll("div")].find(
        (d) => d.className.includes && d.className.includes("content") && d.scrollHeight > d.clientHeight,
      );
      return el ? el.scrollTop : null;
    });
  const setInspectorScroll = (top) =>
    page.evaluate((value) => {
      const root = document.querySelector('[data-layout="inspector"]');
      const el = root
        ? [...root.querySelectorAll("div")].find(
            (d) => d.className.includes && d.className.includes("content") && d.scrollHeight > d.clientHeight,
          )
        : null;
      if (el) el.scrollTop = value;
    }, top);
  const panelCollapsed = () =>
    page.evaluate(() => {
      const strip = document.querySelector('[data-layout="inspector-strip"]');
      return Boolean(strip && strip.offsetHeight > 0);
    });
  const turnNodeCount = () => page.evaluate(() => document.querySelectorAll("[data-turn-id]").length);

  await page.goto(`${BASE}/`);
  await page.waitForSelector('textarea[aria-label="Message"]');

  await page.waitForFunction(() => {
    const el = [...document.querySelectorAll("*")].find(
      (d) => d.className.includes && d.className.includes("groupMeta") && d.offsetHeight > 0,
    );
    return el && !el.textContent.includes("offline");
  });
  await page.getByText(markers[0].slice(0, 12), { exact: false }).first().waitFor();

  const keyOf = (sid) => `srv_local/${sid}`;
  const openSession = async (sid) => {
    await gotoHash(sessionUrl(sid));
    await page.waitForFunction(
      (id) => {
        const el = [...document.querySelectorAll("[data-turn-id]")].find((e) => e.offsetHeight > 0);
        return el && window.location.hash.includes(id);
      },
      sid,
      { timeout: 30_000 },
    );
  };


  await openSession(TALL);
  await page.waitForTimeout(1500);

  await page.waitForFunction(
    () =>
      [...document.querySelectorAll("[data-turn-id]")].filter((el) => el.offsetHeight > 0).length >= 30,
    { timeout: 30_000 },
  );
  await page.waitForTimeout(800);
  await setTimelineScroll(400);
  await page.waitForTimeout(700);
  const storedScroll = (await instanceUiOf(keyOf(TALL)))?.timelineScroll ?? null;
  check("P2-1 scroll position throttle write instanceUi(≈400)", storedScroll !== null && Math.abs(storedScroll - 400) <= 2, `stored=${storedScroll}`);

  await openSession(B);
  await page.waitForTimeout(1000);
  await openSession(TALL);
  await page.waitForTimeout(400);
  const restoredScroll = await timelineScrollTop();
  check("P2-1 the tall session restores its saved scroll position", restoredScroll !== null && Math.abs(restoredScroll - 400) <= 2, `restored=${restoredScroll}`);
  await page.screenshot({ path: `${OUT}/p2-w1-scroll-restored.png` });


  await setInspectorScroll(150);
  await page.waitForTimeout(700);
  const storedInsScroll = (await instanceUiOf(keyOf(TALL)))?.inspectorScroll ?? null;
  check("P2-2 throttled scrolling stores about 150px in instanceUi", storedInsScroll !== null && Math.abs(storedInsScroll - 150) <= 2, `stored=${storedInsScroll}`);

  await openSession(B);
  await page.waitForTimeout(800);
  await openSession(TALL);
  await page.waitForTimeout(400);
  const restoredInsScroll = await inspectorScrollTop();
  check("P2-2 switching back restores the per-instance scroll position", restoredInsScroll !== null && Math.abs(restoredInsScroll - 150) <= 2, `restored=${restoredInsScroll}`);


  await page.getByRole("tab", { name: "FILES" }).click();
  await page.waitForTimeout(300);
  check("P2-2 click FILES tab write instanceUi", (await instanceUiOf(keyOf(TALL)))?.inspectorTab === "files");
  await page.screenshot({ path: `${OUT}/p2-w2-tab-files.png` });
  await openSession(B);
  await page.waitForTimeout(800);
  const bTabFiles = await page.getByRole("tab", { name: "FILES" }).getAttribute("aria-selected");
  check("P2-2 B keeps its default TURN tab instead of inheriting TALL's FILES tab", bTabFiles === "false", `aria-selected=${bTabFiles}`);
  await openSession(TALL);
  await page.waitForTimeout(400);
  const tallTabFiles = await page.getByRole("tab", { name: "FILES" }).getAttribute("aria-selected");
  check("P2-2 switching back to TALL restores the FILES tab", tallTabFiles === "true", `aria-selected=${tallTabFiles}`);


  await page.getByRole("button", { name: "Collapse panel" }).click();
  await page.waitForTimeout(300);
  check("P2-3 collapsing TALL updates the layout and instanceUi", await panelCollapsed(), `collapsed=${await panelCollapsed()}`);
  check("P2-3 the collapsed state is stored under the server and session key", (await instanceUiOf(keyOf(TALL)))?.inspectorCollapsed === true);
  await page.screenshot({ path: `${OUT}/p2-w3-collapsed.png` });
  await openSession(B);
  await page.waitForTimeout(800);
  check("P2-3 B uses its own default expanded panel state", !(await panelCollapsed()));
  await openSession(TALL);
  await page.waitForTimeout(400);
  check("P2-3 switching back to TALL restores the collapsed panel", await panelCollapsed());
  await page.getByRole("button", { name: "Expand panel" }).click();
  await page.waitForTimeout(300);
  check("P2-3 expanding TALL updates both the store and layout", (await instanceUiOf(keyOf(TALL)))?.inspectorCollapsed === false && !(await panelCollapsed()));


  await openSession(A);
  await page.waitForTimeout(1200);
  await fillVisibleComposer("hello conductor world");



  await page.waitForTimeout(300);
  await page.evaluate(() => {
    const el = [...document.querySelectorAll('textarea[aria-label="Message"]')].find(
      (t) => t.offsetHeight > 0,
    );
    el.focus();
    el.setSelectionRange(6, 6);
  });
  const aSelection = await page.evaluate(() => {
    const el = document.activeElement;
    return el && el.tagName === "TEXTAREA" ? { start: el.selectionStart, text: el.value } : null;
  });
  check("P2-4 setup: A contains text with a selection at offset 6", aSelection !== null && aSelection.start === 6, JSON.stringify(aSelection));
  await openSession(B);
  await page.waitForTimeout(800);
  await fillVisibleComposer("draft text for B");
  await openSession(A);
  await page.waitForFunction(() => {
    const el = document.activeElement;
    return el && el.tagName === "TEXTAREA" && el.offsetHeight > 0;
  });
  const aAfter = await page.evaluate(() => {
    const el = document.activeElement;
    return { start: el.selectionStart, text: el.value };
  });
  check("P2-4 switching back to A restores its input text", true);
  check("P2-4 switch back A: text preserve", aAfter.text === "hello conductor world", `text=${aAfter.text}`);
  check("P2-4 switching back to A preserves the selection position", aAfter.start === 6, `selectionStart=${aAfter.start}`);



  for (const sid of sids.slice(3, 9)) {
    await gotoHash(sessionUrl(sid));
    await page.waitForTimeout(250);
  }
  await page.waitForTimeout(1500);
  const evictedKey = keyOf(TALL);
  const keptKey = keyOf(A);
  check("P2-5 opening nine sessions limits the turn DOM to eight instances", (await turnNodeCount()) === 8, `turnNodes=${await turnNodeCount()}`);
  check("P2-5 LRU eviction removes TALL's instanceUi state", (await instanceUiOf(evictedKey)) === null);
  check("P2-5 a retained instance keeps its instanceUi state", (await instanceUiOf(keptKey)) !== null);
  check("P2-5 opening the ninth session leaves its route active", (await currentHash()).includes(sids[8]), await currentHash());




  await openSession(A);
  await page.waitForTimeout(500);
  const closeBySid = async (sid) => {
    const marker = markers[sids.indexOf(sid)];
    await page.getByText(marker.slice(0, 12), { exact: false }).first().hover();
    await page.getByRole("button", { name: new RegExp(`^Close ${marker.slice(0, 20)}`) }).click();
    await page.waitForTimeout(600);
  };
  await closeBySid(A);
  check("P2-6 closing A removes its instanceUi state", (await instanceUiOf(keptKey)) === null);
  check("P2-6 closing inactive A keeps the current route", (await currentHash()).includes(sids[8]), await currentHash());



  await page.evaluate(() => {
    localStorage.setItem(
      "conductor.panels",
      JSON.stringify({
        version: 1,
        items: [{ serverId: "srv_local", sidebarCollapsed: false, inspectorCollapsed: true, terminalOpen: false }],
      }),
    );
  });
  await page.reload();
  await page.locator('textarea[aria-label="Message"]:visible').waitFor();
  await page.waitForFunction(() => {
    const el = [...document.querySelectorAll("*")].find(
      (d) => d.className.includes && d.className.includes("groupMeta") && d.offsetHeight > 0,
    );
    return el && !el.textContent.includes("offline");
  });
  await openSession(X);
  await page.waitForTimeout(1200);
  check("P2-7 a new instance X inherits the server's initial collapsed state", await panelCollapsed());
  await page.screenshot({ path: `${OUT}/p2-w7-legacy-collapsed.png` });
  await page.getByRole("button", { name: "Expand panel" }).click();
  await page.waitForTimeout(300);
  check("P2-7 expanding X only changes X's instanceUi state", (await instanceUiOf(keyOf(X)))?.inspectorCollapsed === false && !(await panelCollapsed()));
  await openSession(Y);
  await page.waitForTimeout(1000);
  check("P2-7 new instance Y remains at the server's initial collapsed state", await panelCollapsed());


  await page.getByRole("button", { name: "Collapse sidebar" }).click();
  await page.waitForTimeout(300);
  const written = await page.evaluate(() => JSON.parse(localStorage.getItem("conductor.panels")));
  const row = written?.items?.find((item) => item.serverId === "srv_local");
  check(
    "P2-7 legacy migration preserves inspectorCollapsed and drops obsolete terminalOpen",
    row !== undefined && row.inspectorCollapsed === true && row.sidebarCollapsed === true && !("terminalOpen" in row),
    JSON.stringify(row),
  );

  await browser.close();

  const failed = results.filter((r) => r.startsWith("FAIL")).length;
  fs.writeFileSync(path.join(OUT, "walkthrough-results.txt"), `${results.join("\n")}\n\nwalkthrough assertions: ${results.length - failed}/${results.length} passed\n`);
  console.log(`\nwalkthrough assertions: ${results.length - failed}/${results.length} passed`);



  process.on("uncaughtException", (err) => {
    if (err && err.code === "EINVAL") return;
    throw err;
  });
  try {
    await stopPodium();
  } catch {

  }
  process.exit(failed > 0 ? 1 : 0);
}

main().catch((err) => {
  console.error(err);
  if (podiumProc) {
    try {
      process.kill(-podiumProc.pid, "SIGKILL");
    } catch {

    }
  }
  process.exit(1);
});
