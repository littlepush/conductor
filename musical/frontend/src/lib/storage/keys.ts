// 浏览器本地存储键位（方案 §3.3-③，全部 conductor. 前缀）。
// conductor.skin / conductor.density 两个键在 stores/ui.ts 里已定义并使用，
// 这里集中声明其余键位，避免散落各处写错名字。

/** 服务器清单：{"version": 1, "items": ServerEntry[]} */
export const SERVERS_KEY = "conductor.servers";

/** 当前服务器 id：纯字符串（ServerEntry.id）。 */
export const ACTIVE_SERVER_KEY = "conductor.activeServer";

/** 最近使用 workdir：{"version": 1, "items": RecentWorkdir[]}，上限 20 条 */
export const RECENT_WORKDIRS_KEY = "conductor.recentWorkdirs";

/** 自定义皮肤（预留键位，本期不写入；避免后续上线时与旧数据冲突） */
export const SKIN_CUSTOM_KEY = "conductor.skin.custom";

/**
 * 面板折叠状态（S2 侧栏的收起展开，服务器级记忆）。
 * 写入方在 U5（S2 默认结构）落地；S3.5 Storage 页的 BROWSER 区先行提供 CLEAR，
 * 键位先定稿避免后续冲突。
 */
export const PANELS_KEY = "conductor.panels";

/**
 * 右栏 inspector 折叠（"true"/"false" 字符串）：全局唯一偏好，不按会话实例
 * 分键（2026-11-04 用户反馈：按实例记忆时，收起后会被切换会话 / 新建会话 /
 * 实例清理 / 刷新等各种情况自动展开）。读写见 stores/ui.ts，与皮肤 / 密度
 * 同一模式：切换即时生效、刷新保持。
 */
export const INSPECTOR_COLLAPSED_KEY = "conductor.inspectorCollapsed";

/**
 * 编排画布节点位置记忆（服务器 × 模板名 → 节点坐标；U8 落地，读写见
 * lib/storage/templateLayout.ts）。DSL 无坐标，位置只是浏览器本地的编辑体验记忆。
 */
export const TEMPLATE_LAYOUT_KEY = "conductor.templateLayout";

/**
 * 已打开的会话清单（走查批 G3 侧栏数据源改版）：侧栏只列已打开的会话，
 * 这份清单持久化（刷新 / 重启不丢）；读写见 lib/storage/openedSessions.ts。
 * 形如 {"version": 1, "items": [{serverId, sid, openedAt}]}。
 */
export const OPENED_SESSIONS_KEY = "conductor.openSessions";

/**
 * 文件查看抽屉宽度（px 纯数字，2026-11-03 用户反馈：抽屉支持左右拖动放大
 * 可视区域后记忆宽度）。读写直接走 lib/storage/json.ts 的 readJson/writeJson。
 */
export const FILE_VIEWER_WIDTH_KEY = "conductor.fileViewerWidth";

/**
 * 设置中心关闭时的回跳路由（纯字符串，2026-11-04 用户反馈配套）：内存里的
 * returnPath 在设置页刷新后会丢（重新初始化时当前路由是 /settings，被跳过
 * → 关闭落到空白草稿页），记一份到 sessionStorage——按标签页隔离，跨标签
 * 不串，刷新后关闭设置仍回最后一次控制台路由。读写见 features/settings/returnPath.ts。
 */
export const SETTINGS_RETURN_PATH_KEY = "conductor.settingsReturnPath";

/**
 * 终端面板高度（px 纯数字，2026-11-04 用户反馈：默认 294 太矮，顶缘支持
 * 上下拖拽调高后记忆高度）。读写直接走 lib/storage/json.ts 的 readJson/
 * writeJson，拖拽松手时写入（同文件抽屉宽度的口径）。
 */
export const TERMINAL_HEIGHT_KEY = "conductor.terminalHeight";

/** 存储信封的版本号：当前为 1。读到大版本不一致或形态损坏时按坏数据处理。 */
export const STORAGE_SCHEMA_VERSION = 1;
