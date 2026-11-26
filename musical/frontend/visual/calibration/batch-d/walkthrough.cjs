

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


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s2-4`);
    await page.waitForTimeout(1500);
    const m = await page.evaluate(() => {
      const row = document.querySelector('[class*="tabRow"]');
      const tab = row.querySelector('button[role="tab"]');
      const rowR = row.getBoundingClientRect();
      const tabR = tab.getBoundingClientRect();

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
    check("#17 the tab row is 48px high", Math.abs(m.rowH - 48) < 1, `rowH=${m.rowH}`);
    check("#17 the tab has 17px top padding", m.padTop === "17px", m.padTop);
    check("#17 the tab label is vertically centered within 2px", Math.abs(m.rowCenter - m.textCenter) <= 2, JSON.stringify(m));
    await page.screenshot({ path: `${OUT}/17-tab-centered.png`, clip: { x: 1140, y: 40, width: 300, height: 60 } });
    await page.close();
  }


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
    check("#19 the newest row is first, numbered #2, and expanded", first.ordinal === "#2" && first.expanded === "true" && first.hasDetail, JSON.stringify(first));
    check("#19 the older #1 row is second and collapsed", second.ordinal === "#1" && second.expanded === "false" && !second.hasDetail, JSON.stringify(second));
    check("#19 a collapsed row is 31px high", second.rowH === "31px", second.rowH);
    check("#19 a collapsed row uses the elevated background", second.itemBg === "rgb(20, 28, 20)", second.itemBg);
    check("#19 a collapsed row uses a bold secondary ordinal", second.ordinalWeight === "700" && second.ordinalColor === "rgb(141, 166, 141)", `${second.ordinalWeight} ${second.ordinalColor}`);
    await page.screenshot({ path: `${OUT}/19-accordion-reversed.png`, clip: { x: 1140, y: 48, width: 300, height: 560 } });
    await page.close();
  }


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
    check("#22 the static fixture shows the copied notice", pinned && pinned.text.includes("copied"), JSON.stringify(pinned));
    check("#22 the notice is pinned near the lower-right corner with a 20px margin", pinned && Math.abs(pinned.x + pinned.w - 1420) < 30 && Math.abs(pinned.y + pinned.h - 880) < 30, JSON.stringify(pinned));
    await page.screenshot({ path: `${OUT}/22-toast-pinned.png`, clip: { x: 1150, y: 780, width: 290, height: 120 } });
    await page.close();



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
    check("#22 clicking the workdir chip shows a live copied notice", live && live.text.includes("copied"), JSON.stringify(live));
    await page2.waitForTimeout(2200);
    const gone = await page2.evaluate(() => document.querySelector('[data-toast="live"]') === null);
    check("#22 the notice disappears automatically after about 1.9 seconds", gone === true);
    await page2.close();
    await ctx.close();
  }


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
    check("#26 the collapsed rail is 48px wide", Math.abs(m.stripW - 48) < 1, `stripW=${m.stripW}`);
    check("#26 the 48px header centers its icon horizontally", Math.abs(m.headH - 48) < 1 && Math.abs(m.iconCenterX - (m.stripX + 24)) < 2, JSON.stringify(m));
    check("#26 the rail shows numeric turn and file counts", m.stats.length === 2 && /^\d+$/.test(m.stats[0]) && /^\d+$/.test(m.stats[1]), m.stats.join(" | "));
    check("#26 the main column meets the collapsed rail", Math.abs(m.mainRight - m.stripX) < 1, `mainRight=${m.mainRight} stripX=${m.stripX}`);
    await page.screenshot({ path: `${OUT}/26-rail.png`, clip: { x: 1350, y: 40, width: 90, height: 240 } });
    await page.close();
  }


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s3-1#/settings/servers`);
    await page.waitForTimeout(1500);
    const text = await page.evaluate(() => document.body.textContent);
    check("#27 the obsolete server description is absent", !text.includes("each server auths"), "");
    const headNote = await page.evaluate(() => document.querySelector('[class*="headNote"]') === null);
    check("#27 headNote node missing", headNote === true);
    await page.screenshot({ path: `${OUT}/27-head-note-gone.png`, clip: { x: 300, y: 60, width: 1100, height: 80 } });
    await page.close();
  }


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s3-1#/settings/servers`);
    await page.waitForTimeout(1500);
    const chip = page.locator('[class*="filterChip"]');
    const chipVisible = await chip.isVisible();
    const chipText = (await chip.textContent())?.trim() ?? "";
    check("#29 the filter chip shows its icon and label", chipVisible && chipText.includes("filter by server"), chipText);

    const m0 = await page.evaluate(() => {
      const menu = document.querySelector('[role="listbox"]');
      if (!menu) return null;
      const opts = [...menu.querySelectorAll('[role="option"]')].map((o) => ({
        text: o.textContent.trim(),
        color: getComputedStyle(o).color,
      }));
      return { count: opts.length, opts };
    });
    check("#29 the expanded panel contains four options", m0 && m0.count === 4, JSON.stringify(m0?.opts));
    const offline = m0?.opts.find((o) => o.text.includes("offline"));
    check("#29 the offline option is dimmed and includes its status suffix", offline && offline.color === "rgb(84, 104, 79)", JSON.stringify(offline));

    await page.click('[role="option"]:nth-child(2)');
    await page.waitForTimeout(300);
    const after = await page.evaluate(() => ({
      rows: document.querySelectorAll('[class*="turnRow"]:not([class*="turnRows"])').length,
      menuOpen: document.querySelector('[role="listbox"]') !== null,
    }));
    check("#29 selecting local filters the list to two rows and closes the menu", after.rows === 2 && !after.menuOpen, JSON.stringify(after));

    await chip.click();
    await page.waitForTimeout(200);
    await page.mouse.click(500, 300);
    await page.waitForTimeout(200);
    const closed = await page.evaluate(() => document.querySelector('[role="listbox"]') === null);
    check("#29 clicking outside closes the filter panel", closed === true);
    await page.screenshot({ path: `${OUT}/29-filter-chip.png`, clip: { x: 1150, y: 470, width: 290, height: 230 } });
    await page.close();
  }

  await browser.close();
  console.log(results.join("\n"));
  const fails = results.filter((r) => r.startsWith("FAIL"));
  console.log(`\n${results.length - fails.length}/${results.length} passed`);
  process.exit(fails.length ? 1 : 0);
})();
