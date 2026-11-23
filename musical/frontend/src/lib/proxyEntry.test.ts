// 代理入口识别的 vitest：路径形态、service_id 校验、id 与 baseUrl 拼装。

import { describe, expect, it } from "vitest";

import { detectProxyEntry, proxyBaseUrl, proxyServerId } from "./proxyEntry";

const SERVICE_ID = "0f4c9b2e-8a31-4d6f-9a52-1b7c3e5d4a10";

describe("detectProxyEntry", () => {
  it("/p/{id}/web/ 与 /p/{id}/web 均识别", () => {
    expect(detectProxyEntry(`/p/${SERVICE_ID}/web/`)).toEqual({ serviceId: SERVICE_ID });
    expect(detectProxyEntry(`/p/${SERVICE_ID}/web`)).toEqual({ serviceId: SERVICE_ID });
    expect(detectProxyEntry(`/p/${SERVICE_ID}/web/assets/x.js`)).toEqual({
      serviceId: SERVICE_ID,
    });
  });

  it("service_id 不是 UUID 形态时不识别", () => {
    expect(detectProxyEntry("/p/hello/web/")).toBeNull();
    expect(detectProxyEntry("/p/0f4c9b2e-8a31-4d6f-9a52/web/")).toBeNull();
  });

  it("本地入口路径返回 null", () => {
    expect(detectProxyEntry("/")).toBeNull();
    expect(detectProxyEntry("/web/")).toBeNull();
    expect(detectProxyEntry("/p/")).toBeNull();
    expect(detectProxyEntry(`/p/${SERVICE_ID}/`)).toBeNull();
    expect(detectProxyEntry(`/p/${SERVICE_ID}/api/sessions`)).toBeNull();
  });

  it("UUID 大小写不敏感", () => {
    expect(detectProxyEntry(`/p/${SERVICE_ID.toUpperCase()}/web/`)).toEqual({
      serviceId: SERVICE_ID.toUpperCase(),
    });
  });
});

describe("proxyServerId / proxyBaseUrl", () => {
  it("条目 id 稳定带 service_id 前缀", () => {
    expect(proxyServerId(SERVICE_ID)).toBe(`srv_p_${SERVICE_ID}`);
  });

  it("baseUrl = 来源 + /p/{service_id}", () => {
    expect(proxyBaseUrl("http://127.0.0.1:8420", SERVICE_ID)).toBe(
      `http://127.0.0.1:8420/p/${SERVICE_ID}`,
    );
  });
});
