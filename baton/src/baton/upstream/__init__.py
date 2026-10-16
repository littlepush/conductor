"""baton 与 server 之间的上行通信（upstream）子包。

包含三条通道：WebSocket（attach / 命令 / 事件）、HTTP（binding 读写）、
断线期间的事件内存暂存。
"""
