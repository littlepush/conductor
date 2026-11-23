# Conductor Stand 菜单定稿设计图

这个目录存放 stand（macOS 菜单栏应用，Conductor.app）菜单部分的定稿设计图。
设计源文件在 Penpot：自建实例 `https://penpot.impush.cc`，团队 **PushLab**，文件
**Conductor — iPhone**，页面 **07 · Stand menu**。改动设计时先在 Penpot 改画板，
再导出图片替换本目录同名文件，不要直接改图片。

导出方式与其他目录一致：定稿 SVG 在 Chromium 里按 1 倍栅格化（画板尺寸即图片
尺寸）。ST1 本轮 SVG 为 penpot.impush.cc 服务端故障期间按下方五态口径直接产出
（画板未能同步落库，恢复后按同一 SVG 重建画板即可 1:1 对齐，见下方导出图说明）。

## 目录内容

| 路径 | 内容 |
| --- | --- |
| `screens/` | stand 菜单定稿图 |

## 画板登记（work item 288）

| 画板 | Penpot ID | 导出图 |
| --- | --- | --- |
| ST1 / Stand menu states | `370e516b-7936-80c2-8008-fc7bacc34356` | [ST1-stand-menu-states.png](screens/ST1-stand-menu-states.png) |

ST1 一张画板并排画出菜单的五种 Conductor 账号状态，菜单其余条目不变。菜单整体
保持 macOS 原生 `.menu` 形态（行高、字体、高亮交给系统渲染；画板里用 Inter 近似
系统字体，浅色系统外观），既有八项固定结构不变：头行（Conductor 版本）、podium
状态行、Turns / Tokens in 7 days 两行统计、Open Web Console、Operator 子菜单、
Settings…、Quit Conductor。

新增的 Conductor 分组插在统计行之后、Open Web Console 之前，五态：

| 状态 | 账号状态行（禁用态灰字） | 可点条目 |
| --- | --- | --- |
| 1 · 远程关闭，未登录（默认） | `Conductor: Not signed in` | `Sign in…`（打开浏览器进行设备授权）、`Enable Remote Access`（无勾选） |
| 2 · 远程关闭，已登录 | `Conductor: Signed in` | `Sign out`、`Enable Remote Access`（无勾选） |
| 3 · 远程开启，未登录 | `Conductor: Sign-in required` | `Sign in…`、`Enable Remote Access`（带勾选） |
| 4 · 远程开启，已连接 | `Conductor: Connected` | `Sign out`、`Enable Remote Access`（带勾选） |
| 5 · 远程开启，连接断开 | `Conductor: Disconnected` | `Sign out`、`Enable Remote Access`（带勾选） |

账号状态行与本机接口 `GET /api/conductor/account` 的 `connection_status` 一一对应：
`disabled` 且无账号 = Not signed in；`disabled` 且有账号 = Signed in；
`login_required` = Sign-in required；`connected` = Connected；`disconnected` =
Disconnected。设计文档 §8 的三态枚举（Not signed in / Connected / Disconnected）
按此扩展为五态。

状态 2 是登录后的正常状态：登录成功不自动启用远程连接（设计方案 §8）。状态 3
是「已打开远程开关、但还没有完成账号授权」的过渡态：账号行提示需要登录，可点
条目只剩 `Sign in…` 与开关本身。

**导出图说明**：本节五态定稿已按设计定义生成 [ST1-stand-menu-states.png](screens/ST1-stand-menu-states.png)
（1940×400，五个菜单并排）。Penpot 画板（Conductor — iPhone 文件，07 · Stand menu 页）当前
仍为三态旧版，五态同步因 penpot.impush.cc 服务端故障（`get-profile` 接口 500、登录页无法加载，
MCP 配对无法建立）暂未落库；服务恢复后按导出图 1:1 重建画板即可。

行为口径（与设计文档 §6 / §8 一致）：

- 启用远程连接是独立开关，默认关闭；登录成功不自动启用远程连接。
- `Sign in…` 打开 conductor 网站的设备授权页 `/activate?code=...`（菜单 URL 只带
  `user_code`，画板见 designs/web 的 S4.4）；podium 在本机轮询授权结果，stand 经
  本机接口展示状态。
- `Sign out` 经 conductor 确认后删除本机设备与服务记录并断开出站连接；
  conductor 不可达时报错并保留授权，可重试。
- 无 stand 的平台由 podium CLI 的 `podium account login/status/logout` 提供同一流程。

菜单里不出现账号邮箱（悬停状态行可见详情的口径与既有状态行一致）；实时连接细节
不在菜单展开，走系统通知。
