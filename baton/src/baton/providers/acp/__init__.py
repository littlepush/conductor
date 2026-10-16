"""ACP（Agent Client Protocol）模式的 provider 子包。

baton 是 ACP 的 Client 角色，agent 是子进程（stdio 换行分隔 JSON-RPC）：
- transport.py / rpc.py：纯协议层，不含归一化；
- handshake.py：initialize / 能力探测 / 兼容补丁匹配；
- session.py：resume / load（吞 replay）/ new / prompt / cancel；
- normalizer.py：sessionUpdate → 统一事件；
- toolmap.py：工具行为归一化（action / targets）；
- patches/：各 agent 的兼容补丁。
"""
