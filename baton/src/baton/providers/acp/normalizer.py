"""归一化核心：sessionUpdate → 统一事件。

负责 messageId 合成（同 (role, subagent) 连续 chunk 共用）、block_index 编号、
tool_call 补丁式字段合并、subagent 标识翻译。
（后续阶段实现，当前为 P0 骨架占位。）
"""
