// 平台分流（mobile 前端方案 M0）：入口按 UA 判断是否移动设备，
// 配合本地偏好决定首跳 /m/* 还是 web 路由树。
// - 判定只用于「首次进入选边」：用户手动切换后以偏好为准，不再看 UA；
// - 桌面访问 /m/* 不强制跳走：调试、visual 截图都依赖桌面能直接打开 mobile 页。

const PLATFORM_PREF_KEY = "conductor.platformPref";

/** 移动设备判定：UA 关键词 + 高端浏览器客户端提示，二者其一命中即算 */
export function isMobileDevice(): boolean {
  if (typeof navigator === "undefined") {
    return false;
  }
  const ua = navigator.userAgent;
  if (/Android|iPhone|iPad|iPod|Mobile/i.test(ua)) {
    return true;
  }
  // iPadOS 13+ 伪装桌面 UA，用客户端提示兜底
  const hint = (navigator as Navigator & { userAgentData?: { mobile?: boolean } }).userAgentData;
  return hint?.mobile === true;
}

/** 读手动切换偏好（"mobile" | "web" | null） */
export function readPlatformPref(): "mobile" | "web" | null {
  try {
    const value = window.localStorage.getItem(PLATFORM_PREF_KEY);
    return value === "mobile" || value === "web" ? value : null;
  } catch {
    return null;
  }
}

/** 写手动切换偏好，之后入口分流不再看 UA */
export function writePlatformPref(pref: "mobile" | "web"): void {
  try {
    window.localStorage.setItem(PLATFORM_PREF_KEY, pref);
  } catch {
    // 隐私模式等存储不可用时静默放弃：下次入口回落到 UA 判定
  }
}

/** 当前 hash 是否在 /m 路由树内 */
export function isMobileRoute(hash: string): boolean {
  return hash === "#/m" || hash.startsWith("#/m/");
}

/**
 * 入口分流（main.tsx 渲染前调用一次）：
 * 移动设备 + 无手动偏好 + 当前不在 /m → replace 到 /m/home。
 * 有偏好（用户选过边）或本来就在 /m 时不动，保证 URL 可分享、后退不弹跳。
 */
export function routeEntryForDevice(): void {
  if (!isMobileRoute(window.location.hash)) {
    if (readPlatformPref() === "web") {
      return;
    }
    if (isMobileDevice()) {
      window.location.replace("#/m/home");
    }
  }
}
