"""各 agent 的兼容补丁（compat patches）。

每个补丁针对一个 agent 的 ACP 实现差异做输入输出改写：
按 agentInfo 匹配，翻译私有 _meta（subagent 等）、无 messageId 的交错输出、
工具命名差异等。原则：只翻译、不发明。首个补丁 opencode 在 P3 阶段落地。
"""
