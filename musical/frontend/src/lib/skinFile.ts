// 皮肤文件的序列化 / 解析（musical Issue #123 方案 §4.5）：自定义皮肤的跨
// 部署共享走 `.skin.json` 文件——导出 = 表单值 + 识别字段下载；导入 = 三道
// 识别（能不能解析？是不是皮肤文件？版本支不支持？）后进编辑器预填，用户
// SAVE 才真正落库（导入是「给新建表单填值的方式」，不是静默创建）。
//
// 格式只做 JSON 一种：与 /api/custom-skins 请求体同构，校验规则复用同一套
// （16 键 + 6/8 位 hex），不引入任何第三方解析依赖。顶层未知键一律忽略
// （向前兼容：未来加字段不破坏旧版导入）；colors 键集不符按「不是皮肤文件」
// 拒绝，单值非法不整份拒绝——照常预填，由编辑器的字段错误态拦到修完为止。
//
// 安全边界：解析层只把值当字符串透传，任何进入 CSS 变量注入的值都在运行时
// 注入层之前经过 hex 校验（stores/ui / lib/customSkinRuntime 同一条规则），
// 借导入文件注入 CSS 的路径被堵死。

import { SKIN_COLOR_KEYS, type SkinColors } from "./api/customSkins";

/** 文件识别字段（type 不符 → 「不是皮肤文件」）。 */
export const SKIN_FILE_TYPE = "conductor-skin";

/** 当前写入的格式版本；导入支持到该版本（更大 → 「文件版本过新」）。 */
export const SKIN_FILE_VERSION = 1;

/** 导入支持的最大格式版本（当前 = 写入版本；未来放宽时此处单独演进）。 */
export const SKIN_FILE_MAX_SUPPORTED_VERSION = 1;

/** 皮肤文件的磁盘名后缀。 */
export const SKIN_FILE_SUFFIX = ".skin.json";

/** 编辑器交给本模块的表单值（与编辑器 FormState 的相关子集一致）。 */
export interface SkinFileSource {
  name: string;
  base_skin: string | null;
  colors: SkinColors;
}

/** `.skin.json` 文件形态（api.md §4.8 对象去掉服务端生成的 id 与时间戳）。 */
export interface SkinFile {
  type: string;
  version: number;
  name: string;
  base_skin: string | null;
  colors: SkinColors;
}

/** 表单值 -> 文件对象（颜色 16 键原样带上，值保持表单里的写法）。 */
export function serializeSkinFile(source: SkinFileSource): SkinFile {
  return {
    type: SKIN_FILE_TYPE,
    version: SKIN_FILE_VERSION,
    name: source.name.trim(),
    base_skin: source.base_skin,
    colors: { ...source.colors },
  };
}

/** 文件名安全化：文件系统非法字符统一替换为 -（皮肤名可含任意字符）。 */
export function skinFileName(name: string): string {
  const safe = name.trim().replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^[-.]+/, "") || "skin";
  return `${safe}${SKIN_FILE_SUFFIX}`;
}

/** 触发浏览器下载（导出按钮调用；纯前端，不调服务端）。 */
export function downloadSkinFile(file: SkinFile): void {
  const blob = new Blob([JSON.stringify(file, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = skinFileName(file.name);
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

export type SkinFileParseResult =
  | { kind: "ok"; file: SkinFile }
  | { kind: "parse_error" }
  | { kind: "not_a_skin" }
  | { kind: "version_too_new"; version: number };

/** 文本 -> 皮肤文件（三道识别；colors 键集不符归入「不是皮肤文件」）。 */
export function parseSkinFile(text: string): SkinFileParseResult {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { kind: "parse_error" };
  }
  if (typeof parsed !== "object" || parsed === null) {
    return { kind: "not_a_skin" };
  }
  const record = parsed as Record<string, unknown>;
  if (record.type !== SKIN_FILE_TYPE || typeof record.version !== "number" || typeof record.colors !== "object" || record.colors === null) {
    return { kind: "not_a_skin" };
  }
  if (record.version > SKIN_FILE_MAX_SUPPORTED_VERSION) {
    return { kind: "version_too_new", version: record.version };
  }
  const rawColors = record.colors as Record<string, unknown>;
  const keys = Object.keys(rawColors).sort();
  const expected = [...SKIN_COLOR_KEYS].sort();
  if (keys.length !== expected.length || keys.some((key, index) => key !== expected[index])) {
    return { kind: "not_a_skin" };
  }
  // 值合法性不整份拒绝：非法值原样透传，编辑器的字段错误态负责拦到修完
  const colors = Object.fromEntries(SKIN_COLOR_KEYS.map((key) => [key, String(rawColors[key] ?? "")])) as SkinColors;
  const name = typeof record.name === "string" ? record.name : "";
  const baseSkin = typeof record.base_skin === "string" ? record.base_skin : null;
  return { kind: "ok", file: { type: SKIN_FILE_TYPE, version: record.version, name, base_skin: baseSkin, colors } };
}
