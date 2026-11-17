import { useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties, PointerEvent, WheelEvent } from "react";

import { ScrollViewport } from "../../components/ScrollViewport";
import type { SessionTimeline, TurnTimeline, VisualChunk } from "../console/timeline/model";
import {
  PROVIDER_RADIUS,
  SCENE_WIDTH,
  activeJobs,
  ballisticMotion,
  buildVisualScene,
  chunkAppearance,
  completedRecords,
  currentFinalResponse,
  currentUserInput,
  jobCounts,
  turnElapsed,
  usageRows,
  visualChunks,
} from "./model";
import type { CompletedRecord, SceneObject, SceneRegion } from "./model";
import styles from "./VisualMode.module.css";

interface VisualModeProps {
  timeline: SessionTimeline | undefined;
  now: number;
  onOpenMessage: () => void;
}

type SceneStyle = CSSProperties & { "--camera-rotation": string };
type PointStyle = CSSProperties & { "--x": string; "--y": string };
type CubeStyle = CSSProperties & {
  "--size": string;
  "--x25": string;
  "--y25": string;
  "--x50": string;
  "--y50": string;
  "--x75": string;
  "--y75": string;
  "--x100": string;
  "--y100": string;
  "--duration": string;
  "--rotation": string;
};

interface CameraState {
  zoom: number;
  rotation: number;
  panX: number;
  panY: number;
}

interface FlightChunk {
  chunk: VisualChunk;
}

function latestEntry(timeline: SessionTimeline | undefined): TurnTimeline | null {
  const id = timeline?.order[timeline.order.length - 1];
  return id ? (timeline?.turns[id] ?? null) : null;
}

function screenPoint(point: { x: number; y: number; z: number }) {
  return { x: point.x, y: point.z - point.y };
}

function ProviderCrystal({
  region,
  selected,
  onSelect,
}: {
  region: SceneRegion;
  selected: boolean;
  onSelect: () => void;
}) {
  const label = region.job.provider || region.job.agent || region.job.step_id || "Provider";
  const point = screenPoint(region.center);
  return (
    <button
      type="button"
      className={`${styles.sceneObject} ${styles.provider} ${region.active ? styles.providerActive : styles.providerStill} ${selected ? styles.selectedObject : ""}`}
      style={{ "--x": `${point.x}px`, "--y": `${point.y}px` } as PointStyle}
      aria-label={`${label}, ${region.job.status} provider job`}
      onClick={onSelect}
    >
      <span className={styles.upright}>
        <span className={styles.crystal} aria-hidden="true">
          <span className={styles.crystalFacet} />
          <span className={styles.crystalCore} />
          <span className={styles.crystalGlint} />
        </span>
        <span className={styles.objectLabel}>{label}</span>
        <span className={styles.objectStatus}>{region.job.status}</span>
      </span>
    </button>
  );
}

function TargetCrystal({ object, selected, onSelect }: { object: SceneObject; selected: boolean; onSelect: () => void }) {
  const point = screenPoint(object.position);
  return (
    <button
      type="button"
      className={`${styles.sceneObject} ${styles.target} ${styles[`target${object.kind[0].toUpperCase()}${object.kind.slice(1)}`]} ${selected ? styles.selectedObject : ""}`}
      style={{ "--x": `${point.x}px`, "--y": `${point.y}px` } as PointStyle}
      aria-label={`${object.label}, ${object.status}`}
      onClick={onSelect}
    >
      <span className={styles.upright}>
        <span className={styles.crystal} aria-hidden="true">
          <span className={styles.crystalFacet} />
          <span className={styles.crystalCore} />
          <span className={styles.crystalGlint} />
        </span>
        <span className={styles.objectLabel}>{object.label}</span>
        <span className={styles.objectStatus}>{object.status}</span>
      </span>
    </button>
  );
}

