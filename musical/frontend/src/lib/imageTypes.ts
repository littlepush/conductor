// 图片文件类型识别（2026-11-06 文件查看器图片预览）：扩展名白名单与 podium
// fs/raw 端点（api.md §13.7 的 IMAGE_MIME_TYPES）保持同一份口径——前端用
// isImageName 决定走 raw 端点渲染 <img>，服务端用同一份白名单做最终检查。

/** 扩展名（小写）→ MIME 类型；与 podium IMAGE_MIME_TYPES 逐项一致。 */
const IMAGE_MIME_TYPES: Record<string, string> = {
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  gif: "image/gif",
  webp: "image/webp",
  bmp: "image/bmp",
  ico: "image/x-icon",
  avif: "image/avif",
  svg: "image/svg+xml",
};

/** 路径最后一节（posix 口径）。 */
function baseName(path: string): string {
  const index = path.lastIndexOf("/");
  return index >= 0 ? path.slice(index + 1) : path;
}

/** 文件名是否在图片白名单内（大小写不敏感；不看内容只看扩展名）。 */
export function isImageName(name: string): boolean {
  const dot = baseName(name).lastIndexOf(".");
  if (dot <= 0 || dot === baseName(name).length - 1) {
    return false;
  }
  return baseName(name).slice(dot + 1).toLowerCase() in IMAGE_MIME_TYPES;
}

/** 文件名 → MIME 类型；不在白名单内返回 null。 */
export function mimeForImageName(name: string): string | null {
  const dot = baseName(name).lastIndexOf(".");
  if (dot <= 0 || dot === baseName(name).length - 1) {
    return null;
  }
  return IMAGE_MIME_TYPES[baseName(name).slice(dot + 1).toLowerCase()] ?? null;
}
