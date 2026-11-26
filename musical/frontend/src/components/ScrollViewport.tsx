import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode, UIEventHandler } from "react";

import styles from "./ScrollViewport.module.css";







const FADE_DELAY_MS = 1000;

interface ScrollViewportProps {
  children: ReactNode;
  className?: string;
  onScroll?: UIEventHandler<HTMLDivElement>;
  /** Height cap in pixels: the viewport grows with its content up to the cap
   * and then scrolls (used by max-height containers such as banner snapshot
   * blocks). Without it the viewport fills its parent's height. */
  maxHeight?: number;
}

export function ScrollViewport({ children, className, maxHeight, onScroll }: ScrollViewportProps) {
  const scrollerRef = useRef<HTMLDivElement>(null);
  const thumbRef = useRef<HTMLDivElement>(null);
  const fadeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const dragging = useRef<{ startY: number; startScrollTop: number } | null>(null);
  const [thumbVisible, setThumbVisible] = useState(false);
  const [hovering, setHovering] = useState(false);

  const syncThumb = useCallback(() => {
    const scroller = scrollerRef.current;
    const thumb = thumbRef.current;
    if (!scroller || !thumb) return;
    const { clientHeight, scrollHeight, scrollTop } = scroller;
    if (scrollHeight <= clientHeight) {
      thumb.style.display = "none";
      return;
    }
    thumb.style.display = "block";
    const trackHeight = clientHeight - 4;
    const ratio = clientHeight / scrollHeight;
    const thumbHeight = Math.max(24, trackHeight * ratio);
    const maxScroll = scrollHeight - clientHeight;
    const top = 2 + (scrollTop / maxScroll) * (trackHeight - thumbHeight);
    thumb.style.height = `${thumbHeight}px`;
    thumb.style.top = `${top}px`;
  }, []);

  const reveal = useCallback(() => {
    if (fadeTimer.current) clearTimeout(fadeTimer.current);
    setThumbVisible(true);
    fadeTimer.current = setTimeout(() => setThumbVisible(false), FADE_DELAY_MS);
  }, []);


  useEffect(() => {
    const scroller = scrollerRef.current;
    if (!scroller) return;
    syncThumb();
    const observer = new ResizeObserver(syncThumb);
    observer.observe(scroller);
    const contentObserver = new MutationObserver(syncThumb);
    contentObserver.observe(scroller, { childList: true, subtree: true, characterData: true });
    document.fonts?.ready.then(syncThumb).catch(() => undefined);
    return () => {
      observer.disconnect();
      contentObserver.disconnect();
    };
  }, [syncThumb]);

  const handleScroll: UIEventHandler<HTMLDivElement> = (event) => {
    syncThumb();
    reveal();
    onScroll?.(event);
  };

  const onThumbPointerDown = (event: React.PointerEvent<HTMLDivElement>) => {
    const scroller = scrollerRef.current;
    if (!scroller) return;
    event.preventDefault();
    dragging.current = { startY: event.clientY, startScrollTop: scroller.scrollTop };
    thumbRef.current?.classList.add(styles.dragging);
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const onThumbPointerMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const scroller = scrollerRef.current;
    if (!scroller || !dragging.current) return;
    const trackHeight = scroller.clientHeight - 4;
    const ratio = scroller.clientHeight / scroller.scrollHeight;
    const thumbHeight = Math.max(24, trackHeight * ratio);
    const delta = event.clientY - dragging.current.startY;
    const maxScroll = scroller.scrollHeight - scroller.clientHeight;
    scroller.scrollTop = dragging.current.startScrollTop + (delta / (trackHeight - thumbHeight)) * maxScroll;
  };

  const onThumbPointerUp = (event: React.PointerEvent<HTMLDivElement>) => {
    dragging.current = null;
    thumbRef.current?.classList.remove(styles.dragging);
    event.currentTarget.releasePointerCapture(event.pointerId);
  };

  const capped = maxHeight != null;
  return (
    <div
      className={`${styles.viewport} ${capped ? styles.autoHeight : ""} ${className ?? ""}`}
      style={capped ? { maxHeight } : undefined}
      onMouseEnter={() => setHovering(true)}
      onMouseLeave={() => setHovering(false)}
    >
      <div
        ref={scrollerRef}
        className={`${styles.scroller} ${capped ? styles.cappedScroller : ""} overlay-scroll`}
        onScroll={handleScroll}
      >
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
