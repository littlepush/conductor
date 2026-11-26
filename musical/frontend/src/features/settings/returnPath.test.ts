









import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";



async function loadModule() {
  vi.resetModules();
  return await import("./returnPath");
}

describe("settings returnPath(close settings)", () => {
  beforeEach(() => {
    window.sessionStorage.clear();
  });

  afterEach(() => {
    window.sessionStorage.clear();
  });

  it("record session route after close → session (contain?server=)", async () => {
    const { rememberConsoleLocation, settingsReturnPath } = await loadModule();
    rememberConsoleLocation({ pathname: "/session/s1", search: "?server=srv_local" });
    expect(settingsReturnPath()).toBe("/session/s1?server=srv_local");
  });

  it("with record (directly open in settings)→ close /", async () => {
    const { settingsReturnPath } = await loadModule();
    expect(settingsReturnPath()).toBe("/");
  });

  it("settings update record", async () => {
    const { rememberConsoleLocation, settingsReturnPath } = await loadModule();
    rememberConsoleLocation({ pathname: "/session/s1", search: "?server=x" });
    rememberConsoleLocation({ pathname: "/settings", search: "" });
    rememberConsoleLocation({ pathname: "/settings/appearance", search: "" });
    rememberConsoleLocation({ pathname: "/settings/storage", search: "" });
    expect(settingsReturnPath()).toBe("/session/s1?server=x");
  });

  it("settings before of last (session)", async () => {
    const { rememberConsoleLocation, settingsReturnPath } = await loadModule();
    rememberConsoleLocation({ pathname: "/session/s1", search: "?server=x" });
    rememberConsoleLocation({ pathname: "/session/s2", search: "?server=x" });
    rememberConsoleLocation({ pathname: "/settings/servers", search: "" });
    rememberConsoleLocation({ pathname: "/session/s3", search: "?server=x" });
    expect(settingsReturnPath()).toBe("/session/s3?server=x");
  });

  it("does not treat a /settingsX prefix as the settings route", async () => {
    const { rememberConsoleLocation, settingsReturnPath } = await loadModule();
    rememberConsoleLocation({ pathname: "/settingsX", search: "" });
    expect(settingsReturnPath()).toBe("/settingsX");
  });

  it("settings new ()→ from sessionStorage last", async () => {
    const first = await loadModule();
    first.rememberConsoleLocation({ pathname: "/session/s9", search: "?server=x" });

    const second = await loadModule();
    expect(second.settingsReturnPath()).toBe("/session/s9?server=x");
  });

  it("sessionStorage(under load)", async () => {
    const { rememberConsoleLocation } = await loadModule();
    rememberConsoleLocation({ pathname: "/session/s1", search: "?server=x" });
    expect(window.sessionStorage.getItem("conductor.settingsReturnPath")).toBe(
      "/session/s1?server=x",
    );
  });
});
