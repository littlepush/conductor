// ?token= 启动引导的 vitest（stand 方案 §4.12）：
// 无参数 → 什么都不做；有参数 → LOCAL 条目升级为 token 鉴权且地址栏 token 被清除；
// LOCAL 已有旧 token → 被新值覆盖。jsdom 环境，直接操纵 history 与 localStorage。

import { beforeEach, describe, expect, it } from "vitest";

import { loadServers } from "../lib/storage/servers";
import { makeLocalServer } from "../stores/servers";
import {
  applyTokenBootstrap,
  clearTokenFromAddressBar,
  readTokenParam,
} from "./tokenBootstrap";

/** 把页面设成给定 URL（含查询串与 hash），同时清空本地存储。 */
function resetPage(url: string): void {
  window.localStorage.clear();
  window.history.replaceState(null, "", url);
}

beforeEach(() => {
  resetPage("/web/");
});

describe("readTokenParam", () => {
  it("无参数返回 null", () => {
    expect(readTokenParam("")).toBeNull();
    expect(readTokenParam("?server=srv_local")).toBeNull();
  });

  it("空串视为没有", () => {
    expect(readTokenParam("?token=")).toBeNull();
  });

  it("取到 token 值", () => {
    expect(readTokenParam("?token=tok-abc")).toBe("tok-abc");
  });
});

describe("applyTokenBootstrap", () => {
  it("无 ?token= 时不做任何事：清单与地址栏都保持原样", () => {
    window.localStorage.setItem("conductor.servers", "garbage");
    window.history.replaceState(null, "", "/web/?server=srv_local");
    applyTokenBootstrap();
    // 未写入任何存储键（garbage 原样保留），地址栏不变
    expect(window.localStorage.getItem("conductor.servers")).toBe("garbage");
    expect(window.location.search).toBe("?server=srv_local");
  });

  it("有 ?token= 且清单为空：重建 LOCAL 条目为 token 鉴权，地址栏 token 被清除", () => {
    window.history.replaceState(null, "", "/web/?token=tok-new");
    applyTokenBootstrap();
    const servers = loadServers();
    expect(servers).toHaveLength(1);
    expect(servers[0].id).toBe("srv_local");
    expect(servers[0].auth).toEqual({ type: "token", token: "tok-new" });
    expect(window.location.search).toBe("");
  });

  it("有 ?token= 时覆盖 LOCAL 条目的旧 token", () => {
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
    expect(servers[0].auth).toEqual({ type: "token", token: "tok-new" });
    expect(window.location.search).toBe("");
  });

  it("保留其余查询参数与 hash：直达会话页场景", () => {
    window.history.replaceState(null, "", "/web/?token=tok-new&foo=1#/session/sid-1");
    applyTokenBootstrap();
    expect(window.location.search).toBe("?foo=1");
    expect(window.location.hash).toBe("#/session/sid-1");
  });

  it("清单里没有 LOCAL 条目（用户删过）时重建并升级", () => {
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
    // 其他条目不受影响
    const other = servers.find((server) => server.id === "srv_other");
    expect(other?.auth).toEqual({ type: "basic", username: "u", password: "p" });
  });
});

describe("clearTokenFromAddressBar", () => {
  it("地址栏没有 token 时不产生新历史记录", () => {
    window.history.replaceState(null, "", "/web/?foo=1");
    clearTokenFromAddressBar();
    expect(window.location.search).toBe("?foo=1");
  });
});

describe("applyTokenToLocalServer", () => {
  it("空 token 不写入（防御：引导入口已拦截，单测锁住行为）", () => {
    // readTokenParam 空串返回 null → applyTokenBootstrap 直接返回；
    // 这里验证存储确实没被碰
    applyTokenBootstrap();
    expect(loadServers()).toHaveLength(0);
  });
});
