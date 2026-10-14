"""exec 模式执行器：子进程 + 超时 + 退出码映射。

退出码映射：0 → end_turn；超时被杀 → cancelled；非 0 → error。
命令必须来自内置 catalog，安全红线与 ACP 模式一致。
（后续阶段实现，当前为 P0 骨架占位。）
"""
