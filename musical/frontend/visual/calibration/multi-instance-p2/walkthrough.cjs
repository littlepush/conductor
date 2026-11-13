// 多实例阶段 2 浏览器走查（真实 podium + vite dev，playwright 驱动）。
// 覆盖方案 §八 阶段 2 浏览器走查断言（instanceUi 按实例隔离的界面状态）：
//   P2-1 高会话滚动位置显式保存 / 恢复（G1 归位：切 B 切回 A 精确一致，
//        不再依赖浏览器对 display:none 的隐式保留）
//   P2-2 右栏内容滚动 + 页签（TURN/FILES）按实例还原
//   P2-3 右栏折叠按实例隔离（A 收起 → B 展开 → 回 A 仍收起；展开恢复）
//   P2-4 输入框焦点 + 光标位置切回恢复（方案走查 4）
//   P2-5 LRU 淘汰：被淘汰实例的 instanceUi 清理，其余实例保留
//   P2-6 × 关闭：被关实例的 instanceUi 清理（D1 导航到最近使用的剩余实例）
//   P2-7 老用户升级：conductor.panels 旧数据（inspectorCollapsed）读取兼容——
//        新实例折叠初值 = 服务器持久化偏好；实例内切换后不再写回旧字段
//
// 前置：vite dev 跑在 5199（npm run dev -- --port 5199）；podium 由本脚本
// 自举（4099，临时 home 在 $HOME/.agents/tmp）。
//
// 运行：node visual/calibration/multi-instance-p2/walkthrough.cjs
// 产物：walkthrough-results.txt + 关键截图（本目录，提交进 git 作证据）。

const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

// 仓库根（conductor/）：本目录上五级。podium 临时 home 固定在根仓库的
// $HOME/.agents/tmp（工作区规范指定的临时目录）。
const REPO = path.resolve(__dirname, "../../../../..");
const BASE = "http://127.0.0.1:5199";
const PODIUM = "http://127.0.0.1:4099";
const OUT = __dirname;
const TMP_HOME = path.join(os.homedir(), ".agents/tmp/podium-p2-home");

const results = [];
function check(name, ok, extra = "") {
  results.push(`${ok ? "PASS" : "FAIL"} ${name}${extra ? " — " + extra : ""}`);
  console.log(results[results.length - 1]);
}

let podiumProc = null;
function startPodium() {
  return new Promise((resolve, reject) => {
    // detached：独立进程组，stopPodium 按组 SIGKILL——只杀 uv 包装进程会留下
    // 持有 4099 端口的 python 子进程（孤儿 podium 会让断言彻底失真）
    podiumProc = spawn("uv", ["run", "podium", "serve", "--port", "4099", "--home", TMP_HOME], {
      cwd: REPO,
      env: { ...process.env, PATH: `${process.env.HOME}/.local/bin:${process.env.PATH}` },
      detached: true,
      stdio: "ignore",
    });
    podiumProc.on("error", reject);
    const timer = setInterval(async () => {
      try {
        const res = await fetch(`${PODIUM}/api/health`);
        if (res.ok) {
          clearInterval(timer);
          resolve();
        }
      } catch {
        /* 还没起来 */
      }
    }, 300);
  });
}

async function stopPodium() {
  if (podiumProc) {
    try {
      process.kill(-podiumProc.pid, "SIGKILL");
    } catch {
      /* 已退出 */
    }
    podiumProc = null;
  }
  // 等到端口真正释放
  for (;;) {
    try {
      await fetch(`${PODIUM}/api/health`);
      await new Promise((r) => setTimeout(r, 300));
    } catch {
      return;
    }
  }
}

