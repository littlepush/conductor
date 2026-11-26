import { useEffect } from "react";
import { useParams } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import { FieldRow } from "../components/FieldRow";
import { SkinPreview } from "../components/SkinPreview";
import { LogoConductor } from "../components/logo/LogoConductor";
import { LogoMark17 } from "../components/logo/LogoMark17";
import { LogoMark40 } from "../components/logo/LogoMark40";
import { SessionItem } from "../features/console/SessionItem";
import { HumanBanner } from "../features/console/timeline/HumanBanner";
import { HumanRequestRow } from "../features/console/timeline/HumanRequestRow";
import { MsgUser } from "../features/console/timeline/MsgUser";
import { QueueRow } from "../features/console/timeline/QueueSection";
import {
  ArtifactRow,
  ThinkingRow,
  ToolCallRow,
} from "../features/console/timeline/rows";
import rowsStyles from "../features/console/timeline/rows.module.css";
import { ListEditor } from "../features/settings/templates/ListEditor";
import { StepNode } from "../features/settings/templates/StepNode";
import { applyFixtureMode, useFixture } from "../lib/fixture";
import { Composer } from "../features/console/Composer";
import type { ConsoleFixture } from "../features/console/consoleFixture";
import type { ServerEntry } from "../lib/api/types";
import { AdditionalInputItemSheet } from "./AdditionalInputsAnatomyPage";





interface ComponentSpec {
  width: number;
  height: number;

  background?: string;
  render: () => React.ReactNode;
}



const TAKEOVER_SERVER = {
  id: "srv_local",
  name: "local",
  baseUrl: "http://127.0.0.1:9",
  auth: { kind: "none" },
  createdAt: "2026-11-14T00:00:00Z",
} as unknown as ServerEntry;

function TakeoverComposerPreview() {
  const fx = useFixture<ConsoleFixture>();
  if (fx.kind !== "on") {
    return null;
  }
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });


  return (
    <QueryClientProvider client={client}>
      <Composer
        server={TAKEOVER_SERVER}
        session={{ session_id: "cs_takeover" } as never}
        draftKey="cs_takeover"
      />
    </QueryClientProvider>
  );
}

