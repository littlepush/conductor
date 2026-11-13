# 多实例阶段 1 走查（实例注册表与生命周期）

日期：2026-10-29 ｜ 分支：`feat/multi-instance-p1` ｜ 方案：`.opencode/plans/req-musical-session-multi-instance-design.md` §七阶段 1 + §八阶段 1 验证

## 覆盖范围

方案 §八阶段 1 浏览器走查断言 + 审阅补充断言，逐项对应：

| 断言 | 方案条目 |
| --- | --- |
| W1 打开多个会话来回切换：无全量 turns 重拉；滚动位置 / 折叠 turn / 选中 turn / 输入草稿全部保留 | 阶段 1 走查 1（切换零损失，切离不清数据） |
| W2 × 关闭非当前（路由不动、草稿消失）/ 关当前切最近使用的剩余实例 / 全关回空白页 | 阶段 1 走查 2、3（D1 页签式语义） |
| W3 开 9 个会话：最久未看的实例被卸载（DOM 消失），重开全量重拉，其余不受影响 | 阶段 1 走查 4（LRU 上限 8） |
| W4 浏览器后退 / 前进等价于侧栏切换 | 阶段 1 走查 6 |
| W5 跨服务器切换 activeServer 跟随（D2）；删除服务器 → 实例消失、导航收敛 | 阶段 1 走查 5 + 决策 D2 |
| W6 离线打开（离线服务器的会话照常挂载、呈现离线态）；恢复在线自动重订阅补拉、消息文本无重复 | 审阅补充的离线打开规则 + 闪断行规则 + 块级去重 |
| W7 不存在的会话（无 server 参数）not-found 空呈现且 activeServer 不动；伪造 server 参数 → unknown server 提示 | 审阅补充断言（既有行为锁定防误伤） |

文件抽屉归属清理（方案走查 7）由 `closeInstance` 单测覆盖（`src/features/console/closeInstance.test.ts` 抽屉归属两态），走查不复刻。

## 环境

- 真实 podium（0.1.0，`uv run podium serve --port 4099`，临时 home 在 `$HOME/.agents/tmp/podium-p1-home`）+ vite dev（5199，/api /ws 代理到 podium）。
- 造 15 个会话（`POST /api/sessions`，provider opencode、workdir = 本仓库）：首 turn 起 baton 快速失败——会话 / turn / user 消息正常落库，走查只依赖时间线帧，不依赖 provider 真实可用。s14 追加第二个 turn（多 turn 才有 turn 组头）；s15 共 30 个 turn（折叠行堆出滚动条，滚动断言用）。
- 健康探活无自动轮询（`features/settings/hooks.ts`），离线 / 恢复后按 U9 走查惯例用 dev 控制台句柄 `__conductor.queryClient.invalidateQueries` 失效探活缓存。
- 重放口径：「无全量重拉」= `GET /api/sessions/{sid}/turns` 零新增（时间线整组拉取）；会话详情 GET 是 WS 帧节流失效驱动的例行刷新，不算整页重建。

## 复跑

```bash
npm run dev -- --port 5199   # 一个终端
node visual/calibration/multi-instance-p1/walkthrough.cjs   # 另一个终端（自举 podium）
```

产物：`walkthrough-results.txt` + `w*.png` 截图。

## 结果

见 `walkthrough-results.txt`：**31/31 条断言通过，1 条已知差距（KNOWN-GAP）**。

已知差距（不在本阶段修，方案已登记）：

- **W1 高会话滚动位置**：切去空白页再切回滚动保留（400→400）；会话↔会话切换滚动丢失（400→0）。`display:none` 滚动容器的保留行为 CSS 规范不保证，即方案 G1 已登记的差距；显式按实例保存 / 恢复归阶段 2（instanceUi store）。
- **W7 unknown server 提示容器**：提示渲染进 DOM 但容器带 `instanceHidden`（display:none）是基础版（Issue #24）既有形态，走查锁定「不误伤」（不进注册表、不切服务器）；视觉呈现列入存量问题上报。
