

import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { SessionItem } from "./SessionItem";

const base = {
  dot: "ok" as const,
  title: "session title",
  provider: "kimi",
  updatedAt: "2026-11-05T10:00:00.000Z",
};

describe("SessionItem workdir", () => {
  it("absolute path only render last one section directory full path in title in", () => {
    const { container } = render(
      <SessionItem {...base} workdir="/Users/example/projects/conductor" />,
    );
    const workdir = container.querySelector('[class*="workdir"]') as HTMLElement;
    expect(workdir.textContent).toBe("conductor");
    expect(workdir.title).toBe("/Users/example/projects/conductor");
  });

  it("with ~ path also only render last one section", () => {
    const { container } = render(<SessionItem {...base} workdir="~/Projects/conductor" />);
    expect(container.querySelector('[class*="workdir"]')?.textContent).toBe("conductor");
  });

  it("empty workdir(directory) render empty string", () => {
    const { container } = render(<SessionItem {...base} workdir="" draft provider="draft" />);
    expect(container.querySelector('[class*="workdir"]')?.textContent).toBe("");
  });
});
