




//









import { useEffect, useId, useState } from "react";

import { useUiStore } from "../stores/ui";
import { HorizontalScroll } from "./HorizontalScroll";
import styles from "./MermaidDiagram.module.css";






const STREAM_DEBOUNCE_MS = 200;









let renderHost: HTMLDivElement | null = null;
const getRenderHost = (): HTMLDivElement => {
  if (!renderHost) {
    renderHost = document.createElement("div");
    renderHost.setAttribute("aria-hidden", "true");
    const style = renderHost.style;
    style.position = "fixed";
    style.top = "0";
    style.left = "0";
    style.width = "0";
    style.height = "0";
    style.overflow = "hidden";
    style.pointerEvents = "none";
    document.body.appendChild(renderHost);
  }
  return renderHost;
};

export function MermaidDiagram({ code }: { code: string }) {
  const skin = useUiStore((s) => s.skin);

  const domId = useId().replace(/[^a-zA-Z0-9]/g, "");


  type RenderState = { kind: "pending" } | { kind: "ok"; svg: string } | { kind: "error"; message: string };
  const [state, setState] = useState<RenderState>({ kind: "pending" });

  useEffect(() => {
    let cancelled = false;


    const timer = setTimeout(() => {
      import("mermaid")
        .then((mermaid) => {
          if (cancelled) {
            return undefined;
          }
          mermaid.default.initialize({
            startOnLoad: false,
            securityLevel: "strict",
            theme: skin === "paper" ? "neutral" : "dark",


            suppressErrorRendering: true,
          });
          return mermaid.default.render(`mermaid${domId}`, code, getRenderHost());
        })
        .then((rendered) => {
          if (!cancelled && rendered) {
            setState({ kind: "ok", svg: rendered.svg });
          }
        })
        .catch((err: unknown) => {
          if (!cancelled) {
            const message = err instanceof Error ? err.message : String(err);
            setState({ kind: "error", message: message.slice(0, 200) });
          }
        });
    }, STREAM_DEBOUNCE_MS);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [code, skin, domId]);

  if (state.kind === "ok") {
    return (
      <HorizontalScroll className={styles.figure}>
        {
}
        <div dangerouslySetInnerHTML={{ __html: state.svg }} />
      </HorizontalScroll>
    );
  }
  if (state.kind === "error") {
    return (
      <div className={styles.fallback}>
        <div className={styles.error}>✕ Failed to parse the mermaid diagram: {state.message}</div>
        <HorizontalScroll className={styles.code}>{code}</HorizontalScroll>
      </div>
    );
  }
  return <div className={styles.pending}>mermaid …</div>;
}
