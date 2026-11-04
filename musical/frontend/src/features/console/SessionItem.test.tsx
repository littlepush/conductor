// SessionItem 渲染测试（2026-11-05 用户反馈：workdir 全路径太长，只显示
// 最后一段目录名；全路径留在 title 悬停提示里）。
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { SessionItem } from "./SessionItem";

const base = {
  dot: "ok" as const,
  title: "会话标题",
  provider: "kimi",
  updatedAt: "2026-11-05T10:00:00.000Z",
};

describe("SessionItem workdir 短名", () => {
  it("绝对路径只渲染最后一段目录名，全路径在 title 里", () => {
    const { container } = render(
      <SessionItem {...base} workdir="/Users/littlepush/projects/conductor" />,
    );
    const workdir = container.querySelector('[class*="workdir"]') as HTMLElement;
    expect(workdir.textContent).toBe("conductor");
    expect(workdir.title).toBe("/Users/littlepush/projects/conductor");
  });

  it("带 ~ 的相对路径同样只渲染最后一段", () => {
    const { container } = render(<SessionItem {...base} workdir="~/Projects/conductor" />);
    expect(container.querySelector('[class*="workdir"]')?.textContent).toBe("conductor");
  });

  it("空 workdir（草稿未选目录）渲染空串", () => {
    const { container } = render(<SessionItem {...base} workdir="" draft provider="draft" />);
    expect(container.querySelector('[class*="workdir"]')?.textContent).toBe("");
  });
});
