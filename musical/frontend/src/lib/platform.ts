// Device routing uses the user preference after the first visit. The user-agent
// check only chooses the initial route and never overrides a manual choice.
const PLATFORM_PREF_KEY = "conductor.platformPref";


export function isMobileDevice(): boolean {
  if (typeof navigator === "undefined") {
    return false;
  }
  const ua = navigator.userAgent;
  if (/Android|iPhone|iPad|iPod|Mobile/i.test(ua)) {
    return true;
  }

  const hint = (navigator as Navigator & { userAgentData?: { mobile?: boolean } }).userAgentData;
  return hint?.mobile === true;
}


export function readPlatformPref(): "mobile" | "web" | null {
  try {
    const value = window.localStorage.getItem(PLATFORM_PREF_KEY);
    return value === "mobile" || value === "web" ? value : null;
  } catch {
    return null;
  }
}


export function writePlatformPref(pref: "mobile" | "web"): void {
  try {
    window.localStorage.setItem(PLATFORM_PREF_KEY, pref);
  } catch {
    // Ignore expected cleanup failures.
  }
}


export function isMobileRoute(hash: string): boolean {
  return hash === "#/m" || hash.startsWith("#/m/");
}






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
