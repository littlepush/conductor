"""WebSocket 通道：attach / 命令分发 / 事件发送 / 断线重连。

- attach 帧声明本进程归属的 chat session 与 provider（重连携带同一 baton_instance）；
- 断线后指数退避重连（1s 起、倍增、上限 60s、加抖动）；
- 单条连接天然保序，事件单出口顺序发送。
（后续阶段实现，当前为 P0 骨架占位。）
"""
