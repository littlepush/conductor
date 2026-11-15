import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { Button } from "../components/Button";
import { Chip } from "../components/Chip";
import { ConfirmModal } from "../components/ConfirmModal";
import { Drawer } from "../components/Drawer";
import { IconButton } from "../components/IconButton";
import { Input } from "../components/Input";
import { Link } from "../components/Link";
import { Modal } from "../components/Modal";
import { ScrollViewport } from "../components/ScrollViewport";
import { Select, type SelectOption } from "../components/Select";
import { Tabs } from "../components/Tabs";
import { Tooltip } from "../components/Tooltip";
import { SKINS, useUiStore } from "../stores/ui";
import { applyFixtureMode } from "../lib/fixture";
import styles from "./ControlsPage.module.css";

// #/_dev/controls：控件库全状态预览页（仅 DEV 构建注册）。
// 对照 S0.3 定稿图逐状态核对：按钮三变体、下拉三态、输入框五态、文字五类、
// 边框圆角八档、tab、chip、图标按钮四态、链接、滚动条行为、
// Modal / Drawer / 危险确认弹窗（ConfirmModal）/ Tooltip，以及皮肤 × 密度切换。

const PROVIDER_OPTIONS: SelectOption[] = [
  { value: "opencode", label: "opencode" },
  { value: "claude", label: "claude" },
  { value: "kimi", label: "kimi" },
  { value: "codex", label: "codex (not installed)", disabled: true },
];

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className={styles.section}>
      <div className={styles.sectionTitle}>{title}</div>
      {children}
    </div>
  );
}

function Cell({ caption, children }: { caption: string; children: ReactNode }) {
  return (
    <div className={styles.cell}>
      {children}
      <span className={styles.caption}>{caption}</span>
    </div>
  );
}

function SkinBar() {
  const skin = useUiStore((s) => s.skin);
  const setBuiltInSkin = useUiStore((s) => s.setBuiltInSkin);
  return (
    <div className={styles.row}>
      {SKINS.map((s) => (
        <Button key={s} variant={s === skin ? "primary" : "ghost"} onClick={() => setBuiltInSkin(s)}>
          {s.toUpperCase()}
        </Button>
      ))}
    </div>
  );
}

