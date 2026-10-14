"""probe 模式的本地 debug 缓存。

位置：~/.conductor/baton/debug/<session>.json，内容为 provider → agent_session_id 的映射。
probe 启动时读缓存：命中则 resume / load，未命中则 new 并写回——与正式模式的
binding 交换逻辑同构，只是存储位置从 server 换成本地文件。格式私有、可随时删除。
（后续阶段实现，当前为 P0 骨架占位。）
"""
