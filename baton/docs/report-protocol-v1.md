# baton 上报协议 v1

> 状态：**占位框架**。协议唯一权威规范将在后续阶段定稿；v1 阶段不考虑兼容性
> （`protocol` 恒为 1，字段随需增删）。

## 帧总览

（待补）一条 WebSocket 消息 = 一帧：attach（baton → server）/ command（server → baton）/ event（baton → server）。

## binding HTTP 契约

（待补）键 = `(chat_session_id, provider)`，值 = `provider_session_id`；baton 侧只有查询与写回两个语义。

## 事件

（待补）envelope 字段（event_id / ts / baton_instance / session_id / agent_session_id / provider / subagent / cmd_id / data）与全部事件类型。

## 命令

（待补）attach_ack / prompt / cancel_turn（respond_permission 暂缓保留）。

## 聚合规则

（待补）聚合在 server 端执行；baton 的 message 模式遵循同一份规范。

## event_id 去重与断线重发

（待补）重连后整体重发暂存事件，server 按 event_id 去重；重发先于新事件。

## 退出码

（待补）0 正常完成 / 2 启动自检失败 / 3 attach 被拒 / 4 turn 以 error 收尾 / 130 被信号终止。

## 版本规则

（待补）`protocol` 恒为 1；升级由用户明确通知后启用。
