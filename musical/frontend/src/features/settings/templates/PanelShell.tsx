import { useEffect, useRef, type ReactNode } from "react";

import { ScrollViewport } from "../../../components/ScrollViewport";

import styles from "./PanelShell.module.css";

// 右栏面板骨架（Issue #122 改版定稿）：标题（固定）+ 可选副头（固定，如页签行）
// + 内容区（随内容变化、可滚动）+ 可选 footer（固定，放删除类操作）。
// 右栏三个面板（Template level / Step Info / Transition）共用同一外壳；
// 标题统一句式写法（body 11 600，对齐 Template level 原行版，
// Issue #121 决策 2：界面文字不用 mono）。

export interface PanelShellProps {
  title: string;
  /** 固定在标题与滚动内容之间的副头（如步骤面板的页签行）。 */
  subhead?: ReactNode;
  /** 固定在面板底部的 footer（删除类操作按钮）。不传则不渲染。 */
  footer?: ReactNode;
  /** 变化时滚动到内容区对应 [data-section] 区块并高亮闪烁（END 节点直达 Final reply 用）。 */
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
