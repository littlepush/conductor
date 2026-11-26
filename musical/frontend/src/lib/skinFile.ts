



//




//




import { SKIN_COLOR_KEYS, type SkinColors } from "./api/customSkins";


export const SKIN_FILE_TYPE = "conductor-skin";


export const SKIN_FILE_VERSION = 1;


export const SKIN_FILE_MAX_SUPPORTED_VERSION = 1;


export const SKIN_FILE_SUFFIX = ".skin.json";


export interface SkinFileSource {
  name: string;
  base_skin: string | null;
  colors: SkinColors;
}


export interface SkinFile {
  type: string;
  version: number;
  name: string;
  base_skin: string | null;
  colors: SkinColors;
}


export function serializeSkinFile(source: SkinFileSource): SkinFile {
  return {
    type: SKIN_FILE_TYPE,
    version: SKIN_FILE_VERSION,
    name: source.name.trim(),
    base_skin: source.base_skin,
    colors: { ...source.colors },
  };
}


export function skinFileName(name: string): string {
  const safe = name.trim().replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^[-.]+/, "") || "skin";
  return `${safe}${SKIN_FILE_SUFFIX}`;
}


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

  const colors = Object.fromEntries(SKIN_COLOR_KEYS.map((key) => [key, String(rawColors[key] ?? "")])) as SkinColors;
  const name = typeof record.name === "string" ? record.name : "";
  const baseSkin = typeof record.base_skin === "string" ? record.base_skin : null;
  return { kind: "ok", file: { type: SKIN_FILE_TYPE, version: record.version, name, base_skin: baseSkin, colors } };
}
