



export function formatTokenCount(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1_000_000) {
    return `${trimDecimals(value / 1_000_000)}M`;
  }
  if (abs >= 1_000) {
    return `${trimDecimals(value / 1_000)}K`;
  }
  return String(value);
}


function trimDecimals(value: number): string {
  return value.toFixed(2).replace(/\.?0+$/, "");
}


export function formatDeltaPct(deltaPct: number | null): string | null {
  if (deltaPct === null) return null;
  return String(Math.trunc(deltaPct));
}


function pad2(value: number): string {
  return String(value).padStart(2, "0");
}


function localDateTime(date: Date, withSeconds: boolean): string {
  const ymd = `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`;
  const hm = `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
  return `${ymd} ${hm}${withSeconds ? `:${pad2(date.getSeconds())}` : ""}`;
}







export function formatGeneratedAt(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso.slice(0, 16).replace("T", " ");
  }
  return localDateTime(date, false);
}





export function formatDateTimeWithSeconds(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso.slice(0, 19).replace("T", " ");
  }
  return localDateTime(date, true);
}


export function formatSessionTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso.slice(5, 16).replace("T", " ");
  }
  const mm = pad2(date.getMonth() + 1);
  const dd = pad2(date.getDate());
  const hh = pad2(date.getHours());
  const mi = pad2(date.getMinutes());
  return `${mm}-${dd} ${hh}:${mi}`;
}


export function formatElapsed(ms: number): string {
  const totalSeconds = Math.max(0, Math.floor(ms / 1000));
  const hours = Math.floor(totalSeconds / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  const mm = String(minutes).padStart(2, "0");
  const ss = String(seconds).padStart(2, "0");
  return hours > 0 ? `${hours}:${mm}:${ss}` : `${mm}:${ss}`;
}


export function formatLastSeen(fromTs: number, nowTs: number = Date.now()): string {
  const minutes = Math.floor((nowTs - fromTs) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}






export function formatRelativeDay(iso: string, now: Date = new Date()): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  const diffMs = now.getTime() - date.getTime();
  const minutes = Math.floor(diffMs / 60_000);
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes}m`;

  const dayStart = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const dayDiff = Math.round((dayStart(now) - dayStart(date)) / 86_400_000);
  if (dayDiff === 1) return "Yesterday";
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h`;
  const weekdays = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  return weekdays[date.getDay()];
}








export function workdirName(path: string): string {
  if (path === "" || path === "/") {
    return path;
  }
  const trimmed = path.endsWith("/") ? path.slice(0, -1) : path;
  const idx = trimmed.lastIndexOf("/");
  return idx >= 0 ? trimmed.slice(idx + 1) : trimmed;
}
