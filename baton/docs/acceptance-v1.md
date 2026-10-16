# baton v1 验收对账（P6）

| 项目 | 内容 |
| --- | --- |
| 验收依据 | 《baton 框架设计》v4.5 §9 最终验收清单 |
| 验收日期 | 2026-10-15 |
| 代码锚点 | P0-P5 交付链（55e81b3 → 23e70b0）+ P6 本提交 |
| 环境 | macOS / opencode v2.0.18 / Python 3.14 / uv workspace |

## 逐项对账

| # | 验收项（§9 原文摘录） | 结果 | 证据 |
| --- | --- | --- | --- |
| 1 | `baton providers list` 展示 catalog 与安装状态；未安装项 `run` 报错退出（码 2） | ✅ | `test_cli.py::test_providers_list`、`test_catalog.py`、`test_exec_mode.py::test_invalid_entry_fields_rejected`（自检退出码 2）；真机 `providers list` 输出见下 |
| 2 | probe 真实对话一轮（binding 行 + turn_started/finished）；同 --session 第二次恢复且 agent session id 相同；换 --session / --fresh 回到 new | ✅ | P3/P6 真机执行（本文「真机记录」）；断言测试 `test_app_probe.py`（first new → second resume → fresh 重置） |
| 3 | `baton run` 全链路：new+写回 / 命中恢复 / 换 provider miss→new / 切回接续 | ✅ | `test_run_e2e.py::test_binding_exchange_full_matrix`（mock 四用例全过） |
| 4 | 附件链路：prompt 拼附件本地地址，agent 按路径读到文件 | ✅（resource_link 块形态待真机补验） | 真机 probe（P3/P6 多次）：prompt 拼路径文本 → read_file → agent 复述文件内容；resource_link 块在 run 链路原样透传（协议 §3 约束 + exec `_prompt_text` 取 uri）；resource_link 真机补验随 server 联调 |
| 5 | §2.7 归一化保证有自动化测试；恶意样本不崩溃 | ✅ | `test_normalizer.py`（golden + 显式断言，含 messageId 合成 / block_index / tool 生命周期 / open_tool_calls / end_turn 切换）、`test_acp_session.py::test_malicious_stream_does_not_crash`、`test_exec_mode.py::test_jsonl_malformed_lines_skipped` |
| 6 | mock server 联调：attach / prompt / 事件 / 断线重连整体重发 / event_id 去重全覆盖 | ✅ | `test_run_e2e.py`（全链路 + `test_disconnect_reconnect_resend_dedup`：重发发生、落库无重复）、`test_upstream_ws.py` |
| 7 | 真实 server 联调（web ui → 流式 → 落库） | ⏸ 挂待办 | server 最小 API 未实现；按验收规则「mock 先行、真机补验」，mock 已全覆盖；server 就绪后补验（last-status 待办） |
| 8 | opencode 补丁：action+targets 统一 / subagent 归属 / background 不混流 + open_tool_calls / 无授权请求 / 实测记录 | ✅ | `test_opencode_patch.py`（实测样本比对 + 全链路）；真机实测：sed 区分、targets 绝对路径、8 条子代理 chunk 归属、bg=true、全程无 request_permission；记录见 `providers.md` |
| 9 | exec 模式框架验证（样例 CLI 即可） | ✅ | `test_exec_mode.py`（echo 型样例 CLI + 真实 CLI cat；超时 / 非零 / cancel 映射；jsonl toolmap 同源） |
| 10 | 四类故障演练 + 父死检测 | ✅ | `test_hardening.py`：① agent 崩溃（error+finished，码 4）② baton 被杀 → 对账 → 新 turn resume 接续 ③ 断线重连重发去重无重复落库 ④ 暂存超限放弃（buffer_overflow + 码 4）；父死：进程级演练（杀中间父 → baton 随即退出无孤儿）+ 同步 kill_child 断言 |
| 11 | 边界复核：配置无凭证 / 命令通道无可执行内容 / 日志无未脱敏信息 | ✅ | catalog 为代码内置静态条目（frozen，无凭证）；命令通道只接受 catalog 命令 + id 类参数，prompt 走 WS 命令且块类型白名单校验；日志为轮转文件（本地路径 + 状态行，无敏感信息）；doctor 输出仅本地路径 |
| 12 | ruff / pytest 全绿；第 7 章文档随代码同分支提交 | ✅ | 133 测试全过（P5 审阅修复后即 133，P6 重跑确认）；ruff check / format 全绿；本文与 architecture / report-protocol-v1 / providers 同分支提交 |

## 真机记录（打包二进制 dist/baton，v1.0.0）

```
$ ./dist/baton --version
baton 1.0.0

$ ./dist/baton providers list
NAME      MODE  COMMAND     INSTALLED
opencode  acp   opencode    /opt/homebrew/bin/opencode

$ ./dist/baton probe --provider opencode --session cs_p6_bin --workdir …/p3work \
    --prompt "读取 note.txt 并复述第一行内容" --fresh
[会话] cs_p6_bin：查无 binding → new（agent session: ses_ec34694e…）
[turn] 开始（保真度 full，能力：loadSession, embeddedContext, image）
[tool_call] read（action=read_file → …/p3work/note.txt）…… 完成
[assistant] note.txt 的第一行内容是：
[turn] 结束 stop_reason=end_turn 用时 4.7s

$ ./dist/baton probe … --session cs_p6_bin --prompt "我上一条消息让你读什么文件？"
[会话] cs_p6_bin：debug 缓存命中 → load（吞 replay）（agent session: 同上，与上轮相同）
（agent 正确复述：note.txt —— 上下文接续实证）

$ ./dist/baton probe … --session cs_p6_bin --fresh
[会话] cs_p6_bin：查无 binding → new（agent session: 新 id）
```

恢复方式说明：opencode 本次广播 loadSession only → 按 §2.3 择优走 load（吞 replay），
agent session id 一致即多 turn 复用达标（resume / load 均算，见验收项 2 括号）。

## 待办（不阻塞 v1 验收）

- 真实 server 最小 API 联调补验（server 侧就绪后）：web ui 发消息 → 实时流式 →
  聚合落库；附件 resource_link 块的真机往返。
- exec 首批目标 agent 按需启用（catalog 加 `mode=exec` 条目）。
