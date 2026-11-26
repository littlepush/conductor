






import { memo, useState } from "react";

import { Icon } from "../../../components/icons";
import type { TimelineNode } from "./model";
import styles from "./SubagentGroupRow.module.css";

interface SubagentGroupProps {
  node: Extract<TimelineNode, { type: "subagent_group" }>;

  renderNode: (node: TimelineNode) => React.ReactNode;
}

function groupSpanText(node: Extract<TimelineNode, { type: "subagent_group" }>): string | null {

  let start: string | null = null;
  let end: string | null = null;
  for (const child of node.children) {
    if (child.type === "tool_call") {
      if (child.tool.started_at && (start === null || child.tool.started_at < start)) {
        start = child.tool.started_at;
      }
      if (child.tool.ended_at && (end === null || child.tool.ended_at > end)) {
        end = child.tool.ended_at;
      }
    }
  }
  if (start === null || end === null) {
    return null;
  }
  const ms = new Date(end).getTime() - new Date(start).getTime();
  if (ms < 0) {
    return null;
  }
  const total = Math.floor(ms / 1000);
  const mm = Math.floor(total / 60);
  const ss = String(total % 60).padStart(2, "0");
  return `${mm}m ${ss}s`;
}

function SubagentGroupInner({ node, renderNode }: SubagentGroupProps) {
  const [open, setOpen] = useState(false);
  const running = node.children.some(
    (child) => child.type === "tool_call" && (child.tool.status === "in_progress" || child.tool.status === "pending"),
  );
  const toolCount = node.children.filter((child) => child.type === "tool_call").length;

  const firstText = node.children.find(
    (child) => (child.type === "thinking" || child.type === "message") && child.text.trim() !== "",
  );
  const summary = firstText && (firstText.type === "thinking" || firstText.type === "message")
    ? firstText.text.replace(/\s+/g, " ").trim().slice(0, 40)
    : `${node.children.length} events`;
  const span = running ? null : groupSpanText(node);

  return (
    <div
      className={running ? `${styles.group} ${styles.running}` : styles.group}
      data-subagent={node.name}
    >
      <div
        className={styles.head}
        role="button"
        tabIndex={-1}
        onClick={() => setOpen(!open)}
      >
        <span className={styles.chevron}>
          <Icon name={open ? "chevron-down" : "chevron-right"} size={11} />
        </span>
        <span className={styles.name}>SUBAGENT · {node.name}</span>
        <span className={styles.summary}>{summary}</span>
        <span className={styles.spacer} />
        <span className={styles.meta}>
          {toolCount} tools
          {span && <span> · {span}</span>}
          {running && <span> · running </span>}
        </span>
        {running && <span className={styles.dot}>●</span>}
        <span className={styles.chevron}>
          <Icon name={open ? "chevron-down" : "chevron-right"} size={11} />
        </span>
      </div>
      {open && <div className={styles.body}>{node.children.map(renderNode)}</div>}
    </div>
  );
}

export const SubagentGroup = memo(SubagentGroupInner);
