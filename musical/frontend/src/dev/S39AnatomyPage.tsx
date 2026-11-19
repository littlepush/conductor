import { Icon } from "../components/icons";
import { useFixture } from "../lib/fixture";
import { WEBROOT_SAVED_TOAST, WebRootSection } from "../pages/settings/DebugPage";
import styles from "./S39Anatomy.module.css";

// S3.9.1 four-state anatomy shell (DEV only, /_dev/page/s3-9; benchmark
// designs/web/screens/S3.9.1-debug-states.png): SAVED (success toast) /
// CANDIDATES (directory candidate list) / SUBMITTING (both buttons
// disabled) / SAVE FAILED (400 error, input kept). The panels reuse the
// DebugPage WebRootSection in its compact layout with static data.
//
// The board reproduction values (canvas color, panel corner) travel with
// the s3-9-1 fixture as test data: they describe the exported benchmark
// image, not product UI, so they are not design tokens and stay out of
// tokens.css / design-tokens.md.

const NOOP = () => undefined;

const STARTUP = "/Applications/Conductor.app/Contents/Resources/musical";

const CANDIDATE_DIRS = [
  "/srv/musical/build-a",
  "/srv/musical/build-b",
  "/srv/musical/build-beta",
];

// The real API error format (code · message) for a nonexistent directory.
const SAVE_FAILED_ERROR = "bad_request · path is not an existing directory: /tmp/nope";

type Tone = "ok" | "info" | "warn" | "err";

/** s3-9-1 fixture shape: the shell health data plus the board scan values. */
export interface S39BoardFixture {
  health: Record<string, import("../features/settings/hooks").FixtureHealth>;
  board: { canvas: string; panelRadius: number };
}

export function S39AnatomyPage() {
  const fx = useFixture<S39BoardFixture>("s3-9-1");
  if (fx.kind === "loading") return null;
  const board = fx.kind === "on" ? fx.data.board : { canvas: "#e8e9ea", panelRadius: 6 };

  return (
    <div className={styles.sheet} style={{ background: board.canvas }}>
      <Panel label="SAVED" tone="ok" panelRadius={board.panelRadius}>
        <WebRootSection
          compact
          currentDir="/srv/musical/build-b"
          startupDir={STARTUP}
          input="/srv/musical/build-b"
          onInputChange={NOOP}
          saveError={null}
          submitting={false}
          completionDirs={null}
          completionDismissed
          onPickDir={NOOP}
          onSave={NOOP}
          onReset={NOOP}
        />
        <div className={styles.toast}>
          <Icon name="check" size={12} className={styles.toastIcon} />
          {WEBROOT_SAVED_TOAST}
        </div>
      </Panel>

      <Panel label="CANDIDATES" tone="info" panelRadius={board.panelRadius}>
        <WebRootSection
          compact
          currentDir={STARTUP}
          startupDir={STARTUP}
          input="/srv/musical/b"
          onInputChange={NOOP}
          saveError={null}
          submitting={false}
          completionDirs={CANDIDATE_DIRS}
          completionDismissed={false}
          onPickDir={NOOP}
          onSave={NOOP}
          onReset={NOOP}
        />
      </Panel>

      <Panel label="SUBMITTING" tone="warn" panelRadius={board.panelRadius}>
        <WebRootSection
          compact
          currentDir={STARTUP}
          startupDir={STARTUP}
          input={STARTUP}
          onInputChange={NOOP}
          saveError={null}
          submitting
          completionDirs={null}
          completionDismissed
          onPickDir={NOOP}
          onSave={NOOP}
          onReset={NOOP}
        />
      </Panel>

      <Panel label="SAVE FAILED" tone="err" panelRadius={board.panelRadius}>
        <WebRootSection
          compact
          currentDir={STARTUP}
          startupDir={STARTUP}
          input="/tmp/nope"
          onInputChange={NOOP}
          saveError={SAVE_FAILED_ERROR}
          submitting={false}
          completionDirs={null}
          completionDismissed
          onPickDir={NOOP}
          onSave={NOOP}
          onReset={NOOP}
        />
      </Panel>
    </div>
  );
}

function Panel({
  label,
  tone,
  panelRadius,
  children,
}: {
  label: string;
  tone: Tone;
  panelRadius: number;
  children: React.ReactNode;
}) {
  return (
    <section className={styles.panel} style={{ borderRadius: panelRadius }}>
      <header className={styles.panelHead}>
        <span className={`${styles.dot} ${styles[tone]}`} />
        <span className={styles.panelLabel}>{label}</span>
      </header>
      {children}
    </section>
  );
}
