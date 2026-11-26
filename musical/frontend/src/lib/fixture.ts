




import { useEffect, useState } from "react";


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


export function activeFixture(): FixtureName | null {
  const name = new URLSearchParams(window.location.search).get("fixture");
  if (name && (FIXTURE_NAMES as readonly string[]).includes(name)) {
    return name as FixtureName;
  }
  return null;
}


export function applyFixtureMode(): () => void {
  if (activeFixture() === null) return () => undefined;
  document.documentElement.classList.add("data-fixture");
  return () => document.documentElement.classList.remove("data-fixture");
}

export type FixtureStatus<T> =
  { kind: "off" } | { kind: "loading" } | { kind: "on"; data: T };







export function useFixture<T>(name?: FixtureName): FixtureStatus<T> {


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