function flightMotion(source: SceneRegion, target: SceneObject) {
  const sourcePoint = { ...source.center, y: PROVIDER_RADIUS * 1.45 };
  const directionX = target.position.x - source.center.x;
  const directionZ = target.position.z - source.center.z;
  const length = Math.max(1, Math.hypot(directionX, directionZ));
  const destination = {
    x: target.position.x - (directionX / length) * (PROVIDER_RADIUS * 0.5),
    y: PROVIDER_RADIUS * 0.5,
    z: target.position.z - (directionZ / length) * (PROVIDER_RADIUS * 0.5),
  };
  sourcePoint.x += (directionX / length) * (PROVIDER_RADIUS * 0.82);
  sourcePoint.z += (directionZ / length) * (PROVIDER_RADIUS * 0.82);
  const motion = ballisticMotion(PROVIDER_RADIUS, sourcePoint, destination);
  return { sourcePoint, motion };
}

function flightStyle(chunk: VisualChunk, source: SceneRegion, target: SceneObject): CubeStyle {
  const { sourcePoint, motion } = flightMotion(source, target);
  const start = screenPoint(sourcePoint);
  const relative = motion.samples.map((sample) => {
    const point = screenPoint(sample);
    return { x: point.x - start.x, y: point.y - start.y };
  });
  const appearance = chunkAppearance(chunk.eventId);
  return {
    left: start.x,
    top: start.y,
    "--size": `${appearance.size}px`,
    "--x25": `${relative[1].x}px`,
    "--y25": `${relative[1].y}px`,
    "--x50": `${relative[2].x}px`,
    "--y50": `${relative[2].y}px`,
    "--x75": `${relative[3].x}px`,
    "--y75": `${relative[3].y}px`,
    "--x100": `${relative[4].x}px`,
    "--y100": `${relative[4].y}px`,
    "--duration": `${motion.durationMs}ms`,
    "--rotation": `${appearance.rotation + 180}deg`,
  };
}

function SurfaceCube({ chunk, target }: { chunk: VisualChunk; target: SceneObject }) {
  const appearance = chunkAppearance(chunk.eventId);
  const targetPoint = screenPoint(target.position);
  return (
    <span
      className={styles.surfaceCube}
      style={{
        left: targetPoint.x + appearance.offsetX,
        top: targetPoint.y + appearance.offsetY,
        width: appearance.size,
        height: appearance.size,
        transform: `rotate(${appearance.rotation}deg)`,
      }}
      title={chunk.text || `${chunk.role} output block`}
    />
  );
}