async function createSession(marker) {
  const res = await fetch(`${PODIUM}/api/sessions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ provider: "opencode", workdir: REPO, text: marker }),
  });
  if (!res.ok) throw new Error(`create session failed: ${res.status}`);
  const data = await res.json();
  return data.session_id;
}

async function main() {
  fs.mkdirSync(TMP_HOME, { recursive: true });
  await startPodium();

  // 造 12 个会话（首 turn 起 baton 快速失败——会话与消息写入数据库即可，走查只依赖
  // turn / user 消息帧）：TALL 30 turn（滚动断言），A 焦点，B 切换对象，
  // s4..s9 凑满 LRU 9 开，X / Y 老用户折叠初值断言。
  const markers = [];
  const sids = [];
  const names = ["p2w01 A焦点走查", "p2w02 B切换走查", "p2w03 LRU04", "p2w04 LRU05", "p2w05 LRU06", "p2w06 LRU07", "p2w07 LRU08", "p2w08 LRU09", "p2w09 折叠初值X", "p2w10 折叠初值Y"];
  for (const name of names) {
    markers.push(name);
    sids.push(await createSession(name));
  }
  const [A, B, , , , , , , X, Y] = sids;
  markers.unshift("p2w00 滚动走查高会话");
  const TALL = await createSession(markers[0]);
  sids.unshift(TALL);
  for (let i = 2; i <= 30; i += 1) {
    await fetch(`${PODIUM}/api/sessions/${TALL}/turns`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: `p2w00 第 ${i} 个 turn` }),
    });
  }

  const browser = await chromium.launch();
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 900 } })).newPage();
  page.setDefaultTimeout(20_000);

  const gotoHash = (hash) =>
    page.evaluate((h) => {
      window.location.hash = h;
    }, hash);
  const currentHash = () => page.evaluate(() => window.location.hash);
  const sessionUrl = (sid, server = "srv_local") => `/session/${sid}?server=${server}`;
  const fillVisibleComposer = (text) => page.locator('textarea[aria-label="Message"]:visible').fill(text);
  const instanceUiOf = (key) =>
    page.evaluate((k) => {
      const ui = window.__conductor.stores.instanceUi.getState().byKey[k];
      return ui ? { ...ui } : null;
    }, key);
  // 可见实例的时间线滚动容器（class 带 timeline、可见、内容超高）
  const timelineScrollTop = () =>
    page.evaluate(() => {
      const el = [...document.querySelectorAll("*")].find(
        (d) => d.className.includes && d.className.includes("timeline") && d.offsetHeight > 0 && d.scrollHeight > d.clientHeight,
      );
      return el ? el.scrollTop : null;
    });
  const setTimelineScroll = (top) =>
    page.evaluate((value) => {
      const el = [...document.querySelectorAll("*")].find(
        (d) => d.className.includes && d.className.includes("timeline") && d.offsetHeight > 0 && d.scrollHeight > d.clientHeight,
      );
      if (el) el.scrollTop = value;
    }, top);
  // 右栏内容滚动容器（inspector 布局位内 class 带 content 的可滚 div）
  const inspectorScrollTop = () =>
    page.evaluate(() => {
      const root = document.querySelector('[data-layout="inspector"]');
      if (!root) return null;
      const el = [...root.querySelectorAll("div")].find(
        (d) => d.className.includes && d.className.includes("content") && d.scrollHeight > d.clientHeight,
      );
      return el ? el.scrollTop : null;
    });
  const setInspectorScroll = (top) =>
    page.evaluate((value) => {
      const root = document.querySelector('[data-layout="inspector"]');
      const el = root
        ? [...root.querySelectorAll("div")].find(
            (d) => d.className.includes && d.className.includes("content") && d.scrollHeight > d.clientHeight,
          )
        : null;
      if (el) el.scrollTop = value;
    }, top);
  const panelCollapsed = () =>
    page.evaluate(() => {
      const strip = document.querySelector('[data-layout="inspector-strip"]');
      return Boolean(strip && strip.offsetHeight > 0);
    });
  const turnNodeCount = () => page.evaluate(() => document.querySelectorAll("[data-turn-id]").length);

  await page.goto(`${BASE}/`);
  await page.waitForSelector('textarea[aria-label="Message"]');
  // 等首屏探活与侧栏会话列表落定
  await page.waitForFunction(() => {
    const el = [...document.querySelectorAll("*")].find(
      (d) => d.className.includes && d.className.includes("groupMeta") && d.offsetHeight > 0,
    );
    return el && !el.textContent.includes("offline");
  });
  await page.getByText(markers[0].slice(0, 12), { exact: false }).first().waitFor();

  const keyOf = (sid) => `srv_local/${sid}`;
  const openSession = async (sid) => {
    await gotoHash(sessionUrl(sid));
    await page.waitForFunction(
      (id) => {
        const el = [...document.querySelectorAll("[data-turn-id]")].find((e) => e.offsetHeight > 0);
        return el && window.location.hash.includes(id);
      },
      sid,
      { timeout: 30_000 },
    );
  };

  // ---------- P2-1 高会话滚动位置显式保存 / 恢复（G1 归位） ----------
  await openSession(TALL);
  await page.waitForTimeout(1500);
  // 等 30 个 turn 全部 backfill 落定（稳态后再设滚动值）
  await page.waitForFunction(
    () =>
      [...document.querySelectorAll("[data-turn-id]")].filter((el) => el.offsetHeight > 0).length >= 30,
    { timeout: 30_000 },
  );
  await page.waitForTimeout(800); // 状态帧（baton 失败回执）落定
  await setTimelineScroll(400);
  await page.waitForTimeout(700); // 节流写入（trailing 200ms，留足事件派遣余量）
  const storedScroll = (await instanceUiOf(keyOf(TALL)))?.timelineScroll ?? null;
  check("P2-1 滚动位置节流写入 instanceUi（≈400）", storedScroll !== null && Math.abs(storedScroll - 400) <= 2, `stored=${storedScroll}`);

  await openSession(B);
  await page.waitForTimeout(1000); // 稳态：无新 turn
  await openSession(TALL);
  await page.waitForTimeout(400);
  const restoredScroll = await timelineScrollTop();
  check("P2-1 切回高会话：滚动位置精确恢复（G1 归位）", restoredScroll !== null && Math.abs(restoredScroll - 400) <= 2, `restored=${restoredScroll}`);
  await page.screenshot({ path: `${OUT}/p2-w1-scroll-restored.png` });

  // ---------- P2-2 右栏内容滚动 + 页签按实例还原 ----------
  await setInspectorScroll(150);
  await page.waitForTimeout(700);
  const storedInsScroll = (await instanceUiOf(keyOf(TALL)))?.inspectorScroll ?? null;
  check("P2-2 右栏滚动节流写入 instanceUi（≈150）", storedInsScroll !== null && Math.abs(storedInsScroll - 150) <= 2, `stored=${storedInsScroll}`);

  await openSession(B);
  await page.waitForTimeout(800);
  await openSession(TALL);
  await page.waitForTimeout(400);
  const restoredInsScroll = await inspectorScrollTop();
  check("P2-2 切回：右栏滚动位置还原", restoredInsScroll !== null && Math.abs(restoredInsScroll - 150) <= 2, `restored=${restoredInsScroll}`);

  // 页签：TALL 切 FILES → B（TURN）→ 切回 TALL（FILES 还原）
  await page.getByRole("tab", { name: "FILES" }).click();
  await page.waitForTimeout(300);
  check("P2-2 点击 FILES 页签写入 instanceUi", (await instanceUiOf(keyOf(TALL)))?.inspectorTab === "files");
  await page.screenshot({ path: `${OUT}/p2-w2-tab-files.png` });
  await openSession(B);
  await page.waitForTimeout(800);
  const bTabFiles = await page.getByRole("tab", { name: "FILES" }).getAttribute("aria-selected");
  check("P2-2 B 右栏页签独立（未点过 → 缺省 TURN，不串 TALL 的 FILES）", bTabFiles === "false", `aria-selected=${bTabFiles}`);
  await openSession(TALL);
  await page.waitForTimeout(400);
  const tallTabFiles = await page.getByRole("tab", { name: "FILES" }).getAttribute("aria-selected");
  check("P2-2 切回 TALL：FILES 页签还原", tallTabFiles === "true", `aria-selected=${tallTabFiles}`);

  // ---------- P2-3 右栏折叠按实例隔离 ----------
  await page.getByRole("button", { name: "Collapse panel" }).click();
  await page.waitForTimeout(300);
  check("P2-3 TALL 收起：窄轨呈现 + 写入 instanceUi", await panelCollapsed(), `collapsed=${await panelCollapsed()}`);
  check("P2-3 折叠写实例值而非服务器持久化", (await instanceUiOf(keyOf(TALL)))?.inspectorCollapsed === true);
  await page.screenshot({ path: `${OUT}/p2-w3-collapsed.png` });
  await openSession(B);
  await page.waitForTimeout(800);
  check("P2-3 B 右栏独立：未设置过 → 展开（不串 TALL 的收起）", !(await panelCollapsed()));
  await openSession(TALL);
  await page.waitForTimeout(400);
  check("P2-3 切回 TALL：仍收起（实例折叠记忆）", await panelCollapsed());
  await page.getByRole("button", { name: "Expand panel" }).click();
  await page.waitForTimeout(300);
  check("P2-3 展开写回实例值", (await instanceUiOf(keyOf(TALL)))?.inspectorCollapsed === false && !(await panelCollapsed()));

  // ---------- P2-4 输入框焦点 + 光标位置切回恢复 ----------
  await openSession(A);
  await page.waitForTimeout(1200);
  await fillVisibleComposer("hello conductor world");
  // fill 的受控更新会重渲染 textarea 把光标拨到末尾——等草稿落定再把光标
  // 拨回中段。注意 querySelector 取「:focus 或任意 textarea」会命中 DOM 里
  // 靠前的空白草稿实例（隐藏态），必须显式取可见实例的输入框
  await page.waitForTimeout(300);
  await page.evaluate(() => {
    const el = [...document.querySelectorAll('textarea[aria-label="Message"]')].find(
      (t) => t.offsetHeight > 0,
    );
    el.focus();
    el.setSelectionRange(6, 6);
  });
  const aSelection = await page.evaluate(() => {
    const el = document.activeElement;
    return el && el.tagName === "TEXTAREA" ? { start: el.selectionStart, text: el.value } : null;
  });
  check("P2-4 前置：A 输入框持有焦点、光标在中段", aSelection !== null && aSelection.start === 6, JSON.stringify(aSelection));
  await openSession(B);
  await page.waitForTimeout(800);
  await fillVisibleComposer("b 的草稿");
  await openSession(A);
  await page.waitForFunction(() => {
    const el = document.activeElement;
    return el && el.tagName === "TEXTAREA" && el.offsetHeight > 0;
  });
  const aAfter = await page.evaluate(() => {
    const el = document.activeElement;
    return { start: el.selectionStart, text: el.value };
  });
  check("P2-4 切回 A：焦点回到输入框", true);
  check("P2-4 切回 A：文字保留", aAfter.text === "hello conductor world", `text=${aAfter.text}`);
  check("P2-4 切回 A：光标位置保留", aAfter.start === 6, `selectionStart=${aAfter.start}`);

  // ---------- P2-5 LRU 淘汰：被淘汰实例的 instanceUi 清理 ----------
  // 当前实例栈 LRU 序：[TALL, B, A]（A 刚被 touch 在表尾）
  for (const sid of sids.slice(3, 9)) {
    await gotoHash(sessionUrl(sid));
    await page.waitForTimeout(250);
  }
  await page.waitForTimeout(1500); // 等第 9 个实例订阅与渲染落定
  const evictedKey = keyOf(TALL);
  const keptKey = keyOf(A);
  check("P2-5 开 9 个会话：实例数收敛到上限 8（turn DOM 8 个）", (await turnNodeCount()) === 8, `turnNodes=${await turnNodeCount()}`);
  check("P2-5 LRU 淘汰 TALL：instanceUi 条目已清理", (await instanceUiOf(evictedKey)) === null);
  check("P2-5 其余实例的 instanceUi 保留（A）", (await instanceUiOf(keptKey)) !== null);
  check("P2-5 第 9 开落定后路由在最新打开的实例（未受淘汰干扰）", (await currentHash()).includes(sids[8]), await currentHash());

  // ---------- P2-6 × 关闭：被关实例的 instanceUi 清理（D1 导航） ----------
  // 先回到 A（重新 touch 到表尾并让其成为当前路由），再 × 关它：
  // 期望导航到最近使用的剩余实例（L09 = sids[8]），且 A 的 instanceUi 被清理
  await openSession(A);
  await page.waitForTimeout(500);
  const closeBySid = async (sid) => {
    const marker = markers[sids.indexOf(sid)];
    await page.getByText(marker.slice(0, 12), { exact: false }).first().hover();
    await page.getByRole("button", { name: new RegExp(`^Close ${marker.slice(0, 20)}`) }).click();
    await page.waitForTimeout(600);
  };
  await closeBySid(A); // 关当前 A → 最近使用的剩余实例（L09）
  check("P2-6 × 关闭 A：instanceUi 条目已清理", (await instanceUiOf(keptKey)) === null);
  check("P2-6 × 关闭当前 A：导航到最近使用的剩余实例（D1）", (await currentHash()).includes(sids[8]), await currentHash());

  // ---------- P2-7 老用户升级：旧 conductor.panels 读取兼容 ----------
  // 模拟右栏折叠按服务器记忆时代写入的旧数据：重启后新实例的折叠初值取它
  await page.evaluate(() => {
    localStorage.setItem(
      "conductor.panels",
      JSON.stringify({
        version: 1,
        items: [{ serverId: "srv_local", sidebarCollapsed: false, inspectorCollapsed: true, terminalOpen: false }],
      }),
    );
  });
  await page.reload();
  await page.locator('textarea[aria-label="Message"]:visible').waitFor();
  await page.waitForFunction(() => {
    const el = [...document.querySelectorAll("*")].find(
      (d) => d.className.includes && d.className.includes("groupMeta") && d.offsetHeight > 0,
    );
    return el && !el.textContent.includes("offline");
  });
  await openSession(X);
  await page.waitForTimeout(1200);
  check("P2-7 旧数据兼容：新实例 X 折叠初值 = 服务器持久化偏好（收起）", await panelCollapsed());
  await page.screenshot({ path: `${OUT}/p2-w7-legacy-collapsed.png` });
  await page.getByRole("button", { name: "Expand panel" }).click();
  await page.waitForTimeout(300);
  check("P2-7 X 展开只写实例值（instanceUi collapsed=false）", (await instanceUiOf(keyOf(X)))?.inspectorCollapsed === false && !(await panelCollapsed()));
  await openSession(Y);
  await page.waitForTimeout(1000);
  check("P2-7 新实例 Y 不受影响：仍取旧偏好（收起）", await panelCollapsed());
  // 任意折叠动作触发整表写回：右栏旧字段随修订口径透传保留（方案 §4.6 修订
  // 说明 2026-10-30，阶段 2 审阅 P3），终端旧字段不再写回
  await page.getByRole("button", { name: "Collapse sidebar" }).click();
  await page.waitForTimeout(300);
  const written = await page.evaluate(() => JSON.parse(localStorage.getItem("conductor.panels")));
  const row = written?.items?.find((item) => item.serverId === "srv_local");
  check(
    "P2-7 整表写回透传保留 inspectorCollapsed（修订口径）、丢弃 terminalOpen",
    row !== undefined && row.inspectorCollapsed === true && row.sidebarCollapsed === true && !("terminalOpen" in row),
    JSON.stringify(row),
  );

  await browser.close();

  const failed = results.filter((r) => r.startsWith("FAIL")).length;
  fs.writeFileSync(path.join(OUT, "walkthrough-results.txt"), `${results.join("\n")}\n\n走查断言：${results.length - failed}/${results.length} 通过\n`);
  console.log(`\n走查断言：${results.length - failed}/${results.length} 通过`);

  // 清理 podium（进程组 SIGKILL 后 socket 可能触发 undici 的 setTypeOfService
  // EINVAL 异步异常——只吞这个已知的收尾竞态，其余照常抛出）
  process.on("uncaughtException", (err) => {
    if (err && err.code === "EINVAL") return;
    throw err;
  });
  try {
    await stopPodium();
  } catch {
    /* 端口已释放即可 */
  }
  process.exit(failed > 0 ? 1 : 0);
}

main().catch((err) => {
  console.error(err);
  if (podiumProc) {
    try {
      process.kill(-podiumProc.pid, "SIGKILL");
    } catch {
      /* 已退出 */
    }
  }
  process.exit(1);
});
