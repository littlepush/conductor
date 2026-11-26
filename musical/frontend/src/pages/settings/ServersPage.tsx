import { useEffect, useMemo, useRef, useState } from "react";
import { useQueries, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";

import { Button } from "../../components/Button";
import { ConfirmModal } from "../../components/ConfirmModal";
import { Icon } from "../../components/icons";
import { IconButton } from "../../components/IconButton";
import {
  ServerFormDrawer,
  authFromForm,
  formValuesFromServer,
  validateForm,
  EMPTY_FORM,
  type ServerFormValues,
} from "../../features/settings/servers/ServerFormDrawer";
import { testConnection, type ProbeResult } from "../../features/settings/servers/testConnection";
import { getLastSeen } from "../../features/settings/lastSeen";
import type { FixtureHealth } from "../../features/settings/hooks";
import { useServersHealth } from "../../features/settings/hooks";
import { listProviders } from "../../lib/api/providers";
import { listSessions } from "../../lib/api/sessions";
import type { ServerEntry, SessionItem } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { formatElapsed, formatLastSeen } from "../../lib/format";
import { queryKeys } from "../../lib/query";
import { useServersStore } from "../../stores/servers";
import styles from "./ServersPage.module.css";









export interface ServersPageFixture {
  health: Record<string, FixtureHealth>;

  serversPage?: {
    latencyMs?: Record<string, number>;
    sessionsTotal?: Record<string, number>;
    providersOk?: Record<string, number>;

    activeTurns?: {
      serverId: string;
      sessionId: string;
      title: string;
      status: string;

      elapsed: string | null;
    }[];
    lastSeenText?: Record<string, string>;

    filterOpen?: boolean;

    panel?: {
      mode: "add" | "edit";
      serverId?: string;
      values?: ServerFormValues;
      testResult?: ProbeResult | null;
    } | null;

    highlightServerId?: string;
  };
}

export function ServersPage() {
  const servers = useServersStore((s) => s.servers);
  const activeServerId = useServersStore((s) => s.activeServerId);
  const setActiveServer = useServersStore((s) => s.setActiveServer);
  const addServer = useServersStore((s) => s.addServer);
  const updateServer = useServersStore((s) => s.updateServer);
  const removeServer = useServersStore((s) => s.removeServer);
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const fx = useFixture<ServersPageFixture>();
  const fixtureData = fx.kind === "on" ? (fx.data.serversPage ?? null) : null;
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;

  const health = useServersHealth(servers, fixtureHealth);


  const onlineFlags = servers.map((_, i) => health[i]?.kind === "ok");
  const sessionsQueries = useQueries({
    queries: servers.map((server, i) => ({
      queryKey: queryKeys.sessions(server.id),
      enabled: fixtureData === null && onlineFlags[i] === true,
      staleTime: 30_000,
      queryFn: () => listSessions(server),
    })),
  });
  const providersQueries = useQueries({
    queries: servers.map((server, i) => ({
      queryKey: queryKeys.providers(server.id),
      enabled: fixtureData === null && onlineFlags[i] === true,
      staleTime: 30_000,
      queryFn: () => listProviders(server),
    })),
  });

  const sessionsTotal = (index: number): number | null => {
    if (fixtureData) {
      const fixed = fixtureData.sessionsTotal?.[servers[index].id];
      return fixed === undefined ? null : fixed;
    }
    const query = sessionsQueries[index];
    return query?.isSuccess ? query.data.total : null;
  };

  const providersOk = (index: number): number | null => {
    if (fixtureData) {
      const fixed = fixtureData.providersOk?.[servers[index].id];
      return fixed === undefined ? null : fixed;
    }
    const query = providersQueries[index];
    return query?.isSuccess ? query.data.items.filter((item) => item.ok).length : null;
  };


  const [panelOpen, setPanelOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState<ServerFormValues>(EMPTY_FORM);
  const [errors, setErrors] = useState<Partial<Record<"name" | "baseUrl" | "credential", string>>>({});
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<ProbeResult | null>(null);
  const [confirmingDeleteId, setConfirmingDeleteId] = useState<string | null>(null);



  const [seededPanel, setSeededPanel] = useState<unknown>(null);
  const fixturePanel = fixtureData?.panel;
  if (fixturePanel !== seededPanel) {
    setSeededPanel(fixturePanel);
    if (fixturePanel) {
      setPanelOpen(true);
      setEditingId(fixturePanel.mode === "edit" ? (fixturePanel.serverId ?? null) : null);
      setForm(fixturePanel.values ?? EMPTY_FORM);
      setTestResult(fixturePanel.testResult ?? null);
    }
  }

  const openAdd = () => {
    setEditingId(null);
    setForm(EMPTY_FORM);
    setErrors({});
    setTestResult(null);
    setTesting(false);
    setPanelOpen(true);
  };

  const openEdit = (server: ServerEntry) => {
    setEditingId(server.id);
    setForm(formValuesFromServer(server));
    setErrors({});
    setTestResult(null);
    setTesting(false);
    setPanelOpen(true);
  };

  const editingServer = editingId ? (servers.find((s) => s.id === editingId) ?? null) : null;

  const handleTest = () => {
    const auth = authFromForm(form.authType, form.credential.trim());
    const probeTarget: ServerEntry = {
      id: "srv_probe",
      name: form.name.trim() || "probe",
      baseUrl: form.baseUrl.trim(),
      auth,
      createdAt: new Date().toISOString(),
    };
    setTesting(true);
    setTestResult(null);
    void testConnection(probeTarget)
      .then(setTestResult)
      .catch(() => setTestResult({ rest: { ok: false, line: "✕ GET /api/health · unreachable" }, ws: null }))
      .finally(() => setTesting(false));
  };

  const handleSave = () => {
    const nextErrors = validateForm({ ...form, name: form.name.trim(), baseUrl: form.baseUrl.trim() });
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) return;
    const auth = authFromForm(form.authType, form.credential.trim());
    if (editingServer) {
      updateServer(editingServer.id, { name: form.name.trim(), baseUrl: form.baseUrl.trim(), auth });
      void queryClient.invalidateQueries({ queryKey: [editingServer.id] });
    } else {
      const created = addServer({ name: form.name.trim(), baseUrl: form.baseUrl.trim(), auth });

      void queryClient.invalidateQueries({ queryKey: queryKeys.health(created.id) });
    }
    setPanelOpen(false);
  };

  const handleDelete = (server: ServerEntry) => {
    removeServer(server.id);
    setConfirmingDeleteId(null);
  };




  const [now, setNow] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1_000);
    return () => clearInterval(timer);
  }, []);

  interface TurnRow {
    serverId: string;
    serverName: string;
    sessionId: string;
    title: string;
    status: string;
    elapsed: string | null;
  }

  const turnRows = useMemo((): TurnRow[] => {
    if (fixtureData?.activeTurns) {
      return fixtureData.activeTurns.map((row) => ({
        ...row,
        serverName: servers.find((s) => s.id === row.serverId)?.name ?? row.serverId,
      }));
    }
    const rows: TurnRow[] = [];
    if (now === 0) return rows;
    servers.forEach((server, index) => {
      const query = sessionsQueries[index];
      if (!query?.isSuccess) return;
      for (const session of query.data.items as SessionItem[]) {
        const turn = session.active_turn;
        if (!turn) continue;
        rows.push({
          serverId: server.id,
          serverName: server.name,
          sessionId: session.session_id,
          title: session.title,
          status: turn.status,
          elapsed: turn.started_at ? formatElapsed(now - new Date(turn.started_at).getTime()) : null,
        });
      }
    });
    return rows;
  }, [fixtureData, servers, sessionsQueries, now]);

  const [turnFilter, setTurnFilter] = useState<string>("all");
  const visibleTurnRows = turnRows.filter((row) => turnFilter === "all" || row.serverId === turnFilter);



  const [filterOpen, setFilterOpen] = useState(false);
  const filterWrapRef = useRef<HTMLDivElement>(null);
  const [seededFilterOpen, setSeededFilterOpen] = useState<unknown>(null);
  const fixtureFilterOpen = fixtureData?.filterOpen ?? null;
  if (fixtureFilterOpen !== seededFilterOpen) {
    setSeededFilterOpen(fixtureFilterOpen);
    if (fixtureFilterOpen) {
      setFilterOpen(true);
    }
  }
  useEffect(() => {
    if (!filterOpen) {
      return;
    }
    const onPointerDown = (event: PointerEvent) => {
      if (filterWrapRef.current && !filterWrapRef.current.contains(event.target as Node)) {
        setFilterOpen(false);
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [filterOpen]);
  const serverOnline = (serverId: string): boolean => {
    const index = servers.findIndex((s) => s.id === serverId);
    return index >= 0 && health[index]?.kind === "ok";
  };

  const turnStatusLabel = (status: string): string => status.toUpperCase().replace(/_/g, " ");

  const openSession = (serverId: string, sessionId: string) => {
    navigate(`/session/${sessionId}?server=${serverId}`);
  };

  const latencyOf = (index: number): number | null => {
    const state = health[index];
    if (state?.kind === "ok") return state.latencyMs;
    if (fixtureData?.latencyMs) return fixtureData.latencyMs[servers[index].id] ?? null;
    return null;
  };

  return (
    <div className={styles.page}>
      <div className={styles.titleRow}>
        <span className={styles.title}>
          SERVERS<span className={styles.titleCount}>{servers.length}</span>
        </span>
        <span className={styles.spacer} />
        <Button variant="primary" className={styles.addButton} onClick={openAdd}>
          <Icon name="plus" size={12} />
          {"\u00a0"}ADD SERVER
        </Button>
      </div>

      <div className={styles.cardList}>
        {servers.map((server, index) => {
          const state = health[index];
          const online = state?.kind === "ok";
          const isActive = server.id === activeServerId;
          const latency = latencyOf(index);
          const sessions = online ? sessionsTotal(index) : null;
          const providers = online ? providersOk(index) : null;
          const highlighted = isActive || (panelOpen && editingId === server.id) || fixtureData?.highlightServerId === server.id;
          const lastSeenText = fixtureData?.lastSeenText?.[server.id];
          const lastSeenTs = getLastSeen(server.id);
          return (
            <div
              key={server.id}
              className={`${styles.card} ${highlighted ? styles.cardActive : ""} ${online ? "" : styles.cardOffline}`}
            >
              <span className={`${styles.dot} ${online ? styles.dotOk : state?.kind === "fail" ? styles.dotErr : styles.dotPending}`} />
              <button
                type="button"
                className={styles.nameBlock}
                onClick={() => setActiveServer(server.id)}
                title={isActive ? undefined : "Connect to this server"}
              >
                <span className={styles.nameRow}>
                  <span className={styles.name}>{server.name.toLowerCase()}</span>
                  {isActive ? (
                    <span className={styles.connectedTag}>CONNECTED</span>
                  ) : (
                    <span className={styles.connectTag}>CONNECT</span>
                  )}
                </span>
                <span className={styles.url}>{server.baseUrl}</span>
              </button>
              <div className={styles.metrics}>
                <div className={`${styles.metric} ${styles.metricVersion}`}>
                  <span className={styles.metricLabel}>VERSION</span>
                  {online && state ? (
                    <span className={styles.metricValue}>
                      v{state.info.version} <span className={styles.versionSuffix}>· p{state.info.protocol}</span>
                    </span>
                  ) : (
                    <span className={`${styles.metricValue} ${styles.valueDim}`}>—</span>
                  )}
                </div>
                <div className={`${styles.metric} ${styles.metricLatency}`}>
                  <span className={styles.metricLabel}>LATENCY</span>
                  {online && latency !== null ? (
                    <span className={`${styles.metricValue} ${styles.valueLatency}`}>{latency}ms</span>
                  ) : (
                    <span className={`${styles.metricValue} ${styles.valueDim}`}>—</span>
                  )}
                </div>
                <div className={`${styles.metric} ${styles.metricSessions}`}>
                  <span className={styles.metricLabel}>SESSIONS</span>
                  {sessions !== null ? (
                    <span className={styles.metricValue}>{sessions}</span>
                  ) : (
                    <span className={`${styles.metricValue} ${styles.valueDim}`}>—</span>
                  )}
                </div>
                <div className={`${styles.metric} ${styles.metricProviders}`}>
                  <span className={styles.metricLabel}>PROVIDERS</span>
                  {providers !== null ? (
                    <span className={styles.metricValue}>{providers} ok</span>
                  ) : (
                    <span className={`${styles.metricValue} ${styles.valueDim}`}>—</span>
                  )}
                </div>
                <div className={styles.metric}>
                  <span className={styles.metricLabel}>AUTH</span>
                  <span
                    className={`${styles.authBadge} ${
                      server.auth.type === "token"
                        ? styles.authToken
                        : server.auth.type === "basic"
                          ? styles.authBasic
                          : styles.authNone
                    }`}
                  >
                    {server.auth.type.toUpperCase()}
                  </span>
                </div>
              </div>
              <div className={styles.actions}>
                {online && state ? (
                  <span className={styles.baton}>baton {state.info.baton_version}</span>
                ) : state?.kind === "fail" ? (
                  <span className={styles.offlineText}>
                    <span className={styles.offlineErr}>offline</span>
                    <span className={styles.offlineDim}>
                      {" "}
                      · last seen {lastSeenText ?? (lastSeenTs !== null ? formatLastSeen(lastSeenTs) : "never")}
                    </span>
                  </span>
                ) : (
                  <span className={`${styles.metricValue} ${styles.valueDim}`}>—</span>
                )}
                <span className={styles.iconGroup}>
                  <IconButton
                    icon="plug"
                    size={15}
                    label="Test connection"
                    onClick={() => void queryClient.invalidateQueries({ queryKey: queryKeys.health(server.id) })}
                  />
                  <IconButton icon="pencil" size={15} label="Edit server" onClick={() => openEdit(server)} />
                  <IconButton
                    icon="trash-2"
                    size={15}
                    label="Delete server"
                    onClick={() => setConfirmingDeleteId(server.id)}
                  />
                </span>
              </div>
            </div>
          );
        })}
      </div>

      <div className={styles.turnSection}>
        <div className={styles.turnHead}>
          <span className={styles.turnTitle}>
            ALL ACTIVE TURNS<span className={styles.turnCount}>{turnRows.length}</span>
          </span>
          <span className={styles.spacer} />
          <span className={styles.turnNote}>cross-server aggregate</span>
          <div className={styles.filterWrap} ref={filterWrapRef}>
            <button
              type="button"
              className={styles.filterChip}
              aria-expanded={filterOpen}
              aria-haspopup="listbox"
              onClick={() => setFilterOpen((v) => !v)}
            >
              <Icon name="funnel" size={10} />
              <span>filter by server</span>
              <Icon name="chevron-down" size={10} />
            </button>
            {filterOpen && (
              <div className={styles.filterMenu} role="listbox" aria-label="filter by server">
                <button
                  type="button"
                  role="option"
                  aria-selected={turnFilter === "all"}
                  className={`${styles.filterOption} ${turnFilter === "all" ? styles.filterOptionSelected : ""}`}
                  onClick={() => {
                    setTurnFilter("all");
                    setFilterOpen(false);
                  }}
                >
                  <span>all servers</span>
                  {turnFilter === "all" && <Icon name="check" size={10} />}
                </button>
                {servers.map((server) => {
                  const online = serverOnline(server.id);
                  const selected = turnFilter === server.id;
                  return (
                    <button
                      key={server.id}
                      type="button"
                      role="option"
                      aria-selected={selected}
                      className={`${styles.filterOption} ${selected ? styles.filterOptionSelected : ""} ${online ? "" : styles.filterOptionOffline}`}
                      onClick={() => {
                        setTurnFilter(server.id);
                        setFilterOpen(false);
                      }}
                    >
                      <span>
                        {server.name.toLowerCase()}
                        {online ? "" : " (offline)"}
                      </span>
                      {selected && <Icon name="check" size={10} />}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </div>
        <div className={styles.turnRows}>
          {visibleTurnRows.length === 0 ? (
            <div className={styles.turnEmpty}>no active turns</div>
          ) : (
            visibleTurnRows.map((row) => (
              <button
                key={`${row.serverId}:${row.sessionId}`}
                type="button"
                className={styles.turnRow}
                onClick={() => openSession(row.serverId, row.sessionId)}
              >
                <span className={styles.turnChip}>{row.serverName.toLowerCase()}</span>
                <span className={styles.turnTitleText}>{row.title}</span>
                <span
                  className={`${styles.turnStatus} ${
                    row.status === "running"
                      ? styles.statusRunning
                      : row.status === "waiting_human"
                        ? styles.statusWaiting
                        : styles.statusOther
                  }`}
                >
                  {turnStatusLabel(row.status)}
                  {row.elapsed ? ` ${row.elapsed}` : ""}
                </span>
                <Icon name="arrow-right" size={13} className={styles.turnArrow} />
              </button>
            ))
          )}
        </div>
      </div>

      <ServerFormDrawer
        open={panelOpen}
        editing={editingServer}
        values={form}
        onValuesChange={(patch) => {
          setForm((current) => ({ ...current, ...patch }));
          setErrors({});
        }}
        errors={errors}
        testing={testing}
        testResult={testResult}
        onTest={handleTest}
        onSave={handleSave}
        onClose={() => setPanelOpen(false)}
      />

      {
}
      <ConfirmModal
        open={confirmingDeleteId !== null}
        onClose={() => setConfirmingDeleteId(null)}
        title="DELETE SERVER"
        onConfirm={() => {
          const server = servers.find((item) => item.id === confirmingDeleteId);
          if (server) handleDelete(server);
        }}
      >
        Server "{servers.find((item) => item.id === confirmingDeleteId)?.name ?? ""}" will be removed from the
        list. Sessions already created on it are not deleted.
      </ConfirmModal>
    </div>
  );
}
