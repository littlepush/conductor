import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
  type ForwardedRef,
  type ReactNode,
} from "react";

import { ComposerInput, type ComposerInputHandle } from "./ComposerInput";
import { SkillMenu } from "./SkillMenu";
import {
  buildSkillItems,
  filterSkillItems,
  groupSkillItems,
  moveSkillActive,
  type SkillMenuItem,
} from "./skillToken";
import type { MetadataProviderEntry } from "../../lib/api/types";
import styles from "./promptInput.module.css";





//











export interface PromptInputProps {
  value: string;
  onChange: (text: string) => void;
  placeholder?: string;

  ariaLabel?: string;

  providers: MetadataProviderEntry[];

  activeProvider?: string | null;

  slashEnabled?: boolean;

  onSkillPicked?: (item: SkillMenuItem) => void;

  onPickFiles?: (files: File[]) => void;

  onEnter?: () => void;
  onFocus?: () => void;
  onBlur?: () => void;

  actions?: ReactNode;
}


export interface PromptInputHandle {
  focus(): void;
}

export const PromptInput = forwardRef<PromptInputHandle, PromptInputProps>(
  function PromptInput(
    {
      value,
      onChange,
      placeholder = "",
      ariaLabel,
      providers,
      activeProvider = null,
      slashEnabled = true,
      onSkillPicked,
      onPickFiles,
      onEnter,
      onFocus,
      onBlur,
      actions,
    }: PromptInputProps,
    ref: ForwardedRef<PromptInputHandle>,
  ) {
    const rootRef = useRef<HTMLDivElement>(null);
    const inputRef = useRef<ComposerInputHandle>(null);

    useImperativeHandle(
      ref,
      () => ({
        focus: () => inputRef.current?.focus(),
      }),
      [],
    );
    const [menuOpen, setMenuOpen] = useState(false);
    const [active, setActive] = useState(0);


    const [query, setQuery] = useState("");

    const skillItems = useMemo(
      () => buildSkillItems(providers, activeProvider),
      [providers, activeProvider],
    );
    const skillNames = useMemo(
      () => new Set(skillItems.map((item) => item.name)),
      [skillItems],
    );
    const filteredSkillItems = useMemo(
      () => filterSkillItems(skillItems, query),
      [skillItems, query],
    );
    const skillGroups = useMemo(
      () => groupSkillItems(filteredSkillItems, activeProvider),
      [filteredSkillItems, activeProvider],
    );



    const [prevQuery, setPrevQuery] = useState(query);
    if (prevQuery !== query) {
      setPrevQuery(query);
      setActive(0);
    }

    const closeMenu = (clearTemp: boolean) => {
      setMenuOpen(false);


      if (clearTemp) {
        inputRef.current?.deleteSlashToken();
      }
    };

    const pickSkill = (item: SkillMenuItem) => {


      inputRef.current?.replaceTokenWithSkill(item.name);
      onSkillPicked?.(item);
      setMenuOpen(false);
      inputRef.current?.focus();
    };


    const handleSlashToken = (tokenQuery: string | null) => {
      if (!menuOpen) {
        return;
      }
      if (tokenQuery === null) {
        setMenuOpen(false);
        return;
      }
      setQuery(tokenQuery);
    };

    const handleKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
      const composing = event.nativeEvent.isComposing;



      if (menuOpen && !composing) {
        if (event.key === "ArrowDown") {
          event.preventDefault();
          setActive((index) =>
            moveSkillActive(index, 1, filteredSkillItems.length),
          );
          return;
        }
        if (event.key === "ArrowUp") {
          event.preventDefault();
          setActive((index) =>
            moveSkillActive(index, -1, filteredSkillItems.length),
          );
          return;
        }


        if (event.key === "Tab" || (event.key === "Enter" && !event.shiftKey)) {
          event.preventDefault();
          const item = filteredSkillItems[active];
          if (item) {
            pickSkill(item);
          }
          return;
        }
        if (event.key === "Escape") {
          event.preventDefault();
          closeMenu(true);
          return;
        }
        if (event.key === " ") {
          setMenuOpen(false);
          return;
        }
      }



      if (
        event.key === "/" &&
        slashEnabled &&
        !composing &&
        inputRef.current?.caretAtTokenBoundary()
      ) {
        setMenuOpen(true);
        setQuery("");
        setActive(0);
        return;
      }
      if (event.key === "Enter" && !event.shiftKey && !composing && onEnter) {
        event.preventDefault();
        onEnter();
      }
    };



    useEffect(() => {
      if (!menuOpen) {
        return;
      }
      const onPointerDown = (event: PointerEvent) => {
        if (
          rootRef.current &&
          !rootRef.current.contains(event.target as Node)
        ) {
          setMenuOpen(false);
        }
      };
      document.addEventListener("pointerdown", onPointerDown);
      return () => document.removeEventListener("pointerdown", onPointerDown);
    }, [menuOpen]);

    return (
      <div ref={rootRef} className={styles.root}>
        {menuOpen && (
          <SkillMenu
            groups={skillGroups}
            activeIndex={active}
            total={filteredSkillItems.length}
            note={`${filteredSkillItems.length} skills · ↑↓ to choose · ⏎ to confirm · esc to close`}
            emptyMessage={
              skillItems.length === 0 ? "No skills available from the current provider" : "No matching skills"
            }
            onPick={pickSkill}
          />
        )}
        <ComposerInput
          ref={inputRef}
          value={value}
          skillNames={skillNames}
          placeholder={placeholder}
          ariaLabel={ariaLabel}
          menuOpen={menuOpen}
          activeDescendant={
            menuOpen && filteredSkillItems.length > 0
              ? `skill-option-${active}`
              : undefined
          }
          onChange={onChange}
          onKeyDown={handleKeyDown}
          onSlashToken={handleSlashToken}
          onFocus={onFocus ?? (() => undefined)}
          onBlur={onBlur ?? (() => undefined)}
          onPickFiles={onPickFiles}
        />
        {actions ? <div className={styles.actions}>{actions}</div> : null}
      </div>
    );
  },
);
