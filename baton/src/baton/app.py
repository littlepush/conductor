"""启动序列编排。

负责把一个 turn 从头到尾串起来：
自检 → attach → binding 交换 → open_session → 等待 prompt → 执行 turn → 优雅退出。
（后续阶段实现，当前为 P0 骨架占位。）
"""
