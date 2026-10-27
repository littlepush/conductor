import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Button } from "./Button";
import { Chip } from "./Chip";
import { Select } from "./Select";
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
