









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

  it("drops the obsolete server parameter from the return path", async () => {
    const { rememberConsoleLocation, settingsReturnPath } = await loadModule();
    rememberConsoleLocation({ pathname: "/session/s1", search: "?server=srv_local" });
    expect(settingsReturnPath()).toBe("/session/s1");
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
    expect(settingsReturnPath()).toBe("/session/s1");
  });

  it("settings before of last (session)", async () => {
    const { rememberConsoleLocation, settingsReturnPath } = await loadModule();
    rememberConsoleLocation({ pathname: "/session/s1", search: "?server=x" });
    rememberConsoleLocation({ pathname: "/session/s2", search: "?server=x" });
    rememberConsoleLocation({ pathname: "/settings/servers", search: "" });
    rememberConsoleLocation({ pathname: "/session/s3", search: "?server=x" });
    expect(settingsReturnPath()).toBe("/session/s3");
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
    expect(second.settingsReturnPath()).toBe("/session/s9");
  });

  it("removes a saved server parameter when the module loads", async () => {
    window.sessionStorage.setItem(
      "conductor.settingsReturnPath",
      "/settings/templates/example?server=srv_remote&tab=steps",
    );

    const { settingsReturnPath } = await loadModule();

    expect(settingsReturnPath()).toBe("/settings/templates/example?tab=steps");
    expect(window.sessionStorage.getItem("conductor.settingsReturnPath")).toBe(
      "/settings/templates/example?tab=steps",
    );
  });

  it("sessionStorage(under load)", async () => {
    const { rememberConsoleLocation } = await loadModule();
    rememberConsoleLocation({ pathname: "/session/s1", search: "?server=x" });
    expect(window.sessionStorage.getItem("conductor.settingsReturnPath")).toBe(
      "/session/s1",
    );
  });
});
