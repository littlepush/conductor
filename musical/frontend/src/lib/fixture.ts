// 像素对比的 fixture 机制（方案 §4.7-4）：URL 参数 ?fixture=<名> 激活固定数据态，
// 复刻设计稿示例内容，让截图可复现。本模块只做「激活判定 + DEV 门 + 加载钩子」，
// fixture 数据本体在 ../dev/fixtures（仅 DEV 构建，动态 import 被 import.meta.env.DEV
// 门挡住，生产构建整段死代码被裁掉，产物不含 fixture 字符串，U1 已验证该模式）。

import { useEffect, useState } from "react";

/** 全部 fixture 名（新增 fixture 时在这里登记）。 */
export const FIXTURE_NAMES = [
  "about",
  "appearance",
  "providers",
  "storage",
  "s1",
  "s1-1",
  "s1-2",
  "s3-1",
  "s3-1-1",
  "s3-1-2",
  "s2-4",
  "s2",
  "s2-1",
  "s2-2",
  "s2-3",
  "s2-5",
  "s2-9",
  "s2-takeover",
  "s2-6",
  "s2-7",
  "s2-8",
  "s2-10",
  "s3-2",
  "s3-3",
  "s3-3-1",
  "s3-3-2",
  "s3-3-3",
  "s3-9",
  "s3-9-1",
  "extensions",
  "m-home",
  "m-console",
] as const;
export type FixtureName = (typeof FIXTURE_NAMES)[number];

/** 读取当前 URL 的 fixture 参数；没有或名字不认识时返回 null。 */
export function activeFixture(): FixtureName | null {
  const name = new URLSearchParams(window.location.search).get("fixture");
  if (name && (FIXTURE_NAMES as readonly string[]).includes(name)) {
    return name as FixtureName;
  }
  return null;
}

/** fixture 态生效时给 <html> 加 data-fixture（禁用过渡动画），返回清理函数。 */
export function applyFixtureMode(): () => void {
  if (activeFixture() === null) return () => undefined;
  document.documentElement.classList.add("data-fixture");
  return () => document.documentElement.classList.remove("data-fixture");
}

export type FixtureStatus<T> =
  { kind: "off" } | { kind: "loading" } | { kind: "on"; data: T };

/**
 * 页面级 fixture 钩子：URL 带 ?fixture=<名> 且 DEV 构建时，加载 dev/fixtures 里
 * 对应数据（loading → on）；否则恒为 off（生产行为零影响）。
 * 不传 name 时取当前 URL 激活的 fixture（外壳组件用， health 等跨页面数据）。
 * fixture 激活期间自动给 <html> 挂 data-fixture。
 */
export function useFixture<T>(name?: FixtureName): FixtureStatus<T> {
  // 激活条件：DEV 构建 + URL 带 ?fixture=<名>；显式传 name 的页面只在 URL
  // 名字匹配时激活（外壳不传 name，跟随 URL 任意 fixture 取 health）。
  const urlFixture = activeFixture();
  const target = name ?? urlFixture;
  const active =
    import.meta.env.DEV && target !== null && urlFixture === target;
  const [loaded, setLoaded] = useState<{
    name: FixtureName;
    data: unknown;
  } | null>(null);

  useEffect(() => {
    if (!active || target === null) return;
    let alive = true;
    const cleanupMode = applyFixtureMode();
    void import("../dev/fixtures")
      .then((module) => {
        const entry = module.getFixture(target);
        if (!alive || !entry) return;
        // seed（如注入服务器清单 / 设定密度）必须在 setState 前完成，
        // 保证子组件首次渲染就能读到种子数据
        entry.apply?.();
        setLoaded({ name: target, data: entry.data });
      })
      .catch(() => undefined);
    return () => {
      alive = false;
      cleanupMode();
    };
  }, [active, target]);

  if (!active || target === null) return { kind: "off" };
  if (loaded?.name !== target) return { kind: "loading" };
  return { kind: "on", data: loaded.data as T };
}
