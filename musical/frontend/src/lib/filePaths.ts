// 文件路径的判定与拆分口径（Issue #232 抽到 lib）：时间线 model 的 targets
// 过滤与消息区 Markdown 文件链接共用同一份实现，不两处各写一套规则。
// 过滤是黑名单式，不限制字符集——中文等非 ASCII 文件名不误伤；挡的是明显
// 不可能是真实文件路径的 token（URL、glob、shell 元字符、纯数字文件名）。

/** 含 shell 元字符 / 空白的 token（`2>/dev/null;`、`$(ls …`）不可能是文件路径。 */
const IMPLAUSIBLE_PATH = /[;|&<>(){}$*?[\]'"`\\\s]/;
/** URL scheme 分段（`http:`）；真文件名不含 `:`。 */
const SCHEME_LIKE = /^[A-Za-z][A-Za-z0-9+.-]*:$/;
/** host:port 分段（`localhost:5173`）。 */
const HOST_PORT_LIKE = /^[A-Za-z0-9.-]+:[0-9]+$/;
/** 纯数字 basename（`0.5`）。 */
const NUMBER_LIKE = /^[0-9][0-9.,]*$/;

/** 分段级过滤：normpath 之后不会留双斜杠——有就是 URL（http://）拼进路径的
 *  痕迹；`~` 分段是旧版 ~ 未展开拼进 workdir 的痕迹（新版 baton 已展开）。
 *  allowHomeLead 只给 Markdown 链接的 `~/x`、`~user/x` 写法用：家目录展开
 *  发生在服务端（浏览器可能不在服务器那台机器上），前端必须原样放行。 */
function plausibleSegments(path: string, allowHomeLead: boolean): boolean {
  if (path.includes("//") || path === "/dev/null" || path.endsWith("/dev/null")) {
    return false;
  }
  const segments = path.split("/");
  const basename = segments[segments.length - 1];
  if (NUMBER_LIKE.test(basename)) {
    return false;
  }
  return segments.every(
    (segment, index) =>
      segment === "" ||
      (segment === "~" ? allowHomeLead && index === 0 : !segment.includes("::") && !SCHEME_LIKE.test(segment) && !HOST_PORT_LIKE.test(segment)),
  );
}

/** targets / 文件链接候选的展示过滤：明显不是文件路径的返回 false。 */
export function isPlausibleFilePath(path: string): boolean {
  if (!path || path === "." || path === "..") {
    return false;
  }
  if (IMPLAUSIBLE_PATH.test(path)) {
    return false;
  }
  // 工具 targets 一律是已展开家目录的绝对路径，`~` 开头属旧数据，照旧过滤
  if (path.startsWith("~")) {
    return false;
  }
  return plausibleSegments(path, false);
}

/** Markdown 链接 href → 服务器上的文件路径；不是文件形态返回 null。
 *  只接三种写法：`/` 开头绝对路径、`~/` 或 `~user/` 家目录写法、`file://`
 *  本地 URI；其余（http(s)、相对链接、锚点、file://host 远程形态）一律交回
 *  默认 `<a>` 行为。href 里的百分号编码先解码再判定（`/a%20b` 解码出空格
 *  即被黑名单挡下，与正文裸路径同一口径）。 */
export function filePathFromHref(href: string | undefined): string | null {
  if (!href) {
    return null;
  }
  let path = href;
  if (path.startsWith("file://")) {
    // file://host/path 是远程文件形态，不是本机路径，不当文件处理
    if (/^file:\/\/[^/]/.test(path)) {
      return null;
    }
    path = path.slice("file://".length);
  }
  let decoded: string;
  try {
    decoded = decodeURIComponent(path);
  } catch {
    return null; // 非法百分号编码，保守放弃
  }
  if (IMPLAUSIBLE_PATH.test(decoded)) {
    return null;
  }
  if (decoded.startsWith("/")) {
    return plausibleSegments(decoded, false) ? decoded : null;
  }
  if (decoded.startsWith("~")) {
    return plausibleSegments(decoded, true) ? decoded : null;
  }
  return null;
}

/** 绝对路径（或 `~` 写法）→ 文件查看抽屉的浏览根与相对路径（Issue #232）：
 *  - workdir 内：root = workdir、rel = 相对路径，取数走会话端点（§13.1/13.2）；
 *  - workdir 外：root = 文件所在目录、rel = 文件名，取数走 §13.6 workdir 级
 *    端点（`~` 写法的目录部分原样传递，服务端 expanduser 展开，与 §13.5
 *    归一化同一套）；抽屉以该目录为根浏览，不能向上一级。
 *  尾斜杠（目录链接）rel 为空串，抽屉打开后列该目录（内容区按非常规文件提示）。 */
export function splitViewerRoot(
  absolutePath: string,
  workdir: string,
): { inside: boolean; root: string; rel: string } {
  const normalized = workdir.replace(/\/+$/, "");
  if (normalized && (absolutePath === normalized || absolutePath.startsWith(`${normalized}/`))) {
    const rel = absolutePath === normalized ? "" : absolutePath.slice(normalized.length + 1);
    return { inside: true, root: workdir, rel };
  }
  const slash = absolutePath.lastIndexOf("/");
  if (slash < 0) {
    return { inside: false, root: absolutePath, rel: "" };
  }
  return {
    inside: false,
    root: slash === 0 ? "/" : absolutePath.slice(0, slash),
    rel: absolutePath.slice(slash + 1),
  };
}
