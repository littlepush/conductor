import { useRef, useState } from "react";
import { useNavigate } from "react-router";

import { Icon } from "../../components/icons";
import { IconButton } from "../../components/IconButton";
import { SkinPreview } from "../../components/SkinPreview";
import type { CustomSkin } from "../../lib/api/customSkins";
import { parseSkinFile } from "../../lib/skinFile";
import { stashImportDraft } from "../../lib/skinImportDraft";
import { useCustomSkinsStore } from "../../stores/customSkins";
import { SKINS, useUiStore, type Skin } from "../../stores/ui";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import styles from "./AppearancePage.module.css";

// zustand v5 的选择器按 Object.is 判定变化：缺键时每次返回新的 [] 会引发
// 无限重渲染（React #185），缺省值必须用模块级常量保持引用稳定。
const EMPTY_SKINS: CustomSkin[] = [];

// S3 设置 - 外观（designs/web/screens/S3-设置中心.png；musical Issue #123）：
// 八套内置皮肤卡（实时预览各自配色）+ 本服务器自定义皮肤卡（预览经运行时
// 变量注入，悬浮出现编辑铅笔）+ 两张虚线功能卡（New custom skin 进编辑器
// 新建；Import skin file 选 .skin.json 解析，成功后暂存草稿进编辑器预填，
// SAVE 才真正落库——导入是给新建表单填值的方式，不是静默创建）。
// 皮肤选中值 = 内置名或自定义 id（stores/ui.ts），切换即时生效；自定义皮肤
// 本体跟服务端走（stores/customSkins，api.md §4.8）。密度切换已于 2026-11-11
// 移除。

/** 导入识别失败的提示文案（可读，指到下一步动作）。 */
function importErrorText(kind: "parse_error" | "not_a_skin" | "version_too_new"): string {
  switch (kind) {
    case "parse_error":
      return "Could not parse the file — expected a .skin.json file.";
    case "not_a_skin":
      return "This file is not a conductor skin file.";
    case "version_too_new":
      return "This skin file was made by a newer version — upgrade the app first.";
  }
}

export function AppearancePage() {
  const navigate = useNavigate();
  const skin = useUiStore((s) => s.skin);
  const setBuiltInSkin = useUiStore((s) => s.setBuiltInSkin);
  const setCustomSkin = useUiStore((s) => s.setCustomSkin);
  const activeServer = selectActiveServer(useServersStore.getState());
  const customSkins = useCustomSkinsStore((s) =>
    activeServer ? (s.byServer[activeServer.id] ?? EMPTY_SKINS) : EMPTY_SKINS,
  );
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [importError, setImportError] = useState<string | null>(null);

  /** Import 卡的文件选择回调：解析 → 暂存草稿 → 编辑器新建模式预填。 */
  const handleImportFile = async (file: File) => {
    setImportError(null);
    const result = parseSkinFile(await file.text());
    if (result.kind !== "ok") {
      setImportError(importErrorText(result.kind));
      return;
    }
    stashImportDraft({ name: result.file.name, base_skin: result.file.base_skin, colors: result.file.colors });
    navigate("/settings/appearance/custom/new");
  };

  return (
    <div className={styles.page}>
      <div className={styles.title}>APPEARANCE</div>
      <div className={styles.subtitle}>Skin applies instantly and is remembered · sets the default for new windows</div>

      <div className={styles.cards} role="radiogroup" aria-label="Skin">
        {SKINS.map((item) => (
          <SkinCard key={item} skin={item} selected={item === skin} onSelect={() => setBuiltInSkin(item)} />
        ))}
        {customSkins.map((item) => (
          <CustomSkinCard
            key={item.id}
            skin={item}
            selected={item.id === skin}
            onSelect={() => setCustomSkin(item)}
            onEdit={() => navigate(`/settings/appearance/custom/${item.id}`)}
          />
        ))}
        <button
          type="button"
          className={styles.customCard}
          onClick={() => navigate("/settings/appearance/custom/new")}
          aria-label="New custom skin"
        >
          <Icon name="plus" size={18} className={styles.customIcon} />
          <span className={styles.customName}>New custom skin</span>
        </button>
        <button
          type="button"
          className={styles.customCard}
          onClick={() => fileInputRef.current?.click()}
          aria-label="Import skin file"
        >
          <Icon name="folder-open" size={18} className={styles.customIcon} />
          <span className={styles.customName}>Import skin file</span>
          <span className={styles.customNote}>.skin.json</span>
        </button>
        <input
          ref={fileInputRef}
          type="file"
          accept=".json,application/json"
          className={styles.importInput}
          aria-hidden="true"
          tabIndex={-1}
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) void handleImportFile(file);
          }}
        />
      </div>
      {importError !== null && <div className={styles.importError}>{importError}</div>}
    </div>
  );
}

function SkinCard({ skin, selected, onSelect }: { skin: Skin; selected: boolean; onSelect: () => void }) {
  return (
    <div
      className={`${styles.card} ${selected ? styles.selected : ""}`}
      role="radio"
      aria-checked={selected}
      tabIndex={0}
      onClick={onSelect}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onSelect();
        }
      }}
    >
      <SkinPreview skin={skin} className={styles.previewInCard} />
      <div className={styles.cardFooter}>
        <span className={styles.radio} />
        <span className={styles.cardName}>{skin[0].toUpperCase() + skin.slice(1)}</span>
        {skin === "terminal" && (
          <span className={styles.defaultBadge}>
            <Icon name="check" size={9} />
            DEFAULT
          </span>
        )}
      </div>
    </div>
  );
}

function CustomSkinCard({
  skin,
  selected,
  onSelect,
  onEdit,
}: {
  skin: CustomSkin;
  selected: boolean;
  onSelect: () => void;
  onEdit: () => void;
}) {
  return (
    <div
      className={`${styles.card} ${selected ? styles.selected : ""}`}
      role="radio"
      aria-checked={selected}
      tabIndex={0}
      onClick={onSelect}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onSelect();
        }
      }}
    >
      <SkinPreview skin={skin.id} className={styles.previewInCard} />
      <div className={styles.cardFooter}>
        <span className={styles.radio} />
        <span className={styles.cardName} title={skin.name}>
          {skin.name}
        </span>
        <IconButton
          icon="pencil"
          size={12}
          label={`Edit ${skin.name}`}
          className={styles.editButton}
          onClick={onEdit}
        />
      </div>
    </div>
  );
}
