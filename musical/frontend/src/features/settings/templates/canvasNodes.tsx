import { Handle, MarkerType, Position, type Edge, type Node, type NodeProps } from "@xyflow/react";

import type { StepDraft, TemplateDraft, ToSpec, TransitionDraft } from "./model";
import { END_NODE_ID, FAILED_NODE_ID, transitionEdgeLabel } from "./model";
import { StepNode } from "./StepNode";
import styles from "./canvasNodes.module.css";

// 画布节点包装：React Flow 侧的连接点（Handle）与连线构建。
// StepNode 组件本体不感知 React Flow（组件截图与预览直接渲染本体），
// 这里用包装组件把左右连接点挂上；终态伪节点（END / FAILED）只有入口连接点。

export interface StepNodeData extends Record<string, unknown> {
  step: StepDraft;
  entry: boolean;
}

function StepNodeWrap({ data }: NodeProps<Node<StepNodeData>>) {
  const { step, entry } = data;
  const target =
    step.type === "human"
      ? "type: human"
      : `${step.provider ?? "—"}${step.agent ? ` · ${step.agent}` : ""}`;
  return (
    <div className={styles.wrap}>
      <Handle type="target" position={Position.Left} className={styles.handle} />
      <StepNode
        name={step.id}
        stepType={step.type}
        entry={entry}
        target={target}
        contract={step.output?.kind === "marker" ? step.output.name : null}
        inputs={step.extraInputs}
        artifact={step.artifact?.name ?? null}
      />
      <Handle type="source" position={Position.Right} className={styles.handle} />
    </div>
  );
}

export interface TerminalNodeData extends Record<string, unknown> {
  kind: "end" | "failed";
}

/** 终态伪节点：✓ END（成功收尾，to null）/ ✕ FAILED（失败终止，to failed）。 */
function TerminalNode({ data }: NodeProps<Node<TerminalNodeData>>) {
  return (
    <div className={styles.wrap}>
      <Handle type="target" position={Position.Left} className={styles.handle} />
      <div className={`${styles.terminal} ${data.kind === "end" ? styles.end : styles.failed}`}>
        <span className={styles.terminalGlyph}>{data.kind === "end" ? "✓" : "✕"}</span>
        {data.kind === "end" ? "END" : "FAILED"}
      </div>
    </div>
  );
}

export const CANVAS_NODE_TYPES = {
  step: StepNodeWrap,
  terminal: TerminalNode,
};

/** 构建 React Flow 节点：步骤节点 + 有转移指向的终态伪节点。 */
export function buildCanvasNodes(
  draft: TemplateDraft,
  positions: Record<string, { x: number; y: number }>,
): Node[] {
  const nodes: Node[] = draft.steps.map((step) => ({
    id: step.id,
    type: "step",
    position: positions[step.id] ?? { x: 56, y: 56 },
    data: { step, entry: step.id === draft.entry },
  }));
  const hasEnd = draft.transitions.some((transition) => transition.to.kind === "end");
  const hasFailed = draft.transitions.some((transition) => transition.to.kind === "failed");
  if (hasEnd) {
    nodes.push({
      id: END_NODE_ID,
      type: "terminal",
      position: positions[END_NODE_ID] ?? { x: 56, y: 56 },
      data: { kind: "end" },
      deletable: false,
      selectable: false,
    });
  }
  if (hasFailed) {
    nodes.push({
      id: FAILED_NODE_ID,
      type: "terminal",
      position: positions[FAILED_NODE_ID] ?? { x: 56, y: 172 },
      data: { kind: "failed" },
      deletable: false,
      selectable: false,
    });
  }
  return nodes;
}

/** 连线颜色（SVG 属性不吃 CSS 变量，取计算后的皮肤值，皮肤切换重建）。 */
export interface CanvasEdgeColors {
  edge: string;
  accent: string;
}

function targetsOf(to: ToSpec): string[] {
  if (to.kind === "end") return [END_NODE_ID];
  if (to.kind === "failed") return [FAILED_NODE_ID];
  return to.ids;
}

/** 构建 React Flow 连线：一条转移按目标拆边（多目标 = 多条边共用转移 id）。 */
export function buildCanvasEdges(draft: TemplateDraft, colors: CanvasEdgeColors): Edge[] {
  const edges: Edge[] = [];
  for (const transition of draft.transitions) {
    for (const target of targetsOf(transition.to)) {
      edges.push({
        id: edgeId(transition, target),
        source: transition.from,
        target,
        type: "default",
        label: transitionEdgeLabel(transition),
        style: { stroke: colors.edge, strokeWidth: 1 },
        labelStyle: { fill: "var(--text-secondary)", fontSize: 9, fontFamily: "var(--font-mono)" },
        labelBgStyle: { fill: "var(--bg-base)", fillOpacity: 0.9 },
        labelBgPadding: [5, 3] as [number, number],
        labelBgBorderRadius: 3,
        markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color: colors.edge },
      });
    }
  }
  return edges;
}

/** 边 id：转移本地 id + 目标（同一条多目标转移拆出的边各自可删）。 */
export function edgeId(transition: TransitionDraft, target: string): string {
  return `${transition.id}::${target}`;
}

/** 从边 id 反解转移 id 与目标（删除单边时用）。 */
export function parseEdgeId(id: string): { transitionId: string; target: string } | null {
  const sep = id.indexOf("::");
  if (sep < 0) return null;
  return { transitionId: id.slice(0, sep), target: id.slice(sep + 2) };
}
