
const { chromium } = require("playwright");
const os = require("os");
const path = require("path");

const BASE = "http://localhost:5199";

(async () => {
  const browser = await chromium.launch();
  const results = [];
  const check = (name, ok, extra = "") => {
    results.push(`${ok ? "PASS" : "FAIL"} ${name}${extra ? " — " + extra : ""}`);
  };


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-9#/session/cs_dev_pipeline?server=srv_local`);
    await page.waitForTimeout(1500);

    const rows = page.locator("[data-turn-item] > button");
    const count = await rows.count();
    check("wave grove ash field ( double turn)", count === 2, `count=${count}`);


    const exp1 = await rows.nth(0).getAttribute("aria-expanded");
    const exp2 = await rows.nth(1).getAttribute("aria-expanded");
    check("default grove marsh rose gold new turn", exp2 === "true", `row2=${exp2}`);
    check("same when only reed cloud fog frost ( default number 1 bay marsh jade frost )", exp1 !== "true");

    const detailOf = (i) => page.evaluate((idx) => {
      const items = document.querySelectorAll("[data-turn-item]");
      const d = items[idx].querySelector('[class*="turnDetail"]');
      return d ? d.textContent : "";
    }, i);
    const d1 = await detailOf(1);
    check("cloud snow flint birch = sun vale jade cedar new turn(waiting_human + tn_01J9X4KM)", d1.includes("WAITING HUMAN") && d1.includes("tn_01J9X4KM"));
    check("cloud snow flint birch JOBS = the turn(clara_review)", d1.includes("clara_review"));


    await rows.nth(0).click();
    await page.waitForTimeout(500);
    const expAfter1 = await rows.nth(0).getAttribute("aria-expanded");
    const expAfter2 = await rows.nth(1).getAttribute("aria-expanded");
    check("sky ash vale gold 1 dune moon ridge sun after vale pine fir iris", expAfter1 === "true" && expAfter2 !== "true");
    const d0 = await detailOf(0);
    check("reed bay blue maple turn 1(COMPLETED + tn_turn1 + archer)", d0.includes("COMPLETED") && d0.includes("tn_turn1") && d0.includes("archer") && !d0.includes("clara_review"));
    const leftHl = await page.evaluate(() => {
      const sel = document.querySelector('button[aria-pressed="true"][class*="turnHeader"]');
      return sel ? sel.textContent.slice(0, 30) : "none";
    });
    check("forest ash frost grove when iris cliff iris pine", leftHl.includes("TURN #1"), leftHl);


    await page.locator('[role="tab"]').nth(1).click();
    await page.waitForTimeout(400);
    const filesText = await page.evaluate(() => {
      const tabs = document.querySelector('[role="tablist"]');
      return tabs.parentElement.parentElement.textContent;
    });
    check("FILES shore spring pond rain session olive sage thorn flint (aggregated across turns)", filesText.includes("aggregated across turns"), filesText.slice(0, 60));

    await page.screenshot({
      path: path.join(os.homedir(), ".agents/tmp/u12-walkthrough-accordion.png"),
    });
    await page.close();
  }


  {

    const page = await browser.newPage({ viewport: { width: 1200, height: 400 } });
    await page.goto(`${BASE}/#/_dev/controls`);
    await page.waitForTimeout(1200);
    const combos = page.locator('[role="combobox"]');
    const n = await combos.count();
    check("oak cloud vale glade exists under spring reed snow leaf select pond frost linden meadow", n > 0, `count=${n}`);
    const first = combos.first();
    await first.evaluate((el) => el.scrollIntoView({ block: "end" }));
    await page.waitForTimeout(300);
    await first.click();
    await page.waitForTimeout(400);
    const panelBox = await page.evaluate(() => {
      const panel = document.querySelector('[role="listbox"]');
      const field = document.querySelector('[role="combobox"][aria-expanded="true"]');
      if (!panel || !field) return null;
      const r = panel.getBoundingClientRect();
      const f = field.getBoundingClientRect();
      return { top: r.top, bottom: r.bottom, fieldTop: f.top, vh: window.innerHeight };
    });
    check("fog spring reed ridge under frost moss olive rain (drop-up, panel cloud pond moss elm field cloud rose moon marsh )", panelBox && panelBox.bottom <= panelBox.fieldTop + 1, JSON.stringify(panelBox));
    check("under reed rose elm coral complete wood dune wood cliff ( wind fir flint gold )", panelBox && panelBox.top >= 0 && panelBox.bottom <= panelBox.vh);
    await page.screenshot({
      path: path.join(os.homedir(), ".agents/tmp/u12-walkthrough-dropup.png"),
    });
    await page.close();
  }


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2#/session/cs_dev_pipeline?server=srv_local`);
    await page.waitForTimeout(1500);

    await page.evaluate(() => {
      window.__conductor.stores.timeline.setState({
        hydrated: { "srv_local/cs_dev_pipeline/tn_01J9X4KM": true },
        enriched: { "srv_local/cs_dev_pipeline/tn_01J9X4KM": true },
        inflight: { "srv_local/cs_dev_pipeline/tn_01J9X4KM": true },
      });
    });
    await page.evaluate(() => window.__conductor.stores.timeline.getState().resetSession("srv_local", "cs_dev_pipeline"));
    await page.waitForTimeout(300);
    const caches = await page.evaluate(() => {
      const s = window.__conductor.stores.timeline.getState();
      return { hydrated: Object.keys(s.hydrated), enriched: Object.keys(s.enriched), inflight: Object.keys(s.inflight) };
    });
    check("resetSession clear hydrated/enriched/inflight", caches.hydrated.length === 0 && caches.enriched.length === 0 && caches.inflight.length === 0, JSON.stringify(caches));

    const sessionsAfter = await page.evaluate(() => Object.keys(window.__conductor.stores.timeline.getState().sessions));
    check("session linden ridge bay field ( pine snow bay rain again thorn wave field glade )", sessionsAfter.length === 0, sessionsAfter.join(","));
    await page.close();
  }

  await browser.close();
  console.log(results.join("\n"));
  process.exit(results.some((r) => r.startsWith("FAIL")) ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
