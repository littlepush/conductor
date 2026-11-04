// 横向滚动容器（design-spec.md §三「滚动条」一节的横向版）：代码块、宽图横向
// 超出时，原生滚动条会露出白底（2026-11-04 用户截图反馈），这里换成与
// ScrollViewport 同一规格的覆盖式滚动条：默认隐藏；滚动中或悬停时淡入；停止
// 滚动约 1 秒后淡出；只有滑块没有轨道；滑块高 8（悬停/拖拽 10）、圆角 4、
// border-strong 60% 透明度（悬停 100%）；不占布局高度（原生滚动条隐藏，滑块
// 是绝对定位的覆盖层）。支持拖拽滑块滚动。
//
// 用法：把原来「overflow-x: auto」的容器改成本组件，外观类（底色、内边距、
// 圆角、外边距）通过 className 挂在滚动容器上，横向溢出交给本组件处理。

import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import styles from "./HorizontalScroll.module.css";

const FADE_DELAY_MS = 1000;

interface HorizontalScrollProps {
  children: ReactNode;
  /** 滚动容器的外观类：底色 / 内边距 / 圆角 / 外边距等，横向溢出由本组件接管 */
  className?: string;
}

export function HorizontalScroll({ children, className }: HorizontalScrollProps) {
  const scrollerRef = useRef<HTMLDivElement>(null);
  const thumbRef = useRef<HTMLDivElement>(null);
  const fadeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const dragging = useRef<{ startX: number; startScrollLeft: number } | null>(null);
  const [thumbVisible, setThumbVisible] = useState(false);
  const [hovering, setHovering] = useState(false);

  const syncThumb = useCallback(() => {
    const scroller = scrollerRef.current;
    const thumb = thumbRef.current;
    if (!scroller || !thumb) return;
    const { clientWidth, scrollWidth, scrollLeft } = scroller;
    if (scrollWidth <= clientWidth) {
      thumb.style.display = "none";
      return;
    }
    thumb.style.display = "block";
    const trackWidth = clientWidth - 4; /* 左右各留 2px 内缩 */
    const ratio = clientWidth / scrollWidth;
    const thumbWidth = Math.max(24, trackWidth * ratio);
    const maxScroll = scrollWidth - clientWidth;
    const left = 2 + (scrollLeft / maxScroll) * (trackWidth - thumbWidth);
    thumb.style.width = `${thumbWidth}px`;
    thumb.style.left = `${left}px`;
  }, []);

  const reveal = useCallback(() => {
    if (fadeTimer.current) clearTimeout(fadeTimer.current);
    setThumbVisible(true);
    fadeTimer.current = setTimeout(() => setThumbVisible(false), FADE_DELAY_MS);
  }, []);

  // 尺寸或内容变化时重新计算滑块（字体加载完也会触发一次）
  useEffect(() => {
    const scroller = scrollerRef.current;
    if (!scroller) return;
    syncThumb();
    const observer = new ResizeObserver(syncThumb);
    observer.observe(scroller);
    document.fonts?.ready.then(syncThumb).catch(() => undefined);
    return () => observer.disconnect();
  }, [syncThumb]);

  const handleScroll = () => {
    syncThumb();
    reveal();
  };

  const onThumbPointerDown = (event: React.PointerEvent<HTMLDivElement>) => {
    const scroller = scrollerRef.current;
    if (!scroller) return;
    event.preventDefault();
    dragging.current = { startX: event.clientX, startScrollLeft: scroller.scrollLeft };
    thumbRef.current?.classList.add(styles.dragging);
    // setPointerCapture 在 jsdom 无实现，测试环境直接派发事件即可
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      /* 环境不支持时跳过捕获 */
    }
  };

  const onThumbPointerMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const scroller = scrollerRef.current;
    if (!scroller || !dragging.current) return;
    const trackWidth = scroller.clientWidth - 4;
    const ratio = scroller.clientWidth / scroller.scrollWidth;
    const thumbWidth = Math.max(24, trackWidth * ratio);
    const delta = event.clientX - dragging.current.startX;
    const maxScroll = scroller.scrollWidth - scroller.clientWidth;
    scroller.scrollLeft = dragging.current.startScrollLeft + (delta / (trackWidth - thumbWidth)) * maxScroll;
  };

  const onThumbPointerUp = (event: React.PointerEvent<HTMLDivElement>) => {
    dragging.current = null;
    thumbRef.current?.classList.remove(styles.dragging);
    try {
      event.currentTarget.releasePointerCapture(event.pointerId);
    } catch {
      /* 环境不支持时跳过释放 */
    }
  };

  return (
    <div className={styles.host} onMouseEnter={() => setHovering(true)} onMouseLeave={() => setHovering(false)}>
      <div ref={scrollerRef} className={`${styles.scroller} overlay-scroll ${className ?? ""}`} onScroll={handleScroll}>
        {children}
      </div>
      <div
        ref={thumbRef}
        className={`${styles.thumb} ${thumbVisible || hovering ? "" : styles.hidden}`}
        onPointerDown={onThumbPointerDown}
        onPointerMove={onThumbPointerMove}
        onPointerUp={onThumbPointerUp}
      />
    </div>
  );
}
