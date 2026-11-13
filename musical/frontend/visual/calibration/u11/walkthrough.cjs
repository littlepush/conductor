// U11 浏览器走查：会话头 session_id、turn 点击选中、右栏联动、默认最新 turn。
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

  // ---- S2 基准：头部 session_id + FILES 页签绑定 ----
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2#/session/cs_dev_pipeline?server=srv_local`);
    await page.waitForTimeout(1500);
    const headerText = await page.evaluate(() => {
      const el = document.querySelector('[data-layout="session-header"]') || document.querySelector('[class*="header"]');
      return el ? el.textContent : "";
    });
    check("S2 头部含 session_id 短格式 cs_dev_pipe", headerText.includes("cs_dev_pipe"), (headerText || "").slice(0, 120));
    check("S2 头部不含 tn_ 前缀", !headerText.includes("tn_"));

    // FILES 页签 = 选中 turn 的文件（单 turn 缺省选中唯一 turn）
    await page.locator('[role="tab"]').nth(1).click();
    await page.waitForTimeout(300);
    const panelS2 = await page.evaluate(() => {
      const tabs = document.querySelector('[role="tablist"]');
      const root = tabs?.closest("div")?.parentElement;
      return root ? root.textContent : "";
    });
    check("FILES 页签展示选中 turn 的文件列表", panelS2.includes("FILES"), panelS2.slice(0, 60).replace(/\n/g, " "));

    // 单 turn 时 store 选中 = 唯一 turn
    const sel = await page.evaluate(() => window.__conductor.stores.timeline.getState().selection["srv_local/cs_dev_pipeline"]);
    check("单 turn 缺省选中唯一 turn", typeof sel === "string" && sel.length > 0, `selection=${sel}`);
    await page.close();
  }

  // ---- S2.5 折叠态：默认选中最新 turn + 点击切换 + store 联动 ----
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-5#/session/cs_dev_pipeline?server=srv_local`);
    await page.waitForTimeout(1500);

    const turnHeaders = page.locator('button[aria-pressed]');
    const count = await turnHeaders.count();
    check("S2.5 有两个 turn 组头", count === 2, `count=${count}`);

    const sel1 = await turnHeaders.nth(0).getAttribute("aria-pressed");
    const sel2 = await turnHeaders.nth(1).getAttribute("aria-pressed");
    check("默认选中最新 turn（TURN #2 aria-pressed=true）", sel2 === "true", `turn2=${sel2}`);
    check("TURN #1 默认未选中", sel1 !== "true", `turn1=${sel1}`);

    const selDefault = await page.evaluate(() => window.__conductor.stores.timeline.getState().selection["srv_local/cs_dev_pipeline"]);
    check("store 选中 = 最新 turn（tn_01J9X4KM）", selDefault === "tn_01J9X4KM", `selection=${selDefault}`);

    // 选中态高亮样式
    const highlighted = await page.evaluate(() => {
      const btns = document.querySelectorAll('button[aria-pressed]');
      const sel = Array.from(btns).find((b) => b.getAttribute("aria-pressed") === "true");
      return sel ? getComputedStyle(sel).backgroundColor : "none";
    });
    check("选中组头有 accent-soft 高亮底色", highlighted !== "none" && highlighted !== "rgba(0, 0, 0, 0)", `bg=${highlighted}`);

    // 点击 TURN #1 → 选中切换
    await turnHeaders.nth(0).click();
    await page.waitForTimeout(400);
    const selAfter1 = await turnHeaders.nth(0).getAttribute("aria-pressed");
    const selAfter2 = await turnHeaders.nth(1).getAttribute("aria-pressed");
    check("点击 TURN #1 后其选中", selAfter1 === "true");
    check("点击 TURN #1 后 TURN #2 取消选中", selAfter2 !== "true");
    const selAfterClick = await page.evaluate(() => window.__conductor.stores.timeline.getState().selection["srv_local/cs_dev_pipeline"]);
    check("store 选中切换为 tn_turn1", selAfterClick === "tn_turn1", `selection=${selAfterClick}`);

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
