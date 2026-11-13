# 多实例阶段 2 走查（实例级界面状态 instanceUi）

日期：2026-10-30 ｜ 分支：`feat/multi-instance-p2` ｜ 方案：`.opencode/plans/req-musical-session-multi-instance-design.md` §七阶段 2 + §八阶段 2 验证

## 覆盖范围

方案 §八阶段 2 浏览器走查断言逐项对应（单测覆盖见 `src/stores/instanceUi.test.ts`、`src/stores/panels.test.ts`）：

| 断言 | 方案条目 |
| --- | --- |
| P2-1 高会话滚动到中部 → 切 B → 切回 A：滚动位置精确一致（开发者工具读 scrollTop 对比，400→400）；滚动值节流写入 instanceUi | 阶段 2 走查 1（G1 归位：显式保存/恢复，不依赖浏览器行为） |
| P2-2 右栏内容滚动（TURN 页签）与 FILES 页签：切走再切回页签与滚动均还原，且互不串实例 | 阶段 2 走查 2（右栏三态实例级） |
| P2-3 右栏折叠：A 收起 → B 展开 → 回 A 仍收起；展开写回实例值 | 阶段 2 走查 3（折叠实例级，D3） |
| P2-4 输入框有文字且光标在中段 → 切 B 输入 → 切回 A：文字、光标位置、焦点俱在 | 阶段 2 走查 4（G13 焦点恢复） |
| P2-5 开 9 个会话：LRU 淘汰最久未看实例，其 instanceUi 条目清理，其余实例保留 | 阶段 2 验证「淘汰清理」+ 阶段 1 走查 4 合并 |
| P2-6 × 关闭当前实例：被关实例的 instanceUi 清理，导航到最近使用的剩余实例（D1） | 阶段 2 验证「× 关闭清理」 |
| P2-7 老用户升级：localStorage 旧 conductor.panels（含 inspectorCollapsed）读取兼容——新实例折叠初值 = 服务器持久化偏好；实例内切换只写 instanceUi，整表写回按 §4.6 修订口径（2026-10-30 阶段 2 审阅 P3）透传保留右栏旧字段、丢弃 terminalOpen | 阶段 2 走查 6 + 单测「旧数据兼容」 |

## 环境

- 真实 podium（0.1.0，`uv run podium serve --port 4099`，临时 home 在根仓库 `$HOME/.agents/tmp/podium-p2-home`）+ vite dev（5199，/api /ws 代理到 podium）。
- 造 12 个会话（`POST /api/sessions`，provider opencode、workdir = 仓库根）：首 turn 起 baton 快速失败——会话 / turn / user 消息正常写入数据库，走查只依赖时间线帧。TALL 共 30 个 turn（右栏手风琴与时间线都滚得动）；s4–s9 凑满 LRU 9 开；X / Y 用于旧数据折叠初值断言。
- 焦点断言经 DEV 控制台句柄 `__conductor.stores.instanceUi` 读 instanceUi 分键值。

## 复跑

```bash
npm run dev -- --port 5199   # 一个终端
node visual/calibration/multi-instance-p2/walkthrough.cjs   # 另一个终端（自举 podium）
```

产物：`walkthrough-results.txt` + `p2-w*.png` 截图。

## 结果

见 `walkthrough-results.txt`：**26/26 条断言通过**（2026-10-30，Chromium）。
