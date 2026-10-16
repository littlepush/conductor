"""provider 子包：各类 agent 的接入实现。

- base.py：Provider / AgentSession 接口；
- registry.py：catalog 条目 → Provider 实例；
- acp/：走 ACP 协议的 provider（子进程 + stdio JSON-RPC）；
- exec_mode/：无 ACP 的兜底 provider（每 turn 一次子进程执行）。
"""
