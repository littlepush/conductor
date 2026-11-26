import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { Button } from "./Button";
import { Chip } from "./Chip";
import { SELECT_PANEL_MAX_HEIGHT, Select } from "./Select";
import { Tabs } from "./Tabs";




describe("Button", () => {
  it("render variant and text, disable when", () => {
    const onClick = vi.fn();
    const { container } = render(
      <Button variant="danger" disabled onClick={onClick}>
        delete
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

  it("panel after", () => {
    const onChange = vi.fn();
    render(<Select value={null} options={options} onChange={onChange} placeholder="—" />);
    fireEvent.click(screen.getByRole("combobox"));
    expect(screen.getByRole("listbox")).toBeTruthy();
    fireEvent.click(screen.getByRole("option", { name: "Beta" }));
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("option", { name: "Alpha" }));
    expect(onChange).toHaveBeenCalledWith("a");
  });

  it("disabled when open panel", () => {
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

  it("renders one heading for adjacent options in the same group and shows hints", () => {


    const grouped = [
      { value: "account:p1/GLM-5.3", label: "GLM-5.3", group: "GLM-5.3", hint: "p1" },
      { value: "account:p2/GLM-5.3", label: "GLM-5.3", group: "GLM-5.3", hint: "p2" },
      { value: "m1", label: "kimi-k3" },
    ];
    const { container } = render(
      <Select value={null} options={grouped} onChange={() => undefined} placeholder="—" />,
    );
    fireEvent.click(screen.getByRole("combobox"));

    expect(container.querySelectorAll('[role="presentation"]')).toHaveLength(1);

    expect(screen.getByText("p1")).toBeTruthy();
    expect(screen.getByText("p2")).toBeTruthy();

    expect(screen.getByRole("option", { name: "kimi-k3" })).toBeTruthy();
  });

  it("option 10 when panel scroll", () => {



    const many = Array.from({ length: 15 }, (_, i) => ({ value: `v${i}`, label: `Option ${i}` }));
    const { container } = render(<Select value={null} options={many} onChange={() => undefined} />);
    fireEvent.click(screen.getByRole("combobox"));
    expect(container.querySelector('[role="listbox"]')).toBeTruthy();
    expect(screen.getAllByRole("option")).toHaveLength(15);

    expect(SELECT_PANEL_MAX_HEIGHT).toBe(310);
  });
});

describe("Tabs / Chip", () => {
  it("Tabs current key", () => {
    const onChange = vi.fn();
    render(<Tabs tabs={[{ key: "x", label: "X" }, { key: "y", label: "Y" }]} active="x" onChange={onChange} />);
    fireEvent.click(screen.getByRole("tab", { name: "Y" }));
    expect(onChange).toHaveBeenCalledWith("y");
  });

  it("Chip disable when", () => {
    const onClick = vi.fn();
    render(<Chip label="gpu-01" disabled dot="err" onClick={onClick} />);
    fireEvent.click(screen.getByRole("button", { name: /gpu-01/ }));
    expect(onClick).not.toHaveBeenCalled();
  });
});
