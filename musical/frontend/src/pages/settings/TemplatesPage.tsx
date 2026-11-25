import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";

import { Button } from "../../components/Button";
import { ConfirmModal } from "../../components/ConfirmModal";
import { Icon } from "../../components/icons";
import { IconButton } from "../../components/IconButton";
import { Modal } from "../../components/Modal";
import { OfflineNotice } from "../../features/settings/OfflineNotice";
import type { FixtureHealth } from "../../features/settings/hooks";
import { useServersHealth } from "../../features/settings/hooks";
import {
  TemplateImportDialog,
  type TemplateImportDraft,
} from "../../features/settings/templates/TemplateImportDialog";
import {
  createTemplateFile,
  downloadTemplateFile,
  readTemplateFile,
  type TemplateImportContent,
} from "../../features/settings/templates/templateFile";
import {
  deleteTemplate,
  getTemplate,
  listTemplates,
} from "../../lib/api/templates";
import { ApiError } from "../../lib/api/request";
import type { Template } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { formatSessionTime } from "../../lib/format";
import { queryKeys } from "../../lib/query";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import styles from "./TemplatesPage.module.css";

// S3.2 设置 - 编排模板列表（designs/web/screens/S3.2 定稿）：
// 当前服务器的模板清单（api.md §11 GET /api/templates）。版式遵循 S3 页面标题行
// 统一规范（Issue #124）：标题行 = 标题（TEMPLATES + 计数）+ 弹性空隙 + NEW TEMPLATE
// 按钮，同行垂直居中；列头（NAME/ENTRY · STEPS · RULES · UPDATED · ACTIONS）独立成行，
// 下接分隔线与模板行（高 40、行距 15，字段右对齐列网）。
// NEW TEMPLATE → S3.3 空白画布；✎ → S3.3 载入；🗑 删除确认弹窗 DELETE（唯一删除入口）。

/** fixture 态（?fixture=s3-2）注入的页面数据。 */
export interface TemplatesPageFixture {
  health: Record<string, FixtureHealth>;
  /** 模板列表固定值（api.md §11.2 响应形态）。 */
  templates?: { items: Template[]; total: number };
}

/** 列表行展示用的模板摘要（body 里的计数与 entry）。 */
interface TemplateRow {
  name: string;
  entry: string;
  steps: number;
  rules: number;
  updatedAt: string;
}

function summarize(template: Template): TemplateRow {
  const body = template.body;
  const steps =
    typeof body.steps === "object" && body.steps !== null
      ? Object.keys(body.steps as object).length
      : 0;
  const stepsRecord =
    typeof body.steps === "object" && body.steps !== null
      ? (body.steps as Record<string, Record<string, unknown>>)
      : {};
  const rules = Object.values(stepsRecord).reduce<number>((count, step) => {
    // v4：规则只挂步骤（step.routing 单表；条目级 routing 已随协议删除）
    const routing = Array.isArray(step.routing) ? step.routing : [];
    return count + routing.length;
  }, 0);
  return {
    name: template.name,
    entry: typeof body.entry === "string" ? body.entry : "—",
    steps,
    rules,
    updatedAt: formatSessionTime(template.updated_at),
  };
}

/** NEW TEMPLATE 进画布的占位路由名：__ 前缀是服务端保留给系统模板的命名空间
 * （templates.md §2.1），真实模板不可能叫这个名字，拿来当「新建态」路由零冲突。 */
export const NEW_TEMPLATE_ROUTE = "__new__";

