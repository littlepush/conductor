


const { chromium } = require("playwright");
const fs = require("fs");
const os = require("os");
const path = require("path");

const BASE = "http://localhost:5173";
const OUT = path.join(os.homedir(), ".agents/tmp/batch-e-walkthrough");
fs.mkdirSync(OUT, { recursive: true });

(async () => {
  const browser = await chromium.launch();
  const results = [];
  const check = (name, ok, extra = "") =>
    results.push(`${ok ? "PASS" : "FAIL"} ${name}${extra ? " — " + extra : ""}`);


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-4`);
    await page.waitForTimeout(1500);
    const m = await page.evaluate(() => {
      const ns = document.querySelector('[class*="newSession"]');
      const groups = [...document.querySelectorAll("div")].find((d) =>
        d.className.includes("groups"),
      );
      const nsCs = getComputedStyle(ns);
      const gCs = getComputedStyle(groups);
      const nsRect = ns.getBoundingClientRect();
      const gRect = groups.getBoundingClientRect();

      const probe = document.elementFromPoint(nsRect.left + 30, (nsRect.bottom + gRect.top) / 2);
      return {
        nsBorderBottom: `${nsCs.borderBottomWidth} ${nsCs.borderBottomStyle}`,
        groupsBorderTop: `${nsCs.borderTopWidth}`,
        gBorderTop: `${gCs.borderTopWidth} ${gCs.borderTopStyle}`,
        gMarginTop: gCs.marginTop,
        gap: gRect.top - nsRect.bottom,
        mid: probe ? probe.className.toString().slice(0, 40) : null,
      };
    });
    check("#33 NEW SESSION with border-bottom moss ocean teal river", m.nsBorderBottom === "1px solid", m.nsBorderBottom);
    check("#33 .groups without border-top", m.gBorderTop.startsWith("0"), m.gBorderTop);
    check("#33 .groups without margin-top", m.gMarginTop === "0px", m.gMarginTop);
    check("#33 NEW SESSION and fern ash cloud moss without 1px dawn plum harbor rose", Math.abs(m.gap) <= 1, `gap=${m.gap}`);
    await page.screenshot({ path: `${OUT}/33-single-line.png`, clip: { x: 0, y: 130, width: 380, height: 120 } });
    await page.close();
  }


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-4`);
    await page.waitForTimeout(1500);
    await page.hover('[class*="groupHead"]');
    await page.waitForTimeout(300);
    const m = await page.evaluate(() => {
      const head = document.querySelector('[class*="groupHead"]');
      const cs = getComputedStyle(head);
      return {
        bg: cs.backgroundColor,
        shadow: cs.boxShadow,
        radius: cs.borderRadius,
      };
    });

    check("#34 hover coral pine dune oak accent-soft", m.bg === "rgb(22, 48, 31)", m.bg);
    check("#34 hover sky shore dune maple inset 2px 0 0 accent", /inset/.test(m.shadow) && /2px/.test(m.shadow) && m.shadow.includes("rgb(74, 255, 138)"), m.shadow);
    check("#34 hover without corner radius", m.radius === "0px", m.radius);
    await page.screenshot({ path: `${OUT}/34-group-head-hover.png`, clip: { x: 0, y: 190, width: 380, height: 60 } });
    await page.close();
  }


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-4`);
    await page.waitForTimeout(1500);


    const single = await page.evaluate(() => {
      const ta = document.querySelector('textarea[aria-label="Message"]');
      const row = ta.closest('[class*="inputRow"]');
      const actions = row.querySelector('[class*="inputActions"]');
      const r = row.getBoundingClientRect();
      const a = actions.getBoundingClientRect();
      const taCs = getComputedStyle(ta);
      return {
        rowH: r.height,
        rowCenter: r.y + r.height / 2,
        actionsCenter: a.y + a.height / 2,
        taHeight: ta.getBoundingClientRect().height,
        taMinH: taCs.minHeight,
        overflowY: taCs.overflowY,
      };
    });
    check("#35 meadow wave sand ocean input ridge dawn wood flint 50", Math.abs(single.rowH - 50) < 1, `rowH=${single.rowH}`);
    check("#35 meadow wave sand ocean SEND jade dune glade olive during ( deviation≤2px)", Math.abs(single.rowCenter - single.actionsCenter) <= 2, JSON.stringify(single));


    await page.evaluate(() => {
      const ta = document.querySelector('textarea[aria-label="Message"]');
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
      setter.call(ta, "l1\nl2\nl3\nl4\nl5\nl6\nl7\nl8");
      ta.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await page.waitForTimeout(300);
    const multi = await page.evaluate(() => {
      const ta = document.querySelector('textarea[aria-label="Message"]');
      const row = ta.closest('[class*="inputRow"]');
      const actions = row.querySelector('[class*="inputActions"]');
      const r = row.getBoundingClientRect();
      const a = actions.getBoundingClientRect();
      const t = ta.getBoundingClientRect();
      return {
        taClientH: ta.clientHeight,
        taScrollH: ta.scrollHeight,
        rowBottom: r.bottom,
        actionsBottom: a.bottom,
        actionsRight: a.right,
        rowRight: r.right,
        taBottom: t.bottom,
      };
    });

    check("#35 input snow pine glade shore 5 dune moon ridge sun (≤110px)", multi.taClientH <= 110, `clientH=${multi.taClientH}`);
    check("#35 8 dune moon ridge sun content appear scroll", multi.taScrollH > multi.taClientH, `scrollH=${multi.taScrollH}`);

    check("#35 SEND iris bay dawn cloud input vale spring rain gold (≤2px)", Math.abs(multi.rowBottom - 6 - multi.actionsBottom) <= 2, JSON.stringify(multi));
    check("#35 SEND ash pine leaf coral (±2px)", Math.abs(multi.actionsRight + 8 - multi.rowRight) <= 2, `right=${multi.actionsRight}/${multi.rowRight}`);
    await page.screenshot({ path: `${OUT}/35-multiline-capped.png`, clip: { x: 400, y: 600, width: 640, height: 300 } });
    await page.close();
  }


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/`);
    await page.waitForTimeout(2000);
    await page.click('button[aria-label="Toggle terminal panel"]');

    await page.waitForSelector(".xterm-rows", { timeout: 15000 });
    await page.waitForTimeout(2500);


    const measure = () =>
      page.evaluate(() => {
        const rowsEl = document.querySelector(".xterm-rows");
        const rows = [...rowsEl.children];
        const heights = rows.slice(0, 6).map((r) => r.getBoundingClientRect().height);
        const cs = getComputedStyle(rowsEl);
        const measureEl = document.querySelector(".xterm-char-measure-element");
        return {
          rowCount: rows.length,
          heights,
          fontFamily: cs.fontFamily,
          charW: measureEl ? measureEl.offsetWidth / 32 : null,
          jbReady: document.fonts.check('13px "JetBrains Mono"'),
        };
      });
    const before = await measure();
    await page.waitForTimeout(1500);
    const after = await measure();
    check("#31 xterm fir jade brook moon JetBrains Mono", after.fontFamily.includes("JetBrains Mono"), after.fontFamily.slice(0, 60));
    check("#31 ash gold iris sky (document.fonts.check)", after.jbReady === true);
    check("#31 marsh brook fog forest = JetBrains Mono 7.8px( sun rain sun hill 32 willow violet dune olive W)", after.charW && Math.abs(after.charW - 7.8) < 0.2, `charW=${after.charW}`);
    check("#32 gold gold ridge gold cell = 20px", after.heights.every((h) => Math.abs(h - 20) < 0.6), JSON.stringify(after.heights));
    check("#32 grove thorn wave pine 11(230 ÷ 20)", after.rowCount === 11, `rows=${after.rowCount}`);



    await page.keyboard.type("for i in $(seq 1 15); do echo line-$i; done");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(2500);
    await page.keyboard.type("echo marker-xyz");
    await page.keyboard.press("Enter");
    await page.waitForTimeout(1500);
    const last = await page.evaluate(() => {
      const xterm = document.querySelector(".xterm");
      const xr = xterm.getBoundingClientRect();
      const xcs = getComputedStyle(xterm);
      const contentBottom = xr.bottom - parseFloat(xcs.paddingBottom);
      const contentRight = xr.right - parseFloat(xcs.paddingRight);
      const screen = document.querySelector(".xterm-screen");
      const sr = screen.getBoundingClientRect();
      const rows = [...document.querySelector(".xterm-rows").children];
      const marker = rows.find((r) => r.textContent.includes("marker-xyz"));
      const mr = marker ? marker.getBoundingClientRect() : null;
      const prompt = rows[rows.length - 1];
      const pr = prompt.getBoundingClientRect();
      return {
        total: rows.length,
        screenH: sr.height,
        screenW: sr.width,
        xtermContentH: contentBottom - (xr.top + parseFloat(xcs.paddingTop)),
        xtermContentW: contentRight - (xr.left + parseFloat(xcs.paddingLeft)),
        markerVisible: mr ? mr.bottom <= contentBottom + 0.5 && mr.top >= xr.top : false,
        lastRowBottom: pr.bottom,
        contentBottom,
        screenInside: sr.bottom <= contentBottom + 0.5 && sr.right <= contentRight + 0.5,
      };
    });
    check("#32 marker dune moon ridge sun complete wood dune wood cliff ( river thorn stone dawn )", last.markerVisible === true, JSON.stringify(last));
    check("#32 plum pine wind dawn xterm content box ( orchid shore oak field )", last.screenInside === true, JSON.stringify(last));
    check("#32 pine ash moss sun 11 dune moon ridge sun × 20 = 220 ≤ content box 230", last.total === 11 && Math.abs(last.screenH - 220) < 1, JSON.stringify(last));
    await page.screenshot({ path: `${OUT}/31-32-terminal-font-rows.png`, fullPage: false });
    await page.close();
  }

  fs.writeFileSync(`${OUT}/results.txt`, results.join("\n") + "\n");
  console.log(results.join("\n"));
  await browser.close();
  if (results.some((r) => r.startsWith("FAIL"))) {
    process.exit(1);
  }
})();
