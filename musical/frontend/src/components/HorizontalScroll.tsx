





//



import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import styles from "./HorizontalScroll.module.css";

const FADE_DELAY_MS = 1000;

interface HorizontalScrollProps {
  children: ReactNode;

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
    const trackWidth = clientWidth - 4;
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

    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      // Ignore expected cleanup failures.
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
      // Ignore expected cleanup failures.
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
