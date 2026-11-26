import { useEffect, useRef, type ReactNode } from "react";

import { ScrollViewport } from "../../../components/ScrollViewport";

import styles from "./PanelShell.module.css";







export interface PanelShellProps {
  title: string;

  subhead?: ReactNode;

  footer?: ReactNode;

  focusSection?: string | null;
  focusRequest?: number;
  children: ReactNode;
}

export function PanelShell({ title, subhead, footer, focusSection, focusRequest, children }: PanelShellProps) {
  const bodyRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!focusSection) return;
    const timer = setTimeout(() => {
      const el = bodyRef.current?.querySelector(`[data-section="${focusSection}"]`);
      if (!el) return;
      el.scrollIntoView({ block: "start", behavior: "smooth" });
      let control = el.matches("input, button, [tabindex]")
        ? el
        : el.querySelector("input, button, [tabindex]");
      let sibling = el.nextElementSibling;
      while (!control && sibling && !sibling.hasAttribute("data-section")) {
        control = sibling.matches("input, button, [tabindex]")
          ? sibling
          : sibling.querySelector("input, button, [tabindex]");
        sibling = sibling.nextElementSibling;
      }
      if (control instanceof HTMLElement) control.focus({ preventScroll: true });
      el.classList.add(styles.sectionFlash);
      setTimeout(() => el.classList.remove(styles.sectionFlash), 1600);
    }, 60);
    return () => clearTimeout(timer);
  }, [focusRequest, focusSection]);

  return (
    <div className={styles.panel}>
      <div className={styles.head}>
        <span className={styles.headTitle}>{title}</span>
      </div>
      {subhead ? <div className={styles.subhead}>{subhead}</div> : null}
      <ScrollViewport className={styles.scrollBody}><div ref={bodyRef} className={styles.body}>
        {children}
      </div></ScrollViewport>
      {footer ? <div className={styles.footer}>{footer}</div> : null}
    </div>
  );
}
