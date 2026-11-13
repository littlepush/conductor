# 多实例阶段 3 走查（终端按服务器保活 terminalSessions）

日期：2026-10-30 ｜ 分支：`feat/multi-instance-p3` ｜ 方案：`.opencode/plans/req-musical-session-multi-instance-design.md` §七阶段 3 + §八阶段 3 验证

## 覆盖范围

方案 §八阶段 3 浏览器走查断言逐项对应（单测覆盖见 `src/stores/terminalSessions.test.ts`、`src/features/terminal-dock/TerminalDock.test.tsx`、`src/stores/panels.test.ts`、`src/features/console/closeInstance.test.ts`）：

| 断言 | 方案条目 |
| --- | --- |
| P3-1 面板开着在 LOCAL 终端起标记进程（`echo P3AMARKER_$$`）→ 切到 B 的会话（新终端体、面板头跟随）→ 切回 LOCAL：回滚保留、shell pid 不变（PTY 未断）；A 的终端体保持挂载隐藏（display:none） | 阶段 3 走查 1（G5：跨服务器切换 PTY 保活） |
| P3-2 依次看 C、D（第四台）：最久未用的 B 被挂断——保活表收敛到上限 3、B 终端体卸载、`ps` 查不到 B 的 PTY 子进程；A/C/D 的进程都活着 | 阶段 3 走查 2（上限 3 淘汰，服务器上子进程消失） |
| P3-3 收起面板：open=false、保活表清空、A/C/D 子进程全部消失；重开只对当前服务器（D）新建终端且是新 PTY（pid 变化） | 阶段 3 走查 3（收起 = 挂断全终端） |
| P3-4 刷新页面：面板默认收起（不在 DOM）、开合状态复位；`conductor.panels` 不再携带 `terminalOpen` | 阶段 3 走查 4（开合不持久化，terminalOpen 废弃） |
| P3-5 隐藏-显示一轮后终端重绘正确（可见 pane 的 xterm-screen 有实际尺寸，fit 生效）；全程控制台无异常噪音（display:none 期间 ResizeObserver / fit 不炸控制台） | 阶段 3 走查 5 + §4.7「隐藏期间的输出写入」审阅提示 |
| P3-6 删除服务器（D）：保活表移除其终端、终端体卸载、PTY 子进程被回收；当前服务器回退后其终端补上 | 阶段 3 WBS「服务器删除挂断终端」 |
| P3-7 无参直达 `#/session/cs_x`：URL 被 replace 规范化补写 `?server=`；终端 SERVER chip 显式切服务器（D2 不动路由）后 URL 参数不被带偏、右栏窄轨统计不漂移（键仍命中该会话） | 阶段 2 审阅 P2 修复（并入本分支） |

## 环境

- 真实 podium × 4（0.1.0，`uv run podium serve --port 4099/4098/4097/4095`，临时 home 在根仓库 `$HOME/.agents/tmp/podium-p3-home-{a,b,c,d}`；4096 被本机 opencode 占用故跳过）+ vite dev（5199，/api /ws 代理到 4099 的 LOCAL）。B/C/D 带 `--cors-origin http://127.0.0.1:5199`（浏览器直连的跨源服务器，不带的话健康探活的 CORS 报错会污染控制台噪音断言）。
- 每台 podium 造 1 个会话（`POST /api/sessions`，provider opencode、workdir = 仓库根）：首 turn 起 baton 快速失败——会话落库即可，走查只依赖路由 touch + activeServer 跟随 + 终端通道；B/C/D 经 DEV 控制台句柄 `__conductor.stores.servers.addServer` 登记（指向 127.0.0.1 另外三个端口）。
- PTY 存活断言用 `echo $$` 拿 shell pid、走查脚本本机 `ps -p <pid>` 复核子进程回收（挂断后 ps 查不到）。
- 保活表 / 开合状态断言经 DEV 控制台句柄 `__conductor.stores.terminalSessions`。

## 复跑

```bash
npm run dev -- --port 5199   # 一个终端
node visual/calibration/multi-instance-p3/walkthrough.cjs   # 另一个终端（自举四台 podium）
```

产物：`walkthrough-results.txt` + `p3-w*.png` 截图。

## 结果

见 `walkthrough-results.txt`：**29/29 条断言通过**（2026-10-30，Chromium，真实 podium × 4 + 真实 PTY 子进程复核）。
