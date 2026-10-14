"""ACP 会话操作：resume / load（吞 replay）/ new / prompt / cancel。

- resume：不 replay 历史，首选；
- load：会 replay 历史，replay 流就地吞掉不重报；
- new：全新会话，成功后由启动序列把 agent session id 写回 server binding。
（后续阶段实现，当前为 P0 骨架占位。）
"""
