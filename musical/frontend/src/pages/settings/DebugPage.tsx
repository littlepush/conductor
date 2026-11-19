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
import { useServersStore } from "../../stores/servers";
import styles from "./DebugPage.module.css";

// S3.9 设置 - Debug（designs/web/screens/S3.9-settings-debug.png、
// S3.9.1-debug-states.png；work item #271）：只有 WEB ROOT 一项——当前目录、
// 目录输入（复用 S1 的目录补全：GET /api/fs 只列目录，点选候选只填输入框，
// 不自动保存、也不改最近工作目录）、SAVE / RESET 与只读启动目录。
// SAVE = PUT /api/settings/webroot（服务端在写入处检查目录，400 时当前值不变；
// 成功后弹轻提示，失败后保留输入并展示接口错误）；RESET = 一次点击把
// startup_path 作为普通 path 提交同一个 PUT。请求始终发给提供页面的
// podium（baseUrl 与页面 origin 相同的服务器条目）。

/** 保存成功的轻提示文案（S3.9.1 定稿，真实页与状态画板共用）。 */
export const WEBROOT_SAVED_TOAST = "Web root updated. Reload the page to use it.";
/** 页面底部说明文字（S3.9 定稿）。 */
const PAGE_NOTE = "Temporary setting. Restarting podium restores the startup directory.";

/** s3-9 测试数据注入的页面数据。 */
export interface DebugFixture {
  health: Record<string, FixtureHealth>;
  webroot: WebrootSettings;
}

export function DebugPage() {
  const servers = useServersStore((s) => s.servers);
  const fx = useFixture<DebugFixture>("s3-9");
  // 测试数据加载期间不渲染：种子没进 store 前顶栏版本号会闪
  if (fx.kind === "loading") return null;
  const fixtureData = fx.kind === "on" ? fx.data : null;

  return <DebugBody servers={servers} fixtureData={fixtureData} />;
}

function DebugBody({
  servers,
  fixtureData,
}: {
  servers: ServerEntry[];
  fixtureData: DebugFixture | null;
}) {
  const queryClient = useQueryClient();
  // 提供页面的 podium = baseUrl 与页面 origin 相同的条目（token 引导后该
  // 条目自带鉴权头）。找不到（清单被改乱）时不发请求，SAVE / RESET 禁用。
  const servingServer = useMemo(
    () => servers.find((server) => server.baseUrl === window.location.origin) ?? null,
    [servers],
  );

  const fixtureWebroot = fixtureData?.webroot ?? null;
  const webrootQuery = useQuery({
    queryKey: queryKeys.webroot(servingServer?.id ?? ""),
    enabled: servingServer !== null && fixtureWebroot === null,
    retry: 0,
    queryFn: () => getWebroot(servingServer as ServerEntry),
  });

  const current = fixtureWebroot ?? (webrootQuery.isSuccess ? webrootQuery.data : null);
  const loadError =
    fixtureWebroot === null && webrootQuery.isError
      ? webrootQuery.error instanceof Error
        ? webrootQuery.error.message
        : String(webrootQuery.error)
      : null;

  const [input, setInput] = useState("");
  const [seeded, setSeeded] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  // 点选候选后收起的标记：新输入会让候选重算而复弹，没有这个标记浮层关不掉
  //（同 S1 的 completionDismissed 口径）。
  const [completionDismissed, setCompletionDismissed] = useState(false);

  // 首次拿到当前值时把输入框填为当前目录（渲染期派生调整，React 官方模式）；
  // 之后只跟随用户输入，查询刷新不再覆盖。
  if (current !== null && !seeded) {
    setSeeded(true);
    setInput(current.path);
  }

  // ---- 目录候选（复用 S1 匹配口径：按输入前缀的父目录查 GET /api/fs，
  //      只列目录；接口失败时该组整体隐藏） ----
  const parentDir = parentDirectoryOf(input);
  const inputSegment = lastSegmentOf(input);
  const dirsQuery = useQuery({
    queryKey: [servingServer?.id ?? "", "server-fs-dirs", parentDir ?? ""],
    enabled: servingServer !== null && fixtureWebroot === null && parentDir !== null,
    retry: 0,
    staleTime: 60_000,
    queryFn: () => listServerDirectories(servingServer as ServerEntry, parentDir as string),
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
    mutationFn: (path: string) => putWebroot(servingServer as ServerEntry, path),
    onSuccess: (data) => {
      queryClient.setQueryData(queryKeys.webroot(servingServer?.id ?? ""), data);
      setSaveError(null);
      setInput(data.path);
      showToast(WEBROOT_SAVED_TOAST);
    },
    onError: (error) => {
      // 失败保留输入；错误按现有接口错误格式展示（code · message）
      setSaveError(error instanceof ApiError ? `${error.code} · ${error.message}` : String(error));
    },
  });
  const busy = saveMutation.isPending;

  const save = () => {
    if (servingServer === null || busy) return;
    saveMutation.mutate(input.trim());
  };
  const reset = () => {
    if (servingServer === null || busy || current === null) return;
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
          actionsDisabled={servingServer === null}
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
  /** 没有可提供页面的服务器时禁用 SAVE / RESET。 */
  actionsDisabled: boolean;
  /** null = 目录列举不可用（候选组整体隐藏）。 */
  completionDirs: string[] | null;
  completionDismissed: boolean;
  onPickDir: (dir: string) => void;
  onSave: () => void;
  onReset: () => void;
  /** 窄面板版式（S3.9.1 状态画板用）：SAVE / RESET 与输入同一行。 */
  compact?: boolean;
}

/** WEB ROOT 区段：当前目录、目录输入（带候选浮层）、SAVE / RESET、启动目录。 */
export function WebRootSection({
  currentDir,
  startupDir,
  input,
  onInputChange,
  saveError,
  submitting,
  actionsDisabled,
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
            ariaLabel="directory"
            disabled={submitting}
          />
          {completionVisible && <DirCompletion dirs={completionDirs} onPick={onPickDir} />}
        </div>
        <div className={styles.actions}>
          <Button variant="ghost" disabled={submitting || actionsDisabled} onClick={onReset}>
            RESET
          </Button>
          <Button variant="primary" disabled={submitting || actionsDisabled} onClick={onSave}>
            SAVE
          </Button>
        </div>
      </div>
      <div className={`${styles.dirRow} ${styles.startupRow}`}>
        <span className={styles.dirLabel}>Startup directory</span>
        <span className={styles.dirValue} title={startupDir}>
          {startupDir}
        </span>
      </div>
      <div className={styles.note}>{PAGE_NOTE}</div>
    </div>
  );
}

/** 候选路径的最后一段（目录名）；根目录没有名字，返回原样。 */
function dirName(dir: string): string {
  const trimmed = dir.replace(/\/+$/, "");
  return trimmed === "" ? dir : (trimmed.split("/").pop() as string);
}

/** 目录候选浮层（S3.9.1 定稿）：只有 SERVER DIRS 一组，行内 = 目录名 + 完整路径。 */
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
