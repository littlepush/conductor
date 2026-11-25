# Conductor 原生移动端设计图

`designs/mobile/` 下唯一有效的设计图位于
[`screens/campus/`](screens/campus/README.md)。该目录包含原生 iPhone 与 iPad
的页面、组件和交互状态，共 568 张 PNG；索引记录每张图的相对路径、尺寸和
Penpot 画板 ID。

原 `screens/` 直属 M 系列图片和 `native/` 直属 N 系列图片已经过期并删除，
不得用于实现或验收。移动 Web 仍保存 34 张历史裁剪图，其中只有 M2.14 和
M3.4 两个回归用例继续使用；这些裁剪图只用于检查已有 Web 页面没有发生意外
变化，不是当前原生客户端的设计依据。

## 原生 iPhone 客户端的定稿来源（c_major_ios）

原生 iPhone / iPad 客户端（`c_major/`，工程说明见
[`c_major/c_major_ios/README.md`](../../c_major/c_major_ios/README.md)）的唯一设计文档是
`$HOME/.agents/plans/conductor-native-ios-design.md`，唯一视觉来源是当前分支的
[Campus 索引与 PNG](screens/campus/README.md)。提交 `38a6ed84` 是这些 PNG 的
导入记录，只用于确认文件未被替换。旧 Glass 导出批次与已删除的 M、N 系列
都不用于原生客户端验收。移动 Web 的两个现有回归用例只读取仓库中保存的
历史裁剪图，不再从本目录生成图片。
原生 iPad 的工作区、输入与终端、设置和共用设计系统范围见
[`designs/web/README.md`](../web/README.md) 的「原生 iPad 客户端的定稿来源」。

Campus 索引中与 iPhone 直接相关的分组如下：

| 分组 | 数量 | 内容 |
| --- | ---: | --- |
| `iphone` | 123 | 402 × 874 的连接、会话、人工请求、队列、附件、文件、产物与终端 |
| `message-options` | 76 | 新建会话和会话内选项的共用控件、键盘与交互状态 |
| `in-app-browser` | 100 | 手机整页网页、多页、收起、登录、失败与恢复 |
| `design-system` | 86 | 品牌、控件、间距、键盘、焦点、动效和辅助功能 |

每张图必须用分组、PNG 相对路径、画板 ID 和逻辑尺寸一起定位。
组件示例在实际页面中验收，过程帧按各自操作分支验收，可独立导航的页面
必须从应用正常入口进入并返回。2026-11-25 已按索引建立 568 项逐项清单；
其中 `iphone` 有 2 项具备可直接定位的产品截图并通过，121 项待比较。逐项要求
与已有产品截图路径见设计文档第 6 节。

### 当前原生 iPhone 入口与应答范围

- 首次连接页同时提供手动直连和 **Sign in to Conductor**。账号登录、账号页、
  服务列表、空列表和令牌过期页都是当前功能，对应 Campus 索引的
  `iphone/03-iphone/conductor-sign-in-campus.png`、
  `iphone/03-iphone/conductor-sign-in-campus-night.png`、
  `iphone/03-iphone/conductor-account-campus-night.png`、
  `iphone/03-iphone/conductor-services-campus-night.png`、
  `iphone/03-iphone/conductor-services-empty-campus-night.png` 和
  `iphone/03-iphone/conductor-services-token-expired-campus-night.png`。
- 单题请求支持单选、声明判定和自由文本，可从会话标题下方的等待摘要进入。
  对应 `iphone/03-iphone/human-request-waiting.png`、
  `iphone/03-iphone/human-request-answer.png`、
  `iphone/03-iphone/submit-verdict.png` 以及同目录下名称以 `iphone-answer-` 开头的页面。
- 多题请求按原顺序逐题展示，单选题和多选题分别使用圆形标记与复选框，
  最后一题一次提交全部答案。对应
  `iphone/03-iphone/iphone-batch-request-waiting.png` 及同目录下名称以
  `iphone-batch-request-` 开头的页面。
