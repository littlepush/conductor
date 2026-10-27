// fixture 数据态：为像素对比提供确定性状态（方案 §4.7-4）。
// 每个基准图一组固定数据，复刻设计稿示例内容；URL 参数 ?fixture=<名> 激活。
// 本文件只进 DEV 构建（dev 路由懒加载，生产构建整棵 dev 树被裁掉）。

export interface AboutFixture {
  version: string;
  protocol: string;
}

export const FIXTURE_ABOUT: AboutFixture = {
  version: "0.1.0",
  protocol: "v1",
};

const FIXTURES = {
  about: FIXTURE_ABOUT,
} as const;

export type FixtureName = keyof typeof FIXTURES;

/** 读取当前 URL 的 fixture 参数；没有或名字不认识时返回 null。 */
export function activeFixture(): FixtureName | null {
  const name = new URLSearchParams(window.location.search).get("fixture");
  if (name && name in FIXTURES) return name as FixtureName;
  return null;
}

/** fixture 态生效时给 <html> 加 data-fixture（禁用过渡动画），返回清理函数。 */
export function applyFixtureMode(): () => void {
  if (activeFixture() === null) return () => undefined;
  document.documentElement.classList.add("data-fixture");
  return () => document.documentElement.classList.remove("data-fixture");
}