export function VisualMode({ timeline, now, onOpenMessage }: VisualModeProps) {
  const entry = latestEntry(timeline);
  const arenaRef = useRef<HTMLDivElement>(null);
  const recordsRef = useRef<HTMLElement>(null);
  const dragRef = useRef<{ x: number; y: number; camera: CameraState } | null>(null);
  const knownChunksRef = useRef(new Set<string>());
  const knownTurnRef = useRef<string | null>(null);
  const flightTimersRef = useRef(new Map<string, number>());
  const previousRecordIdsRef = useRef(new Set<string>());
  const recordTimerRef = useRef<number | null>(null);
  const [camera, setCamera] = useState<CameraState>({ zoom: 0.9, rotation: 0, panX: 0, panY: 0 });
  const [followLive, setFollowLive] = useState(true);
  const [selectedObjectId, setSelectedObjectId] = useState<string | null>(null);
  const [selectedRecord, setSelectedRecord] = useState<CompletedRecord | null>(null);
  const [inFlight, setInFlight] = useState<FlightChunk[]>([]);
  const [followingRecords, setFollowingRecords] = useState(true);
  const [unreadRecords, setUnreadRecords] = useState(0);
  const [recentRecordIds, setRecentRecordIds] = useState(new Set<string>());
  const [narrowDrawer, setNarrowDrawer] = useState<"messages" | "info" | null>(null);

  const scene = useMemo(() => (entry ? buildVisualScene(entry) : { regions: [], objects: [] }), [entry]);
  const records = useMemo(() => completedRecords(timeline), [timeline]);
  const currentInput = entry ? currentUserInput(entry) : null;
  const finalResponse = entry ? currentFinalResponse(entry) : null;
  const visibleRecords = currentInput ? records.filter((record) => record.id !== currentInput.id) : records;
  const chunks = entry ? visualChunks(entry) : [];
  const chunksKey = chunks.map((chunk) => chunk.eventId).join("\u0000");
  const recordsKey = visibleRecords.map((record) => record.id).join("\u0000");
  const active = entry ? activeJobs(entry) : [];
  const activeJobId = active.length === 1 ? active[0].job_id : null;
  const activeCount = active.length;
  const counts = entry ? jobCounts(entry) : {};
  const usage = entry ? usageRows(entry.turn.usage) : [];
  const reportedTotal = usage.reduce((total, row) => total + (row.value ?? 0), 0);
  const usagePartial = usage.some((row) => row.value == null);
  const waitingJobs = entry?.jobs.filter((job) => job.status === "waiting_human") ?? [];
  const waitingCount = waitingJobs.length || (entry?.turn.wait_kind || entry?.turn.waiting_request ? 1 : 0);
  const objectByMessage = useMemo(
    () => new Map(scene.objects.filter((object) => object.messageId).map((object) => [`${object.messageId}\u0000${object.kind}`, object])),
    [scene.objects],
  );
  const regionByJob = useMemo(() => new Map(scene.regions.map((region) => [region.job.job_id, region])), [scene.regions]);

  useEffect(() => {
    const currentChunks = entry ? visualChunks(entry) : [];
    const turnId = entry?.turn.turn_id ?? null;
    if (knownTurnRef.current !== turnId) {
      for (const timer of flightTimersRef.current.values()) window.clearTimeout(timer);
      flightTimersRef.current.clear();
      knownTurnRef.current = turnId;
      knownChunksRef.current = new Set(currentChunks.map((chunk) => chunk.eventId));
      setInFlight([]);
      return;
    }
    const fresh = currentChunks.filter((chunk) => !knownChunksRef.current.has(chunk.eventId)).slice(-96);
    currentChunks.forEach((chunk) => knownChunksRef.current.add(chunk.eventId));
    if (fresh.length === 0) return;
    setInFlight((current) => [...current, ...fresh.map((chunk) => ({ chunk }))].slice(-96));
    for (const chunk of fresh) {
      const target = objectByMessage.get(`${chunk.messageId}\u0000${chunk.role === "reasoning" ? "reasoning" : "message"}`);
      const source = chunk.jobId ? regionByJob.get(chunk.jobId) : null;
      const duration = target && source ? flightMotion(source, target).motion.durationMs : 0;
      const timer = window.setTimeout(() => {
        setInFlight((current) => current.filter((item) => item.chunk.eventId !== chunk.eventId));
        flightTimersRef.current.delete(chunk.eventId);
      }, duration + 120);
      flightTimersRef.current.set(chunk.eventId, timer);
    }
  }, [chunksKey, entry, objectByMessage, regionByJob]);

  useEffect(() => () => {
    for (const timer of flightTimersRef.current.values()) window.clearTimeout(timer);
    if (recordTimerRef.current != null) window.clearTimeout(recordTimerRef.current);
  }, []);

  useEffect(() => {
    const previous = previousRecordIdsRef.current;
    const added = visibleRecords.filter((record) => !previous.has(record.id)).map((record) => record.id);
    previousRecordIdsRef.current = new Set(visibleRecords.map((record) => record.id));
    if (previous.size === 0 || added.length === 0) return;
    if (followingRecords) {
      const scroller = recordsRef.current?.querySelector<HTMLElement>(".overlay-scroll");
      scroller?.scrollTo({ top: 0, behavior: "smooth" });
      setRecentRecordIds(new Set(added));
      if (recordTimerRef.current != null) window.clearTimeout(recordTimerRef.current);
      recordTimerRef.current = window.setTimeout(() => setRecentRecordIds(new Set()), 260);
    } else {
      setUnreadRecords((count) => count + added.length);
    }
  }, [recordsKey, visibleRecords, followingRecords]);

  useEffect(() => {
    if (!followLive || !entry) return;
    const frame = window.requestAnimationFrame(() => {
      if (activeJobId) {
        const region = scene.regions.find((item) => item.job.job_id === activeJobId);
        if (region) {
          setSelectedObjectId(`job:${region.job.job_id}`);
          setCamera({ zoom: 0.78, rotation: 0, panX: SCENE_WIDTH / 2 - region.center.x, panY: 315 - region.center.z });
        }
      } else {
        setCamera({ zoom: activeCount > 1 ? 0.78 : 0.86, rotation: 0, panX: 0, panY: 0 });
      }
    });
    return () => window.cancelAnimationFrame(frame);
  }, [activeCount, activeJobId, entry, followLive, scene.regions]);

  const selectForReading = () => {
    setFollowingRecords(false);
  };

  const followLatestRecords = () => {
    setFollowingRecords(true);
    setUnreadRecords(0);
    const scroller = recordsRef.current?.querySelector<HTMLElement>(".overlay-scroll");
    scroller?.scrollTo({ top: 0, behavior: "smooth" });
  };

  const focusRegion = (jobId: string) => {
    const region = regionByJob.get(jobId);
    if (!region) return;
    setFollowLive(false);
    setSelectedObjectId(`job:${jobId}`);
    setCamera({ zoom: 0.82, rotation: 0, panX: SCENE_WIDTH / 2 - region.center.x, panY: 315 - region.center.z });
  };

  const showOverview = () => {
    setFollowLive(false);
    setCamera({ zoom: scene.regions.length > 1 ? 0.78 : 0.9, rotation: 0, panX: 0, panY: 0 });
  };

  const fitScene = () => {
    setFollowLive(false);
    setCamera({ zoom: 0.7, rotation: 0, panX: 0, panY: 0 });
  };

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if ((event.target as HTMLElement).closest("[data-visual-overlay], button")) return;
    dragRef.current = { x: event.clientX, y: event.clientY, camera };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag) return;
    setFollowLive(false);
    setCamera({
      ...drag.camera,
      rotation: Math.max(-18, Math.min(18, drag.camera.rotation + (event.clientX - drag.x) * 0.04)),
      panY: drag.camera.panY + (event.clientY - drag.y) * 0.35,
    });
  };
  const onPointerUp = (event: PointerEvent<HTMLDivElement>) => {
    dragRef.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  };
  const onWheel = (event: WheelEvent<HTMLDivElement>) => {
    if ((event.target as HTMLElement).closest("[data-visual-overlay]")) return;
    setFollowLive(false);
    setCamera((value) => ({ ...value, zoom: Math.min(1.3, Math.max(0.58, value.zoom - event.deltaY * 0.0008)) }));
  };

  if (!entry) return <div className={styles.empty}>Visual mode is ready when the session has a turn.</div>;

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
      <div className={styles.horizon} aria-hidden="true" />
      <div
        className={styles.world}
        style={{
          transform: `translate3d(calc(-50% + ${camera.panX}px), calc(-50% + ${camera.panY}px), 0) scale(${camera.zoom}) rotate(${camera.rotation}deg)`,
          "--camera-rotation": `${-camera.rotation}deg`,
        } as SceneStyle}
      >
        <div className={styles.ground} aria-hidden="true" />
        {scene.regions.map((region) => (
          <ProviderCrystal
            key={region.job.job_id}
            region={region}
            selected={selectedObjectId === `job:${region.job.job_id}`}
            onSelect={() => {
              setSelectedObjectId(`job:${region.job.job_id}`);
              setFollowLive(false);
            }}
          />
        ))}
        {scene.objects.map((object) => (
          <TargetCrystal
            key={object.id}
            object={object}
            selected={selectedObjectId === object.id}
            onSelect={() => {
              setSelectedObjectId(object.id);
              setFollowLive(false);
            }}
          />
        ))}
        <div className={styles.surface} aria-label={`${chunks.length} output blocks retained`}>
          {chunks.map((chunk) => {
            const target = objectByMessage.get(`${chunk.messageId}\u0000${chunk.role === "reasoning" ? "reasoning" : "message"}`);
            return target ? <SurfaceCube key={chunk.eventId} chunk={chunk} target={target} /> : null;
          })}
        </div>
        <div className={styles.flight} aria-hidden="true">
          {inFlight.map(({ chunk }) => {
            const target = objectByMessage.get(`${chunk.messageId}\u0000${chunk.role === "reasoning" ? "reasoning" : "message"}`);
            const source = chunk.jobId ? regionByJob.get(chunk.jobId) : null;
            return target && source ? (
              <span key={chunk.eventId} className={styles.flyingCube} style={flightStyle(chunk, source, target)} />
            ) : null;
          })}
        </div>
        {scene.objects.some((object) => object.jobId == null) ? (
          <div className={styles.unassignedLabel}>UNASSIGNED OUTPUT</div>
        ) : null}
      </div>

      <div className={styles.cameraControls} data-visual-overlay>
        <button type="button" onClick={() => active[0] && focusRegion(active[0].job_id)} disabled={active.length === 0}>FOCUS</button>
        <button type="button" onClick={showOverview}>OVERVIEW</button>
        <button type="button" onClick={fitScene}>FIT</button>
        <button
          type="button"
          className={followLive ? styles.controlActive : ""}
          aria-pressed={followLive}
          onClick={() => setFollowLive((value) => !value)}
        >
          FOLLOW LIVE
        </button>
      </div>

      <div className={styles.narrowTabs} data-visual-overlay>
        <button type="button" className={narrowDrawer === "messages" ? styles.controlActive : ""} onClick={() => setNarrowDrawer((value) => value === "messages" ? null : "messages")}>MESSAGES{unreadRecords > 0 ? ` · ${unreadRecords}` : ""}</button>
        <button type="button" className={narrowDrawer === "info" ? styles.controlActive : ""} onClick={() => setNarrowDrawer((value) => value === "info" ? null : "info")}>TURN INFO</button>
      </div>

      <aside
        ref={recordsRef}
        className={`${styles.records} ${narrowDrawer === "messages" ? styles.narrowOpen : ""}`}
        data-visual-overlay
        onPointerEnter={selectForReading}
        onFocusCapture={selectForReading}
        onScrollCapture={selectForReading}
      >
        <div className={styles.overlayTitleRow}>
          <div className={styles.overlayTitle}>MESSAGES</div>
          <button type="button" className={styles.closeNarrow} onClick={() => setNarrowDrawer(null)}>CLOSE</button>
        </div>
        <div className={styles.fixedEntries}>
          <button type="button" disabled={!currentInput} onClick={() => currentInput && setSelectedRecord(currentInput)}>USER INPUT</button>
          <button type="button" disabled={!finalResponse} onClick={() => finalResponse && setSelectedRecord(finalResponse)}>FINAL RESPONSE · {finalResponse ? "READY" : "PENDING"}</button>
        </div>
        <button type="button" className={styles.followRecords} onClick={followLatestRecords}>
          {unreadRecords > 0 ? `NEW MESSAGES (${unreadRecords})` : followingRecords ? "FOLLOWING LATEST" : "RETURN TO LATEST"}
        </button>
        <ScrollViewport className={styles.recordScroll}>
          {visibleRecords.length === 0 ? <div className={styles.muted}>No completed objects yet</div> : null}
          {visibleRecords.map((record, index) => (
            <button
              type="button"
              key={record.id}
              className={`${styles.recordCard} ${recentRecordIds.has(record.id) ? styles.recordCardNew : ""}`}
              style={{ opacity: followingRecords ? Math.max(0.25, 1 - index * 0.2) : 1 }}
              onClick={() => setSelectedRecord(record)}
            >
              <span className={styles.recordMeta}>{record.kind.toUpperCase()} · {new Date(record.endedAt).toLocaleTimeString()}</span>
              <span className={styles.recordTitle}>{record.title}</span>
              <span className={styles.recordSummary}>{record.summary}</span>
            </button>
          ))}
        </ScrollViewport>
      </aside>

      <aside className={`${styles.turnSlab} ${narrowDrawer === "info" ? styles.narrowOpen : ""}`} data-visual-overlay>
        <div className={styles.overlayTitleRow}>
          <div className={styles.overlayTitle}>TURN INFO</div>
          <button type="button" className={styles.closeNarrow} onClick={() => setNarrowDrawer(null)}>CLOSE</button>
        </div>
        <ScrollViewport className={styles.turnInfoBody}>
          <div className={styles.turnInfoContent}>
          <div className={styles.statusLine}><span className={styles.statusDot} />{entry.turn.status.toUpperCase()}</div>
          <dl className={styles.facts}>
            <div><dt>TURN</dt><dd>{entry.turn.turn_id}</dd></div>
            <div><dt>TEMPLATE</dt><dd>{entry.turn.template_name || "Simple provider"}</dd></div>
            <div><dt>ELAPSED</dt><dd>{turnElapsed(entry, now)}</dd></div>
            <div><dt>REPORTED TOKENS</dt><dd>{reportedTotal > 0 || !usagePartial ? reportedTotal.toLocaleString() : "Not reported"}{usagePartial && reportedTotal > 0 ? " · Partial" : ""}</dd></div>
          </dl>
          <div className={styles.usageChart}>
            {usage.map((row) => {
              const percent = row.value != null && reportedTotal > 0 ? (row.value / reportedTotal) * 100 : 0;
              return (
                <div className={styles.usageRow} key={row.label}>
                  <div><span>{row.label}</span><strong>{row.value == null ? "Not reported" : row.value.toLocaleString()}</strong></div>
                  <span className={styles.usageTrack} aria-hidden="true"><span style={{ width: `${percent}%` }} /></span>
                </div>
              );
            })}
          </div>
          <div className={styles.jobCounts}>
            {Object.entries(counts).map(([status, count]) => <span key={status}>{status} {count}</span>)}
          </div>
          {usagePartial ? <div className={styles.partial}>PARTIAL · Missing categories were not reported.</div> : null}
          </div>
        </ScrollViewport>
      </aside>

      <div className={styles.cameraHint} data-visual-overlay>DRAG TO ORBIT · SCROLL TO ZOOM · TAB TO SELECT</div>
      {waitingCount > 0 ? (
        <div className={styles.waitingBar} data-visual-overlay>
          <span><strong>WAITING</strong> · {waitingCount} {waitingCount === 1 ? "request" : "requests"}</span>
          <button type="button" onClick={onOpenMessage}>OPEN MESSAGE</button>
        </div>
      ) : null}

      {selectedRecord ? (
        <div className={styles.detailBackdrop} data-visual-overlay onPointerDown={(event) => {
          if (event.target === event.currentTarget) setSelectedRecord(null);
        }}>
          <section className={styles.detailPanel} role="dialog" aria-modal="true" aria-label={selectedRecord.title}>
            <div className={styles.detailHead}>
              <div><span>{selectedRecord.kind.toUpperCase()}</span><strong>{selectedRecord.title}</strong></div>
              <button type="button" onClick={() => setSelectedRecord(null)}>CLOSE</button>
            </div>
            <ScrollViewport className={styles.detailScroll}>
              <pre>{selectedRecord.body || "No content reported."}</pre>
            </ScrollViewport>
            {selectedRecord.objectId ? (
              <button
                type="button"
                className={styles.locateButton}
                onClick={() => {
                  setSelectedObjectId(selectedRecord.objectId);
                  const object = scene.objects.find((item) => item.id === selectedRecord.objectId);
                  if (object?.jobId) focusRegion(object.jobId);
                  setSelectedRecord(null);
                }}
              >
                LOCATE OBJECT
              </button>
            ) : null}
          </section>
        </div>
      ) : null}
    </section>
  );
}
