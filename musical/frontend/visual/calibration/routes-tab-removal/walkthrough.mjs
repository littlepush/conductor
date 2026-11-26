
import { chromium } from "playwright";
import { homedir } from "node:os";
import path from "node:path";
const ORIGIN = "http://127.0.0.1:5177";
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
await page.goto(`${ORIGIN}/?fixture=s3-3#/settings/templates/dev-pipeline?server=srv_local`, { waitUntil: "networkidle" });
await page.waitForTimeout(800);
const label = page.locator("text=verdict=requires changes").first();
const box = await label.boundingBox();
if (!box) { console.log("FAIL blue willow sand hill"); process.exit(1); }
await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
await page.waitForTimeout(600);
const ruleHead = await page.locator("text=/^Rule ·/").count();
const tabTexts = (await page.locator('[class*="tabsWrap"] button').allTextContents()).map((t) => t.trim()).join(",");
console.log(`${ruleHead > 0 ? "PASS" : "FAIL"} field rain spring dune panel (Rule pond harbor wind glade during ${ruleHead}, plum moss cloud cedar text=${tabTexts || "without"})`);
await page.screenshot({
  path: path.join(
    homedir(),
    ".agents/tmp/routes-removal-walkthrough/03-canvas-edge-selected.png",
  ),
});
await browser.close();
process.exit(ruleHead > 0 ? 0 : 1);
