



import { beforeEach, describe, expect, it } from "vitest";

import { loadServers } from "../lib/storage/servers";
import { makeLocalServer } from "../stores/servers";
import {
  applyTokenBootstrap,
  clearTokenFromAddressBar,
  readTokenParam,
} from "./tokenBootstrap";


function resetPage(url: string): void {
  window.localStorage.clear();
  window.history.replaceState(null, "", url);
}

beforeEach(() => {
  resetPage("/web/");
});

describe("readTokenParam", () => {
  it("without return null", () => {
    expect(readTokenParam("")).toBeNull();
    expect(readTokenParam("?server=srv_local")).toBeNull();
  });

  it("empty with", () => {
    expect(readTokenParam("?token=")).toBeNull();
  });

  it("token value", () => {
    expect(readTokenParam("?token=tok-abc")).toBe("tok-abc");
  });
});

describe("applyTokenBootstrap", () => {
  it("without?token= when list and address keep unchanged", () => {
    window.localStorage.setItem("conductor.servers", "garbage");
    window.history.replaceState(null, "", "/web/?server=srv_local");
    applyTokenBootstrap();

    expect(window.localStorage.getItem("conductor.servers")).toBe("garbage");
    expect(window.location.search).toBe("?server=srv_local");
  });

  it("with?token= empty: rebuild LOCAL token address token", () => {
    window.history.replaceState(null, "", "/web/?token=tok-new");
    applyTokenBootstrap();
    const servers = loadServers();
    expect(servers).toHaveLength(1);
    expect(servers[0].id).toBe("srv_local");
    expect(servers[0].auth).toEqual({ type: "token", token: "tok-new" });
    expect(window.location.search).toBe("");
  });

  it("with?token= replaces a stale local address with the current origin", () => {
    window.localStorage.setItem(
      "conductor.servers",
      JSON.stringify({
        version: 1,
        items: [{ ...makeLocalServer("http://127.0.0.1:4099"), auth: { type: "token", token: "tok-old" } }],
      }),
    );
    window.history.replaceState(null, "", "/web/?token=tok-new");
    applyTokenBootstrap();
    const servers = loadServers();
    expect(servers).toHaveLength(1);
    expect(servers[0].baseUrl).toBe(window.location.origin);
    expect(servers[0].auth).toEqual({ type: "token", token: "tok-new" });
    expect(window.location.search).toBe("");
  });

  it("preserve and hash: session", () => {
    window.history.replaceState(null, "", "/web/?token=tok-new&foo=1#/session/sid-1");
    applyTokenBootstrap();
    expect(window.location.search).toBe("?foo=1");
    expect(window.location.hash).toBe("#/session/sid-1");
  });

  it("with LOCAL (user) when", () => {
    window.localStorage.setItem(
      "conductor.servers",
      JSON.stringify({
        version: 1,
        items: [
          {
            id: "srv_other",
            name: "OTHER",
            baseUrl: "http://192.168.1.2:4099",
            auth: { type: "basic", username: "u", password: "p" },
            createdAt: "2026-10-01T00:00:00.000Z",
          },
        ],
      }),
    );
    window.history.replaceState(null, "", "/web/?token=tok-new");
    applyTokenBootstrap();
    const servers = loadServers();
    expect(servers).toHaveLength(2);
    const local = servers.find((server) => server.id === "srv_local");
    expect(local?.auth).toEqual({ type: "token", token: "tok-new" });

    const other = servers.find((server) => server.id === "srv_other");
    expect(other?.auth).toEqual({ type: "basic", username: "u", password: "p" });
  });
});

describe("clearTokenFromAddressBar", () => {
  it("address with token when new", () => {
    window.history.replaceState(null, "", "/web/?foo=1");
    clearTokenFromAddressBar();
    expect(window.location.search).toBe("?foo=1");
  });
});

describe("empty token handling", () => {
  it("empty token write ()", () => {


    applyTokenBootstrap();
    expect(loadServers()).toHaveLength(0);
  });
});
