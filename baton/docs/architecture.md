# baton 架构

> 状态：**占位框架**。本文是《baton 框架设计》第 2～4 章的落地版，内容将在后续阶段补全；
> 实施中与设计文档的偏差必须回写到本文。

## 定位

（待补）baton 是 conductor 的 agent wrapper：对接各种 agent，把有差异的输入输出归一化后上报给本地 server。核心模型：turn 是服务端对象、每 turn 一个 baton 进程、baton 零存储、上下文连续性靠 binding 与 session id 交互维持。

## 模块划分

（待补）目录骨架已落地，各模块职责见源码文件顶部的 docstring：

- `catalog`：准入闸门（内置 catalog + 安装校验）；
- `app`：启动序列编排（自检 → attach → binding 交换 → open_session → prompt → 退出）；
- `upstream/*`：只管与 server 的通信（ws / http / buffer）；
- `providers/acp`：`transport + rpc` 是纯协议层，`normalizer + patches` 是归一化层；
- `events`：事件模型唯一权威定义。

## 核心流程

（待补）turn 全生命周期主链路、断线重连、取消 / 崩溃 / 恢复。
