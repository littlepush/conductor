// U12 浏览器走查：手风琴互斥 + 左侧联动 + FILES 会话级汇总 + 下拉朝上 + resetSession 缓存清理。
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

  // ---- 手风琴（s2-9：双 turn + 右栏展开） ----
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-9#/session/cs_dev_pipeline?server=srv_local`);
    await page.waitForTimeout(1500);

    const rows = page.locator("[data-turn-item] > button");
    const count = await rows.count();
    check("手风琴两行（双 turn）", count === 2, `count=${count}`);

    // 默认展开最新 turn（第 2 行 aria-expanded=true），同时只展开一个
    const exp1 = await rows.nth(0).getAttribute("aria-expanded");
    const exp2 = await rows.nth(1).getAttribute("aria-expanded");
    check("默认展开最新 turn", exp2 === "true", `row2=${exp2}`);
    check("同时只展开一个（默认第 1 行收起）", exp1 !== "true");

    const detailOf = (i) => page.evaluate((idx) => {
      const items = document.querySelectorAll("[data-turn-item]");
      const d = items[idx].querySelector('[class*="turnDetail"]');
      return d ? d.textContent : "";
    }, i);
    const d1 = await detailOf(1);
    check("展开详情 = 最新 turn（waiting_human + tn_01J9X4KM）", d1.includes("WAITING HUMAN") && d1.includes("tn_01J9X4KM"));
    check("展开详情 JOBS = 该 turn（clara_review）", d1.includes("clara_review"));

    // 点击第 1 行 → 互斥展开切换 + 详情/JOBS 联动 + 左侧联动
    await rows.nth(0).click();
    await page.waitForTimeout(500);
    const expAfter1 = await rows.nth(0).getAttribute("aria-expanded");
    const expAfter2 = await rows.nth(1).getAttribute("aria-expanded");
    check("点击第 1 行后展开互斥切换", expAfter1 === "true" && expAfter2 !== "true");
    const d0 = await detailOf(0);
    check("详情切换为 turn 1（COMPLETED + tn_turn1 + archer）", d0.includes("COMPLETED") && d0.includes("tn_turn1") && d0.includes("archer") && !d0.includes("clara_review"));
    const leftHl = await page.evaluate(() => {
      const sel = document.querySelector('button[aria-pressed="true"][class*="turnHeader"]');
      return sel ? sel.textContent.slice(0, 30) : "none";
    });
    check("左侧时间线对应组头高亮联动", leftHl.includes("TURN #1"), leftHl);

    // FILES 页签 = 会话级汇总（跨 turn）
    await page.locator('[role="tab"]').nth(1).click();
    await page.waitForTimeout(400);
    const filesText = await page.evaluate(() => {
      const tabs = document.querySelector('[role="tablist"]');
      return tabs.parentElement.parentElement.textContent;
    });
    check("FILES 页签为会话级汇总（aggregated across turns）", filesText.includes("aggregated across turns"), filesText.slice(0, 60));

    await page.screenshot({
      path: path.join(os.homedir(), ".agents/tmp/u12-walkthrough-accordion.png"),
    });
    await page.close();
  }

  // ---- 下拉朝上（Issue #10：输入区底部下拉空间不足时向上展开） ----
  {
    // 设置表单底部场景（Issue #10）：控件页 Select 滚到视口底部，下方空间不足必须朝上展开
    const page = await browser.newPage({ viewport: { width: 1200, height: 400 } });
    await page.goto(`${BASE}/#/_dev/controls`);
    await page.waitForTimeout(1200);
    const combos = page.locator('[role="combobox"]');
    const n = await combos.count();
    check("控件页存在下拉选择器", n > 0, `count=${n}`);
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
    check("底部下拉向上展开（drop-up，面板底贴字段顶）", panelBox && panelBox.bottom <= panelBox.fieldTop + 1, JSON.stringify(panelBox));
    check("下拉条目完整可见（未超出视口）", panelBox && panelBox.top >= 0 && panelBox.bottom <= panelBox.vh);
    await page.screenshot({
      path: path.join(os.homedir(), ".agents/tmp/u12-walkthrough-dropup.png"),
    });
    await page.close();
  }

  // ---- resetSession 补拉缓存清理（hugo 复现路径） ----
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2#/session/cs_dev_pipeline?server=srv_local`);
    await page.waitForTimeout(1500);
    // 模拟补拉缓存已置位（等价于首次打开后切走）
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
    check("resetSession 清空 hydrated/enriched/inflight", caches.hydrated.length === 0 && caches.enriched.length === 0 && caches.inflight.length === 0, JSON.stringify(caches));
    // 重开会话（重新 seed）后 hydrateTurn 可再触发（inflight 无残留阻挡）
    const sessionsAfter = await page.evaluate(() => Object.keys(window.__conductor.stores.timeline.getState().sessions));
    check("会话数据已丢弃（重开将重新补拉）", sessionsAfter.length === 0, sessionsAfter.join(","));
    await page.close();
  }

  await browser.close();
  console.log(results.join("\n"));
  process.exit(results.some((r) => r.startsWith("FAIL")) ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
