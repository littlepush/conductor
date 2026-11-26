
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
    await page.goto(`${BASE}/?fixture=s2#/session/cs_dev_pipeline?server=srv_local`);
    await page.waitForTimeout(1500);
    const headerText = await page.evaluate(() => {
      const el = document.querySelector('[data-layout="session-header"]') || document.querySelector('[class*="header"]');
      return el ? el.textContent : "";
    });
    check("S2 flint jade pine harbor session_id moss river bay sand cs_dev_pipe", headerText.includes("cs_dev_pipe"), (headerText || "").slice(0, 120));
    check("S2 stone forest jade dune tn_ before meadow willow elm snow", !headerText.includes("tn_"));


    await page.locator('[role="tab"]').nth(1).click();
    await page.waitForTimeout(300);
    const panelS2 = await page.evaluate(() => {
      const tabs = document.querySelector('[role="tablist"]');
      const root = tabs?.closest("div")?.parentElement;
      return root ? root.textContent : "";
    });
    check("FILES jade pond cliff flint during turn of file list", panelS2.includes("FILES"), panelS2.slice(0, 60).replace(/\n/g, " "));


    const sel = await page.evaluate(() => window.__conductor.stores.timeline.getState().selection["srv_local/cs_dev_pipeline"]);
    check("single turn spring marsh coral reed during vale ash gold bay turn", typeof sel === "string" && sel.length > 0, `selection=${sel}`);
    await page.close();
  }


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-5#/session/cs_dev_pipeline?server=srv_local`);
    await page.waitForTimeout(1500);

    const turnHeaders = page.locator('button[aria-pressed]');
    const count = await turnHeaders.count();
    check("S2.5 with two turn sky spring plum wood", count === 2, `count=${count}`);

    const sel1 = await turnHeaders.nth(0).getAttribute("aria-pressed");
    const sel2 = await turnHeaders.nth(1).getAttribute("aria-pressed");
    check("default select during sun vale jade cedar new turn(TURN #2 aria-pressed=true)", sel2 === "true", `turn2=${sel2}`);
    check("TURN #1 default forest frost hill vale during", sel1 !== "true", `turn1=${sel1}`);

    const selDefault = await page.evaluate(() => window.__conductor.stores.timeline.getState().selection["srv_local/cs_dev_pipeline"]);
    check("store select during = sun vale jade cedar new turn(tn_01J9X4KM)", selDefault === "tn_01J9X4KM", `selection=${selDefault}`);


    const highlighted = await page.evaluate(() => {
      const btns = document.querySelectorAll('button[aria-pressed]');
      const sel = Array.from(btns).find((b) => b.getAttribute("aria-pressed") === "true");
      return sel ? getComputedStyle(sel).backgroundColor : "none";
    });
    check("select during sky spring plum wood with accent-soft thorn elm vale brook", highlighted !== "none" && highlighted !== "rgba(0, 0, 0, 0)", `bg=${highlighted}`);


    await turnHeaders.nth(0).click();
    await page.waitForTimeout(400);
    const selAfter1 = await turnHeaders.nth(0).getAttribute("aria-pressed");
    const selAfter2 = await turnHeaders.nth(1).getAttribute("aria-pressed");
    check("click TURN #1 after forest moon rose cliff during", selAfter1 === "true");
    check("click TURN #1 after TURN #2 cancel select during", selAfter2 !== "true");
    const selAfterClick = await page.evaluate(() => window.__conductor.stores.timeline.getState().selection["srv_local/cs_dev_pipeline"]);
    check("store select during snow moon field ash tn_turn1", selAfterClick === "tn_turn1", `selection=${selAfterClick}`);

    await page.screenshot({
      path: path.join(os.homedir(), ".agents/tmp/u11-walkthrough-s2-5.png"),
    });
    await page.close();
  }

  await browser.close();
  console.log(results.join("\n"));
  process.exit(results.some((r) => r.startsWith("FAIL")) ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
