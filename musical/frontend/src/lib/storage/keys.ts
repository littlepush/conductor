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
 * 面板折叠状态（S2 侧栏 / 右栏 inspector 的收起展开，服务器级记忆）。
 * 写入方在 U5（S2 骨架）落地；S3.5 Storage 页的 BROWSER 区先行提供 CLEAR，
 * 键位先定稿避免后续冲突。
 */
export const PANELS_KEY = "conductor.panels";

/** 存储信封的版本号：当前为 1。读到大版本不一致或形态损坏时按坏数据处理。 */
export const STORAGE_SCHEMA_VERSION = 1;
