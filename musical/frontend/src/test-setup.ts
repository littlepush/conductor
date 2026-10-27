// 测试公共装配：每个用例后卸载 @testing-library 渲染的组件，
// 避免用例之间互相看到对方的 DOM。
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

afterEach(() => {
  cleanup();
});
