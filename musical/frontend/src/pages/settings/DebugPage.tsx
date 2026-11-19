import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "../../components/Button";
import { Icon } from "../../components/icons";
import { Input } from "../../components/Input";
import { MENU_PANEL_MAX_HEIGHT } from "../../components/menuPanel";
import { showToast } from "../../components/toastStore";
import type { FixtureHealth } from "../../features/settings/hooks";
import {
  joinDirPath,
  lastSegmentOf,
  parentDirectoryOf,
} from "../../features/open-session/match";
import { listServerDirectories } from "../../lib/api/fs";
import { ApiError } from "../../lib/api/request";
import type { ServerEntry, WebrootSettings } from "../../lib/api/types";
import { getWebroot, putWebroot } from "../../lib/api/webroot";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import { LOCAL_SERVER_ID, useServersStore } from "../../stores/servers";
import styles from "./DebugPage.module.css";

// S3.9 Settings - Debug (designs/web/screens/S3.9-settings-debug.png,
// S3.9.1-debug-states.png; work item #271). A single WEB ROOT section: the
// current directory, a directory input with server directory candidates
// (reusing the S1 completion matching and GET /api/fs; picking a candidate
// only fills the input, it never saves and never touches recent workdirs),
// SAVE / RESET buttons, and the read-only startup directory.
// SAVE sends PUT /api/settings/webroot to the local server only — the
// entry created for the podium serving this page — never to any other
// server, and no request fires when that entry is missing (the page shows
// a notice instead). On success the current directory updates and a toast
// asks for a reload; on failure the input keeps its value and the API
// error shows. Reset submits startup_path through the same PUT in one
// click. Both buttons are disabled while a submit is running.

/** Toast text after a successful save (S3.9.1 board). */
export const WEBROOT_SAVED_TOAST = "Web root updated. Reload the page to use it.";
/** Note under the section (S3.9 board). */
const PAGE_NOTE = "Temporary setting. Restarting podium restores the startup directory.";

/** Fixture data for the s3-9 visual target. */
export interface DebugFixture {
  health: Record<string, FixtureHealth>;
  webroot: WebrootSettings;
}

export function DebugPage() {
  const servers = useServersStore((s) => s.servers);
  const fx = useFixture<DebugFixture>("s3-9");
  // Do not render while the fixture loads: the shell version would flash.
  if (fx.kind === "loading") return null;
  const fixtureData = fx.kind === "on" ? fx.data : null;

  return <DebugBody servers={servers} fixtureData={fixtureData} />;
}

/** Whether baseUrl refers to the given origin, compared by URL semantics
 * (scheme and host case, default ports, and trailing slashes all
 * normalize). A baseUrl that does not parse never matches. */
function sameOrigin(baseUrl: string, origin: string): boolean {
  try {
    return new URL(baseUrl).origin === origin;
  } catch {
    return false;
  }
}

/**
 * The local server entry of the podium serving this page. Debug only
 * targets the local server: requests must not go to any other entry, and
 * no synthetic entry is created when it is missing. The entry may store a
 * path (e.g. http://host/web); the API still lives at the serving
 * podium's root, so the returned entry keeps the stored auth but
 * rewrites baseUrl to the origin.
 */
function resolveLocalServer(servers: ServerEntry[], origin: string): ServerEntry | null {
  const entry = servers.find((server) => server.id === LOCAL_SERVER_ID);
  if (entry === undefined || !sameOrigin(entry.baseUrl, origin)) return null;
  return { ...entry, baseUrl: origin };
}

export function DebugBody({
  servers,
  fixtureData,
}: {
  servers: ServerEntry[];
  fixtureData: DebugFixture | null;
}) {
  const queryClient = useQueryClient();
  const localServer = useMemo(
    () => resolveLocalServer(servers, window.location.origin),
    [servers],
  );

  const fixtureWebroot = fixtureData?.webroot ?? null;
  const webrootQuery = useQuery({
    queryKey: queryKeys.webroot(localServer?.id ?? "none"),
    enabled: localServer !== null && fixtureWebroot === null,
    retry: 0,
    queryFn: () => getWebroot(localServer as ServerEntry),
  });

  const current = fixtureWebroot ?? (webrootQuery.isSuccess ? webrootQuery.data : null);
  const loadError =
    fixtureWebroot === null
      ? localServer === null
        ? "local server entry not found"
        : webrootQuery.isError
          ? webrootQuery.error instanceof Error
            ? webrootQuery.error.message
            : String(webrootQuery.error)
          : null
      : null;

  const [input, setInput] = useState("");
  const [seeded, setSeeded] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  // Candidates recompute on every input change; without this dismissal flag
  // a picked candidate would immediately reopen the list (same pattern as
  // the S1 completionDismissed).
  const [completionDismissed, setCompletionDismissed] = useState(false);

  // Fill the input with the current directory on first load (the React-
  // sanctioned adjust-state-during-render pattern). User edits win after.
  if (current !== null && !seeded) {
    setSeeded(true);
    setInput(current.path);
  }

  // ---- Directory candidates: the S1 matching rules against GET /api/fs
  //      (parent directory of the input prefix, dirs only). When the listing
  //      fails the group hides entirely. ----
  const parentDir = parentDirectoryOf(input);
  const inputSegment = lastSegmentOf(input);
  const dirsQuery = useQuery({
    queryKey: [localServer?.id ?? "none", "server-fs-dirs", parentDir ?? ""],
    enabled: localServer !== null && fixtureWebroot === null && parentDir !== null,
    retry: 0,
    staleTime: 60_000,
    queryFn: () => listServerDirectories(localServer as ServerEntry, parentDir as string),
  });
  const serverDirs = useMemo((): string[] | null => {
    if (fixtureWebroot !== null) return null;
    if (!dirsQuery.isSuccess) return null;
    return dirsQuery.data.entries
      .filter((entry) => entry.type === "dir")
      .filter((entry) => !inputSegment || entry.name.toLowerCase().startsWith(inputSegment))
      .map((entry) => joinDirPath(parentDir as string, entry.name));
  }, [fixtureWebroot, dirsQuery.isSuccess, dirsQuery.data, inputSegment, parentDir]);

  const saveMutation = useMutation({
    mutationFn: (path: string) => putWebroot(localServer as ServerEntry, path),
    onSuccess: (data) => {
      queryClient.setQueryData(queryKeys.webroot(localServer?.id ?? "none"), data);
      setSaveError(null);
      setInput(data.path);
      showToast(WEBROOT_SAVED_TOAST);
    },
    onError: (error) => {
      // Keep the input; show the API error in the app's error format.
      setSaveError(error instanceof ApiError ? `${error.code} · ${error.message}` : String(error));
    },
  });
  const busy = saveMutation.isPending;

  const save = () => {
    if (localServer === null || busy) return;
    saveMutation.mutate(input.trim());
  };
  const reset = () => {
    if (localServer === null || busy || current === null) return;
    saveMutation.mutate(current.startup_path);
  };

  return (
    <div className={styles.page}>
      <div className={styles.title}>DEBUG</div>
      {loadError !== null ? (
        <div className={styles.loadError} role="alert">
          ✕ {loadError}
        </div>
      ) : current === null ? null : (
        <WebRootSection
          currentDir={current.path}
          startupDir={current.startup_path}
          input={input}
          onInputChange={(value) => {
            setInput(value);
            setCompletionDismissed(false);
          }}
          saveError={saveError}
          submitting={busy}
          completionDirs={serverDirs}
          completionDismissed={completionDismissed}
          onPickDir={(dir) => {
            setInput(dir);
            setCompletionDismissed(true);
          }}
          onSave={save}
          onReset={reset}
        />
      )}
    </div>
  );
}

