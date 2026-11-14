import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Button } from "./Button";
import { Chip } from "./Chip";
import { SELECT_PANEL_MAX_HEIGHT, Select } from "./Select";
import { Tabs } from "./Tabs";

// 控件库冒烟测试：渲染结构、禁用、下拉面板开合与选择、页签切换。
// 视觉状态以像素对比为准，这里只锁行为。

describe("Button", () => {
  it("渲染 variant 与文字，禁用时不触发点击", () => {
    const onClick = vi.fn();
    const { container } = render(
      <Button variant="danger" disabled onClick={onClick}>
        删除
      </Button>,
    );
    const button = container.querySelector("button")!;
    expect(button.disabled).toBe(true);
    fireEvent.click(button);
    expect(onClick).not.toHaveBeenCalled();
  });
});

describe("Select", () => {
  const options = [
    { value: "a", label: "Alpha" },
    { value: "b", label: "Beta", disabled: true },
  ];

  it("点开面板后可选未禁用项，禁用项点不动", () => {
    const onChange = vi.fn();
    render(<Select value={null} options={options} onChange={onChange} placeholder="—" />);
    fireEvent.click(screen.getByRole("combobox"));
    expect(screen.getByRole("listbox")).toBeTruthy();
    fireEvent.click(screen.getByRole("option", { name: "Beta" }));
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("option", { name: "Alpha" }));
    expect(onChange).toHaveBeenCalledWith("a");
  });

  it("disabled 时不打开面板", () => {
    render(<Select value={null} options={options} onChange={() => undefined} disabled />);
    fireEvent.click(screen.getByRole("combobox"));
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  // Issue #209: an empty option list has nothing to pick — the control must
  // expose the disabled state (aria-disabled) and never open an empty panel.
  it("empty options render as disabled and never open the panel", () => {
    render(<Select value={null} options={[]} onChange={() => undefined} placeholder="default" />);
    const combobox = screen.getByRole("combobox");
    expect(combobox.getAttribute("aria-disabled")).toBe("true");
    fireEvent.click(combobox);
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("走查批 G17：相邻同组只渲染一次组头，hint 渲染为条目右侧注记", () => {
    // MODELS 分组下拉的渲染口径：同名模型按账户/套餐归组（zcode 的
    // account:<套餐>/<模型名> 形态），组头相邻同名折叠，套餐名走 hint。
    const grouped = [
      { value: "account:p1/GLM-5.3", label: "GLM-5.3", group: "GLM-5.3", hint: "p1" },
      { value: "account:p2/GLM-5.3", label: "GLM-5.3", group: "GLM-5.3", hint: "p2" },
      { value: "m1", label: "kimi-k3" },
    ];
    const { container } = render(
      <Select value={null} options={grouped} onChange={() => undefined} placeholder="—" />,
    );
    fireEvent.click(screen.getByRole("combobox"));
    // 相邻同组只出一次组头
    expect(container.querySelectorAll('[role="presentation"]')).toHaveLength(1);
    // 组内条目的套餐注记渲染
    expect(screen.getByText("p1")).toBeTruthy();
    expect(screen.getByText("p2")).toBeTruthy();
    // 无组名的平铺条目照常渲染
    expect(screen.getByRole("option", { name: "kimi-k3" })).toBeTruthy();
  });

  it("选项超过 10 个时面板限高且可滚动", () => {
    // 通用标准：面板最高 10 行条目，多余的滚动查看，不再顶出屏幕。
    // jsdom 不注入 CSS，无法断言实际样式，这里锁渲染结构与限高常量；
    // CSS 侧 .panel 的 max-height / overflow-y 由视觉走查确认。
    const many = Array.from({ length: 15 }, (_, i) => ({ value: `v${i}`, label: `Option ${i}` }));
    const { container } = render(<Select value={null} options={many} onChange={() => undefined} />);
    fireEvent.click(screen.getByRole("combobox"));
    expect(container.querySelector('[role="listbox"]')).toBeTruthy();
    expect(screen.getAllByRole("option")).toHaveLength(15);
    // 限高口径：10 行条目 + 间距 + padding，与 CSS .panel 的 max-height 一致
    expect(SELECT_PANEL_MAX_HEIGHT).toBe(310);
  });
});

describe("Tabs / Chip", () => {
  it("Tabs 切换回调当前 key", () => {
    const onChange = vi.fn();
    render(<Tabs tabs={[{ key: "x", label: "X" }, { key: "y", label: "Y" }]} active="x" onChange={onChange} />);
    fireEvent.click(screen.getByRole("tab", { name: "Y" }));
    expect(onChange).toHaveBeenCalledWith("y");
  });

  it("Chip 禁用时不可点", () => {
    const onClick = vi.fn();
    render(<Chip label="gpu-01" disabled dot="err" onClick={onClick} />);
    fireEvent.click(screen.getByRole("button", { name: /gpu-01/ }));
    expect(onClick).not.toHaveBeenCalled();
  });
});
