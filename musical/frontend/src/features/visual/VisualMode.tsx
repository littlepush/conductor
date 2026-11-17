import { useEffect, useRef, useState } from "react";
import type { CSSProperties, PointerEvent, WheelEvent } from "react";

import { ScrollViewport } from "../../components/ScrollViewport";
import type { SessionTimeline, TurnTimeline } from "../console/timeline/model";
import { activeJob, completedRecords, jobCounts, usageRows, visualChunks } from "./model";
import styles from "./VisualMode.module.css";

interface VisualModeProps {
  timeline: SessionTimeline | undefined;
  now: number;
  onOpenMessage: () => void;
}

type CubeStyle = CSSProperties & { "--lane": string; "--delay": string };

function latestEntry(timeline: SessionTimeline | undefined): TurnTimeline | null {
  const id = timeline?.order[timeline.order.length - 1];
  return id ? (timeline?.turns[id] ?? null) : null;
}

function elapsed(entry: TurnTimeline, now: number): string {
  const start = entry.turn.started_at ? new Date(entry.turn.started_at).getTime() : now;
  const end = entry.turn.finished_at ? new Date(entry.turn.finished_at).getTime() : now;
  const seconds = Math.max(0, Math.floor((end - start) / 1000));
  return `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}

function Crystal({ label, active, index }: { label: string; active: boolean; index: number }) {
  return (
    <div
      className={`${styles.provider} ${active ? styles.providerActive : styles.providerPeripheral}`}
      style={{ "--provider-index": index } as CSSProperties}
      aria-label={`${label}${active ? ", active provider" : ""}`}
    >
      <span className={styles.crystal} aria-hidden="true">
        <span className={styles.crystalCore} />
        <span className={styles.crystalGlint} />
      </span>
      <span className={styles.providerLabel}>{label}</span>
    </div>
  );
}

export function VisualMode({ timeline, now, onOpenMessage }: VisualModeProps) {
  const entry = latestEntry(timeline);
  const arenaRef = useRef<HTMLDivElement>(null);
  const dragRef = useRef<{ x: number; y: number; rx: number; ry: number } | null>(null);
  const [camera, setCamera] = useState({ rx: 58, ry: 0, zoom: 1 });
  const knownChunksRef = useRef(new Set<string>());
  const knownTurnRef = useRef<string | null>(null);
  const [inFlight, setInFlight] = useState<ReturnType<typeof visualChunks>>([]);

  const current = entry ? activeJob(entry) : null;
  const jobs = entry?.jobs ?? [];
  const providers = jobs.length > 0 ? jobs : current ? [current] : [];
  const records = entry ? completedRecords(entry) : [];
  const chunks = entry ? visualChunks(entry) : [];
  const chunkKey = chunks.map((chunk) => chunk.eventId).join("\u0000");
  const counts = entry ? jobCounts(entry) : {};
  const waiting = Boolean(
    entry && (entry.turn.wait_kind || entry.turn.waiting_request || jobs.some((job) => job.status === "waiting_human")),
  );

  useEffect(() => {
    const currentChunks = entry ? visualChunks(entry) : [];
    const turnId = entry?.turn.turn_id ?? null;
    if (knownTurnRef.current !== turnId) {
      knownTurnRef.current = turnId;
      knownChunksRef.current = new Set(currentChunks.map((chunk) => chunk.eventId));
      return;
    }
    const fresh = currentChunks.filter((chunk) => !knownChunksRef.current.has(chunk.eventId)).slice(-96);
    currentChunks.forEach((chunk) => knownChunksRef.current.add(chunk.eventId));
    if (fresh.length === 0) return;
    setInFlight((current) => [...current, ...fresh].slice(-96));
    const timer = window.setTimeout(() => setInFlight([]), 2300);
    return () => window.clearTimeout(timer);
  }, [chunkKey, entry]);

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if ((event.target as HTMLElement).closest("[data-visual-overlay]")) return;
    dragRef.current = { x: event.clientX, y: event.clientY, rx: camera.rx, ry: camera.ry };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag) return;
    setCamera((value) => ({
      ...value,
      rx: Math.min(72, Math.max(38, drag.rx - (event.clientY - drag.y) * 0.12)),
      ry: drag.ry + (event.clientX - drag.x) * 0.14,
    }));
  };
  const onPointerUp = (event: PointerEvent<HTMLDivElement>) => {
    dragRef.current = null;
    event.currentTarget.releasePointerCapture(event.pointerId);
  };
  const onWheel = (event: WheelEvent<HTMLDivElement>) => {
    if ((event.target as HTMLElement).closest("[data-visual-overlay]")) return;
    setCamera((value) => ({ ...value, zoom: Math.min(1.35, Math.max(0.72, value.zoom - event.deltaY * 0.0008)) }));
  };

  if (!entry) {
    return <div className={styles.empty}>Visual mode is ready when the session has a turn.</div>;
  }

  return (
    <section
      ref={arenaRef}
      className={styles.root}
      aria-label="Visual execution view"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onWheel={onWheel}
    >
      <div className={styles.stars} aria-hidden="true" />
      <div
        className={styles.world}
        style={{ transform: `translate3d(0, 3%, 0) scale(${camera.zoom}) rotateX(${camera.rx}deg) rotateZ(${camera.ry}deg)` }}
      >
        <div className={styles.ground} aria-hidden="true" />
        {providers.map((job, index) => {
          const active = job.job_id === current?.job_id;
          return (
            <Crystal
              key={job.job_id}
              label={job.provider || job.agent || job.step_id || `provider ${index + 1}`}
              active={active}
              index={active ? 0 : index + 1}
            />
          );
        })}
        <div className={styles.surface} aria-label={`${chunks.length} output blocks retained`}>
          {chunks.slice(-42).map((chunk, index) => (
            <span
              key={chunk.eventId}
              className={styles.surfaceCube}
              style={{
                transform: `translate3d(${(index % 7 - 3) * 15}px, ${(Math.floor(index / 7) - 3) * 13}px, 8px) rotate(45deg)`,
              }}
              title={chunk.text || `${chunk.role} block`}
            />
          ))}
        </div>
        <div className={styles.flight} aria-hidden="true">
          {inFlight.map((chunk, index) => (
            <span
              key={chunk.eventId}
              className={styles.flyingCube}
              style={{
                "--lane": `${((index % 7) - 3) * 12}px`,
                "--delay": `${Math.max(-2.2, (index - inFlight.length) * 0.055)}s`,
              } as CubeStyle}
            />
          ))}
        </div>
      </div>

      <aside className={styles.records} data-visual-overlay>
        <div className={styles.overlayTitle}>COMPLETED OBJECTS</div>
        <ScrollViewport className={styles.recordScroll}>
          {records.length === 0 ? <div className={styles.muted}>No completed objects yet</div> : null}
          {records.map((record, index) => (
            <article key={record.id} className={styles.recordCard} style={{ opacity: Math.max(0.3, 1 - index * 0.08) }}>
              <div className={styles.recordMeta}>{record.kind.toUpperCase()} · {new Date(record.endedAt).toLocaleTimeString()}</div>
              <div className={styles.recordTitle}>{record.title}</div>
              <div className={styles.recordSummary}>{record.summary}</div>
            </article>
          ))}
        </ScrollViewport>
      </aside>

      <aside className={styles.turnSlab} data-visual-overlay>
        <div className={styles.overlayTitle}>TURN INFO</div>
        <div className={styles.statusLine}><span className={styles.statusDot} />{entry.turn.status.toUpperCase()}</div>
        <dl className={styles.facts}>
          <div><dt>ELAPSED</dt><dd>{elapsed(entry, now)}</dd></div>
          <div><dt>PROVIDER</dt><dd>{current?.provider || entry.turn.provider || "Not reported"}</dd></div>
          {usageRows(entry.turn.usage).map((row) => (
            <div key={row.label}><dt>{row.label}</dt><dd>{row.value == null ? "Not reported" : row.value.toLocaleString()}</dd></div>
          ))}
        </dl>
        <div className={styles.jobCounts}>
          {Object.entries(counts).map(([status, count]) => <span key={status}>{status} {count}</span>)}
        </div>
        {entry.turn.usage && usageRows(entry.turn.usage).some((row) => row.value == null) ? (
          <div className={styles.partial}>PARTIAL USAGE</div>
        ) : null}
      </aside>

      <div className={styles.cameraHint} data-visual-overlay>DRAG TO ORBIT · SCROLL TO ZOOM</div>
      {waiting ? (
        <div className={styles.waitingBar} data-visual-overlay>
          <span><strong>WAITING</strong> · Human input is available in Message mode.</span>
          <button type="button" onClick={onOpenMessage}>OPEN MESSAGE</button>
        </div>
      ) : null}
    </section>
  );
}
