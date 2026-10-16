"""podium —— conductor 的本地服务端（讲台）。

对下按冻结协议（baton/docs/report-protocol-v1.md）托管 baton 子进程
（每个 turn 一个进程），对上向 web ui / 移动端 / 编排层提供
HTTP + WebSocket 接口（会话管理 / 任务发布 / 实时订阅 / 历史查询）。
"""

__version__ = "0.1.0"
