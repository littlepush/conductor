import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { activeFixture, useFixture } from "./fixture";





function setUrl(fixture: string | null): void {

  window.history.replaceState(null, "", fixture ? `/?fixture=${fixture}` : "/");
}

describe("documented behavior", () => {
  afterEach(() => setUrl(null));

  it("URL when return", () => {
    setUrl("providers");
    expect(activeFixture()).toBe("providers");
  });

  it("without or when return null", () => {
    setUrl(null);
    expect(activeFixture()).toBeNull();
    setUrl("nope");
    expect(activeFixture()).toBeNull();
  });
});

describe("documented behavior", () => {
  beforeEach(() => setUrl(null));
  afterEach(() => setUrl(null));

  it("URL when return fixture data", async () => {
    setUrl("providers");
    const { result } = renderHook(() => useFixture("providers"));
    await waitFor(() => expect(result.current.kind).toBe("on"));
    expect((result.current as { kind: "on"; data: { health: object } }).data.health).toBeTruthy();
  });

  it("URL when off(path)", () => {
    setUrl("about");
    const { result } = renderHook(() => useFixture("providers"));
    expect(result.current.kind).toBe("off");
  });

  it("without fixture when off", () => {
    const { result } = renderHook(() => useFixture("storage"));
    expect(result.current.kind).toBe("off");
  });

  it("(omit name) follow URL any fixture", async () => {
    setUrl("storage");
    const { result } = renderHook(() => useFixture());
    await waitFor(() => expect(result.current.kind).toBe("on"));
  });
});
