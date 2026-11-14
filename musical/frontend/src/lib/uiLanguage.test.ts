import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// UI language guard (AGENTS.md section 5): text that is neither user input
// nor agent output must be plain English. This is the vitest twin of podium's
// tests/test_runtime_language.py: recursively scan src/ for .ts/.tsx files
// (skipping *.test.* and the src/dev fixture tree), strip comments with a
// string-aware state machine (line //, block /* */ including JSX comments;
// string and template literal contents are kept because they are display
// text), then fail on any CJK character: ideographs, extension A, CJK
// punctuation, and full-width forms.
//
// src/dev is whitelisted as a whole: the dev preview pages render fixture
// data that simulates user input and agent output (mock session titles,
// template configs, enum values, README excerpts). That Chinese is sample
// data, not UI copy. The dev pages' own labels and captions are English and
// live outside the fixture files, so a future Chinese label in a dev page
// component still needs an explicit decision before being added here.

const CJK_PATTERN = /[\u4e00-\u9fff\u3400-\u4dbf\u3000-\u303f\uff00-\uffef]/;
// vitest always runs with the frontend package root as cwd (npm run test),
// so src/ hangs directly off it.
const SRC_ROOT = join(process.cwd(), "src");
const DEV_DIR = join(SRC_ROOT, "dev");

/** Remove line and block comment text while keeping strings and line structure,
    so a CJK hit can still be reported with a line number. */
function stripComments(source: string): string {
  const out: string[] = [];
  let state: "code" | "line" | "block" | "single" | "double" | "template" = "code";
  let index = 0;
  while (index < source.length) {
    const char = source[index] as string;
    const next = source[index + 1] ?? "";
    if (state === "code") {
      if (char === "/" && next === "/") {
        state = "line";
        index += 2;
        continue;
      }
      if (char === "/" && next === "*") {
        state = "block";
        index += 2;
        continue;
      }
      if (char === "'") {
        state = "single";
      } else if (char === '"') {
        state = "double";
      } else if (char === "`") {
        state = "template";
      }
      out.push(char);
      index += 1;
      continue;
    }
    if (state === "line") {
      if (char === "\n") {
        state = "code";
        out.push(char);
      }
      index += 1;
      continue;
    }
    if (state === "block") {
      if (char === "*" && next === "/") {
        state = "code";
        index += 2;
        continue;
      }
      if (char === "\n") {
        out.push(char);
      }
      index += 1;
      continue;
    }
    // Inside a string: keep everything (escaped pair included) until the
    // matching quote. A newline inside a non-template literal resets to code
    // so an unbalanced quote cannot swallow the rest of the file.
    if (char === "\\") {
      out.push(char, next);
      index += 2;
      continue;
    }
    if (
      (state === "single" && char === "'") ||
      (state === "double" && char === '"') ||
      (state === "template" && char === "`")
    ) {
      state = "code";
    } else if (char === "\n" && state !== "template") {
      state = "code";
    }
    out.push(char);
    index += 1;
  }
  return out.join("");
}

function listSourceFiles(dir: string): string[] {
  const files: string[] = [];
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (full === DEV_DIR) {
        continue;
      }
      files.push(...listSourceFiles(full));
      continue;
    }
    if (!/\.(ts|tsx)$/.test(entry) || /\.test\./.test(entry)) {
      continue;
    }
    files.push(full);
  }
  return files.sort();
}

describe("UI language guard", () => {
  it("runtime source files contain no CJK text outside dev fixture data", () => {
    const offenders: string[] = [];
    for (const path of listSourceFiles(SRC_ROOT)) {
      const stripped = stripComments(readFileSync(path, "utf8"));
      stripped.split("\n").forEach((line, lineIndex) => {
        if (CJK_PATTERN.test(line)) {
          offenders.push(`${path.replace(SRC_ROOT, "src")}:${lineIndex + 1} ${line.trim().slice(0, 60)}`);
        }
      });
    }
    expect(
      offenders,
      `runtime UI text must be plain English (AGENTS.md section 5); CJK found in ${offenders.length} lines:\n${offenders.slice(0, 30).join("\n")}`,
    ).toEqual([]);
  });
});
