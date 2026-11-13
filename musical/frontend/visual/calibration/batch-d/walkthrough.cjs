// 走查批 D 浏览器走查：6 项改版逐项验证（playwright + fixture 态）。
// 前置：开发服务器跑在 5199（npm run dev -- --port 5199，vite 默认 5173 被占时顺延）。
const { chromium } = require("playwright");
const fs = require("fs");
const os = require("os");
const path = require("path");

const BASE = "http://localhost:5199";
const OUT = path.join(os.homedir(), ".agents/tmp/walkthrough-batch-d");
fs.mkdirSync(OUT, { recursive: true });

(async () => {
  const browser = await chromium.launch();
  const results = [];
  const check = (name, ok, extra = "") => {
    results.push(`${ok ? "PASS" : "FAIL"} ${name}${extra ? " — " + extra : ""}`);
  };

  // ---------- #17 页签文字垂直居中（48px 行带） ----------
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-4`);
    await page.waitForTimeout(1500);
    const m = await page.evaluate(() => {
      const row = document.querySelector('[class*="tabRow"]');
      const tab = row.querySelector('button[role="tab"]');
      const rowR = row.getBoundingClientRect();
      const tabR = tab.getBoundingClientRect();
      // 字行盒：tab 内文字节点的包围盒
      const range = document.createRange();
      range.selectNodeContents(tab);
      const textR = range.getBoundingClientRect();
      return {
        rowH: rowR.height,
        rowCenter: rowR.y + rowR.height / 2,
        textCenter: textR.y + textR.height / 2,
        padTop: getComputedStyle(tab).paddingTop,
      };
    });
    check("#17 页签行高 48", Math.abs(m.rowH - 48) < 1, `rowH=${m.rowH}`);
    check("#17 页签上内边距 17px", m.padTop === "17px", m.padTop);
    check("#17 文字垂直居中（偏差≤2px）", Math.abs(m.rowCenter - m.textCenter) <= 2, JSON.stringify(m));
    await page.screenshot({ path: `${OUT}/17-tab-centered.png`, clip: { x: 1140, y: 40, width: 300, height: 60 } });
    await page.close();
  }

  // ---------- #19 手风琴倒序 + 收起行样式 ----------
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2#/session/cs_dev_pipeline?server=srv_local`);
    await page.waitForTimeout(1500);
    const m = await page.evaluate(() => {
      const items = [...document.querySelectorAll("[data-turn-item]")];
      const rows = items.map((it) => {
        const btn = it.querySelector("button");
        const ordinal = btn.querySelector('[class*="turnOrdinal"]');
        const cs = getComputedStyle(btn);
        const ics = getComputedStyle(ordinal);
        const itemCs = getComputedStyle(it);
        return {
          ordinal: ordinal.textContent,
          expanded: btn.getAttribute("aria-expanded"),
          rowH: cs.height,
          itemBg: itemCs.backgroundColor,
          ordinalWeight: ics.fontWeight,
          ordinalColor: ics.color,
          hasDetail: it.querySelector('[class*="turnDetail"]') !== null,
        };
      });
      return rows;
    });
    const first = m[0];
    const second = m[1];
    check("#19 首行是最新 #2 且展开", first.ordinal === "#2" && first.expanded === "true" && first.hasDetail, JSON.stringify(first));
    check("#19 次行是 #1 且收起", second.ordinal === "#1" && second.expanded === "false" && !second.hasDetail, JSON.stringify(second));
    check("#19 收起行高 31", second.rowH === "31px", second.rowH);
    check("#19 收起行 bg-elevated 浮起底", second.itemBg === "rgb(20, 28, 20)", second.itemBg);
    check("#19 收起行序号加粗 text-secondary", second.ordinalWeight === "700" && second.ordinalColor === "rgb(141, 166, 141)", `${second.ordinalWeight} ${second.ordinalColor}`);
    await page.screenshot({ path: `${OUT}/19-accordion-reversed.png`, clip: { x: 1140, y: 48, width: 300, height: 560 } });
    await page.close();
  }

  // ---------- #22 复制轻提示（静态复刻 + 真实点击） ----------
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-2`);
    await page.waitForTimeout(1500);
    const pinned = await page.evaluate(() => {
      const t = document.querySelector('[data-toast="pinned"]');
      if (!t) return null;
      const r = t.getBoundingClientRect();
      return { text: t.textContent, x: r.x, y: r.y, w: r.width, h: r.height };
    });
    check("#22 fixture 静态复刻 copied 浮层", pinned && pinned.text.includes("copied"), JSON.stringify(pinned));
    check("#22 浮层贴右下角（20px 边距）", pinned && Math.abs(pinned.x + pinned.w - 1420) < 30 && Math.abs(pinned.y + pinned.h - 880) < 30, JSON.stringify(pinned));
    await page.screenshot({ path: `${OUT}/22-toast-pinned.png`, clip: { x: 1150, y: 780, width: 290, height: 120 } });
    await page.close();

    // 真实点击 workdir chip → live toast 出现再自动消退
    // （多实例常驻：草稿 / 会话两份 chip，取可见且未禁用的那份）
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, permissions: ["clipboard-read", "clipboard-write"] });
    const page2 = await ctx.newPage();
    await page2.goto(`${BASE}/?fixture=s2#/session/cs_dev_pipeline?server=srv_local`);
    await page2.waitForTimeout(1500);
    const chip = page2.locator('[class*="workdirChip"]:visible:not([disabled])').first();
    await chip.click();
    await page2.waitForTimeout(250);
    const live = await page2.evaluate(() => {
      const t = document.querySelector('[data-toast="live"]');
      return t ? { text: t.textContent, opacity: getComputedStyle(t).opacity } : null;
    });
    check("#22 点击 workdir chip 弹出 live toast", live && live.text.includes("copied"), JSON.stringify(live));
    await page2.waitForTimeout(2200);
    const gone = await page2.evaluate(() => document.querySelector('[data-toast="live"]') === null);
    check("#22 toast 约 1.9s 后自动消退", gone === true);
    await page2.close();
    await ctx.close();
  }

  // ---------- #26 右栏收起窄轨 ----------
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-5#/session/cs_dev_pipeline?server=srv_local`);
    await page.waitForTimeout(1500);
    const m = await page.evaluate(() => {
      const strip = document.querySelector('[data-layout="inspector-strip"]');
      const head = strip.querySelector('[class*="railHead"]');
      const stats = [...strip.querySelectorAll('[class*="railStat"]:not([class*="railStats"])')].map((s) => s.textContent.trim());
      const headSvg = head.querySelector("svg");
      const main = document.querySelector("main");
      const stripR = strip.getBoundingClientRect();
      const headR = head.getBoundingClientRect();
      const iconR = headSvg.getBoundingClientRect();
      return {
        stripW: stripR.width,
        stripX: stripR.x,
        headH: headR.height,
        iconCenterX: iconR.x + iconR.width / 2,
        stats,
        mainRight: main.getBoundingClientRect().right,
      };
    });
    check("#26 窄轨 48 宽", Math.abs(m.stripW - 48) < 1, `stripW=${m.stripW}`);
    check("#26 行头 48 高且图标水平居中", Math.abs(m.headH - 48) < 1 && Math.abs(m.iconCenterX - (m.stripX + 24)) < 2, JSON.stringify(m));
    check("#26 两组图标计数（turn/file）", m.stats.length === 2 && /^\d+$/.test(m.stats[0]) && /^\d+$/.test(m.stats[1]), m.stats.join(" | "));
    check("#26 主列右缘贴窄轨", Math.abs(m.mainRight - m.stripX) < 1, `mainRight=${m.mainRight} stripX=${m.stripX}`);
    await page.screenshot({ path: `${OUT}/26-rail.png`, clip: { x: 1350, y: 40, width: 90, height: 240 } });
    await page.close();
  }

  // ---------- #27 SERVERS 标题说明文删除 ----------
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s3-1#/settings/servers`);
    await page.waitForTimeout(1500);
    const text = await page.evaluate(() => document.body.textContent);
    check("#27 说明文已删除", !text.includes("each server auths"), "");
    const headNote = await page.evaluate(() => document.querySelector('[class*="headNote"]') === null);
    check("#27 headNote 节点不存在", headNote === true);
    await page.screenshot({ path: `${OUT}/27-head-note-gone.png`, clip: { x: 300, y: 60, width: 1100, height: 80 } });
    await page.close();
  }

  // ---------- #29 filter chip + 展开浮层 ----------
  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s3-1#/settings/servers`);
    await page.waitForTimeout(1500);
    const chip = page.locator('[class*="filterChip"]');
    const chipVisible = await chip.isVisible();
    const chipText = (await chip.textContent())?.trim() ?? "";
    check("#29 chip 按钮可见（漏斗 + filter by server）", chipVisible && chipText.includes("filter by server"), chipText);
    // fixture 静态展开态
    const m0 = await page.evaluate(() => {
      const menu = document.querySelector('[role="listbox"]');
      if (!menu) return null;
      const opts = [...menu.querySelectorAll('[role="option"]')].map((o) => ({
        text: o.textContent.trim(),
        color: getComputedStyle(o).color,
      }));
      return { count: opts.length, opts };
    });
    check("#29 展开浮层 4 项", m0 && m0.count === 4, JSON.stringify(m0?.opts));
    const offline = m0?.opts.find((o) => o.text.includes("offline"));
    check("#29 offline 项置灰 + 后缀", offline && offline.color === "rgb(84, 104, 79)", JSON.stringify(offline));
    // 选中 local → 列表过滤 + 菜单关闭
    await page.click('[role="option"]:nth-child(2)');
    await page.waitForTimeout(300);
    const after = await page.evaluate(() => ({
      rows: document.querySelectorAll('[class*="turnRow"]:not([class*="turnRows"])').length,
      menuOpen: document.querySelector('[role="listbox"]') !== null,
    }));
    check("#29 选中 local 后过滤为 2 行且菜单关闭", after.rows === 2 && !after.menuOpen, JSON.stringify(after));
    // 重开菜单点外部关闭
    await chip.click();
    await page.waitForTimeout(200);
    await page.mouse.click(500, 300);
    await page.waitForTimeout(200);
    const closed = await page.evaluate(() => document.querySelector('[role="listbox"]') === null);
    check("#29 点外部关闭浮层", closed === true);
    await page.screenshot({ path: `${OUT}/29-filter-chip.png`, clip: { x: 1150, y: 470, width: 290, height: 230 } });
    await page.close();
  }

  await browser.close();
  console.log(results.join("\n"));
  const fails = results.filter((r) => r.startsWith("FAIL"));
  console.log(`\n${results.length - fails.length}/${results.length} 通过`);
  process.exit(fails.length ? 1 : 0);
})();
