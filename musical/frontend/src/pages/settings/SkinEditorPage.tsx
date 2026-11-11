import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router";

import { ApiError } from "../../lib/api/request";
import {
  SKIN_COLOR_KEYS,
  type CustomSkin,
  type SkinColorKey,
  type SkinColors,
} from "../../lib/api/customSkins";
import { Icon } from "../../components/icons";
import { ConfirmModal } from "../../components/ConfirmModal";
import { Input } from "../../components/Input";
import { Select, type SelectOption } from "../../components/Select";
import { SkinPreview } from "../../components/SkinPreview";
import { downloadSkinFile, serializeSkinFile } from "../../lib/skinFile";
import { takeImportDraft } from "../../lib/skinImportDraft";
import { SKINS, isBuiltInSkin, useUiStore } from "../../stores/ui";
import { useCustomSkinsStore } from "../../stores/customSkins";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import styles from "./SkinEditorPage.module.css";

// 缺省值用模块级常量保持引用稳定（zustand v5 按 Object.is 判定变化，
// 缺键时每次返回新数组会引发无限重渲染，React #185）。
const EMPTY_SKINS: CustomSkin[] = [];

// S3 外观页 - 自定义皮肤编辑器（musical Issue #123，designs/web 定稿图待设计侧
// 补充，实现依据为 Issue #123 方案 §4.4.7）：settings 覆盖层子路由
// /settings/appearance/custom/:skinId（new = 新建，skin_… = 编辑）。
// 左表单右预览：Name + 新建时的 Copy from 选择器 + 16 个颜色字段（四组，
// hex 文本框是唯一权威值，色块按钮开原生取色器写回 RGB 部分、8 位 alpha 保留）；
// 预览容器用内联 CSS 变量覆盖（只在编辑器内生效，非法值跳过保证不注入），
// SAVE 成功回外观页并选中新皮肤；DELETE 仅编辑态，ConfirmModal 二次确认。
// 校验：name 1-32；hex 6/8 位；服务端 skin_invalid / skin_exists 落到对应字段。

const HEX_COLOR = /^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$/;

/** 颜色字段的分组与标签（界面语言英文，句子式大小写）。 */
const COLOR_GROUPS: Array<{ title: string; keys: SkinColorKey[]; labels: Partial<Record<SkinColorKey, string>> }> = [
  {
    title: "Background",
    keys: ["bg-base", "bg-panel", "bg-elevated", "bg-inset"],
    labels: {
      "bg-base": "Base background",
      "bg-panel": "Panel background",
      "bg-elevated": "Elevated surface",
      "bg-inset": "Inset background",
    },
  },
  {
    title: "Border",
    keys: ["border-subtle", "border-strong"],
    labels: { "border-subtle": "Subtle border", "border-strong": "Strong border" },
  },
  {
    title: "Text",
    keys: ["text-primary", "text-secondary", "text-dim"],
    labels: { "text-primary": "Primary text", "text-secondary": "Secondary text", "text-dim": "Muted text" },
  },
  {
    title: "Accent & status",
    keys: ["accent", "accent-soft", "ok", "warn", "err", "err-soft", "info"],
    labels: {
      accent: "Accent",
      "accent-soft": "Accent soft",
      ok: "Success",
      warn: "Warning",
      err: "Error",
      "err-soft": "Error soft",
      info: "Info",
    },
  },
];

function allLabels(): Record<SkinColorKey, string> {
  return Object.fromEntries(COLOR_GROUPS.flatMap((group) => Object.entries(group.labels))) as Record<
    SkinColorKey,
    string
  >;
}

const LABELS = allLabels();

/** 内置皮肤的 16 变量取值（读 tokens.css 挂在 .skin-def 作用域的变量，缺省回 terminal 基板）。 */
function builtInColors(name: string): SkinColors {
  const probe = document.createElement("div");
  probe.className = "skin-def";
  probe.dataset.skin = isBuiltInSkin(name) ? name : "terminal";
  probe.style.display = "none";
  document.body.appendChild(probe);
  const computed = getComputedStyle(probe);
  const colors = Object.fromEntries(SKIN_COLOR_KEYS.map((key) => [key, computed.getPropertyValue(`--${key}`).trim()]));
  probe.remove();
  return colors as SkinColors;
}

interface FormState {
  name: string;
  /** 新建态的复制来源（内置皮肤名或已有自定义皮肤 id）；编辑态无此字段。 */
  copyFrom: string;
  colors: SkinColors;
}

