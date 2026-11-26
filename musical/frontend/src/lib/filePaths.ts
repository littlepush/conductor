





const IMPLAUSIBLE_PATH = /[;|&<>(){}$*?[\]'"`\\\s]/;

const SCHEME_LIKE = /^[A-Za-z][A-Za-z0-9+.-]*:$/;

const HOST_PORT_LIKE = /^[A-Za-z0-9.-]+:[0-9]+$/;

const NUMBER_LIKE = /^[0-9][0-9.,]*$/;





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


export function isPlausibleFilePath(path: string): boolean {
  if (!path || path === "." || path === "..") {
    return false;
  }
  if (IMPLAUSIBLE_PATH.test(path)) {
    return false;
  }

  if (path.startsWith("~")) {
    return false;
  }
  return plausibleSegments(path, false);
}






export function filePathFromHref(href: string | undefined): string | null {
  if (!href) {
    return null;
  }
  let path = href;
  if (path.startsWith("file://")) {

    if (/^file:\/\/[^/]/.test(path)) {
      return null;
    }
    path = path.slice("file://".length);
  }
  let decoded: string;
  try {
    decoded = decodeURIComponent(path);
  } catch {
    return null;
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
