# 多实例阶段 4 走查与内存实测（组合场景收官）

日期：2026-10-30 ｜ 分支：`feat/multi-instance-p4` ｜ 方案：`.opencode/plans/req-musical-session-multi-instance-design.md` §七阶段 4 + §八阶段 4 验证（合并场景：8 实例 + 3 终端 + 抽屉 + 断网恢复）

阶段 1–3 的逐项断言已各自收官（`multi-instance-p1/p2/p3/`），本阶段把**全部机制叠加到同一现场**做组合验证，并按 §4.9 / §11 验收第 11 项做内存实测核对。无任何行为代码改动。

## 覆盖范围

| 断言组 | 内容 | 对应方案条目 |
| --- | --- | --- |
| P4-1 | 8 个实例跨 4 台服务器全部挂载；逐实例设置界面状态（a1 草稿 / a2 右栏 FILES 页签 / b1 右栏折叠 / c2 草稿），正逆两轮互切：状态零串扰、全程无全量 turns 重拉（`turns+0`） | 验收 1（切换零损失）× 上限组合 |
| P4-2 | 第 9 个实例打开：最久未看的 a1 被淘汰（实例数收敛 8）、**淘汰的草稿保留**、其余实例状态不受影响 | 验收 2（实例上限与淘汰） |
| P4-3 | 终端保活 × 实例切换：A/B/C 三终端各起标记进程 → 逛到 D 触发上限淘汰最久未用的 B（终端体卸载、PTY `ps` 复核回收、A/C 存活）→ 保活表内来回切实例 PTY 全部不断、表维持 3 条不新建 | 验收 7（终端保活）× 实例切换组合 |
| P4-4 | 抽屉归属与联动（§4.8）：注入 read_file tool_call 走**真实文件链接点击**开抽屉（真实 fs 取数）→ 切 7 次实例抽屉全不动 → LRU 淘汰归属实例 a2 抽屉关闭 → 服务器删除（DEV 句柄 removeServer，p1 W5 / p3 P3-6 同先例）b1 场抽屉关闭 + 导航离开 | 验收 3 / 5（× 关闭语义、服务器删除）的抽屉面 |
| P4-5 | 断网恢复组合：终端面板开着 + 6 实例同现场杀 D 的 podium → d1 时间线数据保留（退订不清数据，G11；对照组 c1 不受影响、A 终端 PTY 存活、6 实例容器全挂载）→ 重启自动重订阅、消息文本无重复拼接（块级去重）、时间线 DOM 复原 | 验收 6（服务器闪断）× 终端 / 实例组合 |
| P4-6 | 断网前全程控制台零异常噪音（含 display:none 期间的 ResizeObserver / fit） | 阶段 3 走查 5 复跑 |

口径说明（走查实测澄清，两处都是预期形态不是缺陷）：

- **离线实例的时间线 DOM 让位给 OfflineNotice**（`SessionConsolePage` 的 `showTimeline = serverOnline` 口径）：数据保留在时间线 store（断言 turns=1），实例容器保持挂载，恢复在线后 DOM 重新投影、turn 节点复原。走查按「容器挂载数 + store 数据保留 + 恢复后 DOM 复原」三件套断言。
- **抽屉是全屏 scrim 模态**：打开时侧栏 × 指针不可达，「× 关闭 + 抽屉开着」真实浏览器走不到；× 路径的归属清理由 `closeInstance.test.ts` 单测覆盖，走查用 LRU 淘汰与服务器删除两条可达路径验证同一规则。

## 内存实测（memory-results.txt）

CDP `HeapProfiler.collectGarbage` 强制 GC 后 `Performance.getMetrics` 的 `JSHeapUsedSize`，3 次取中位数：

| 档位 | 堆已用 | 相对上一档 |
| --- | --- | --- |
| 空白页（0 实例） | 10.6 MB | — |
| 1 实例 | 11.9 MB | +1.3 MB |
| 8 实例（上限） | 13.9 MB | +2.0 MB |
| 8 实例 + 3 终端（双上限） | **16.9 MB** | +3.0 MB |

通过线（方案 §11 验收第 11 项）：8 实例 + 3 终端 ≤ 150 MB —— **PASS（16.9 MB，余量近 9 倍）**。

注意：实测会话为单 turn 轻量场（baton 快速失败），单实例增量 ~0.3 MB 低于方案 §4.9 的 1–3 MB/实例口径——后者按真实内容会话（几百 turn）估计，本实测核对的是「上界远低于门槛」这一结论，门槛余量对内容量级不敏感。

## 环境

- 真实 podium × 4（0.1.0，`uv run podium serve --port 4099/4098/4097/4095`，临时 home 在根仓库 `$HOME/.agents/tmp/podium-p4-home-{a,b,c,d}`；4096 被本机 opencode 占用故跳过）+ vite dev（5199，/api /ws 代理到 4099 的 LOCAL）。B/C/D 带 `--cors-origin http://127.0.0.1:5199`。
- 每台 podium 造 2–3 个会话（`POST /api/sessions`，provider opencode、workdir = 仓库根）：首 turn 起 baton 快速失败——会话落库即可；9 个会话摊在 4 台服务器（3/2/2/1），外加 x1 作 LRU 淘汰驱动。B/C/D 经 DEV 控制台句柄 `__conductor.stores.servers.addServer` 登记。
- PTY 存活断言用 `echo $$` 拿 shell pid、走查脚本本机 `ps -p <pid>` 复核（挂断后查不到）；抽屉场景用 DEV 句柄往时间线注 `tool_call` 事件（targets 指向仓库根 README.md，会话 workdir 即仓库根）渲染出真实文件链接点击进抽屉。
- 保活表 / 时间线数据断言经 DEV 控制台句柄 `__conductor.stores.terminalSessions` / `.timeline`；健康探活按 U9 惯例 `__conductor.queryClient.invalidateQueries` 失效。

## 复跑

```bash
npm run dev -- --port 5199   # 一个终端
node visual/calibration/multi-instance-p4/walkthrough.cjs   # 另一个终端（自举四台 podium）
node visual/calibration/multi-instance-p4/memory.cjs        # 内存实测（同样自举，需与走查错开跑）
```

产物：`walkthrough-results.txt` + `p4-w*.png` 截图 + `memory-results.txt`。

## 结果

见 `walkthrough-results.txt`：**47/47 条断言通过**（2026-10-30，Chromium，真实 podium × 4 + 真实 PTY 子进程复核）；内存实测 **PASS（16.9 MB ≤ 150 MB）**（`memory-results.txt`）。
