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



const EMPTY_SKINS: CustomSkin[] = [];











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
