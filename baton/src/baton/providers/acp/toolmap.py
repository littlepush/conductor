"""工具行为归一化：通用映射表 + 参数嗅探（action / targets）。

映射优先级：provider 补丁显式映射 > 内置通用映射表 > ACP kind 粗映射 > other 兜底。
判定不了就标 other 并保留 name / raw，绝不瞎猜、绝不因映射失败丢事件。
（后续阶段实现，当前为 P0 骨架占位。）
"""