export function TemplatesPage() {
  const activeServer = useServersStore(selectActiveServer);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const fx = useFixture<TemplatesPageFixture>();
  const fixtureTemplates =
    fx.kind === "on" ? (fx.data.templates ?? null) : null;
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;

  const health = useServersHealth(
    activeServer ? [activeServer] : [],
    fixtureHealth,
  );
  const serverHealth = health[0] ?? { kind: "pending" as const };
  const online = serverHealth.kind === "ok";

  const templatesQuery = useQuery({
    queryKey: queryKeys.templates(activeServer?.id ?? ""),
    enabled: fixtureTemplates === null && online && activeServer !== null,
    staleTime: 5_000,
    queryFn: () => listTemplates(activeServer!),
  });

  const rows: TemplateRow[] =
    fixtureTemplates !== null
      ? fixtureTemplates.items.map(summarize)
      : templatesQuery.data
        ? templatesQuery.data.items.map(summarize)
        : [];

  const [confirming, setConfirming] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [exportingName, setExportingName] = useState<string | null>(null);
  const [includeProviderSettings, setIncludeProviderSettings] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [importDraft, setImportDraft] = useState<TemplateImportDraft | null>(
    null,
  );
  const [importContent, setImportContent] =
    useState<TemplateImportContent | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const importIdRef = useRef(0);
  const [dialogServerId, setDialogServerId] = useState(
    activeServer?.id ?? null,
  );

  useEffect(
    () =>
      useServersStore.subscribe((state, previousState) => {
        if (state.activeServerId !== previousState.activeServerId)
          importIdRef.current += 1;
      }),
    [],
  );

  if (dialogServerId !== (activeServer?.id ?? null)) {
    setDialogServerId(activeServer?.id ?? null);
    setImportDraft(null);
    setImportContent(null);
    setExportingName(null);
    setExportError(null);
  }

  const remove = async (name: string) => {
    if (!activeServer || deleting) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteTemplate(activeServer, name);
      await queryClient.invalidateQueries({
        queryKey: queryKeys.templates(activeServer.id),
      });
      setConfirming(null);
    } catch (error) {
      setDeleteError(
        error instanceof ApiError
          ? `${error.code} · ${error.message}`
          : String(error),
      );
    } finally {
      setDeleting(false);
    }
  };

  const openExport = (name: string) => {
    setExportingName(name);
    setIncludeProviderSettings(false);
    setExportError(null);
  };

  const closeExport = () => {
    if (exporting) return;
    setExportingName(null);
    setExportError(null);
  };

  const runExport = async () => {
    if (!activeServer || exportingName === null || exporting) return;
    setExporting(true);
    setExportError(null);
    try {
      const detail = await getTemplate(activeServer, exportingName);
      const file = createTemplateFile(
        { body: detail.body, canvas: detail.canvas ?? null },
        includeProviderSettings,
      );
      downloadTemplateFile(file);
      setExportingName(null);
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        void queryClient.invalidateQueries({
          queryKey: queryKeys.templates(activeServer.id),
        });
      }
      setExportError(
        error instanceof ApiError
          ? `${error.code} · ${error.message}`
          : String(error),
      );
    } finally {
      setExporting(false);
    }
  };

  const chooseImportFile = () => {
    if (!activeServer || !online) return;
    if (fileInputRef.current) fileInputRef.current.value = "";
    fileInputRef.current?.click();
  };

  const selectImportFile = async (input: HTMLInputElement) => {
    const selected = input.files?.[0];
    if (!selected || !activeServer) return;
    importIdRef.current += 1;
    const id = importIdRef.current;
    const serverId = activeServer.id;
    setImportContent(null);
    const result = await readTemplateFile(selected);
    if (
      useServersStore.getState().activeServerId !== serverId ||
      importIdRef.current !== id
    )
      return;
    setImportDraft(
      result.kind === "ok"
        ? {
            id,
            serverId,
            fileName: selected.name,
            kind: "file",
            file: result.file,
          }
        : {
            id,
            serverId,
            fileName: selected.name,
            kind: "error",
            error: result.error,
          },
    );
  };

  return (
    <div className={styles.page}>
      <div className={styles.titleRow}>
        <h1 className={styles.title}>
          TEMPLATES <span className={styles.count}>{rows.length}</span>
        </h1>
        <span className={styles.spacer} />
        <Button
          variant="ghost"
          className={styles.importButton}
          disabled={!online || activeServer === null}
          onClick={chooseImportFile}
        >
          <Icon name="plus" size={12} />
          {"\u00a0"}IMPORT
        </Button>
        <Button
          variant="primary"
          className={styles.newButton}
          onClick={() => navigate(`/settings/templates/${NEW_TEMPLATE_ROUTE}`)}
        >
          <Icon name="plus" size={12} />
          {"\u00a0"}NEW TEMPLATE
        </Button>
      </div>

      <div className={styles.grid}>
        <span className={`${styles.cellName} text-field-label`}>
          NAME / ENTRY
        </span>
        {/* 走查批 G14：列内只显示纯计数，「数量 / 上限」的旧写法被读成
            「第 n 个 / 共 16 个」；上限挪到列头 tooltip（画布状态栏校验同口径） */}
        <span className={`${styles.cellSteps} text-field-label`}>STEPS</span>
        <span className={`${styles.cellRules} text-field-label`}>RULES</span>
        <span className={`${styles.cellUpdated} text-field-label`}>
          UPDATED
        </span>
        <span className={`${styles.cellActions} text-field-label`}>
          ACTIONS
        </span>
      </div>
      <div className={styles.divider} />

      {!online && activeServer ? (
        <OfflineNotice
          serverName={activeServer.name}
          onRetry={() => {
            void queryClient.invalidateQueries({
              queryKey: queryKeys.health(activeServer.id),
            });
          }}
        />
      ) : (
        <div className={styles.rows}>
          {rows.map((row) => (
            <div key={row.name} className={styles.row} role="row">
              <span className={styles.cellName}>
                <span className={styles.name}>{row.name}</span>
                <span className={styles.entry}>entry: {row.entry}</span>
              </span>
              <span className={`${styles.cellSteps} ${styles.metric}`}>
                {row.steps}
              </span>
              <span className={`${styles.cellRules} ${styles.metric}`}>
                {row.rules}
              </span>
              <span className={`${styles.cellUpdated} ${styles.metric}`}>
                {row.updatedAt}
              </span>
              <span className={styles.cellActions}>
                <IconButton
                  icon="pencil"
                  size={13}
                  label={`edit ${row.name}`}
                  onClick={() =>
                    navigate(
                      `/settings/templates/${encodeURIComponent(row.name)}`,
                    )
                  }
                />
                <IconButton
                  icon="trash-2"
                  size={13}
                  label={`delete ${row.name}`}
                  onClick={() => {
                    setDeleteError(null);
                    setConfirming(row.name);
                  }}
                />
                <IconButton
                  icon="download"
                  size={13}
                  label={`export ${row.name}`}
                  onClick={() => openExport(row.name)}
                />
              </span>
            </div>
          ))}
          {rows.length === 0 && online && (
            <div className={styles.empty}>
              no templates yet — NEW TEMPLATE to create one
            </div>
          )}
        </div>
      )}

      {/* 删除确认（Issue #87：行内确认条改弹窗）。DELETE /api/templates/{name} 是服务端物理删除 */}
      <ConfirmModal
        open={confirming !== null}
        onClose={() => {
          setConfirming(null);
          setDeleteError(null);
        }}
        title="DELETE TEMPLATE"
        onConfirm={() => {
          if (confirming !== null) void remove(confirming);
        }}
      >
        Template "{confirming ?? ""}" will be permanently deleted from the
        server. This cannot be undone.
        {deleteError && <p role="alert">{deleteError}</p>}
      </ConfirmModal>

      <input
        ref={fileInputRef}
        className={styles.fileInput}
        type="file"
        accept=".json,application/json"
        aria-label="Choose template JSON file"
        onChange={(event) => void selectImportFile(event.currentTarget)}
      />

      <Modal
        open={exportingName !== null}
        onClose={closeExport}
        title="Export template"
        className={styles.exportModal}
        footer={
          <>
            <Button variant="ghost" disabled={exporting} onClick={closeExport}>
              Cancel
            </Button>
            <Button disabled={exporting} onClick={() => void runExport()}>
              {exporting ? "Exporting…" : "Export"}
            </Button>
          </>
        }
      >
        <div className={styles.exportBody}>
          <span className={styles.exportLabel}>Template</span>
          <span className={styles.exportName}>{exportingName ?? ""}</span>
          <label className={styles.checkboxRow}>
            <input
              type="checkbox"
              checked={includeProviderSettings}
              onChange={(event) =>
                setIncludeProviderSettings(event.currentTarget.checked)
              }
            />
            <span>Include provider settings</span>
          </label>
          <p>Include provider, agent, model and thought level selections.</p>
          <div className={styles.exportNotice}>
            <Icon name="info" size={12} />
            Credentials and server settings are never included.
          </div>
          {exportError && (
            <div className={styles.exportError} role="alert">
              {exportError}
            </div>
          )}
        </div>
      </Modal>

      {importDraft && (
        <TemplateImportDialog
          key={importDraft.id}
          draft={importDraft}
          server={activeServer}
          onCancel={() => {
            setImportDraft(null);
            setImportContent(null);
          }}
          onChooseAnotherFile={chooseImportFile}
          onReady={(content) => setImportContent(content)}
        />
      )}
      {importContent && (
        <span className={styles.importReadyMarker} data-template-import-ready />
      )}
    </div>
  );
}
