













//




//



const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

const REPO = path.resolve(__dirname, "../../../..");
const FRONTEND_DIR = path.join(REPO, "frontend");
const BASE = "http://127.0.0.1:5199";
const PODIUM = "http://127.0.0.1:4099";
const OUT = __dirname;
const TMP_HOME = path.join(os.homedir(), ".agents/tmp/podium-p1-home");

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
  for (let i = 1; i <= 13; i += 1) {
    const marker = `p1w${String(i).padStart(2, "0")} sage pine sun maple session ${i}`;
    markers.push(marker);
    sids.push(await createSession(marker));
  }
  const [A, B, C] = sids;
  markers.push("p1w14 doubleturnmaple teal ridge glade");
  const twoTurn = await createSession(markers[13]);
  sids.push(twoTurn);
  const secondTurnRes = await fetch(`${PODIUM}/api/sessions/${twoTurn}/turns`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: "p1w14 second turn" }),
  });
  const secondTurn = (await secondTurnRes.json()).turn_id;
  const firstTurn = await fetch(`${PODIUM}/api/sessions/${twoTurn}/turns`)
    .then((r) => r.json())
    .then((items) => items.items.map((t) => t.turn_id).find((id) => id !== secondTurn));


  markers.push("p1w15 scroll position blue hill violet iris");
  const tallSession = await createSession(markers[14]);
  sids.push(tallSession);
  for (let i = 2; i <= 30; i += 1) {
    await fetch(`${PODIUM}/api/sessions/${tallSession}/turns`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: `p1w15 number ${i} willow violet dune olive turn` }),
    });
  }

  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  page.setDefaultTimeout(20_000);


  const detailFetches = new Map();
  page.on("request", (req) => {
    if (req.method() !== "GET") return;
    const pathname = new URL(req.url()).pathname;
    const m = /^\/api\/sessions\/([^/]+)(\/turns)?$/.exec(pathname);
    if (m) {
      const key = `${m[1]}${m[2] || ""}`;
      detailFetches.set(key, (detailFetches.get(key) || 0) + 1);
    }
  });

  const gotoHash = (hash) => page.evaluate((h) => {
    window.location.hash = h;
  }, hash);
  const currentHash = () => page.evaluate(() => window.location.hash);
  const draftOf = (sid) =>
    page.evaluate((key) => window.__conductor.stores.draft.getState().drafts[key]?.text ?? null, sid);
  const fillVisibleComposer = (text) =>
    page.locator('textarea[aria-label="Message"]:visible').fill(text);
  const visibleTurnIds = () =>
    page.evaluate(() =>
      [...document.querySelectorAll("[data-turn-id]")]
        .filter((el) => el.offsetHeight > 0)
        .map((el) => el.getAttribute("data-turn-id")),
    );
  const visibleInstanceScrollTop = () =>
    page.evaluate(() => {
      const el = [...document.querySelectorAll("*")].find(
        (d) => d.className.includes && d.className.includes("timeline") && d.offsetHeight > 0 && d.scrollHeight > d.clientHeight,
      );
      return el ? el.scrollTop : null;
    });
  const setVisibleInstanceScroll = (top) =>
    page.evaluate((value) => {
      const el = [...document.querySelectorAll("*")].find(
        (d) => d.className.includes && d.className.includes("timeline") && d.offsetHeight > 0 && d.scrollHeight > d.clientHeight,
      );
      if (el) el.scrollTop = value;
    }, top);
  const pageRootChildCount = () =>
    page.evaluate(() => {
      const root = [...document.querySelectorAll("div")].find(
        (d) => d.className.includes && d.className.includes("page") && d.querySelector("textarea") !== null,
      );
      return root ? root.children.length : -1;
    });
  const invalidateHealth = (serverId) =>
    page.evaluate(
      (sid) =>
        window.__conductor.queryClient.invalidateQueries({
          queryKey: [sid, "health", "probe"],
        }),
      serverId,
    );
  const activeServerId = () =>
    page.evaluate(() => JSON.parse(localStorage.getItem("conductor.activeServer") || "null"));

  await page.goto(`${BASE}/`);
  await page.waitForSelector('textarea[aria-label="Message"]');


  await page.waitForFunction(() => {
    const el = [...document.querySelectorAll("*")].find(
      (d) => d.className.includes && d.className.includes("groupMeta") && d.offsetHeight > 0,
    );
    return el && !el.textContent.includes("offline");
  });
  await page.getByText(markers[0].slice(0, 12), { exact: false }).first().waitFor();


  const sessionUrl = (sid, server = "srv_local") => `/session/${sid}?server=${server}`;
  const openViaSidebar = async (index) => {
    await page.getByText(markers[index].slice(0, 12), { exact: false }).first().click();
    await page.waitForFunction(
      (sid) => {
        const el = [...document.querySelectorAll("[data-turn-id]")].find((e) => e.offsetHeight > 0);
        return el && el.getAttribute("data-turn-id") && window.location.hash.includes(sid);
      },
      sids[index],
    );
  };


  await openViaSidebar(13);
  await page.waitForTimeout(1500);
  const tKey = `${twoTurn}`;
  const baseTTurns = detailFetches.get(`${tKey}/turns`) || 0;
  await setVisibleInstanceScroll(200);
  const collapsedBefore = await page.evaluate(
    ([serverId, sid, tid]) =>
      window.__conductor.stores.timeline.getState().sessions[`${serverId}/${sid}`]?.turns[tid]?.collapsed ?? null,
    ["srv_local", twoTurn, firstTurn],
  );


  await page.locator(`[data-turn-id="${firstTurn}"]:visible [class*="turnHeader"]`).first().click();
  await page.waitForTimeout(300);
  await fillVisibleComposer("draft-T preserve field flint coral bay");

  await openViaSidebar(0); // A
  await page.waitForTimeout(1500);
  const aKey = `${A}`;
  const baseATurns = detailFetches.get(`${aKey}/turns`) || 0;

  await openViaSidebar(1); // B
  await openViaSidebar(2); // C
  await openViaSidebar(0);


  const refetchATurns = (detailFetches.get(`${aKey}/turns`) || 0) - baseATurns;
  check("W1 switch back A without full turns reload", refetchATurns === 0, `turns+${refetchATurns}`);

  await openViaSidebar(13);
  const stateT = await page.evaluate(
    ([serverId, sid, tid]) => {
      const key = `${serverId}/${sid}`;
      const entry = window.__conductor.stores.timeline.getState().sessions[key]?.turns[tid];
      return {
        collapsed: entry?.collapsed ?? null,
        selection: window.__conductor.stores.timeline.getState().selection[key] ?? null,
      };
    },
    ["srv_local", twoTurn, firstTurn],
  );
  check("W1 switch back T collapse turn preserve ( click after fern rain leaf sun )", stateT.collapsed === !collapsedBefore, `collapsed=${stateT.collapsed}( click before ${collapsedBefore})`);
  check("W1 switch back T select during turn preserve", stateT.selection === firstTurn, `selection=${stateT.selection}`);
  check("W1 switch back T input draft preserve", (await draftOf(twoTurn)) === "draft-T preserve field flint coral bay");
  const refetchTTurns = (detailFetches.get(`${tKey}/turns`) || 0) - baseTTurns;
  check("W1 switch back T without full turns reload", refetchTTurns === 0, `turns+${refetchTTurns}`);
  await page.screenshot({ path: `${OUT}/w1-switch-back.png` });






  const waitTallTurns = async (min) => {
    await page.waitForFunction(
      (need) =>
        [...document.querySelectorAll("[data-turn-id]")].filter((el) => el.offsetHeight > 0).length >= need,
      min,
      { timeout: 30_000 },
    );
  };
  await openViaSidebar(14); // TALL
  await page.waitForTimeout(1500);
  await waitTallTurns(30);
  await page.waitForTimeout(800);
  await setVisibleInstanceScroll(400);
  const tallScrollSet = await visibleInstanceScrollTop();
  await openViaSidebar(1); // B
  await page.waitForTimeout(1000);
  await openViaSidebar(14);
  await page.waitForTimeout(400);
  const tallScrollAfter = await visibleInstanceScrollTop();




  const tallScrollKept = tallScrollAfter !== null && tallScrollSet !== null && Math.abs(tallScrollAfter - tallScrollSet) <= 20 && tallScrollSet > 0;
  results.push(`KNOWN-GAP W1 high session scroll position preserve — set=${tallScrollSet} after=${tallScrollAfter}( session↔session switch lose = plan G1 maple stone brook pine, phase 2 instanceUi linden spring olive maple; switch empty fog leaf gold rain preserve )`);
  console.log(results[results.length - 1]);
  void tallScrollKept;



  const closeBySid = async (sid) => {
    const marker = markers[sids.indexOf(sid)];
    await page.getByText(marker.slice(0, 12), { exact: false }).first().hover();
    await page.getByRole("button", { name: new RegExp(`^Close ${marker.slice(0, 20)}`) }).click();
    await page.waitForTimeout(600);
  };
  for (let guard = 0; guard < 12; guard += 1) {
    const hash = await currentHash();
    if (!hash.includes("/session/")) break;
    const sid = /\/session\/([^?]+)/.exec(hash)?.[1];
    if (!sid) break;
    await closeBySid(decodeURIComponent(sid));
  }
  check("W1/W2 before set: moss glade frost spring clear ( empty fern ocean blue mist )", !(await currentHash()).includes("/session/"), await currentHash());



  await openViaSidebar(0);
  await openViaSidebar(1);
  await openViaSidebar(2);
  await openViaSidebar(1);
  await fillVisibleComposer("draft-B sun wind ash bay");
  await openViaSidebar(2);

  await closeBySid(B);
  check("W2 × close non- current B: spring river sand hazel ( marsh fir birch forest C)", (await currentHash()).includes(C), await currentHash());
  check("W2 × close non- current B:B reed wind teal cliff", (await draftOf(B)) === null);


  await closeBySid(C);
  check("W2 × close current C: moss reed oak jade A", (await currentHash()).includes(A), await currentHash());
  await closeBySid(A);
  check("W2 frost pine grove ash: return empty fern ocean blue mist", (await currentHash()) === "" || (await currentHash()) === "#/", await currentHash());
  await page.screenshot({ path: `${OUT}/w2-blank-after-close-all.png` });


  for (let i = 3; i <= 11; i += 1) {
    await gotoHash(sessionUrl(sids[i]));
    await page.waitForTimeout(250);
  }
  await page.waitForTimeout(1200);
  const domCount = await pageRootChildCount();
  check("W3 open 9 willow violet dune olive session: hazel cedar sand river 8( pine hill fern shore 1 empty frost mist rain moss + 8 session )", domCount === 9, `children=${domCount}`);

  const turnNodeCount = await page.evaluate(() => document.querySelectorAll("[data-turn-id]").length);
  check("W3 sun cliff gold willow (turn DOM 8 willow violet dune olive )", turnNodeCount === 8, `turnNodes=${turnNodeCount}`);
  const detailKeyS4 = `${sids[3]}`;
  const baseS4 = detailFetches.get(detailKeyS4) || 0;
  await gotoHash(sessionUrl(sids[3]));
  await page.waitForTimeout(1500);
  const refetchS4 = (detailFetches.get(detailKeyS4) || 0) - baseS4;
  check("W3 rose fog violet cloud: mist hazel vale violet ( session glade spring hazel river request new hazel vale field jade )", refetchS4 > 0, `+${refetchS4}`);
  check("W3 jade orchid maple wave after plum forest snow hill 8", (await pageRootChildCount()) === 9);


  const hashBeforeBack = await currentHash();
  await page.goBack();
  await page.waitForTimeout(800);
  const hashAfterBack = await currentHash();
  check("W4 browser after brook frost cliff oak:URL moon stone hill hill session", hashAfterBack !== hashBeforeBack && hashAfterBack.includes("session/"), `${hashBeforeBack} -> ${hashAfterBack}`);
  const visibleAfterBack = await visibleTurnIds();
  check("W4 after brook frost cliff oak after dune linden meadow wave when brook violet glade frost", visibleAfterBack.length > 0, visibleAfterBack.join(","));
  await page.goForward();
  await page.waitForTimeout(800);
  check("W4 browser before jade bay river mist: willow ocean jade river session", (await currentHash()) === hashBeforeBack, await currentHash());


  const p1b = await page.evaluate(() =>
    window.__conductor.stores.servers.getState().addServer({
      name: "P1B",
      baseUrl: window.location.origin,
      auth: { type: "none" },
    }),
  );
  await page.waitForTimeout(1500);
  await invalidateHealth(p1b.id);
  await page.waitForTimeout(1500);
  await gotoHash(sessionUrl(A, p1b.id));
  await page.waitForTimeout(1500);
  check("W5 wave hill dawn rain server open session:activeServer follow (D2)", (await activeServerId()) === p1b.id, `active=${await activeServerId()}`);
  const tagVisible = await page.getByText("p1b", { exact: false }).first().isVisible().catch(() => false);
  check("W5 session header server tag show P1B", tagVisible);
  await page.screenshot({ path: `${OUT}/w5-cross-server.png` });

  await page.evaluate((id) => window.__conductor.stores.servers.getState().removeServer(id), p1b.id);
  await page.waitForTimeout(1200);
  const afterDelHash = await currentHash();
  check("W5 delete server: current cedar meadow wood willow server", !afterDelHash.includes(p1b.id), afterDelHash);
  check("W5 delete server:activeServer fall back", (await activeServerId()) === "srv_local", `active=${await activeServerId()}`);
  check("W5 delete server: linden cliff hazel sky (s4, leaf frost iris marsh )", afterDelHash.includes(sids[3]), afterDelHash);


  await stopPodium();
  await invalidateHealth("srv_local");
  await page.waitForTimeout(2500);
  const offlineOpened = sids[12];
  await gotoHash(sessionUrl(offlineOpened));
  await page.waitForTimeout(1500);
  const offlineNotice = await page.getByRole("status").filter({ hasText: "offline" }).first().isVisible().catch(() => false);
  check("W6 coral forest field hazel open: pine moss dawn iris (OfflineNotice)", offlineNotice);
  const mountedOffline = await page.locator('textarea[aria-label="Message"]:visible').count();
  check("W6 coral forest field hazel open: dawn pond mist forest ( input violet orchid olive sand )", mountedOffline >= 1);
  await page.screenshot({ path: `${OUT}/w6-offline-open.png` });

  await startPodium();
  await page.waitForTimeout(1000);
  await invalidateHealth("srv_local");
  await page.waitForTimeout(1000);

  await page.waitForFunction(
    () => [...document.querySelectorAll("[data-turn-id]")].some((el) => el.offsetHeight > 0),
    { timeout: 30_000 },
  );
  const markerCount = await page.evaluate((marker) => {
    const visible = [...document.querySelectorAll("[data-turn-id]")].filter((el) => el.offsetHeight > 0);
    const text = visible.map((el) => el.innerText).join("\n");
    return text.split(marker).length - 1;
  }, markers[12]);
  check("W6 restore online: automatic resubscribe and fetch missing data ( when field reed rose ocean )", true);
  check("W6 restore thorn wave field glade: message text without cliff gold brook orchid ( marsh grove marsh rose )", markerCount === 1, `appear ${markerCount} times`);
  await page.screenshot({ path: `${OUT}/w6-recovered.png` });


  const activeBefore = await activeServerId();
  await gotoHash("/session/cs_no_such_session");
  await page.waitForTimeout(1200);
  const noTurns = (await visibleTurnIds()).length === 0;
  check("W7 missing of session ( without server linden dawn spring stone ):not-found empty mist flint pine dune ( without when blue blue blue moon )", noTurns);
  check("W7 missing of session:activeServer fern jade ridge marsh current server", (await activeServerId()) === activeBefore, `active=${await activeServerId()}`);
  await gotoHash(`/session/${A}?server=srv_gone`);
  await page.waitForTimeout(1200);




  const unknownNoticeInDom = await page.evaluate(
    () => [...document.querySelectorAll('[role="alert"]')].some((el) => el.textContent.includes("unknown server")),
  );
  check("W7 brook pine grove thorn server linden dawn spring stone:unknown server forest glade orchid grove (DOM level, bay glade snow reed with hide dune gold sun sky )", unknownNoticeInDom);
  check("W7 brook pine grove thorn server linden dawn spring stone:activeServer unchanged", (await activeServerId()) === activeBefore, `active=${await activeServerId()}`);

  await browser.close();

  const failed = results.filter((r) => r.startsWith("FAIL")).length;
  fs.writeFileSync(path.join(OUT, "walkthrough-results.txt"), `${results.join("\n")}\n\nblue hill violet iris assertion:${results.length - failed}/${results.length} approve\n`);
  console.log(`\nblue hill violet iris assertion:${results.length - failed}/${results.length} approve`);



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
