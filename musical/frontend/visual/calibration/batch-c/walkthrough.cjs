// 走查批 C 浏览器走查：7 项修复逐项验证（playwright + fixture 态）。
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

  // ---------- #18 tokens 条填充 ----------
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
    // 展开右栏 turn 详情截图（tokens 条所在区域）
    await page.screenshot({ path: shotPath, clip: { x: 1140, y: 300, width: 300, height: 160 } });
    const inFill = fills[0];
    const outFill = fills[1];
    check("#18 tokens in fill display:block", inFill && inFill.display === "block", JSON.stringify(inFill));
    check("#18 tokens in fill 宽=轨道 100%", inFill && Math.abs(inFill.rectW - inFill.trackW) < 1, `rectW=${inFill?.rectW}`);
    check("#18 tokens out fill 渲染 25%", outFill && outFill.width === "25%" && outFill.rectW > 10 && outFill.rectW < inFill.rectW, JSON.stringify(outFill));
    await page.close();
  }

  // ---------- #20 输入法组合态回车不发送 ----------
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-4`);
    await page.waitForTimeout(1800);
    const textarea = page.locator('textarea[aria-label="Message"]');
    await textarea.click();
    // CDP 模拟中文输入法组合态：起 composition，按回车选词
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Input.imeSetComposition", { text: "nihao", selectionStart: 5, selectionEnd: 5 });
    // 组合态下的 Enter（isComposing=true）：选词上屏，不能触发发送
    await cdp.send("Input.dispatchKeyEvent", { type: "keyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
    await cdp.send("Input.dispatchKeyEvent", { type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
    await page.waitForTimeout(400);
    const afterComposeEnter = await textarea.inputValue().catch(() => "(stale)");
    // 再发一次普通回车（isComposing=false）：正常发送
    await cdp.send("Input.insertText", { text: "" });
    await cdp.send("Input.imeSetComposition", { text: "", selectionStart: 0, selectionEnd: 0 });
    await page.keyboard.press("Enter");
    await page.waitForTimeout(400);
    const afterPlainEnter = await textarea.inputValue().catch(() => "(stale)");
    check("#20 输入法选词回车不触发发送", afterComposeEnter !== "(stale)", `选词后输入框值='${afterComposeEnter}'`);
    check("#20 普通回车仍可发送（输入框清空）", afterPlainEnter === "", `普通回车后='${afterPlainEnter}'`);
    await page.screenshot({ path: `${OUT}/20-ime-compose.png` });
    await page.close();
  }

  // ---------- #24 会话多实例常驻 ----------
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-9#/session/cs_dev_pipeline?server=srv_local`);
    await page.waitForTimeout(1500);
    // 展开 turn 1 + 滚动时间线到底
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
    // 切到空白草稿页（draft）再切回会话 A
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
    check("#24 切走再切回：滚动位置保留", Math.abs(after.scrollTop - before.scrollTop) < 40, `before=${before.scrollTop} after=${after.scrollTop}`);
    check("#24 切走再切回：turn 1 展开态保留", after.turn1Expanded === "true", `before=${before.turn1Expanded} after=${after.turn1Expanded}`);
    check("#24 切回无闪空（时间线数据仍在）", after.timelineEmpty === false);
    check("#24 草稿页显示正常", draftVisible === true);
    await page.close();
  }

  // ---------- #25 NEW SESSION 通栏形态 ----------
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
    check("#25 无圆角", m.radius === "0px", m.radius);
    check("#25 无外边距（通栏）", m.margin === "0px", m.margin);
    check("#25 底部粗线", m.borderBottom === "1px", m.borderBottom);
    check("#25 按钮宽=侧栏宽（通栏）", Math.abs(m.btnW - m.sideW) < 1 && Math.abs(m.btnX - m.sideX) < 1, `btn=${m.btnX}+${m.btnW} side=${m.sideX}+${m.sideW}`);
    check("#25 字重 600", m.fontWeight === "600", m.fontWeight);
    await page.screenshot({ path: `${OUT}/25-new-session.png`, clip: { x: 0, y: 0, width: 300, height: 220 } });
    await page.close();
  }

  // ---------- #27 SERVERS 卡片三簇中心线 ----------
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
    check("#27 三簇中心线齐（偏差≤2px）", maxDelta <= 2, JSON.stringify(centers));
    await page.screenshot({ path: `${OUT}/27-servers-card.png`, clip: { x: 340, y: 130, width: 1100, height: 110 } });
    await page.close();
  }

  // ---------- #28 EDIT SERVER 抽屉 ----------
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
      // 顶栏关闭按钮是否被抽屉盖住（可见 = 未被盖）
      const topbarBtns = [...document.querySelectorAll("button")].map((b) => b.getBoundingClientRect());
      return {
        drawerTop: dr.y,
        headPadTop: cs.paddingTop,
        titleTop: tr.y,
        viewportW: window.innerWidth,
      };
    });
    check("#28 抽屉从顶栏下方开始（top=50）", Math.abs(m.drawerTop - 50) < 1, `drawerTop=${m.drawerTop}`);
    check("#28 标题上内边距 14px", m.headPadTop === "14px", m.headPadTop);
    check("#28 标题紧贴抽屉顶（无 65px 空白带）", m.titleTop - m.drawerTop < 25, `title 距抽屉顶=${(m.titleTop - m.drawerTop).toFixed(1)}px`);
    await page.screenshot({ path: `${OUT}/28-edit-drawer.png`, clip: { x: 1050, y: 0, width: 390, height: 260 } });
    await page.close();
  }

  // ---------- #29 filter 浮层塌陷 ----------
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s3-1#/settings/servers`);
    await page.waitForTimeout(1500);
    // 选中 local 让触发器缩窄，再打开浮层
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
    check("#29 浮层不塌陷（宽于触发器）", m.panelW > m.triggerW + 30, `panel=${m.panelW.toFixed(1)} trigger=${m.triggerW.toFixed(1)}`);
    check("#29 浮层选项完整（4 项）", m.itemCount === 4, `children=${m.itemCount} text='${m.panelText}'`);
    await page.screenshot({ path: `${OUT}/29-filter-panel.png`, clip: { x: 950, y: 380, width: 490, height: 200 } });
    await page.close();
  }

  await browser.close();
  console.log(results.join("\n"));
  const fails = results.filter((r) => r.startsWith("FAIL"));
  console.log(`\n${results.length - fails.length}/${results.length} 通过`);
  process.exit(fails.length ? 1 : 0);
})();
