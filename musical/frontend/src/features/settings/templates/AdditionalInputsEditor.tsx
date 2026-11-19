import { useEffect, useRef, useState } from "react";

import { Icon } from "../../../components/icons";
import { IconButton } from "../../../components/IconButton";
import { Input } from "../../../components/Input";
import { Select } from "../../../components/Select";
import { buildArtifactChoices } from "./ArtifactPicker";
import { reorderValues } from "./ListEditor";
import type { TemplateDraft } from "./model";
import styles from "./AdditionalInputsEditor.module.css";

interface AdditionalInputsEditorProps {
  draft: TemplateDraft;
  excludeStepId: string;
  values: string[];
  titles: Record<string, string>;
  titleErrors?: Record<string, string>;
  onChange: (values: string[], titles: Record<string, string>) => void;
}

/** Escape the heading exactly as the prompt renderer does. */
export function escapeAdditionalInputTitle(title: string): string {
  return Array.from(title, (character) => {
    const codePoint = character.codePointAt(0) ?? 0;
    const isAsciiPunctuation =
      (codePoint >= 0x21 && codePoint <= 0x2f) ||
      (codePoint >= 0x3a && codePoint <= 0x40) ||
      (codePoint >= 0x5b && codePoint <= 0x60) ||
      (codePoint >= 0x7b && codePoint <= 0x7e);
    return isAsciiPunctuation ? `\\${character}` : character;
  }).join("");
}

/** Ordered editor for the additional artifacts included in a step prompt. */
export function AdditionalInputsEditor({
  draft,
  excludeStepId,
  values,
  titles,
  titleErrors = {},
  onChange,
}: AdditionalInputsEditorProps) {
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const pendingFocusKey = useRef<string | null>(null);
  const titleInputs = useRef(new Map<string, HTMLInputElement>());
  const choices = buildArtifactChoices(draft, excludeStepId);
  const choiceByKey = new Map(choices.map((choice) => [choice.key, choice]));
  const available = choices.filter((choice) => !values.includes(choice.key));

  useEffect(() => {
    if (pendingFocusKey.current === null) return;
    const input = titleInputs.current.get(pendingFocusKey.current);
    if (!input) return;
    input.focus();
    pendingFocusKey.current = null;
  }, [values]);

  const move = (from: number, to: number) => {
    onChange(reorderValues(values, from, to), titles);
  };

  const remove = (key: string) => {
    const nextTitles = { ...titles };
    delete nextTitles[key];
    onChange(values.filter((value) => value !== key), nextTitles);
  };

  const setTitle = (key: string, title: string) => {
    const nextTitles = { ...titles };
    if (title === "") delete nextTitles[key];
    else nextTitles[key] = title;
    onChange(values, nextTitles);
  };

  const add = (key: string) => {
    pendingFocusKey.current = key;
    onChange([...values, key], titles);
  };

  return (
    <div className={styles.editor}>
      {values.length === 0 && <div className={styles.empty}>No additional inputs selected.</div>}
      <div className={styles.items}>
        {values.map((key, index) => {
          const choice = choiceByKey.get(key);
          const title = titles[key] ?? "";
          const effectiveTitle = title === "" ? key : title;
          const itemClasses = [styles.item, dragIndex === index ? styles.dragging : ""]
            .filter(Boolean)
            .join(" ");
          return (
            <div
              key={key}
              className={styles.itemGroup}
              onDragOver={(event) => {
                if (dragIndex !== null) event.preventDefault();
              }}
              onDrop={(event) => {
                event.preventDefault();
                if (dragIndex === null) return;
                move(dragIndex, index);
                setDragIndex(null);
              }}
            >
              <div className={itemClasses} role="group" aria-label={`Additional input ${index + 1}`}>
                <div className={styles.itemHead}>
                  <span className={styles.order}>{index + 1}</span>
                  <button
                    type="button"
                    className={styles.grip}
                    draggable
                    aria-label={`Drag input ${index + 1}`}
                    title="Drag to reorder"
                    onDragStart={(event) => {
                      setDragIndex(index);
                      event.dataTransfer.effectAllowed = "move";
                      event.dataTransfer.setData("text/plain", String(index));
                    }}
                    onDragEnd={() => setDragIndex(null)}
                  >
                    <Icon name="grip-vertical" size={11} />
                  </button>
                  <span className={styles.itemActions}>
                    <IconButton
                      icon="chevron-up"
                      size={11}
                      label={`Move input ${index + 1} up`}
                      disabled={index === 0}
                      onClick={() => move(index, index - 1)}
                    />
                    <IconButton
                      icon="chevron-down"
                      size={11}
                      label={`Move input ${index + 1} down`}
                      disabled={index === values.length - 1}
                      onClick={() => move(index, index + 1)}
                    />
                    <IconButton
                      icon="x"
                      size={11}
                      label={`Remove input ${key}`}
                      danger
                      onClick={() => remove(key)}
                    />
                  </span>
                </div>
                <div className={styles.sourceBlock}>
                  <span className={styles.label}>Source</span>
                  <span className={choice ? styles.sourceName : styles.missingSource}>
                    {choice?.sourceLabel ?? "Missing artifact"}
                  </span>
                  <span className={styles.sourceKey}>{key}</span>
                </div>
                <label className={styles.titleField}>
                  <span className={styles.label}>Prompt title</span>
                  <Input
                    ref={(input) => {
                      if (input) titleInputs.current.set(key, input);
                      else titleInputs.current.delete(key);
                    }}
                    className={styles.titleInput}
                    value={title}
                    onChange={(nextTitle) => setTitle(key, nextTitle)}
                    placeholder="Add a descriptive title"
                    ariaLabel={`Prompt title for ${key}`}
                    error={titleErrors[key] ?? null}
                  />
                </label>
                <div className={styles.preview}># Additional Input: {escapeAdditionalInputTitle(effectiveTitle)}</div>
              </div>
              {title === "" && (
                <div className={styles.fallback}>Using artifact name. Add a descriptive title.</div>
              )}
            </div>
          );
        })}
      </div>
      <Select
        className={
          values.length === 0 ? `${styles.addSelect} ${styles.addSelectEmpty}` : styles.addSelect
        }
        value={null}
        options={available.map((choice) => ({
          value: choice.key,
          label: choice.sourceLabel,
          hint: choice.hint,
        }))}
        onChange={add}
        placeholder="Add input"
        prefix={<Icon name="plus" size={11} />}
      />
    </div>
  );
}
