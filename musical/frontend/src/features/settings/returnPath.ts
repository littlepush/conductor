
//






//





import { SETTINGS_RETURN_PATH_KEY } from "../../lib/storage/keys";

function withoutServerParameter(path: string): string {
  const hashAt = path.indexOf("#");
  const hash = hashAt >= 0 ? path.slice(hashAt) : "";
  const pathAndSearch = hashAt >= 0 ? path.slice(0, hashAt) : path;
  const queryAt = pathAndSearch.indexOf("?");
  if (queryAt < 0) {
    return path;
  }
  const pathname = pathAndSearch.slice(0, queryAt);
  const search = new URLSearchParams(pathAndSearch.slice(queryAt));
  search.delete("server");
  const query = search.toString();
  return `${pathname}${query ? `?${query}` : ""}${hash}`;
}

const storedReturnPath = typeof window !== "undefined"
  ? window.sessionStorage.getItem(SETTINGS_RETURN_PATH_KEY)
  : null;
let returnPath: string | null = null;
if (storedReturnPath !== null) {
  const cleanedReturnPath = withoutServerParameter(storedReturnPath);
  returnPath = cleanedReturnPath;
  if (cleanedReturnPath !== storedReturnPath) {
    window.sessionStorage.setItem(SETTINGS_RETURN_PATH_KEY, cleanedReturnPath);
  }
}


export interface ReturnPathLocation {
  pathname: string;
  search: string;
}





export function rememberConsoleLocation(location: ReturnPathLocation): void {
  if (location.pathname === "/settings" || location.pathname.startsWith("/settings/")) {
    return;
  }
  const path = withoutServerParameter(`${location.pathname}${location.search}`);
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
