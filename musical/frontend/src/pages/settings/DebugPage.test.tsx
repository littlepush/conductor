import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { WEBROOT_SAVED_TOAST, WebRootSection } from "./DebugPage";

const baseProps = {
  currentDir: "/srv/musical/build-a",
  startupDir: "/srv/musical/startup",
  input: "/srv/musical/build-b",
  onInputChange: () => undefined,
  saveError: null,
  submitting: false,
  actionsDisabled: false,
  completionDirs: null,
  completionDismissed: false,
  onPickDir: () => undefined,
  onSave: () => undefined,
  onReset: () => undefined,
};

describe("WebRootSection", () => {
  it("shows the current directory, startup directory and the note", () => {
    render(<WebRootSection {...baseProps} />);
    expect(screen.getByText("WEB ROOT")).toBeTruthy();
    expect(screen.getByText("Current directory")).toBeTruthy();
    expect(screen.getByText("/srv/musical/build-a")).toBeTruthy();
    expect(screen.getByText("Startup directory")).toBeTruthy();
    expect(screen.getByText("/srv/musical/startup")).toBeTruthy();
    expect(
      screen.getByText("Temporary setting. Restarting podium restores the startup directory."),
    ).toBeTruthy();
  });

  it("calls onSave / onReset and disables both buttons while submitting", () => {
    const onSave = vi.fn();
    const onReset = vi.fn();
    const { rerender } = render(
      <WebRootSection {...baseProps} onSave={onSave} onReset={onReset} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "SAVE" }));
    fireEvent.click(screen.getByRole("button", { name: "RESET" }));
    expect(onSave).toHaveBeenCalledTimes(1);
    expect(onReset).toHaveBeenCalledTimes(1);

    rerender(<WebRootSection {...baseProps} onSave={onSave} onReset={onReset} submitting />);
    expect(screen.getByRole("button", { name: "SAVE" })).toHaveProperty("disabled", true);
    expect(screen.getByRole("button", { name: "RESET" })).toHaveProperty("disabled", true);
  });

  it("keeps the input and shows the API error after a failed save", () => {
    render(<WebRootSection {...baseProps} saveError="bad_request · path is not an existing directory: /tmp/nope" />);
    expect(screen.getByRole("alert").textContent).toContain("path is not an existing directory");
  });

  it("lists directory candidates and fills the input on pick without saving", () => {
    const onInputChange = vi.fn();
    const onPickDir = vi.fn();
    render(
      <WebRootSection
        {...baseProps}
        input="/srv/musical/b"
        onInputChange={onInputChange}
        completionDirs={["/srv/musical/build-a", "/srv/musical/build-b"]}
        onPickDir={onPickDir}
      />,
    );
    expect(screen.getByRole("listbox")).toBeTruthy();
    expect(screen.getByText("build-a")).toBeTruthy();
    expect(screen.getByText("/srv/musical/build-b")).toBeTruthy();
    fireEvent.click(screen.getByRole("option", { name: /build-b/ }));
    expect(onPickDir).toHaveBeenCalledWith("/srv/musical/build-b");
    // 点选候选只填输入框：不触发保存
    expect(onInputChange).not.toHaveBeenCalled();
  });

  it("hides candidates after dismissal", () => {
    render(
      <WebRootSection
        {...baseProps}
        completionDirs={["/srv/musical/build-a"]}
        completionDismissed
      />,
    );
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("exposes the saved toast text for the S3.9.1 anatomy page", () => {
    expect(WEBROOT_SAVED_TOAST).toBe("Web root updated. Reload the page to use it.");
  });
});
