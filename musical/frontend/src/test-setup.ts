// 测试公共装配：每个用例后卸载 @testing-library 渲染的组件，
// 避免用例之间互相看到对方的 DOM。
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// jsdom 没有 ResizeObserver（真实浏览器早已全量支持）：输入盒拇指与布局
// 观察依赖它，这里给最小桩（observe / unobserve / disconnect 空实现）。
class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}
if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver;
}

// jsdom 没有 CSS.escape（真实浏览器全量支持）：时间线定位查询用属性选择器
// 转义 turn_id / job_id，这里给最小实现（非字母数字 / _ / - 的字符前插反斜杠）。
if (typeof globalThis.CSS === "undefined" || typeof globalThis.CSS.escape !== "function") {
  const cssEscape = (value: string) => value.replace(/[^a-zA-Z0-9_-]/g, (ch) => `\\${ch}`);
  globalThis.CSS = { ...(globalThis.CSS ?? {}), escape: cssEscape } as typeof CSS;
}

afterEach(() => {
  cleanup();
});
