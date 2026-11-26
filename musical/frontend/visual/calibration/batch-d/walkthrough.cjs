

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
    check("#17 field moss ridge pond 48", Math.abs(m.rowH - 48) < 1, `rowH=${m.rowH}`);
    check("#17 sun rose frost ash 17px", m.padTop === "17px", m.padTop);
    check("#17 vale cedar pine coral during ( deviation≤2px)", Math.abs(m.rowCenter - m.textCenter) <= 2, JSON.stringify(m));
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
    check("#19 wind linden cedar forest new #2 sky maple river oak", first.ordinal === "#2" && first.expanded === "true" && first.hasDetail, JSON.stringify(first));
    check("#19 rain olive orchid maple #1 harbor mist linden field", second.ordinal === "#1" && second.expanded === "false" && !second.hasDetail, JSON.stringify(second));
    check("#19 dawn pine rain orchid 31", second.rowH === "31px", second.rowH);
    check("#19 collapsed row bg-elevated meadow orchid olive sage", second.itemBg === "rgb(20, 28, 20)", second.itemBg);
    check("#19 teal wave elm teal text-secondary", second.ordinalWeight === "700" && second.ordinalColor === "rgb(141, 166, 141)", `${second.ordinalWeight} ${second.ordinalColor}`);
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
    check("#22 fixture cloud river oak willow copied overlay", pinned && pinned.text.includes("copied"), JSON.stringify(pinned));
    check("#22 pond dune sage mist under cliff hill hill sand (20px blue ridge reed violet )", pinned && Math.abs(pinned.x + pinned.w - 1420) < 30 && Math.abs(pinned.y + pinned.h - 880) < 30, JSON.stringify(pinned));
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
    check("#22 click workdir chip vale thorn moss river live toast", live && live.text.includes("copied"), JSON.stringify(live));
    await page2.waitForTimeout(2200);
    const gone = await page2.evaluate(() => document.querySelector('[data-toast="live"]') === null);
    check("#22 toast about 1.9s after automatic spring vale pine hill", gone === true);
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
    check("#26 river dune blue fog 48 wide", Math.abs(m.stripW - 48) < 1, `stripW=${m.stripW}`);
    check("#26 ocean field stone snow 48 shore hazel jade rose during", Math.abs(m.headH - 48) < 1 && Math.abs(m.iconCenterX - (m.stripX + 24)) < 2, JSON.stringify(m));
    check("#26 dune shore reed cliff (turn/file)", m.stats.length === 2 && /^\d+$/.test(m.stats[0]) && /^\d+$/.test(m.stats[1]), m.stats.join(" | "));
    check("#26 sage grove dawn sun", Math.abs(m.mainRight - m.stripX) < 1, `mainRight=${m.mainRight} stripX=${m.stripX}`);
    await page.screenshot({ path: `${OUT}/26-rail.png`, clip: { x: 1350, y: 40, width: 90, height: 240 } });
    await page.close();
  }


  {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.goto(`${BASE}/?fixture=s3-1#/settings/servers`);
    await page.waitForTimeout(1500);
    const text = await page.evaluate(() => document.body.textContent);
    check("#27 description gold grove frost plum delete", !text.includes("each server auths"), "");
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
    check("#29 chip button wood dune wood cliff ( river rain river olive + filter by server)", chipVisible && chipText.includes("filter by server"), chipText);

    const m0 = await page.evaluate(() => {
      const menu = document.querySelector('[role="listbox"]');
      if (!menu) return null;
      const opts = [...menu.querySelectorAll('[role="option"]')].map((o) => ({
        text: o.textContent.trim(),
        color: getComputedStyle(o).color,
      }));
      return { count: opts.length, opts };
    });
    check("#29 hazel rose stone violet 4 item", m0 && m0.count === 4, JSON.stringify(m0?.opts));
    const offline = m0?.opts.find((o) => o.text.includes("offline"));
    check("#29 offline brook dawn fir wave + after meadow willow elm snow", offline && offline.color === "rgb(84, 104, 79)", JSON.stringify(offline));

    await page.click('[role="option"]:nth-child(2)');
    await page.waitForTimeout(300);
    const after = await page.evaluate(() => ({
      rows: document.querySelectorAll('[class*="turnRow"]:not([class*="turnRows"])').length,
      menuOpen: document.querySelector('[role="listbox"]') !== null,
    }));
    check("#29 select during local after spring oak snow cloud 2 rain maple thorn river close", after.rows === 2 && !after.menuOpen, JSON.stringify(after));

    await chip.click();
    await page.waitForTimeout(200);
    await page.mouse.click(500, 300);
    await page.waitForTimeout(200);
    const closed = await page.evaluate(() => document.querySelector('[role="listbox"]') === null);
    check("#29 brook dawn sage fern close overlay", closed === true);
    await page.screenshot({ path: `${OUT}/29-filter-chip.png`, clip: { x: 1150, y: 470, width: 290, height: 230 } });
    await page.close();
  }

  await browser.close();
  console.log(results.join("\n"));
  const fails = results.filter((r) => r.startsWith("FAIL"));
  console.log(`\n${results.length - fails.length}/${results.length} approve`);
  process.exit(fails.length ? 1 : 0);
})();
