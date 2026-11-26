









import type { RecentWorkdir } from "../../lib/storage/recentWorkdirs";


export function filterRecents(recents: RecentWorkdir[], input: string): RecentWorkdir[] {
  const query = input.trim().toLowerCase();
  if (!query) return [];

  return recents.filter((item) => item.workdir.toLowerCase().includes(query) && item.workdir.toLowerCase() !== query);
}


export function listAllRecents(recents: RecentWorkdir[]): RecentWorkdir[] {
  return recents;
}


export function completionNote(matched: number, serverDirsAvailable: boolean): string {
  return serverDirsAvailable
    ? "candidates = server directories (dirs only) · local recents pinned on top"
    : `${matched} local recents matched · server directory listing unavailable`;
}









export function parentDirectoryOf(input: string): string | null {
  const trimmed = input.trim();
  if (trimmed === "~") return "~";
  const slash = trimmed.lastIndexOf("/");
  if (slash === 0) return trimmed.startsWith("/") ? "/" : null;
  if (slash < 0) return null;
  return trimmed.slice(0, slash);
}


export function lastSegmentOf(input: string): string {
  const trimmed = input.trim();
  if (trimmed === "~") return "";
  const slash = trimmed.lastIndexOf("/");
  return slash >= 0 ? trimmed.slice(slash + 1).toLowerCase() : trimmed.toLowerCase();
}





export function joinDirPath(parentDir: string, name: string): string {
  return parentDir === "/" ? `/${name}` : `${parentDir}/${name}`;
}
