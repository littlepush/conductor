"""exec 模式子包：无 ACP 的兜底 provider。

每 turn 一次子进程执行（runner.py），输出按 plain / jsonl 解析（parsers.py），
保真度固定为 degraded。
"""