- 会话中的 **Files** 打开会话文件汇总，再进入文件树或具体文件；工具记录中的
  文件直接打开该文件，有 unified diff 时允许切换 source 与 diff。对应
  `iphone/03-iphone/file-viewer-session-files.png`、
  `iphone/03-iphone/browse-files.png`、`iphone/03-iphone/file-viewer-core-py.png` 和其他
  名称以 `file-viewer-` 开头的页面。

## Conductor 账号与服务

账号与服务的六种页面状态全部使用 Campus 索引中的原图：

| 页面 | Penpot ID | Campus 原图 |
| --- | --- | --- |
| Conductor sign-in / Campus Night | `370e516b-7936-80c2-8008-fc7ac22ac8d3` | [`conductor-sign-in-campus-night.png`](screens/campus/iphone/03-iphone/conductor-sign-in-campus-night.png) |
| Conductor sign-in / Campus | `370e516b-7936-80c2-8008-fc7ac21537d4` | [`conductor-sign-in-campus.png`](screens/campus/iphone/03-iphone/conductor-sign-in-campus.png) |
| Conductor account / Campus Night | `370e516b-7936-80c2-8008-fc7ad0ac55c5` | [`conductor-account-campus-night.png`](screens/campus/iphone/03-iphone/conductor-account-campus-night.png) |
| Conductor services / Campus Night | `370e516b-7936-80c2-8008-fc7adfbbd337` | [`conductor-services-campus-night.png`](screens/campus/iphone/03-iphone/conductor-services-campus-night.png) |
| Conductor services / Empty / Campus Night | `370e516b-7936-80c2-8008-fc7aea195c2e` | [`conductor-services-empty-campus-night.png`](screens/campus/iphone/03-iphone/conductor-services-empty-campus-night.png) |
| Conductor services / Token expired / Campus Night | `370e516b-7936-80c2-8008-fc7af455e008` | [`conductor-services-token-expired-campus-night.png`](screens/campus/iphone/03-iphone/conductor-services-token-expired-campus-night.png) |

功能说明如下：

- **登录**：Email + Password 换取账号令牌（`POST /api/conductor/app-tokens`），
  令牌只存设备钥匙串；卡底链接指向 conductor 网站注册页（App 内不做注册）。
- **账号页**：登录后显示账号邮箱、令牌到期日（签发后 30 天）与服务数；Your
  services 行进服务列表；Sign out 调 `DELETE /api/conductor/app-tokens/current`
  撤销当前令牌，并移除本机保存的该账号远程服务记录；conductor 不可达时报错并
  保留令牌，可重试。podium 设备与其服务不受 iOS 退出影响；只有在 podium
  退出时才会删除设备与服务。
- **服务列表**：行 = 状态点（在线 good / 离线 soft）+ 服务名 + 最近连接时间 +
  行尾动作（已添加 = Added，未添加 = Add）。选中服务后以 `app_base_url` 作为既有
  服务地址接入，API 与 WebSocket 走 `/p/{service_id}` 前缀并用同一账号令牌。
- **空状态**：账号下没有服务时显示 logo、No services yet 与引导文。
- **令牌失效**：接口返回 401 时列表顶部出现 wait 色横幅「Your session
  expired. Sign in again.」，行内容置灰，主按钮变 Sign in again 回登录页；重新登录
  签发新令牌。

实现说明（2026-11-25）：登录页复用上一页已填写或账号已保存的服务地址，
Campus 图对应状态只显示 Email 与 Password。两个地址来源都为空时才显示
Server 输入，避免把账号密码发送到推测的地址。当前实现与验收只使用上表
Campus 原图，不使用 Web 的像素差异阈值。

## 使用规则

1. 原生页面只按 Campus 索引查找设计图，并同时记录分组、相对路径、尺寸和画板 ID。
2. 组件示例在实际页面中验收，过程帧按对应操作顺序验收，完整页面从正常入口进入并返回。
3. 新增或修改页面、控件时，先更新 Penpot 画板，再导出受影响的 Campus 原图并更新索引。
4. 移动 Web 的历史裁剪图不得用于原生客户端验收，也不得重新生成到已删除的旧路径。
