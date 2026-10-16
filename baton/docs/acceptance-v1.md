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
| 4 | 附件链路：prompt 拼附件本地地址，agent 按路径读到文件 | ✅（resource_link 真机行为见验收项 7 记录） | 真机 probe（P3/P6 多次）：prompt 拼路径文本 → read_file → agent 复述文件内容；resource_link 块在 run 链路原样透传（协议 §3 约束 + exec `_prompt_text` 取 uri）；**S6 真机补验**：podium→baton 透传正确（turns.prompt_json 原样），opencode v2.0.18 ACP 侧忽略该块类型（详见项 7 记录）；既定方向：附件路径由 podium 拼接提示词带入（见待办） |
| 5 | §2.7 归一化保证有自动化测试；恶意样本不崩溃 | ✅ | `test_normalizer.py`（golden + 显式断言，含 messageId 合成 / block_index / tool 生命周期 / open_tool_calls / end_turn 切换）、`test_acp_session.py::test_malicious_stream_does_not_crash`、`test_exec_mode.py::test_jsonl_malformed_lines_skipped` |
| 6 | mock server 联调：attach / prompt / 事件 / 断线重连整体重发 / event_id 去重全覆盖 | ✅ | `test_run_e2e.py`（全链路 + `test_disconnect_reconnect_resend_dedup`：重发发生、落库无重复）、`test_upstream_ws.py` |
| 7 | 真实 server 联调（web ui → 流式 → 落库） | ✅（web ui 链路按 WBS 降级为 curl + wscat 等价验证） | S6 真机联调（2026-10-16，podium 0.1.0 二进制 `dist/podium` + 真机 opencode v2.0.18）：**发布 → 流式订阅 → 聚合落库 → 历史查询**全链路通过；证据摘录见下「真机记录（S6：podium 联调）」 |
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

- ~~真实 server 最小 API 联调补验~~（✅ 已随 podium S6 闭环，见验收项 7 与「真机记录（S6：podium 联调）」）。
- ~~resource_link 块的 opencode 侧支持~~（**已定性：不支持**。用户决策（2026-10-16）：podium 转发 prompt 给 baton 时，由 podium 主动把附件路径拼接进提示词带入，底层 agent 自己根据路径地址读取——不再依赖 resource_link 块的 agent 侧支持；podium/baton 现有的块透传链路保持不变）。
- exec 首批目标 agent 按需启用（catalog 加 `mode=exec` 条目）。

## 真机记录（S6：podium 联调，2026-10-16）

环境：`dist/podium` 二进制（PyInstaller，v0.1.0）+ 仓库 venv baton 1.0.0 + 真机 opencode v2.0.18。

```
$ ./dist/podium serve --host 127.0.0.1 --port 4099        # HOME 覆盖临时目录
podium v0.1.0 已启动
  监听地址：http://127.0.0.1:4099
  存储：…/s6-home/.conductor/podium/podium.db
  鉴权：无鉴权（未配置凭证，放行所有请求）
  baton：1.0.0

$ wscat 等价（websockets 客户端）连 /ws/client
[hello] 0.1.0 protocol=1 → subscribe → sub_ack(scope={session_id})

$ curl -X POST …/api/sessions -d '{"provider":"opencode","workdir":…,
    "prompt":[{"type":"resource_link","uri":"file://…/notes.txt","name":"notes.txt"},
              {"type":"text","text":"读取 resource_link 指向的 notes.txt，复述它的第一行"}]}'
202 {"session_id":"cs_01m52j5ps…","turn_id":"tn_01m52j5ps…","status":"pending"}

# 订阅端实时帧：turn(pending→running→completed)、event×28
#   （session_started / turn_started / message_chunk×13 / tool_call×12 / usage / turn_finished）、
#   message×4（user(回显前) 无、reasoning×3、assistant×1 —— 聚合闭合即推）

$ curl …/turns/…/messages
[podium/user]      '读取 resource_link 指向的 notes.txt，复述它的第一行'
[agent/reasoning]  'The user says "读取 resource_link 指向的 notes.txt…" — read the notes.txt poin…'
[agent/reasoning]  'No MCP resources. …' / '… I did NOT receive a re[source_link] …'
[agent/assistant]  完整回答（分片拼接）

$ sqlite3 turns.prompt_json → resource_link 块原样下发 ✓（透传正确的权威证据）
```

**真机发现（如实记录）**：`prompt_json` 证明 podium→baton 的 resource_link 块**原样下发**；但 opencode v2.0.18 的 ACP 实现忽略该块类型——agent 明确报告「未收到 resource_link 附件块」（MCP resources 列表为空），文件内容是 agent 按 text 指令自行 read 的（内容往返成功，但非经 resource_link 通道）。**用户决策（2026-10-16）：不支持依赖该块传递附件；既定方向为 podium 在转发 prompt 给 baton 时主动把附件路径拼接进提示词带入，底层 agent 自己根据路径地址读取**（podium/baton 现有块透传链路保持不变）。链路本体（发布 → 流式 → 聚合落库 → 历史查询）全部通过。