export interface WebRootSectionProps {
  currentDir: string;
  startupDir: string;
  input: string;
  onInputChange: (value: string) => void;
  saveError: string | null;
  submitting: boolean;
  /** null = the directory listing is unavailable (the group hides). */
  completionDirs: string[] | null;
  completionDismissed: boolean;
  onPickDir: (dir: string) => void;
  onSave: () => void;
  onReset: () => void;
  /** Narrow panel layout for the S3.9.1 state board: actions share the input row. */
  compact?: boolean;
}

/** The WEB ROOT section: current directory, directory input with candidates,
 * SAVE / RESET, and the startup directory. */
export function WebRootSection({
  currentDir,
  startupDir,
  input,
  onInputChange,
  saveError,
  submitting,
  completionDirs,
  completionDismissed,
  onPickDir,
  onSave,
  onReset,
  compact = false,
}: WebRootSectionProps) {
  const completionVisible =
    !completionDismissed && completionDirs !== null && completionDirs.length > 0;
  return (
    <div className={`${styles.section} ${compact ? styles.compact : ""}`}>
      <div className={styles.sectionLabel}>WEB ROOT</div>
      <div className={styles.dirRow}>
        <span className={styles.dirLabel}>Current directory</span>
        <span className={styles.dirValue} title={currentDir}>
          {currentDir}
        </span>
      </div>
      <div className={styles.fieldLabel}>Directory</div>
      <div className={styles.inputRow}>
        <div className={styles.fieldArea}>
          <Input
            value={input}
            onChange={onInputChange}
            error={saveError}
            errorClassName={saveError ? styles.saveErrorText : undefined}
            errorPrefix=""
            ariaLabel="directory"
          />
          {completionVisible && <DirCompletion dirs={completionDirs} onPick={onPickDir} />}
        </div>
        <div className={styles.actions}>
          <Button variant="ghost" disabled={submitting} onClick={onReset}>
            RESET
          </Button>
          <Button
            variant="primary"
            className={submitting ? styles.saveBusy : undefined}
            disabled={submitting}
            onClick={onSave}
          >
            SAVE
          </Button>
        </div>
      </div>
      <div className={`${styles.dirRow} ${styles.startupRow} ${saveError ? styles.startupAfterError : ""}`}>
        <span className={styles.dirLabel}>Startup directory</span>
        <span className={styles.dirValue} title={startupDir}>
          {startupDir}
        </span>
      </div>
      <div className={styles.note}>{PAGE_NOTE}</div>
    </div>
  );
}

/** Last path segment of a candidate (its directory name); the root has no
 * name and is returned as is. */
function dirName(dir: string): string {
  const trimmed = dir.replace(/\/+$/, "");
  return trimmed === "" ? dir : (trimmed.split("/").pop() as string);
}

/** Directory candidate list (S3.9.1 CANDIDATES board): no group header, no
 * footer, one row per directory = name + full path. Expands in flow and
 * pushes the content below it down. */
function DirCompletion({ dirs, onPick }: { dirs: string[]; onPick: (dir: string) => void }) {
  return (
    <div className={styles.completion} role="listbox">
      <div
        className={`${styles.completionScroll} overlay-scroll`}
        style={{ maxHeight: MENU_PANEL_MAX_HEIGHT }}
      >
        {dirs.map((dir, index) => (
          <button
            key={dir}
            type="button"
            role="option"
            aria-selected={index === 0}
            className={`${styles.completionRow} ${index === 0 ? styles.active : ""}`}
            onClick={() => onPick(dir)}
          >
            <Icon name="folder" size={13} className={styles.folderIcon} />
            <span className={styles.rowName}>{dirName(dir)}</span>
            <span className={styles.rowPath} title={dir}>
              {dir}
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}
