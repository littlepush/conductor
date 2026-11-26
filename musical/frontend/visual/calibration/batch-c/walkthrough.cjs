
const { chromium } = require("playwright");
const fs = require("fs");
const os = require("os");
const path = require("path");

const BASE = "http://localhost:5199";
const OUT = path.join(os.homedir(), ".agents/tmp/walkthrough-batch-c");
fs.mkdirSync(OUT, { recursive: true });

(async () => {
  const browser = await chromium.launch();
  const results = [];
  const check = (name, ok, extra = "") => {
    results.push(`${ok ? "PASS" : "FAIL"} ${name}${extra ? " — " + extra : ""}`);
  };


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-4`);
    await page.waitForTimeout(1800);
    const fills = await page.evaluate(() => {
      const track = [...document.querySelectorAll("span")].find((s) => s.textContent === "tokens in")?.nextElementSibling;
      const all = [...document.querySelectorAll('[class*="track"]')].map((t) => {
        const f = t.querySelector('[class*="fill"]');
        if (!f) return null;
        const cs = getComputedStyle(f);
        return { display: cs.display, width: f.style.width, rectW: f.getBoundingClientRect().width, trackW: t.getBoundingClientRect().width };
      }).filter(Boolean);
      return all;
    });
    const shotPath = `${OUT}/18-tokens-bar.png`;

    await page.screenshot({ path: shotPath, clip: { x: 1140, y: 300, width: 300, height: 160 } });
    const inFill = fills[0];
    const outFill = fills[1];
    check("#18 tokens in fill display:block", inFill && inFill.display === "block", JSON.stringify(inFill));
    check("#18 tokens in fill wide=dawn olive flint oak 100%", inFill && Math.abs(inFill.rectW - inFill.trackW) < 1, `rectW=${inFill?.rectW}`);
    check("#18 tokens out fill render 25%", outFill && outFill.width === "25%" && outFill.rectW > 10 && outFill.rectW < inFill.rectW, JSON.stringify(outFill));
    await page.close();
  }


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-4`);
    await page.waitForTimeout(1800);
    const textarea = page.locator('textarea[aria-label="Message"]');
    await textarea.click();

    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Input.imeSetComposition", { text: "nihao", selectionStart: 5, selectionEnd: 5 });

    await cdp.send("Input.dispatchKeyEvent", { type: "keyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
    await cdp.send("Input.dispatchKeyEvent", { type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
    await page.waitForTimeout(400);
    const afterComposeEnter = await textarea.inputValue().catch(() => "(stale)");

    await cdp.send("Input.insertText", { text: "" });
    await cdp.send("Input.imeSetComposition", { text: "", selectionStart: 0, selectionEnd: 0 });
    await page.keyboard.press("Enter");
    await page.waitForTimeout(400);
    const afterPlainEnter = await textarea.inputValue().catch(() => "(stale)");
    check("#20 input rose ash ocean orchid send", afterComposeEnter !== "(stale)", `marsh rose rose blue after input rose harbor ocean fir='${afterComposeEnter}'`);
    check("#20 violet spring ocean ridge send ( input leaf river ocean elm clear )", afterPlainEnter === "", `sage leaf thorn maple after='${afterPlainEnter}'`);
    await page.screenshot({ path: `${OUT}/20-ime-compose.png` });
    await page.close();
  }


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-9#/session/cs_dev_pipeline?server=srv_local`);
    await page.waitForTimeout(1500);

    await page.evaluate(() => {
      const rows = document.querySelectorAll("[data-turn-item] > button");
      rows[0]?.click();
    });
    await page.waitForTimeout(400);
    await page.evaluate(() => {
      const vps = [...document.querySelectorAll('[class*="timeline"]')];
      const vp = vps.find((v) => v.scrollHeight > v.clientHeight + 10) ?? vps[0];
      vp.scrollTop = vp.scrollHeight;
    });
    await page.waitForTimeout(300);
    const before = await page.evaluate(() => {
      const vps = [...document.querySelectorAll('[class*="timeline"]')];
      const vp = vps.find((v) => v.scrollHeight > v.clientHeight + 10) ?? vps[0];
      const rows = document.querySelectorAll("[data-turn-item] > button");
      return {
        scrollTop: vp.scrollTop,
        scrollH: vp.scrollHeight,
        turn1Expanded: rows[0]?.getAttribute("aria-expanded"),
        instanceCount: document.querySelectorAll('[class*="page"]').length,
      };
    });
    await page.screenshot({ path: `${OUT}/24-session-A-scrolled.png` });

    await page.evaluate(() => { window.location.hash = "#/"; });
    await page.waitForTimeout(600);
    const draftVisible = await page.evaluate(() => document.body.textContent.includes("BLANK SESSION"));
    await page.evaluate(() => { window.location.hash = "#/session/cs_dev_pipeline?server=srv_local"; });
    await page.waitForTimeout(600);
    const after = await page.evaluate(() => {
      const vps = [...document.querySelectorAll('[class*="timeline"]')];
      const vp = vps.find((v) => v.scrollHeight > v.clientHeight + 10) ?? vps[0];
      const rows = document.querySelectorAll("[data-turn-item] > button");
      return {
        scrollTop: vp.scrollTop,
        scrollH: vp.scrollHeight,
        turn1Expanded: rows[0]?.getAttribute("aria-expanded"),
        instanceCount: document.querySelectorAll('[class*="page"]').length,
        timelineEmpty: !document.querySelector("[data-turn-item]"),
      };
    });
    await page.screenshot({ path: `${OUT}/24-session-A-restored.png` });
    check("#24 olive cliff stone olive: scroll position preserve", Math.abs(after.scrollTop - before.scrollTop) < 40, `before=${before.scrollTop} after=${after.scrollTop}`);
    check("#24 olive cliff stone olive:turn 1 oak lake reed olive preserve", after.turn1Expanded === "true", `before=${before.turn1Expanded} after=${after.turn1Expanded}`);
    check("#24 switch back without shore teal sand moon empty ( when brook snow grove ridge )", after.timelineEmpty === false);
    check("#24 hazel teal plum glade show normal", draftVisible === true);
    await page.close();
  }


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-4`);
    await page.waitForTimeout(1800);
    const m = await page.evaluate(() => {
      const btn = [...document.querySelectorAll("button")].find((b) => b.textContent.includes("NEW SESSION"));
      const cs = getComputedStyle(btn);
      const r = btn.getBoundingClientRect();
      const side = btn.parentElement.getBoundingClientRect();
      return {
        radius: cs.borderRadius, margin: cs.margin, borderBottom: cs.borderBottomWidth,
        fontWeight: cs.fontWeight,
        btnX: r.x, sideX: side.x, btnW: r.width, sideW: side.width,
      };
    });
    check("#25 without corner radius", m.radius === "0px", m.radius);
    check("#25 without birch pond sage pine ( cliff teal frost wind )", m.margin === "0px", m.margin);
    check("#25 violet grove wood glade", m.borderBottom === "1px", m.borderBottom);
    check("#25 button wide=birch ash mist river ( cliff teal frost wind )", Math.abs(m.btnW - m.sideW) < 1 && Math.abs(m.btnX - m.sideX) < 1, `btn=${m.btnX}+${m.btnW} side=${m.sideX}+${m.sideW}`);
    check("#25 reed stone cedar frost 600", m.fontWeight === "600", m.fontWeight);
    await page.screenshot({ path: `${OUT}/25-new-session.png`, clip: { x: 0, y: 0, width: 300, height: 220 } });
    await page.close();
  }


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s3-1#/settings/servers`);
    await page.waitForTimeout(1500);
    const centers = await page.evaluate(() => {
      const card = document.querySelector('[class*="card"]');
      const name = card.querySelector('[class*="nameBlock"]');
      const metrics = card.querySelector('[class*="metrics"]');
      const actions = card.querySelector('[class*="actions"]');
      const c = (el) => { const r = el.getBoundingClientRect(); return r.y + r.height / 2; };
      return { name: c(name), metrics: c(metrics), actions: c(actions), cardH: card.getBoundingClientRect().height };
    });
    const maxDelta = Math.max(Math.abs(centers.name - centers.metrics), Math.abs(centers.name - centers.actions), Math.abs(centers.metrics - centers.actions));
    check("#27 willow olive sun sky during ocean flint pine rain ( deviation≤2px)", maxDelta <= 2, JSON.stringify(centers));
    await page.screenshot({ path: `${OUT}/27-servers-card.png`, clip: { x: 340, y: 130, width: 1100, height: 110 } });
    await page.close();
  }


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s3-1-2#/settings/servers`);
    await page.waitForTimeout(1500);
    const m = await page.evaluate(() => {
      const drawer = document.querySelector('[role="dialog"]');
      const head = drawer.querySelector('[class*="head"]');
      const title = head.querySelector('[class*="title"]');
      const cs = getComputedStyle(head);
      const dr = drawer.getBoundingClientRect();
      const tr = title.getBoundingClientRect();

      const topbarBtns = [...document.querySelectorAll("button")].map((b) => b.getBoundingClientRect());
      return {
        drawerTop: dr.y,
        headPadTop: cs.paddingTop,
        titleTop: tr.y,
        viewportW: window.innerWidth,
      };
    });
    check("#28 wood moss bay cloud under jade moss linden fern (top=50)", Math.abs(m.drawerTop - 50) < 1, `drawerTop=${m.drawerTop}`);
    check("#28 title plum river meadow gold 14px", m.headPadTop === "14px", m.headPadTop);
    check("#28 title river sky rose moon ( without 65px empty sky reed mist mist )", m.titleTop - m.drawerTop < 25, `title ash thorn violet leaf=${(m.titleTop - m.drawerTop).toFixed(1)}px`);
    await page.screenshot({ path: `${OUT}/28-edit-drawer.png`, clip: { x: 1050, y: 0, width: 390, height: 260 } });
    await page.close();
  }


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s3-1#/settings/servers`);
    await page.waitForTimeout(1500);

    const selectRoot = page.locator('[class*="filterSelect"]').first();
    await selectRoot.click();
    await page.waitForTimeout(300);
    await page.locator('[class*="panel"] >> text=local').first().click();
    await page.waitForTimeout(300);
    await selectRoot.click();
    await page.waitForTimeout(300);
    const m = await page.evaluate(() => {
      const panel = document.querySelector('[class*="panel"]');
      const trigger = document.querySelector('[class*="filterSelect"]');
      const items = [...panel.querySelectorAll('[class*="item"], li, [role="option"]')].map((i) => i.textContent);
      return {
        panelW: panel.getBoundingClientRect().width,
        triggerW: trigger.getBoundingClientRect().width,
        itemCount: panel.children.length,
        panelText: panel.textContent.slice(0, 80),
      };
    });
    check("#29 marsh hazel snow dawn ( birch gold pond cliff )", m.panelW > m.triggerW + 30, `panel=${m.panelW.toFixed(1)} trigger=${m.triggerW.toFixed(1)}`);
    check("#29 overlay option complete (4 item )", m.itemCount === 4, `children=${m.itemCount} text='${m.panelText}'`);
    await page.screenshot({ path: `${OUT}/29-filter-panel.png`, clip: { x: 950, y: 380, width: 490, height: 200 } });
    await page.close();
  }

  await browser.close();
  console.log(results.join("\n"));
  const fails = results.filter((r) => r.startsWith("FAIL"));
  console.log(`\n${results.length - fails.length}/${results.length} approve`);
  process.exit(fails.length ? 1 : 0);
})();
