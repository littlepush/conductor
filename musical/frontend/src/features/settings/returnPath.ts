
//






//





import { SETTINGS_RETURN_PATH_KEY } from "../../lib/storage/keys";

let returnPath: string | null = typeof window !== "undefined"
  ? window.sessionStorage.getItem(SETTINGS_RETURN_PATH_KEY)
  : null;


export interface ReturnPathLocation {
  pathname: string;
  search: string;
}





export function rememberConsoleLocation(location: ReturnPathLocation): void {
  const path = `${location.pathname}${location.search}`;

  if (location.pathname === "/settings" || location.pathname.startsWith("/settings/")) {
    return;
  }
  returnPath = path;
  window.sessionStorage.setItem(SETTINGS_RETURN_PATH_KEY, path);
}


export function settingsReturnPath(): string {
  return returnPath ?? "/";
}


export function resetReturnPathForTest(): void {
  returnPath = null;
  window.sessionStorage.removeItem(SETTINGS_RETURN_PATH_KEY);
}