export function SkinEditorPage() {
  const { skinId } = useParams<{ skinId: string }>();
  const navigate = useNavigate();
  const activeServer = selectActiveServer(useServersStore.getState());
  const serverId = activeServer?.id ?? null;
  const skinList = useCustomSkinsStore((s) => (serverId ? (s.byServer[serverId] ?? EMPTY_SKINS) : EMPTY_SKINS));
  const editing = skinId !== undefined && skinId !== "new" ? (skinList.find((item) => item.id === skinId) ?? null) : null;
  const setCustomSkin = useUiStore((s) => s.setCustomSkin);
  const removeSkin = useCustomSkinsStore((s) => s.remove);

  const [form, setForm] = useState<FormState>(() => {
    // 新建模式先取导入草稿（外观页 Import 卡解析成功后暂存，读后即清）：
    // 预填 name / colors，复制来源取文件的 base_skin（候选里没有时落回 terminal，
    // colors 已带全量值，来源只是元数据展示）
    const draft = skinId === "new" ? takeImportDraft() : null;
    if (draft !== null) {
      return {
        name: draft.name,
        copyFrom: draft.base_skin ?? "terminal",
        colors: { ...draft.colors },
      };
    }
    return {
      name: editing?.name ?? "",
      copyFrom: "terminal",
      colors: editing?.colors ?? builtInColors("terminal"),
    };
  });
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [nameError, setNameError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const isEditing = editing !== null;

  // 「复制自」候选项：八套内置 + 本服务器已有自定义皮肤（编辑态不渲染选择器）
  const copyOptions: SelectOption[] = useMemo(
    () => [
      ...SKINS.map((name) => ({ value: name, label: name })),
      ...skinList.map((item) => ({ value: item.id, label: item.name })),
    ],
    [skinList],
  );

  const invalidKeys = useMemo(
    () => SKIN_COLOR_KEYS.filter((key) => !HEX_COLOR.test(form.colors[key])),
    [form.colors],
  );
  const trimmedName = form.name.trim();
  const nameInvalid = trimmedName.length < 1 || trimmedName.length > 32;
  const canSave = !nameInvalid && invalidKeys.length === 0 && !saving && serverId !== null;

  const setColors = (colors: SkinColors) => setForm((prev) => ({ ...prev, colors }));

  /** 「复制自」切换：把来源皮肤的 16 值整体复制进表单（编辑器内即时预览）。 */
  const applyCopyFrom = (source: string) => {
    const fromList = skinList.find((item) => item.id === source);
    setForm((prev) => ({
      ...prev,
      copyFrom: source,
      colors: fromList ? { ...fromList.colors } : builtInColors(source),
    }));
  };

  /** 原生取色器写回：只写 RGB 部分，原值带 8 位 alpha 时保留后两位。 */
  const applyPicker = (key: SkinColorKey, rgbHex: string) => {
    const current = form.colors[key];
    const alpha = typeof current === "string" && HEX_COLOR.test(current) && current.length === 9 ? current.slice(7) : "";
    setColors({ ...form.colors, [key]: `${rgbHex}${alpha}` });
  };

  const save = async () => {
    if (serverId === null || !canSave) return;
    setSaving(true);
    setNameError(null);
    setFormError(null);
    try {
      const skin = isEditing
        ? await useCustomSkinsStore.getState().update(serverId, editing.id, {
            name: trimmedName,
            colors: form.colors,
          })
        : await useCustomSkinsStore.getState().create(serverId, {
            name: trimmedName,
            base_skin: form.copyFrom,
            colors: form.colors,
          });
      // 保存成功：选中新皮肤（回退与核对由 customSkins store 统一处理）并回外观页
      setCustomSkin(skin);
      navigate("/settings/appearance");
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.code === "skin_exists") {
          setNameError("This name is already taken");
        } else if (error.code === "skin_invalid") {
          setFormError(error.message);
        } else {
          setFormError(error.message);
        }
      } else {
        setFormError(error instanceof Error ? error.message : "Failed to save skin");
      }
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (serverId === null || editing === null) return;
    setSaving(true);
    try {
      await removeSkin(serverId, editing.id);
      navigate("/settings/appearance");
    } catch (error) {
      setFormError(error instanceof Error ? error.message : "Failed to delete skin");
      setConfirmDelete(false);
    } finally {
      setSaving(false);
    }
  };

  if (serverId === null) {
    return (
      <div className={styles.page}>
        <div className={styles.empty}>Add a server before managing custom skins.</div>
      </div>
    );
  }

  return (
    <div className={styles.page}>
      <div className={styles.title}>{isEditing ? "EDIT SKIN" : "NEW SKIN"}</div>
      <div className={styles.subtitle}>
        {isEditing ? `Editing ${editing.name} · colors apply to this podium` : "Copy a built-in skin and adjust any of the 16 colors"}
      </div>

      <div className={styles.columns}>
        <div className={styles.form}>
          <div className={styles.field}>
            <div className={styles.fieldLabelRow}>
              <span className={styles.fieldLabel}>Name</span>
              <span className={styles.fieldNote}>1-32 characters · unique on this podium</span>
            </div>
            <Input
              value={form.name}
              onChange={(value) => setForm((prev) => ({ ...prev, name: value }))}
              error={nameError ?? (nameInvalid && form.name.length > 0 ? "Name must be 1-32 characters" : null)}
              ariaLabel="Skin name"
            />
          </div>

          {!isEditing && (
            <div className={styles.field}>
              <div className={styles.fieldLabelRow}>
                <span className={styles.fieldLabel}>Copy from</span>
                <span className={styles.fieldNote}>all 16 colors are copied, then adjust freely</span>
              </div>
              <Select
                value={form.copyFrom}
                options={copyOptions}
                onChange={(value) => applyCopyFrom(value)}
              />
            </div>
          )}

          {COLOR_GROUPS.map((group) => (
            <div key={group.title} className={styles.group}>
              <div className={styles.groupTitle}>{group.title}</div>
              {group.keys.map((key) => {
                const value = form.colors[key] ?? "";
                const valid = HEX_COLOR.test(value);
                return (
                  <div key={key} className={styles.colorRow}>
                    <span className={styles.colorLabel}>{LABELS[key]}</span>
                    <span className={styles.colorKey}>{key}</span>
                    <input
                      type="color"
                      value={valid ? value.slice(0, 7) : "#000000"}
                      onChange={(event) => applyPicker(key, event.target.value)}
                      className={styles.picker}
                      aria-label={`${LABELS[key]} color picker`}
                    />
                    <input
                      className={`${styles.hexInput} ${valid ? "" : styles.hexInvalid}`}
                      value={value}
                      onChange={(event) => setColors({ ...form.colors, [key]: event.target.value })}
                      spellCheck={false}
                      aria-label={`${LABELS[key]} hex value`}
                    />
                  </div>
                );
              })}
            </div>
          ))}

          {formError !== null && <div className={styles.formError}>{formError}</div>}
        </div>

        <div className={styles.previewColumn}>
          <div className={styles.previewTitle}>Preview</div>
          <ColorPreview colors={form.colors} valid={invalidKeys.length === 0} />
          <div className={styles.previewNote}>
            {invalidKeys.length > 0
              ? "Fix invalid hex values to see the full preview."
              : "Preview uses the exact values from the form."}
          </div>
        </div>
      </div>

      <div className={styles.footer}>
        <button type="button" className={styles.cancelLink} onClick={() => navigate("/settings/appearance")}>
          Cancel
        </button>
        <div className={styles.footerSpacer} />
        <button
          type="button"
          className={styles.exportButton}
          onClick={() =>
            downloadSkinFile(
              serializeSkinFile({
                name: trimmedName || "skin",
                base_skin: isEditing ? editing.base_skin : form.copyFrom,
                colors: form.colors,
              }),
            )
          }
        >
          <Icon name="download" size={12} />
          Export
        </button>
        {isEditing && (
          <button type="button" className={styles.deleteButton} onClick={() => setConfirmDelete(true)} disabled={saving}>
            <Icon name="trash-2" size={12} />
            Delete
          </button>
        )}
        <button type="button" className={styles.saveButton} onClick={save} disabled={!canSave}>
          {saving ? "Saving…" : "Save"}
        </button>
      </div>

      <ConfirmModal
        open={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        title="Delete skin"
        confirmLabel="Delete"
        onConfirm={remove}
      >
        The skin &ldquo;{editing?.name}&rdquo; will be removed from this podium. Windows using it fall back to the terminal skin.
      </ConfirmModal>
    </div>
  );
}

/** 编辑器内预览：容器上以内联 CSS 变量覆盖 16 个值（合法值才注入，非法值落回当前皮肤）。 */
function ColorPreview({ colors, valid }: { colors: SkinColors; valid: boolean }) {
  const inlineVars = useMemo(() => {
    const style: Record<string, string> = {};
    for (const key of SKIN_COLOR_KEYS) {
      const value = colors[key];
      if (typeof value === "string" && HEX_COLOR.test(value)) {
        style[`--${key}`] = value;
      }
    }
    return style as React.CSSProperties;
  }, [colors]);

  return (
    <div className="skin-def" style={inlineVars} data-skin="terminal">
      <SkinPreview skin="terminal" className={styles.previewSkin} />
      <div className={styles.samples}>
        <button type="button" className={styles.samplePrimary}>Primary</button>
        <span className={styles.sampleChip}>Selected</span>
        <div className={styles.sampleInput}>Input field</div>
        <div className={styles.sampleStatuses}>
          <span className={styles.sampleDot} style={{ background: "var(--ok)" }} />
          <span className={styles.sampleDot} style={{ background: "var(--warn)" }} />
          <span className={styles.sampleDot} style={{ background: "var(--err)" }} />
          <span className={styles.sampleDot} style={{ background: "var(--info)" }} />
          <span className={valid ? styles.sampleOk : styles.sampleBad}>
            {valid ? "All values valid" : "Invalid hex values"}
          </span>
        </div>
      </div>
    </div>
  );
}