const COMPONENTS: Record<string, ComponentSpec> = {
  "field-row": {
    width: 232,
    height: 46,
    render: () => <FieldRow label="LABEL" value="value" />,
  },

  "logo-mark-17": {
    width: 17,
    height: 17,
    render: () => (
      <div style={{ color: "var(--accent)" }}>
        <LogoMark17 />
      </div>
    ),
  },
  "logo-mark-40": {
    width: 40,
    height: 40,
    render: () => (
      <div style={{ color: "var(--accent)" }}>
        <LogoMark40 />
      </div>
    ),
  },
  "logo-conductor": {
    width: 400,
    height: 400,
    render: () => (
      <div style={{ color: "var(--accent)" }}>
        <LogoConductor />
      </div>
    ),
  },

  "skin-preview": {
    width: 200,
    height: 132,
    render: () => <SkinPreview skin="terminal" />,
  },



  "session-item": {
    width: 237,
    height: 55,
    background: "var(--bg-elevated)",
    render: () => (
      <SessionItem
        dot="ok"
        title="Organize the installation steps into a table"
        provider="opencode"
        workdir="~/Projects/conductor"
        updatedAt={new Date(Date.now() - 2 * 60_000).toISOString()}
        framed
      />
    ),
  },



  "session-item-wait": {
    width: 237,
    height: 55,
    background: "var(--bg-elevated)",
    render: () => (
      <SessionItem
        dot="wait"
        title="Update the migration guide after choosing a database"
        provider="kimi"
        workdir="~/Projects/conductor"
        updatedAt={new Date(Date.now() - 11 * 60_000).toISOString()}
        framed
      />
    ),
  },


  "msg-user": {
    width: 760,
    height: 49.5,
    render: () => (
      <MsgUser
        serverId="srv_preview"
        sessionId="cs_preview"
        message={{
          id: 1,
          turn_id: "tn_preview",
          session_id: "cs_preview",
          message_id: "m_1",
          role: "user",
          subagent: null,
          origin: "podium",
          content: [
            {
              type: "resource_link",
              uri: "file:///Users/dev/Documents/file.txt",
              name: "file.txt",
            },
          ],
          text: "user message content",
          synthetic_message_id: false,
          started_at: "2026-10-25T14:02:11",
          ended_at: "2026-10-25T14:02:11",
        }}
      />
    ),
  },


  "thinking-row": {
    width: 400,
    height: 25,
    render: () => (
      <div className={rowsStyles.thinkingCard}>
        <ThinkingRow
          durationSec={4.1}
          live={false}
          open={false}
          onToggle={() => undefined}
        />
      </div>
    ),
  },

  "toolcall-row": {
    width: 400,
    height: 27,
    render: () => (
      <ToolCallRow
        server={{
          id: "preview",
          name: "preview",
          baseUrl: "http://127.0.0.1:9",
          auth: { type: "none" },
          createdAt: "",
        }}
        sessionId="cs_preview"
        turnId="tn_preview"
        workdir="/repo"
        tool={{
          turn_id: "tn_preview",
          tool_call_id: "tc_1",
          session_id: "cs_preview",
          subagent: null,
          title: "src/main.py",
          name: "Read",
          kind: "execute",
          action: "read_file",
          targets: ["/repo/src/main.py"],
          status: "completed",
          background: false,
          content: null,
          locations: null,
          started_at: "2026-10-25T14:00:00",
          ended_at: "2026-10-25T14:00:00.400",
        }}
      />
    ),
  },

  "artifact-row": {
    width: 400,
    height: 26,
    render: () => (
      <ArtifactRow
        viewer={{
          serverId: "preview",
          sessionId: "cs_preview",
          workdir: "/repo",
        }}
        artifact={{
          turn_id: "tn_preview",
          session_id: "cs_preview",
          name: "plan",
          job_id: "jb_1",
          formatted: false,
          format: null,
          update_mode: "overwrite",
          consume: "always",
          content: "# content",
          created_at: "2026-10-25T14:00:00",
        }}
      />
    ),
  },




  "composer-takeover": {
    width: 800,
    height: 140,
    render: () => <TakeoverComposerPreview />,
  },



  "human-banner-verdict": {
    width: 761,
    height: 190,
    render: () => (
      <HumanBanner
        server={{
          id: "preview",
          name: "preview",
          baseUrl: "http://127.0.0.1:9",
          auth: { type: "none" },
          createdAt: "",
        }}
        sessionId="cs_preview"
        turnId="tn_preview"
        request={{
          kind: "verdict",
          title: "Please provide a review result",
          description: "",
          options: ["approve", "requires changes"],
          inputs: [
            {
              name: "review_notes",
              content:
                "Review feedback: the login flow needs rate limiting and verification codes.",
            },
          ],
        }}
        requestId={null}
        waitKind="declared"
        stepLabel="human_review"
        onSubmitted={() => undefined}
        onError={() => undefined}
      />
    ),
  },



  "human-banner-declared": {
    width: 761,
    height: 180,
    render: () => (
      <HumanBanner
        server={{
          id: "preview",
          name: "preview",
          baseUrl: "http://127.0.0.1:9",
          auth: { type: "none" },
          createdAt: "",
        }}
        sessionId="cs_preview"
        turnId="tn_preview"
        request={{
          kind: "input",
          title: "Please describe the next step",
          description: "",
          options: [],
          inputs: [
            {
              name: "review_notes",
              content:
                "Review feedback: the login flow needs rate limiting and verification codes.",
            },
          ],
        }}
        requestId={null}
        waitKind="declared"
        stepLabel="human_review"
        onSubmitted={() => undefined}
        onError={() => undefined}
      />
    ),
  },



  "human-banner": {
    width: 761,
    height: 200,
    render: () => (
      <HumanBanner
        server={{
          id: "preview",
          name: "preview",
          baseUrl: "http://127.0.0.1:9",
          auth: { type: "none" },
          createdAt: "",
        }}
        sessionId="cs_preview"
        turnId="tn_preview"
        request={{
          kind: "question",
          title: "Deployment target",
          description: "Where should this service be deployed?",
          options: ["option A", "option B"],
          questions: [
            {
              header: "Deployment target",
              question: "Where should this service be deployed?",
              options: ["option A", "option B"],
              optionDetails: [
                { label: "option A", description: "Deploy to the staging environment." },
              ],
            },
          ],
        }}
        requestId="rq_xx"
        waitKind={null}
        stepLabel="step"
        onSubmitted={() => undefined}
        onError={() => undefined}
      />
    ),
  },



  "human-banner-multi": {
    width: 761,
    height: 470,
    render: () => (
      <HumanBanner
        server={{
          id: "preview",
          name: "preview",
          baseUrl: "http://127.0.0.1:9",
          auth: { type: "none" },
          createdAt: "",
        }}
        sessionId="cs_preview"
        turnId="tn_preview"
        request={{
          kind: "question",
          title: "How should the blocked turn be handled?",
          description: "How should the blocked turn be handled?\n\nWhich files should be changed?",
          options: ["Cancel it for me", "I will stop it in the interface", "a.py", "b.py"],
          questions: [
            {
              header: "Blocked turn",
              question: "How should the blocked turn be handled?",
              options: ["Cancel it for me", "I will stop it in the interface"],
              optionDetails: [
                { label: "Cancel it for me", description: "Send cancel and confirm the terminal state." },
              ],
            },
            {
              header: "Change scope",
              question: "Which files should be changed?",
              options: ["a.py", "b.py"],
              multiSelect: true,
            },
          ],
        }}
        requestId="rq_mm"
        waitKind={null}
        stepLabel="step"
        onSubmitted={() => undefined}
        onError={() => undefined}
      />
    ),
  },


  "human-request-row-answered": {
    width: 761,
    height: 196,
    render: () => (
      <HumanRequestRow
        requestId="hr_1"
        kind="question"
        title="Tenant definition"
        description="Review the proposed environment changes before continuing."
        options={[
          "Deploy a separate instance",
          "Add multi-tenant support",
          "Verify locally first",
          "Deploy directly to Kubernetes",
        ]}
        answers={[
          'Environment: select "Use the existing environment".',
          'Verification: select "Run the relevant checks".',
        ]}
        outcome="answered"
      />
    ),
  },


  "human-request-row-closed": {
    width: 761,
    height: 132,
    render: () => (
      <HumanRequestRow
        requestId="hr_1"
        kind="question"
        title="Tool AskUserQuestion requires user interaction"
        description="After a user selects a skill, how should the agent invoke it? Which source provides the menu entries?"
        options={[
          "Inline text prefix (Recommended)",
          "Structured parameter",
          "Chip row (Recommended)",
          "Plain inline text",
        ]}
        answers={[]}
        outcome="closed"
      />
    ),
  },



  "step-node": {
    width: 191,
    height: 80,
    background: "var(--bg-base)",
    render: () => (
      <div style={{ padding: 1 }}>
        <StepNode
          name="step_id"
          stepType="agent"
          target="provider · agent"
          contract="badge"
          artifact="out"
        />
      </div>
    ),
  },

  "list-editor": {
    width: 321,
    height: 86,
    background: "var(--bg-base)",
    render: () => (
      <ListEditor values={["Value A", "Value B"]} onChange={() => undefined} />
    ),
  },
  "additional-input-item": {
    width: 720,
    height: 500,
    background: "var(--bg-base)",
    render: () => <AdditionalInputItemSheet />,
  },

  "queue-row": {
    width: 700,
    height: 28,
    render: () => (
      <QueueRow
        server={{
          id: "preview",
          name: "preview",
          baseUrl: "http://127.0.0.1:9",
          auth: { type: "none" },
          createdAt: "",
        }}
        sessionId="cs_preview"
        item={{
          queue_id: "qu_1",
          session_id: "cs_preview",
          created_at: "2026-10-25T14:02:40",
          provider: null,
          agent: null,
          thought_level: null,
          model: null,
          workdir: "/repo",
          prompt: [{ type: "text", text: "Preview of a queued task" }],
          conductor_template: null,
          preferred: false,
        }}
        index={0}
        busy={false}
        onRun={() => undefined}
        onEdit={() => undefined}
        onWithdraw={() => undefined}
      />
    ),
  },
};

export function ComponentPreviewPage() {
  const { name } = useParams();
  useEffect(() => applyFixtureMode(), []);

  const spec = name ? COMPONENTS[name] : undefined;
  if (!spec) {
    return (
      <div
        style={{
          padding: 24,
          color: "var(--text-dim)",
          fontFamily: "var(--font-mono)",
          fontSize: 11,
        }}
      >
        unknown component: {name ?? "(empty)"} · available:
        {Object.keys(COMPONENTS).join(", ")}
      </div>
    );
  }

  return (
    <div
      data-visual
      style={{
        width: spec.width,
        height: spec.height,
        background: spec.background ?? "var(--bg-base)",
        overflow: "hidden",
      }}
    >
      {spec.render()}
    </div>
  );
}
