



export type DiffLineKind = "header" | "add" | "remove" | "context";

export interface DiffLine {
  kind: DiffLineKind;

  text: string;
}





export function parseUnifiedDiff(text: string): DiffLine[] {
  if (!text) {
    return [];
  }
  return text.split("\n").map((line): DiffLine => {
    if (line.startsWith("@@")) {
      return { kind: "header", text: line };
    }
    if (line.startsWith("+++") || line.startsWith("---")) {
      return { kind: "header", text: line };
    }
    if (line.startsWith("+")) {
      return { kind: "add", text: line };
    }
    if (line.startsWith("-")) {
      return { kind: "remove", text: line };
    }
    return { kind: "context", text: line };
  });
}







export function coerceDiffText(raw: string): string {
  if (!raw || !raw.trimStart().startsWith("{")) {
    return raw;
  }
  try {
    const parsed = JSON.parse(raw) as {
      display?: { structuredPatch?: { lines?: unknown }[] };
    };
    const patches = parsed?.display?.structuredPatch;
    if (!Array.isArray(patches)) {
      return raw;
    }
    const lines: string[] = [];
    for (const patch of patches) {
      if (Array.isArray(patch?.lines)) {
        for (const line of patch.lines) {
          if (typeof line === "string") {
            lines.push(line);
          }
        }
      }
    }
    return lines.length > 0 ? lines.join("\n") : raw;
  } catch {
    return raw;
  }
}
