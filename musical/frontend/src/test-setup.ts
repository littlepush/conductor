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

afterEach(() => {
  cleanup();
});