export function ControlsPage() {
  useEffect(() => applyFixtureMode(), []);

  const [selectValue, setSelectValue] = useState<string | null>("opencode");
  const [inputValue, setInputValue] = useState("~/Projects/con");
  const [tab, setTab] = useState("blank");
  const [modalOpen, setModalOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);

  return (
    <div className={`${styles.page} overlay-scroll`}>
      <Section title="SKIN (switch applies immediately)">
        <SkinBar />
      </Section>

      <Section title="BUTTON">
        <div className={styles.row}>
          <Cell caption="primary · default (hover to see the hover state)">
            <Button variant="primary">SEND</Button>
          </Cell>
          <Cell caption="primary · disabled (no hover)">
            <Button variant="primary" disabled>
              SEND
            </Button>
          </Cell>
          <Cell caption="ghost · default">
            <Button variant="ghost">Cancel</Button>
          </Cell>
          <Cell caption="ghost · disabled">
            <Button variant="ghost" disabled>
              Cancel
            </Button>
          </Cell>
          <Cell caption="danger · default">
            <Button variant="danger">Delete</Button>
          </Cell>
          <Cell caption="danger · hover">
            <Button variant="danger">Delete</Button>
          </Cell>
        </div>
      </Section>

      <Section title="SELECT">
        <div className={styles.row}>
          <Cell caption="closed / focus opens it / disabled">
            <Select
              value={selectValue}
              options={PROVIDER_OPTIONS}
              onChange={setSelectValue}
              style={{ width: 200 }}
            />
            <Select
              value={selectValue}
              options={PROVIDER_OPTIONS}
              onChange={setSelectValue}
              disabled
              style={{ width: 200 }}
            />
          </Cell>
          <Cell caption="panel: default / hover / selected / disabled (open it to see item states)">
            <Select
              value={selectValue}
              options={PROVIDER_OPTIONS}
              onChange={setSelectValue}
              style={{ width: 200 }}
            />
          </Cell>
        </div>
      </Section>

      <Section title="INPUT">
        <div className={styles.row}>
          <Cell caption="default · placeholder">
            <Input value="" onChange={() => undefined} placeholder="Type here…" style={{ width: 200 }} />
          </Cell>
          <Cell caption="filled / focus">
            <Input value={inputValue} onChange={setInputValue} placeholder="Type here…" style={{ width: 200 }} />
          </Cell>
          <Cell caption="error · bad_request">
            <Input
              value="/nonexist"
              onChange={() => undefined}
              error="workdir does not exist"
              style={{ width: 200 }}
            />
          </Cell>
          <Cell caption="disabled">
            <Input value="~/locked" onChange={() => undefined} disabled style={{ width: 200 }} />
          </Cell>
        </div>
      </Section>

      <Section title="LABEL / TEXT">
        <div className={styles.row}>
          <Cell caption="field label · mono 9.5 dim ls1">
            <span className="text-field-label">PROVIDER</span>
          </Cell>
          <Cell caption="section title · mono 10 700 secondary ls2">
            <span className="text-section-title">TURN</span>
          </Cell>
          <Cell caption="body · Inter 13 primary lh1.6">
            <span className="text-body">Sample message body text</span>
          </Cell>
          <Cell caption="note / source annotation · mono 9 dim">
            <span className="text-note">items are references, stored on the podium server</span>
          </Cell>
          <Cell caption="data value · mono 11 primary">
            <span className="text-data">sess-8F3K2A</span>
          </Cell>
        </div>
      </Section>

      <Section title="BORDER & RADIUS">
        <div className={styles.row}>
          <Cell caption="panel divider · input default">
            <div className={styles.sampleBox} />
          </Cell>
          <Cell caption="overlay · emphasis">
            <div className={`${styles.sampleBox} ${styles.strong}`} />
          </Cell>
          <Cell caption="focus · selected">
            <div className={`${styles.sampleBox} ${styles.focus}`} />
          </Cell>
          <Cell caption="error">
            <div className={`${styles.sampleBox} ${styles.error}`} />
          </Cell>
          <Cell caption="r3 · rows / small blocks">
            <div className={`${styles.sampleBox} ${styles.r3}`} />
          </Cell>
          <Cell caption="r8 · page cards">
            <div className={`${styles.sampleBox} ${styles.r8}`} />
          </Cell>
          <Cell caption="r14 · pill chips">
            <div className={`${styles.sampleBox} ${styles.r14}`} />
          </Cell>
        </div>
      </Section>

      <Section title="TAB / CHIP">
        <div className={styles.row}>
          <Cell caption="tab · active | inactive">
            <Tabs
              tabs={[
                { key: "blank", label: "NEW BLANK" },
                { key: "history", label: "OPEN HISTORY" },
              ]}
              active={tab}
              onChange={setTab}
            />
          </Cell>
          <Cell caption="chip · selected | default | disabled">
            <div className={styles.row}>
              <Chip label="local" selected dot="ok" />
              <Chip label="devbox" dot="ok" />
              <Chip label="gpu-01" dot="err" disabled />
            </div>
          </Cell>
        </div>
      </Section>

      <Section title="ICON BUTTON">
        <div className={styles.row}>
          <Cell caption="default · dim">
            <IconButton icon="mic" label="Voice input" />
          </Cell>
          <Cell caption="hover · secondary">
            <IconButton icon="mic" label="Voice input" />
          </Cell>
          <Cell caption="danger · err">
            <IconButton icon="trash-2" danger label="Delete" />
          </Cell>
          <Cell caption="disabled · 40%">
            <IconButton icon="mic" label="Voice input" disabled />
          </Cell>
          <Cell caption="danger confirm · ConfirmModal popup">
            <IconButton icon="trash-2" danger label="Delete" onClick={() => setConfirmOpen(true)} />
          </Cell>
        </div>
      </Section>

      <Section title="LINK">
        <div className={styles.row}>
          <Cell caption="default · accent / hover · underline">
            <Link>view all templates →</Link>
          </Cell>
          <Cell caption="link row · list row hover highlight">
            <span className={styles.wide} style={{ background: "var(--accent-soft)", borderRadius: 3, padding: "7px 10px", display: "inline-flex", alignItems: "center", gap: 8 }}>
              <Link>dev-pipeline</Link>
              <span style={{ color: "var(--accent)", display: "inline-flex" }}>
                →
              </span>
            </span>
          </Cell>
        </div>
      </Section>

      <Section title="SCROLLBAR (fades in while scrolling or hovering, fades out about 1s after it stops)">
        <div className={styles.row}>
          <Cell caption="ScrollViewport: scroll / hover / drag the thumb">
            <div className={styles.scrollDemo}>
              <ScrollViewport>
                {[240, 290, 200, 260, 150, 230, 280, 210, 160, 250].map((w, i) => (
                  <div key={i} style={{ padding: "4px 0" }}>
                    <div className={styles.scrollContentBar} style={{ width: w }} />
                  </div>
                ))}
              </ScrollViewport>
            </div>
          </Cell>
        </div>
      </Section>

      <Section title="OVERLAY">
        <div className={styles.row}>
          <Cell caption="Modal (scrim)">
            <Button variant="ghost" onClick={() => setModalOpen(true)}>
              Open modal
            </Button>
          </Cell>
          <Cell caption="Drawer (scrim-soft backdrop)">
            <Button variant="ghost" onClick={() => setDrawerOpen(true)}>
              Open drawer
            </Button>
          </Cell>
          <Cell caption="Tooltip">
            <Tooltip content="palette · switch skin">
              <IconButton icon="palette" label="Skin" />
            </Tooltip>
          </Cell>
        </div>
      </Section>

      <Section title="SYNTAX (all colors reuse skin variables)">
        <div className={styles.syntaxRow}>
          <span className={styles.syntaxKeyword}>import</span>
          <span className={styles.syntaxString}>"hono"</span>
          <span className={styles.syntaxType}>Hono</span>
          <span className={styles.syntaxComment}>// note comment</span>
          <span className={styles.syntaxDefault}>meta</span>
          <span className={styles.syntaxPunct}>{`{ }`}</span>
          <span>punct</span>
        </div>
      </Section>

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title="NEW SESSION"
        footer={
          <>
            <Button variant="ghost" onClick={() => setModalOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" onClick={() => setModalOpen(false)}>
              CREATE
            </Button>
          </>
        }
      >
        <span className="text-body">Modal body area.</span>
      </Modal>

      <Drawer open={drawerOpen} onClose={() => setDrawerOpen(false)}>
        <div style={{ padding: 18 }}>
          <span className="text-section-title">FILE VIEWER</span>
          <p className="text-body">Drawer body area.</p>
        </div>
      </Drawer>

      <ConfirmModal
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        title="DELETE ITEM"
        onConfirm={() => undefined}
      >
        Danger confirm modal demo: Esc / clicking the scrim / Cancel dismisses it; Delete confirms.
      </ConfirmModal>
    </div>
  );
}
