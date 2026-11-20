import { useEffect, useState } from "react";
import { Outlet } from "react-router";

import { OpenSessionSheet } from "./sessions/OpenSessionSheet";

/** Visible viewport height (CSS px); null = VisualViewport unsupported, fall
 *  back to 100dvh. */
function useVisualViewportHeight(): number | null {
  const [height, setHeight] = useState<number | null>(null);
  useEffect(() => {
    const viewport = window.visualViewport;
    if (!viewport) {
      return;
    }
    // A real soft keyboard (iOS/Android) changes the visible viewport, and
    // some browsers do not sync the layout viewport (100dvh) back after the
    // keyboard closes — the page then keeps a blank block below the content
    // and the scroll area can stay inactive (Issue #277 items 6/7, 2026-11-20).
    // Tracking the visible viewport height directly restores the shell as soon
    // as the close triggers a resize, so layout scrolls again.
    const sync = () => setHeight(Math.round(viewport.height));
    sync();
    viewport.addEventListener("resize", sync);
    viewport.addEventListener("scroll", sync);
    return () => {
      viewport.removeEventListener("resize", sync);
      viewport.removeEventListener("scroll", sync);
    };
  }, []);
  return height;
}

// /m route tree layout shell (mobile design M0):
// - height follows the visible viewport (tracks soft keyboard open/close, no
//   blank area after close); falls back to 100dvh when unsupported (follows
//   the phone URL bar collapse); bottom keeps the safe-area inset;
// - no built-in top bar: HOME top bar (logo group + badges) and the console
//   top bar (≡ title ▤ >_ ⋯) differ in structure, so each page brings its own
//   header (M0.1 adaptation spec: top bar 48, page margin 16).
export function MobileShell() {
  const viewportHeight = useVisualViewportHeight();
  return (
    <main
      style={{
        height: viewportHeight ?? "100dvh",
        display: "flex",
        flexDirection: "column",
        paddingBottom: "env(safe-area-inset-bottom)",
      }}
    >
      <Outlet />
      {/* 打开会话 bottom sheet：全局单例（HOME / 会话抽屉的 NEW SESSION 都从
          web 同款 openSession store 触发） */}
      <OpenSessionSheet />
    </main>
  );
}
