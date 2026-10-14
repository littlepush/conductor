"""HTTP 通道：binding 查询与写回。

- 查询：GET …/sessions/{session_id}/providers/{provider}/binding → 200 带 agent_session_id 或 404；
- 写回：PUT 同路径，body 为 agent_session_id；失败按短退避重试（默认 3 次），
  仍失败则继续本 turn 并上报 error（code=binding_write_failed）。
（后续阶段实现，当前为 P0 骨架占位。）
"""
