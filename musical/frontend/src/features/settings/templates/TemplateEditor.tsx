import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  BackgroundVariant,
  ConnectionMode,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  useStoreApi,
  type Connection,
  type Edge,
  type EdgeChange,
  type FinalConnectionState,
  type Node,
  type NodeChange,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";

import { Button } from "../../../components/Button";
import { ConfirmModal } from "../../../components/ConfirmModal";
import { Icon } from "../../../components/icons";
import { IconButton } from "../../../components/IconButton";
import type { MetadataEnvelope, ServerEntry, Template } from "../../../lib/api/types";
import { ApiError } from "../../../lib/api/request";
import { createTemplate, deleteTemplate, updateTemplate, updateTemplateCanvas } from "../../../lib/api/templates";
import { queryKeys } from "../../../lib/query";
import { loadTemplateLayout } from "../../../lib/storage/templateLayout";
import { useUiStore } from "../../../stores/ui";
import { clampOffset, nearestEdgeOfRect, pruneCorners, SEGMENT_SNAP_TOLERANCE, snapValue, type Pt, type Vec } from "./edgeGeometry";
import {
  TERMINAL_SIZES,
  alignCanvasToDraft,
  alignWaypointEndCorners,
  CANVAS_OFFSET_LIMIT,
  canvasFromLegacy,
  DEFAULT_VIEWPORT,
  edgeKey,
  ensureEdgeSpecs,
  handleSide,
  initialCanvasFromTemplate,
  isDefaultViewport,
  NODE_ALIGNMENT_TOLERANCE,
  parseCanvas,
  serializeCanvas,
  serializeCanvasForCompare,
  snapNodePosition,
  translateWaypointsForNode,
  STEP_NODE_HEIGHT,
  STEP_NODE_WIDTH,
  type CanvasDraft,
  type CanvasPoint,
  type NodeAlignmentGuides,
} from "./canvasModel";
import {
  END_NODE_ID,
  newStepDraft,
  nextStepName,
  newTemplateDraft,
  parseTemplateBody,
  routingTables,
  serializeTemplateDraft,
  type BranchDraft,
  type BranchWhen,
  type StepDraft,
  type TemplateDraft,
} from "./model";
import { StepInspector, type InspectorTab } from "./StepInspector";
import { TemplateSettingsPanel } from "./TemplateSettingsDrawer";
import { TransitionPanel } from "./TransitionPanel";
import { firstIssue, useTemplateValidation } from "./useTemplateValidation";
import {
  buildCanvasEdges,
  buildCanvasNodes,
  CANVAS_EDGE_TYPES,
  CANVAS_NODE_TYPES,
  edgeId,
  parseEdgeId,
  specKeyForBranch,
  type CanvasColors,
  mix,
} from "./canvasNodes";
import styles from "./TemplateEditor.module.css";

// S3.3 编排画布（模板编辑器）：顶栏（← back / TEMPLATES · 模板名 / + ADD STEP / SAVE）
// + React Flow 画布（步骤节点 = Step Node 组件 190×79 原始尺寸、转移规则连线、
// END / FAILED 终态节点、网格底、缩放控件、小地图）+ 右侧 STEP INSPECTOR +
// 底部状态栏（steps / transitions 计数 + 服务端校验结果，useTemplateValidation
// 调 POST /api/templates/validate，前端不实现校验规则）。
// 数据流：模板规则体 → model.parseTemplateBody 成草稿；画布形态是独立资源
// （api.md §11.5）→ canvasModel.parseCanvas 成画布草稿，节点位置 / 连线连接点 /
// 走向偏移全部查表渲染；SAVE 双写（PUT 规则体 + PUT 画布）；画布记录缺失时
// 从旧版 localStorage 记忆迁移（静默写回服务端），再缺就 autoLayout。
// 终态节点显式存在：ADD STEP 菜单添加、Delete 删除（有指向转移时二次确认），
// 出现与消失完全由显式操作决定，不随规则自动增减。

export interface CanvasFixtureState {
  /** 载入的模板（含 body 全文）。 */
  template: Template;
  /** 画布节点位置（复刻定稿图）。 */
  positions: Record<string, { x: number; y: number }>;
  viewport?: { x: number; y: number; zoom: number };
  selectedStep: string | null;
  tab: InspectorTab;
  dirty: boolean;
  /** 定稿图复刻开关：S3.3 定稿状态栏只有 ✓ VALID（其示例本身含环与缺 otherwise
   * 的 warning，设计稿未画 warning 态）——截图时隐藏 warning 段，warning 渲染
   * 走真实交互与单元测试验证。 */
  hideWarnings?: boolean;
}

export type CanvasSource =
  | { kind: "new" }
  | { kind: "template"; template: Template; canvas: Record<string, unknown> | null }
  | { kind: "missing" };

interface TemplateEditorProps {
  server: ServerEntry;
  /** 路由名；__new__ = 新建态。 */
  routeName: string;
  source: CanvasSource;
  metadata: MetadataEnvelope | null;
  fixture: CanvasFixtureState | null;
}

/** 画布配色（SVG 属性不吃 CSS 变量，取计算后的皮肤值，皮肤切换重建）。
 *  取值口径（S3.3 定稿图逐值扫描，证据 calibration/u8）：画布底 = bg-inset，
 *  网格线 = inset 45% 混 border-subtle（#11170F）间距 88，小地图块 = border-strong。 */
function useCanvasColors(): CanvasColors {
  const skin = useUiStore((s) => s.skin);
  return useMemo(() => {
    void skin;
    const computed = getComputedStyle(document.documentElement);
    const value = (name: string) => computed.getPropertyValue(name).trim();
    const edge = value("--border-strong") || "#2e4030";
    const inset = value("--bg-inset") || "#070a07";
    const subtle = value("--border-subtle") || "#1d281d";
    return {
      edge,
      accent: value("--accent") || "#4aff8a",
      panel: value("--bg-panel") || "#0e140e",
      base: value("--bg-base") || "#0a0e0a",
      canvasBg: inset,
      grid: mix(inset, subtle, 0.45),
    };
  }, [skin]);
}

let localTransitionSeq = 0;
function nextLocalTransitionId(): string {
  localTransitionSeq += 1;
  return `local_${Date.now().toString(36)}_${localTransitionSeq}`;
}

/** 终态节点的 ADD STEP 菜单项（v3 起只有 END；FAILED 随失败终止目标删除）。 */
const TERMINAL_MENU_ITEMS = [
  { id: END_NODE_ID, label: "✓ END" },
] as const;

function isTerminalNodeId(id: string): boolean {
  return id === END_NODE_ID;
}

/** 分支目标展开成画布节点 id 清单（与画布连线构建同口径）。 */
function targetNodeIds(branch: BranchDraft): string[] {
  if (branch.to.kind === "end") return [END_NODE_ID];
  return branch.to.ids;
}

// ---- 分支表操作纯函数（draft.steps 上的局部修改，v3） ----

/** 对步骤的某张路由表应用变换：response 表走 step.routing，条目表走 outputs[].routing。
 *  返回补丁对象（routing / outputs），供调用方展开进步骤。 */
function patchRoutingTable(
  step: StepDraft,
  result: string,
  transform: (branches: BranchDraft[]) => BranchDraft[],
): Partial<StepDraft> {
  if (result === "response") {
    return { routing: transform(step.routing) };
  }
  return {
    outputs: step.outputs.map((entry) => (entry.name === result && entry.routing ? { ...entry, routing: transform(entry.routing) } : entry)),
  };
}

/** 改名传播：分支目标里的旧步骤 id 换成新名。 */
function renameBranchTargets(branches: BranchDraft[], from: string, to: string): BranchDraft[] {
  return branches.map((branch) =>
    branch.to.kind === "steps" && branch.to.ids.includes(from)
      ? { ...branch, to: { kind: "steps", ids: branch.to.ids.map((id) => (id === from ? to : id)) } }
      : branch,
  );
}

/** 删步骤清理：剔除指向该步骤的目标；目标清空的分支整条移除。 */
function dropBranchTarget(branches: BranchDraft[], removed: string): BranchDraft[] {
  const next: BranchDraft[] = [];
  for (const branch of branches) {
    if (branch.to.kind !== "steps") {
      next.push(branch);
      continue;
    }
    const ids = branch.to.ids.filter((id) => id !== removed);
    if (ids.length > 0) next.push({ ...branch, to: { kind: "steps", ids } });
  }
  return next;
}

/** 删线：从指定分支的目标里移除一个目标；目标清空则整条分支移除（步骤级遍历）。 */
function pruneBranchTarget(step: StepDraft, branchId: string, target: string): StepDraft {
  const prune = (branches: BranchDraft[]): BranchDraft[] => {
    const next: BranchDraft[] = [];
    for (const branch of branches) {
      if (branch.id !== branchId) {
        next.push(branch);
        continue;
      }
      if (branch.to.kind !== "steps") {
        next.push(branch);
        continue;
      }
      const ids = branch.to.ids.filter((id) => id !== target);
      if (ids.length > 0) next.push({ ...branch, to: { kind: "steps", ids } });
    }
    return next;
  };
  const routing = prune(step.routing);
  const outputs = step.outputs.map((entry) => (entry.routing ? { ...entry, routing: prune(entry.routing) } : entry));
  const changed = routing !== step.routing || outputs.some((entry, index) => entry !== step.outputs[index]);
  return changed ? { ...step, routing, outputs } : step;
}

/** 按 id 找分支及其归属（步骤 + 结果名）。 */
/** 新空值条件分支（段落 Add branch 用）：本地 id + 空条件 + 默认目标 end。 */
function newBranchDraft(): BranchDraft {
  branchSeq += 1;
  return { id: `local_${Date.now().toString(36)}_${branchSeq}`, when: { kind: "value", op: "match", value: "", values: [] }, to: { kind: "end" } };
}

/** 表模式切换（#143）：true = 转 Always（唯一段 when:true，丢弃条件保留 to）；
 *  false = 转 Conditional（唯一段变首个 if 段，条件置空待填）。仅单分支表可用。 */
function setTableModeOn(step: StepDraft, result: string, branchId: string, always: boolean): StepDraft {
  const apply = (branches: BranchDraft[]): BranchDraft[] =>
    branches.map((branch) => {
      if (branch.id !== branchId) return branch;
      if (always) return { ...branch, when: { kind: "true" } as BranchWhen, continue: false };
      return { ...branch, when: { kind: "value", op: "match", value: "", values: [] } as BranchWhen };
    });
  if (result === "response") return { ...step, routing: apply(step.routing) };
  return { ...step, outputs: step.outputs.map((entry) => (entry.name === result && entry.routing ? { ...entry, routing: apply(entry.routing) } : entry)) };
}

/** 在指定下标前插入一个空值条件分支（默认分支前；无默认分支时追加尾部）。 */
function addBranchAtOn(step: StepDraft, result: string, beforeIndex: number): StepDraft {
  const fresh = newBranchDraft();
  const insert = (branches: BranchDraft[]): BranchDraft[] => {
    const next = [...branches];
    next.splice(Math.min(Math.max(beforeIndex, 0), next.length), 0, fresh);
    return next;
  };
  if (result === "response") return { ...step, routing: insert(step.routing) };
  return { ...step, outputs: step.outputs.map((entry) => (entry.name === result && entry.routing ? { ...entry, routing: insert(entry.routing) } : entry)) };
}

let branchSeq = 0;

function findBranch(draft: TemplateDraft, branchId: string): { step: StepDraft; result: string; branch: BranchDraft } | null {
  for (const step of draft.steps) {
    for (const table of routingTables(step)) {
      const branch = table.branches.find((item) => item.id === branchId);
      if (branch) return { step, result: table.result, branch };
    }
  }
  return null;
}

/** 指向某终态节点（$end）的分支条数（终态删除确认用）。 */
function countBranchesTo(draft: TemplateDraft, terminalId: string): number {
  const canvasTarget = terminalId === END_NODE_ID ? "end" : null;
  let count = 0;
  for (const step of draft.steps) {
    for (const table of routingTables(step)) {
      for (const branch of table.branches) {
        if (canvasTarget === "end" && branch.to.kind === "end") count += 1;
      }
    }
  }
  return count;
}

/** 全部分支条数（状态栏计数）。 */
function countAllBranches(draft: TemplateDraft): number {
  return draft.steps.reduce((count, step) => count + routingTables(step).reduce((n, table) => n + table.branches.length, 0), 0);
}

/**
 * onEdgesChange 直桥（Issue #95 缺陷二）：实测 @xyflow/react 12.12.0 + React
 * 19.3.1 组合下，store 的 onEdgesChange 字段始终未被 StoreUpdater 注入（同为
 * 字段的 onNodesChange / onConnect / onEdgesDelete 均正常），select 类型变更在
 * triggerEdgeChanges 处被静默丢弃，连线选中完全失效。此桥在 ReactFlow 子树内
 * 直接写 store；ReactFlow 的 onEdgesChange prop 同时保留（上游修复后两处写入
 * 同一函数引用，无冲突）。
 */
function EdgeChangeBridge({ onEdgesChange }: { onEdgesChange: (changes: EdgeChange[]) => void }) {
  const store = useStoreApi();
  useEffect(() => {
    // onEdgesChange 是 StoreUpdater 注入丢失的字段（React 19.3.1 + React Flow
    // 12.12.0 组合，select 变更被静默丢弃，连线选中失效——#95），在此直写
    // store 修复注入；ReactFlow 的同名 prop 同时保留，两处写入同一引用无冲突。
    // （onReconnect / onReconnectStart / onReconnectEnd 走 React props 链分发，
    // 不经 store，无需桥接。）
    store.setState({ onEdgesChange });
  }, [store, onEdgesChange]);
  return null;
}

function TemplateEditorBody({ server, routeName, source, metadata, fixture }: TemplateEditorProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const reactFlow = useReactFlow();
  const colors = useCanvasColors();
  const isNew = source.kind === "new";

  // ---- 编辑草稿（服务端数据进 Query，编辑态是画布本地状态） ----
  // source 切换（打开另一模板 / 保存后跳路由）时整体重置：用渲染期状态调整
  // （React 推荐的派生重置模式），不用 effect——避免级联渲染 lint 违例。
  // fixture 态由路由壳保证加载完成后再挂载（fx.kind === "loading" 返回 null），
  // 所以初始 state 可以直接消费 fixture。来源变化信号 = 模板 updated_at（版本号
  // 已删除，Issue #82）+ 画布记录的有无（画布与规则体分开存储，两份都要对齐）。
  const canvasRecorded = source.kind === "template" && source.canvas !== null;
  const sourceKey = `${server.id}:${routeName}:${source.kind}:${source.kind === "template" ? `${source.template.name}@${source.template.updated_at}@${canvasRecorded ? 1 : 0}` : "new"}`;

  // 画布草稿初始化（模板体解析 + 画布记录解析都只算一次，基线同步落定）：
  // 服务端记录 > 旧版 localStorage 迁移 > autoLayout；记录条目与模板体对齐
  // （丢弃孤儿条目）、缺失步骤单独定位；无记录的连线形态在此**首次定形**
  // （ensureEdgeSpecs 推导一次并固化，渲染期不再逐帧推导——拖拽闪烁的根因，
  // Issue #95）。
  const [draft, setDraft] = useState<TemplateDraft>(() =>
    source.kind === "template" ? parseTemplateBody(source.template.body) : newTemplateDraft(),
  );
  const [canvasDraft, setCanvasDraft] = useState<CanvasDraft>(() => {
    if (fixture) {
      const parsed = source.kind === "template" ? parseTemplateBody(source.template.body) : newTemplateDraft();
      const canvas = ensureEdgeSpecs(initialCanvasFromTemplate(parsed, fixture.positions), parsed);
      // 定稿图复刻的视口（zoom 0.82 等）与节点位置配套标定，一并进草稿（Issue #96）
      return { ...canvas, viewport: fixture.viewport ?? canvas.viewport };
    }
    if (source.kind === "template") {
      const parsed = parseTemplateBody(source.template.body);
      const stored = source.canvas !== null ? parseCanvas(source.canvas) : null;
      if (stored) return ensureEdgeSpecs(alignCanvasToDraft(stored, parsed), parsed);
      // 无服务端记录（v2 起含 v1 记录视为无记录）：本地旧记忆迁移或自动布局，
      // 连线形态在此首次定形（渲染期纯查表；拖拽提交也依赖记录存在）
      const legacy = loadTemplateLayout(server.id, routeName);
      return legacy
        ? ensureEdgeSpecs(canvasFromLegacy(parsed, legacy), parsed)
        : ensureEdgeSpecs(initialCanvasFromTemplate(parsed), parsed);
    }
    return { nodes: {}, edges: {}, viewport: DEFAULT_VIEWPORT };
  });

  // draftRef：事件回调里取最新草稿（回调不随 draft 重建，保持连线 data 引用稳定）；
  // 提交后同步（渲染期不写 ref，react-hooks/refs 规则口径），事件都发生在提交之后
  const draftRef = useRef(draft);
  useEffect(() => {
    draftRef.current = draft;
  }, [draft]);
  // 画布草稿的事件回调读取口（onConnectEnd 落点兜底查节点矩形用，同上口径）
  const canvasDraftRef = useRef(canvasDraft);
  useEffect(() => {
    canvasDraftRef.current = canvasDraft;
  }, [canvasDraft]);

  const [baselineDraft, setBaselineDraft] = useState<TemplateDraft>(() => draft);
  const [baselineCanvas, setBaselineCanvas] = useState<CanvasDraft>(() => canvasDraft);
  const [selectedStep, setSelectedStep] = useState<string | null>(() => fixture?.selectedStep ?? null);
  const [selectedTerminal, setSelectedTerminal] = useState<string | null>(null);
  // 终态选中的事件回调读取口（onEdgesDelete 判断「删线」还是「删节点连带」用）
  const selectedTerminalRef = useRef(selectedTerminal);
  useEffect(() => {
    selectedTerminalRef.current = selectedTerminal;
  }, [selectedTerminal]);
  const [selectedEdgeId, setSelectedEdgeId] = useState<string | null>(null);
  /** 正在被拖动的节点 id（Issue #145 状态 4）：其四边连接点全显、意图点隐藏，
   *  相连连线端点圆保持显示；onNodesChange 的 dragging 标记驱动、拖拽收尾清除。 */
  const [draggingNodeId, setDraggingNodeId] = useState<string | null>(null);
  /** 端点拖拽进行中的锚点节点 id：锚点候选连接点常显（Issue #119 问题 1）。 */
  const [endpointDragAnchorNodeId, setEndpointDragAnchorNodeId] = useState<string | null>(null);
  /** 节点拖动对齐辅助线（画布坐标；Issue #119 问题 3）：拖动中显示，松手清除。 */
  const [alignmentGuides, setAlignmentGuides] = useState<NodeAlignmentGuides | null>(null);
  /** 连线拖拽预览（编辑器级状态）：拖拽中的实时偏移 / 端点位置。放在编辑器级
   *  的原因：选中抬升会重挂连线组件，组件内拖拽状态被清零（点击手柄即回退
   *  自动路线、拖拽失效——Issue #109 后续反馈），编辑器级状态重挂安全。 */
  const [edgeDragPreview, setEdgeDragPreview] = useState<{
    edgeId: string;
    offset?: number;
    waypoints?: Pt[];
    endpoint?: { which: "source" | "target"; handleId: string; pos: Pt; normal: Vec };
  } | null>(null);
  const edgeDragPreviewRef = useRef<{ edgeId: string; offset?: number; waypoints?: Pt[]; endpoint?: { which: "source" | "target"; handleId: string; pos: Pt; normal: Vec } } | null>(null);
  const handleEndpointChangeRef = useRef<((edgeId: string, which: "source" | "target", handleId: string) => void) | null>(null);
  const [tab, setTab] = useState<InspectorTab>(() => fixture?.tab ?? "basic");
  const [focusSection, setFocusSection] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [viewportLabel, setViewportLabel] = useState("100%");
  const [addMenuOpen, setAddMenuOpen] = useState(false);
  const [terminalConfirm, setTerminalConfirm] = useState<{ id: string; ruleCount: number } | null>(null);

  const [prevSourceKey, setPrevSourceKey] = useState(sourceKey);
  // 保存刚写回的来源键（save() 里同步置位，先于任何缓存写入）：渲染期读到
  // sourceKey 与它一致的帧 = 保存后的同源缓存刷新。这类帧在「缓存写入 /
  // invalidateQueries 前缀重取回填」的交错下会出现多次，历史上会走整体重置：
  // 清空选中态，并把不跟随实时缩放的挂载草稿视口重新应用（视口跳回旧缩放，
  // Issue #113 的 200%）。ref 同步置位对交错时序免疫——这里必须在渲染期读
  // ref 判定（换 state 会被批处理时序打败，失去保护意义），故局部停用该规则。
  /* eslint-disable react-hooks/refs */
  const savedSourceKeyRef = useRef<string | null>(null);
  if (prevSourceKey !== sourceKey) {
    if (savedSourceKeyRef.current === sourceKey) {
      // 同源刷新：内容就是刚保存的本地草稿，保留编辑态（选中 / 视口），
      // 只对齐来源基线键
      setPrevSourceKey(sourceKey);
    } else {
      setPrevSourceKey(sourceKey);
      const nextDraft = source.kind === "template" ? parseTemplateBody(source.template.body) : newTemplateDraft();
      const stored = source.kind === "template" && source.canvas !== null ? parseCanvas(source.canvas) : null;
      const nextCanvas = stored
        ? ensureEdgeSpecs(alignCanvasToDraft(stored, nextDraft), nextDraft)
        : source.kind === "template"
          ? ensureEdgeSpecs(initialCanvasFromTemplate(nextDraft), nextDraft)
          : { nodes: {}, edges: {}, viewport: DEFAULT_VIEWPORT };
      setDraft(nextDraft);
      setCanvasDraft(nextCanvas);
      setBaselineDraft(nextDraft);
      setBaselineCanvas(nextCanvas);
      setSelectedStep(fixture?.selectedStep ?? null);
      setSelectedTerminal(null);
      setSelectedEdgeId(null);
      setTab(fixture?.tab ?? "basic");
      setSaveError(null);
    }
  }
  /* eslint-enable react-hooks/refs */

  // 旧版 localStorage 画布记忆一次性迁移：静默写回服务端（失败不打扰，下次
  // SAVE 会带上同样内容），成功后刷新画布资源缓存；来源基线预对齐（画布记录
  // 出现不触发编辑器整体重置，正在进行的编辑原地保留）。
  const legacyMigratedRef = useRef(false);
  useEffect(() => {
    if (legacyMigratedRef.current || fixture || isNew || source.kind !== "template" || source.canvas !== null) return;
    const legacy = loadTemplateLayout(server.id, routeName);
    if (!legacy) return;
    legacyMigratedRef.current = true;
    const parsed = parseTemplateBody(source.template.body);
    const payload = serializeCanvas(canvasFromLegacy(parsed, legacy));
    void updateTemplateCanvas(server, routeName, payload)
      .then((saved) => {
        queryClient.setQueryData(queryKeys.templateCanvas(server.id, routeName), saved);
        setPrevSourceKey(`${server.id}:${routeName}:template:${source.template.name}@${source.template.updated_at}@1`);
      })
      .catch(() => undefined);
    // 迁移只在来源模板首次无记录挂载时跑一次（sourceKey 变化重建编辑器状态）
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sourceKey]);

  // 视口初始化（Issue #96）：M2-M4 重构删除了初版的视口恢复逻辑，画布重开后
  // 视口跳回原点（既不还原上次位置，也不按内容居中）。挂载与来源切换后应用
  // 一次草稿里的视口：服务端记录存过实际视口 → setViewport 原样还原；没有
  // （无记录 / 新建 / 记录里就是缺省 0,0,1）→ fitView 按内容计算中心区域。
  // 视口平移不算编辑（不写回草稿），草稿 viewport 只在初始化 / 来源切换时
  // 变化，effect 跟 sourceKey 走、以 ref 标记防止同来源重复应用；双 rAF 等
  // 节点尺寸测量落定，fitView 才能算准内容包围盒（与初版 U8a/b 同口径）。
  const viewportAppliedRef = useRef<string | null>(null);
  const viewportAppliedRouteRef = useRef<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    const applyViewport = async () => {
      await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      if (cancelled || viewportAppliedRef.current === sourceKey) return;
      // 同一路由的来源刷新（保存 / 缓存回填）：保留用户当前视口，不回套草稿
      // 视口——草稿 viewport 不跟随实时缩放，回套会把挂载时的旧缩放套回来
      // （保存后视口跳 200% 的另一条路径，Issue #113）。路由真正切换
      // （换模板 / 新建 / 改名）才按草稿恢复视口。
      const routeIdentity = `${server.id}:${routeName}`;
      if (viewportAppliedRef.current !== null && viewportAppliedRouteRef.current === routeIdentity) {
        viewportAppliedRef.current = sourceKey;
        return;
      }
      viewportAppliedRef.current = sourceKey;
      viewportAppliedRouteRef.current = routeIdentity;
      if (!isDefaultViewport(canvasDraft.viewport)) {
        await reactFlow.setViewport(canvasDraft.viewport);
      } else {
        await reactFlow.fitView({ padding: 0.15, maxZoom: 1 });
      }
      if (!cancelled) {
        setViewportLabel(`${Math.round(reactFlow.getViewport().zoom * 100)}%`);
      }
    };
    void applyViewport();
    return () => {
      cancelled = true;
    };
    // canvasDraft.viewport 对象引用只在草稿初始化 / 来源切换时更换（拖动节点
    // 等编辑共享同一引用），不会引发多余的应用
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sourceKey]);

  // ---- React Flow 节点 / 连线：全部由草稿派生（useMemo）----
  // prevRefs 持有上一帧结果：位置 / 选中 / 内容未变的节点与连线复用同一对象
  // 引用（buildCanvasNodes / buildCanvasEdges 的 previous 参数），React Flow
  // 的 store 同步按引用比较，未受影响的组件整帧跳过重渲染——拖动一帧只更新
  // 被拖节点与相邻连线（拖拽全屏重绘治理，Issue #95）。ref 只作帧缓存读写
  // （同样的 deps 得到同样的结果，幂等），规则按「渲染期访问 ref」保守报警。
  /* eslint-disable react-hooks/refs */
  /** 连接点抓取（按元素模型：选中线的端优先，否则最后连上的线的端）。
   *  从草稿直接派生（不依赖渲染数组）。返回 null = 该连接点上没有可抓的线端。 */
  const connectionPointTarget = useCallback((nodeId: string, side: "left" | "right" | "top" | "bottom") => {
    const draft = draftRef.current;
    const candidates: Array<{ edgeId: string; which: "source" | "target"; handleId: string }> = [];
    const targetsOf = (branch: BranchDraft): string[] => targetNodeIds(branch);
    for (const step of draft.steps) {
      for (const table of routingTables(step)) {
      for (const branch of table.branches) {
      for (const target of targetsOf(branch)) {
        const key = edgeKey(step.id, target, 0);
        const spec = canvasDraft.edges[key];
        if (!spec) continue;
        if (step.id === nodeId && spec.sourceHandle.endsWith(side)) {
          candidates.push({ edgeId: edgeId(branch, target), which: "source", handleId: spec.sourceHandle });
        }
        if (target === nodeId && spec.targetHandle.endsWith(side)) {
          candidates.push({ edgeId: edgeId(branch, target), which: "target", handleId: spec.targetHandle });
        }
      }
      }
      }
    }
    if (candidates.length === 0) return null;
    const selected = candidates.find((c) => selectedEdgeId === c.edgeId);
    return selected ?? candidates[candidates.length - 1];
  }, [canvasDraft, selectedEdgeId]);

  const onConnectionPointGrabRef = useRef<(nodeId: string, side: "left" | "right" | "top" | "bottom") => void>(() => {});
  function onConnectionPointGrab(nodeId: string, side: "left" | "right" | "top" | "bottom") {
    const target = connectionPointTarget(nodeId, side);
    if (!target) return;
    beginEdgeEndpointDrag(target.edgeId, target.which);
  }
  // ref 每次渲染更新（保持最新引用给 useMemo deps 用）
  onConnectionPointGrabRef.current = onConnectionPointGrab;

  /** 连接点抓取：按下边框连接点后，端点拖拽生命周期交给编辑器（重挂安全）。
   *  线端自由跟随指针（流坐标），松手按最近边写回连接点 id。 */

  const prevNodesRef = useRef<Node[]>([]);
  // 选中连线的两端（Issue #145 状态 3）：只有这两端显示边框连接点
  const lineEnds = useMemo(() => {
    if (!selectedEdgeId) return null;
    const parsed = parseEdgeId(selectedEdgeId);
    if (!parsed) return null;
    const branchOwner = findBranch(draftRef.current, parsed.branchId);
    if (!branchOwner) return null;
    const key = specKeyForBranch(draftRef.current, parsed.branchId, parsed.target);
    const spec = key ? canvasDraft.edges[key] : undefined;
    if (!spec) return null;
    return {
      fromNodeId: branchOwner.step.id,
      fromSide: handleSide(spec.sourceHandle),
      toNodeId: parsed.target,
      toSide: handleSide(spec.targetHandle),
    };
  }, [selectedEdgeId, canvasDraft]);
  const nodes = useMemo(() => {
    const next = buildCanvasNodes(draft, canvasDraft, selectedStep, selectedTerminal, prevNodesRef.current, {
      edgeDragPreview,
      endpointDragAnchorNodeId,
      draggingNodeId,
      lineEnds,
      onConnectionPointGrab: onConnectionPointGrabRef.current,
    });
    prevNodesRef.current = next;
    return next;
  }, [draft, canvasDraft, selectedStep, selectedTerminal, edgeDragPreview, endpointDragAnchorNodeId, draggingNodeId, lineEnds]);

  /** 线体拖拽提交（松手一次性调用）：主干偏移绝对值写回画布记录。拖拽过程
   *  中的路径计算只在连线组件的本地状态里进行，不逐帧写受控数组——逐帧重建
   *  会触发 React Flow 内部对被拖节点的连接点重测，相邻连线隔帧卸载（拖拽
   *  闪烁，Issue #98 帧级定位）。 */
  const handleOffsetCommit = useCallback((edgeId: string, offset: number) => {
    const parsed = parseEdgeId(edgeId);
    if (!parsed) return;
    const key = specKeyForBranch(draftRef.current, parsed.branchId, parsed.target);
    if (!key) return;
    const clamped = Math.max(-CANVAS_OFFSET_LIMIT, Math.min(CANVAS_OFFSET_LIMIT, offset));
    setCanvasDraft((current) => {
      const spec = current.edges[key];
      if (!spec) return current;
      if (clamped === spec.offset) return current;
      return { ...current, edges: { ...current.edges, [key]: { ...spec, offset: clamped } } };
    });
  }, []);

  /** 双击连线：恢复当前连接点对下的默认形态（清段级折点 + 主干偏移归零，
   *  连接点对保留——Issue #141 回退 !324 的重选行为）。连接点是用户数据
   *  （换边 / 拖端点写入），双击只清形态不该动它；原始 #131 的钩形观感
   *  根因是同向组合的外侧绕行几何，主干改走中间位后保留连接点的规范形
   *  已是干净形态（并排 Π 形 / 堆叠竖线），无需重选连接点。 */
  const handleOffsetReset = useCallback((edgeId: string) => {
    const parsed = parseEdgeId(edgeId);
    if (!parsed) return;
    const key = specKeyForBranch(draftRef.current, parsed.branchId, parsed.target);
    if (!key) return;
    setCanvasDraft((current) => {
      const spec = current.edges[key];
      if (!spec || (spec.offset === 0 && !spec.waypoints)) return current;
      return { ...current, edges: { ...current.edges, [key]: { sourceHandle: spec.sourceHandle, targetHandle: spec.targetHandle, offset: 0 } } };
    });
  }, []);

  /** 端点换边提交（松手一次性调用）：把被拖端的连接点 id 写回画布记录。 */
  const handleEndpointChange = useCallback((edgeId: string, which: "source" | "target", handleId: string) => {
    const parsed = parseEdgeId(edgeId);
    if (!parsed) return;
    const key = specKeyForBranch(draftRef.current, parsed.branchId, parsed.target);
    if (!key) return;
    setCanvasDraft((current) => {
      const spec = current.edges[key];
      if (!spec) return current;
      const sourceHandle = which === "source" ? handleId : spec.sourceHandle;
      const targetHandle = which === "target" ? handleId : spec.targetHandle;
      if (spec.sourceHandle === sourceHandle && spec.targetHandle === targetHandle) return current;
      // 换边后旧折点相对新锚点不再正交（端段出斜线，Issue #127 实测），段级
      // 形态无法保留：清折点回到新连接点组合下的默认路线；主干偏移保留
      // （L 形组合没有可移主干，渲染自动忽略）。完全恢复默认（含重选连接点）
      // 的入口是双击（Issue #131）。
      return { ...current, edges: { ...current.edges, [key]: { sourceHandle, targetHandle, offset: spec.offset } } };
    });
  }, []);
  useEffect(() => {
    handleEndpointChangeRef.current = handleEndpointChange;
  }, [handleEndpointChange]);

  /** 连线拖拽生命周期（编辑器级，重挂安全）：指针移动只更新预览状态，
   *  松手一次性提交画布记录。组件重挂（选中抬升等）不会丢拖拽状态。 */
  const beginEdgeTrunkDrag = useCallback((edgeId: string, startClient: Pt, perp: Vec, startOffset: number) => {
    const zoom = reactFlow.getViewport().zoom || 1;
    const move = (moveEvent: PointerEvent) => {
      const dx = (moveEvent.clientX - startClient.x) / zoom;
      const dy = (moveEvent.clientY - startClient.y) / zoom;
      const next = { edgeId, offset: clampOffset(startOffset + dx * perp.x + dy * perp.y) };
      edgeDragPreviewRef.current = next;
      setEdgeDragPreview(next);
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      const final = edgeDragPreviewRef.current;
      setEdgeDragPreview(null);
      edgeDragPreviewRef.current = null;
      if (final?.offset !== undefined) handleOffsetCommit(edgeId, final.offset);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }, [handleOffsetCommit, reactFlow]);

  /** 段级拖拽提交（松手一次性调用）：折点剪除退化（吸附合并后的共线 / 重合）
   *  后写回画布记录 waypoints（waypoints 存在时 offset 被忽略）；全部退化时
   *  回默认路线（清 waypoints + offset 归零，Issue #116）。 */
  const handleSegmentCommit = useCallback((edgeId: string, waypoints: Pt[]) => {
    const parsed = parseEdgeId(edgeId);
    if (!parsed) return;
    const key = specKeyForBranch(draftRef.current, parsed.branchId, parsed.target);
    if (!key) return;
    const corners = pruneCorners(waypoints);
    setCanvasDraft((current) => {
      const spec = current.edges[key];
      if (!spec) return current;
      if (corners.length < 2) {
        if (!spec.waypoints && spec.offset === 0) return current;
        return { ...current, edges: { ...current.edges, [key]: { sourceHandle: spec.sourceHandle, targetHandle: spec.targetHandle, offset: 0 } } };
      }
      if (spec.waypoints && JSON.stringify(spec.waypoints) === JSON.stringify(corners)) return current;
      // waypoints 存在时渲染忽略 offset（保留字段满足类型，语义由 waypoints 接管）
      return { ...current, edges: { ...current.edges, [key]: { sourceHandle: spec.sourceHandle, targetHandle: spec.targetHandle, offset: spec.offset, waypoints: corners } } };
    });
  }, []);

  /** 段级拖拽生命周期（编辑器级，重挂安全）：被抓段（折点对）沿该段法向 1:1
   *  平移（zoom 折算），进入磁吸基准容差带时吸附（吸附合并，Issue #116）；
   *  松手一次性提交 waypoints。 */
  const beginEdgeSegmentDrag = useCallback((edgeId: string, corners: Pt[], pair: [number, number], normal: Vec, startClient: Pt, snapTargets: number[]) => {
    const zoom = reactFlow.getViewport().zoom || 1;
    const project = (point: Pt) => point.x * normal.x + point.y * normal.y;
    const base = project(corners[pair[0]]);
    const original = corners.map((corner) => ({ ...corner }));
    const move = (moveEvent: PointerEvent) => {
      const delta = ((moveEvent.clientX - startClient.x) * normal.x + (moveEvent.clientY - startClient.y) * normal.y) / zoom;
      const position = snapValue(base + delta, snapTargets, SEGMENT_SNAP_TOLERANCE);
      const shift = position - base;
      const waypoints = original.map((corner, index) => (index === pair[0] || index === pair[1])
        ? { x: corner.x + normal.x * shift, y: corner.y + normal.y * shift }
        : { ...corner });
      const next = { edgeId, waypoints };
      edgeDragPreviewRef.current = next;
      setEdgeDragPreview(next);
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      const final = edgeDragPreviewRef.current;
      setEdgeDragPreview(null);
      edgeDragPreviewRef.current = null;
      if (final?.waypoints) handleSegmentCommit(edgeId, final.waypoints);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }, [handleSegmentCommit, reactFlow]);

  /** 端点拖拽生命周期（编辑器级）：线端自由跟随指针（流坐标），候选边由
   *  指针相对锚点节点中心的主轴方向决定；松手按最近边写回连接点 id。 */
  /** 端点拖拽生命周期（Issue #119 简化口径）：拖拽期间锚点节点候选连接点常显
   *  （endpointDragAnchorNodeId → 节点四点全亮）；松手按「指针相对锚点节点
   *  矩形的就近边」吸附落点（替换主轴方向推断，落点可预期），矩形取不到时
   *  回退主轴推断。 */
  const beginEdgeEndpointDrag = useCallback((edgeId: string, which: "source" | "target") => {
    const parsed = parseEdgeId(edgeId);
    const branchOwner = parsed ? findBranch(draftRef.current, parsed.branchId) : null;
    const anchorNode = which === "source" ? (branchOwner?.step.id ?? "") : (parsed?.target ?? "");
    setEndpointDragAnchorNodeId(anchorNode || null);
    let lastRect: { left: number; top: number; right: number; bottom: number } | null = null;
    let lastClient: Pt = { x: 0, y: 0 };
    const move = (moveEvent: PointerEvent) => {
      lastClient = { x: moveEvent.clientX, y: moveEvent.clientY };
      const pos = reactFlow.screenToFlowPosition({ x: moveEvent.clientX, y: moveEvent.clientY });
      const nodeEl = Array.from(document.querySelectorAll(".react-flow__node")).find((n) => n.getAttribute("data-id") === anchorNode);
      let normal: Vec = { x: 0, y: -1 };
      // 落点预演（Issue #142）：拖动中就用与松手相同的就近边判定，让将黏贴
      // 的连接点高亮——预演与释放同一套规则，高亮不会说谎
      let pendingSide: "left" | "right" | "top" | "bottom" | null = null;
      if (nodeEl) {
        const r = nodeEl.getBoundingClientRect();
        lastRect = { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
        pendingSide = nearestEdgeOfRect(lastRect, lastClient);
        const dx = moveEvent.clientX - (r.x + r.width / 2), dy = moveEvent.clientY - (r.y + r.height / 2);
        normal = Math.abs(dx) >= Math.abs(dy) ? { x: Math.sign(dx) || 1, y: 0 } : { x: 0, y: Math.sign(dy) || 1 };
      }
      const next = { edgeId, endpoint: { which, handleId: "", pos, normal, pendingSide } };
      edgeDragPreviewRef.current = next;
      setEdgeDragPreview(next);
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      setEndpointDragAnchorNodeId(null);
      const final = edgeDragPreviewRef.current?.endpoint;
      setEdgeDragPreview(null);
      edgeDragPreviewRef.current = null;
      if (final) {
        // 就近边吸附：指针到四条边界的距离取最小者（Issue #119 问题 1）
        const side = lastRect
          ? nearestEdgeOfRect(lastRect, lastClient)
          : final.normal.x > 0 ? "right" : final.normal.x < 0 ? "left" : final.normal.y > 0 ? "bottom" : "top";
        handleEndpointChangeRef.current?.(edgeId, which, `${which === "source" ? "out" : "in"}-${side}`);
      }
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  }, [handleEndpointChangeRef, reactFlow]);


  // 不用 useCallback：这个函数引用了后面定义的 beginEdgeEndpointDrag（普通函数
  // 没有声明顺序限制），且每次渲染都拿到最新引用




  // 两个拖拽回调是稳定的 useCallback（内部读 draftRef 只发生在拖拽事件里，
  // 不在渲染期执行）；规则按「渲染期调用的函数可能读 ref」保守报警
  /* eslint-disable react-hooks/refs */
  const prevEdgesRef = useRef<Edge[]>([]);
  // 段落级选中集合（#143）：选中线的同段兄弟（多目标分支的其余线）一并高亮
  const selectedEdgeIds = useMemo(() => {
    const parsed = selectedEdgeId ? parseEdgeId(selectedEdgeId) : null;
    if (!parsed) return new Set<string>();
    const ids = new Set<string>();
    for (const step of draft.steps) {
      for (const table of routingTables(step)) {
        for (const branch of table.branches) {
          if (branch.id !== parsed.branchId) continue;
          if (branch.to.kind === "end") ids.add(`${branch.id}::$end`);
          else branch.to.ids.forEach((id) => ids.add(`${branch.id}::${id}`));
        }
      }
    }
    return ids;
  }, [draft, selectedEdgeId]);
  const edges = useMemo(() => {
    const next = buildCanvasEdges(
      draft,
      canvasDraft,
      colors,
      {
        selectedEdgeIds,
        draggingNodeId,
        onOffsetCommit: handleOffsetCommit,
        onOffsetReset: handleOffsetReset,
        onEndpointChange: handleEndpointChange,
        onTrunkDragStart: beginEdgeTrunkDrag,
        onSegmentDragStart: beginEdgeSegmentDrag,
        onEndpointDragStart: beginEdgeEndpointDrag,
        edgeDragPreview,
      },
      prevEdgesRef.current,
    );
    prevEdgesRef.current = next;
    return next;
  }, [draft, canvasDraft, colors, selectedEdgeIds, draggingNodeId, handleOffsetCommit, handleOffsetReset, handleEndpointChange, beginEdgeTrunkDrag, beginEdgeSegmentDrag, beginEdgeEndpointDrag, edgeDragPreview]);
  /* eslint-enable react-hooks/refs */

  // ---- 变更应用（受控模式必须应用全部变更类型：select 变更丢弃会让 React Flow
  // 内部选中标志永远清不掉——点空白画布选中残留的根因） ----
  // 拖拽中的 position 变更（dragging: true）逐帧实时写入：受控模式下 React Flow
  // 不自行更新内部位置（updateNodePositions 只回调本 handler），不写节点就不跟手
  // （Issue #98 回归教训）。逐帧重建引发的连线卸载由节点携带的 measured 尺寸防住
  // （React Flow 同步节点时凭 measured 保留连接点测量，parseHandles 口径），
  // 与节点实时跟手并不冲突。
  const onNodesChange = useCallback((changes: NodeChange[]) => {
    const moved: Record<string, CanvasPoint> = {};
    let dragging: string | null = null;
    let dragEnded: string | null = null;
    for (const change of changes) {
      if (change.type === "position" && change.position) {
        moved[change.id] = change.position;
        // 拖动中的节点（Issue #145 状态 4）：边框连接点全显、意图点隐藏；
        // dragging: false 的收尾变更清除状态
        if (change.dragging) dragging = change.id;
        else dragEnded = change.id;
      } else if (change.type === "select") {
        // 步骤与终态节点各有一个选中权威状态（渲染时显式写入节点 selected 字段）
        if (isTerminalNodeId(change.id)) {
          setSelectedTerminal(change.selected ? change.id : (current) => (current === change.id ? null : current));
        } else if (change.selected) {
          setSelectedStep(change.id);
          setSelectedTerminal(null);
        } else {
          setSelectedStep((current) => (current === change.id ? null : current));
        }
      }
    }
    if (dragging) setDraggingNodeId(dragging);
    else if (dragEnded) setDraggingNodeId((current) => (current === dragEnded ? null : current));
    if (Object.keys(moved).length === 1) {
      // 单节点拖动：对齐吸附（与其他节点中心线 / 边线对齐，容差带内磁吸并出
      // 辅助线，Issue #119 问题 3）；段级自定义折点随节点平移（形态跟随，
      // Issue #116）。多选拖动不做吸附（各自独立位移）。
      const [[nodeId, position]] = Object.entries(moved);
      const size = isTerminalNodeId(nodeId) ? TERMINAL_SIZES[nodeId] : { width: STEP_NODE_WIDTH, height: STEP_NODE_HEIGHT };
      const others = Object.entries(canvasDraft.nodes)
        .filter(([id]) => id !== nodeId)
        .map(([id, point]) => ({ position: point, size: isTerminalNodeId(id) ? TERMINAL_SIZES[id] : { width: STEP_NODE_WIDTH, height: STEP_NODE_HEIGHT } }));
      const snapped = snapNodePosition(position, size, others, NODE_ALIGNMENT_TOLERANCE);
      moved[nodeId] = snapped.position;
      setAlignmentGuides(snapped.guides);
      setCanvasDraft((current) => {
        const previous = current.nodes[nodeId];
        let edges = current.edges;
        if (previous) {
          const dx = snapped.position.x - previous.x;
          const dy = snapped.position.y - previous.y;
          if (dx !== 0 || dy !== 0) edges = translateWaypointsForNode(edges, nodeId, dx, dy);
        }
        // 平移后把未移动端的折点端角投影回锚点中线（端段不出斜线，Issue #127）
        edges = alignWaypointEndCorners(edges, new Set([nodeId]), current.nodes);
        return { ...current, nodes: { ...current.nodes, ...moved }, edges };
      });
      return;
    }
    if (Object.keys(moved).length > 1) {
      setAlignmentGuides(null);
      setCanvasDraft((current) => {
        const nodes = { ...current.nodes, ...moved };
        let edges = current.edges;
        for (const [nodeId, position] of Object.entries(moved)) {
          const previous = current.nodes[nodeId];
          if (!previous) continue;
          const dx = position.x - previous.x;
          const dy = position.y - previous.y;
          if (dx === 0 && dy === 0) continue;
          // 段级自定义折点随节点平移（形态跟随节点，连线不脱节，Issue #116）
          edges = translateWaypointsForNode(edges, nodeId, dx, dy);
        }
        // 平移后把未移动端的折点端角投影回锚点中线（端段不出斜线，Issue #127）
        edges = alignWaypointEndCorners(edges, new Set(Object.keys(moved)), current.nodes);
        return { ...current, nodes, edges };
      });
    }
  }, [canvasDraft]);

  const onEdgesChange = useCallback((changes: EdgeChange[]) => {
    for (const change of changes) {
      if (change.type === "select") {
        setSelectedEdgeId((current) => (change.selected ? change.id : current === change.id ? null : current));
      }
    }
  }, []);

  // ---- 草稿修改（脏状态统一走双基线序列化对比，SAVE 后基线刷新） ----
  const patchDraft = useCallback((patch: Partial<TemplateDraft>) => {
    setDraft((current) => ({ ...current, ...patch }));
  }, []);

  const patchStep = useCallback(
    (id: string, patch: Partial<TemplateDraft["steps"][number]>) => {
      setDraft((current) => {
        const renameTo = patch.id !== undefined && patch.id !== id ? patch.id : null;
        // v3：分支表长在步骤内（response 表与条目表），改名只需改步骤自身与
        // 其它步骤分支里的目标引用、condition 的 watch 引用
        const steps = current.steps.map((step) => {
          const patched = step.id === id ? { ...step, ...patch } : step;
          if (renameTo === null) return step.id === id ? patched : step;
          return {
            ...patched,
            routing: renameBranchTargets(patched.routing, id, renameTo),
            outputs: patched.outputs.map((entry) =>
              entry.routing ? { ...entry, routing: renameBranchTargets(entry.routing, id, renameTo) } : entry,
            ),
            detector:
              patched.detector && patched.detector.watch === id
                ? { ...patched.detector, watch: renameTo }
                : patched.detector,
          };
        });
        const entry = renameTo !== null && current.entry === id ? renameTo : current.entry;
        return { ...current, steps, entry };
      });
      if (patch.id !== undefined && patch.id !== id) {
        setSelectedStep((current) => (current === id ? patch.id! : current));
        // 画布键以步骤 id 为键（节点位置 / 连线记录），改名必须同步迁移
        // （Issue #77 口径延伸到画布草稿），否则节点回退缺省位置
        setCanvasDraft((current) => {
          const nodes = { ...current.nodes };
          if (id in nodes) {
            nodes[patch.id!] = nodes[id];
            delete nodes[id];
          }
          const edges: typeof current.edges = {};
          for (const [key, spec] of Object.entries(current.edges)) {
            const parsed = key.match(/^(.+)->(.+)#(\d+)$/);
            if (!parsed) {
              edges[key] = spec;
              continue;
            }
            const [, from, to, ordinal] = parsed;
            edges[`${from === id ? patch.id! : from}->${to === id ? patch.id! : to}#${ordinal}`] = spec;
          }
          return { ...current, nodes, edges };
        });
      }
    },
    [],
  );

  const removeStep = useCallback(
    (id: string) => {
      const current = draftRef.current;
      const steps = current.steps
        .filter((step) => step.id !== id)
        .map((step) => ({
          ...step,
          routing: dropBranchTarget(step.routing, id),
          outputs: step.outputs.map((entry) =>
            entry.routing ? { ...entry, routing: dropBranchTarget(entry.routing, id) } : entry,
          ),
        }));
      const next: TemplateDraft = { ...current, steps, entry: current.entry === id ? "" : current.entry };
      draftRef.current = next;
      setDraft(next);
      setSelectedStep((currentSelected) => (currentSelected === id ? null : currentSelected));
      // 画布记录同步清理该步骤的位置与相关连线（孤儿条目不进内存）
      setCanvasDraft((currentCanvas) => alignCanvasToDraft(currentCanvas, next));
    },
    [],
  );

  const patchBranch = useCallback((stepId: string, result: string, branchId: string, patch: Partial<BranchDraft>) => {
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step) =>
        step.id === stepId ? { ...step, ...patchRoutingTable(step, result, (branches) => branches.map((b) => (b.id === branchId ? { ...b, ...patch } : b))) } : step,
      ),
    }));
  }, []);

  const removeBranch = useCallback((stepId: string, result: string, branchId: string) => {
    const current = draftRef.current;
    const next: TemplateDraft = {
      ...current,
      steps: current.steps.map((step) =>
        step.id === stepId ? { ...step, ...patchRoutingTable(step, result, (branches) => branches.filter((b) => b.id !== branchId)) } : step,
      ),
    };
    draftRef.current = next;
    setDraft(next);
    // 分支删除后对应连线记录可能成为孤儿（同对平行边序号前移），同步对齐
    setCanvasDraft((currentCanvas) => alignCanvasToDraft(currentCanvas, next));
  }, []);

  /** 把分支挪到同一步骤的另一张路由表（面板 Result 字段切换）。 */
  const moveBranchTable = useCallback((stepId: string, fromResult: string, toResult: string, branchId: string) => {
    setDraft((current) => {
      let moved: BranchDraft | null = null;
      const steps = current.steps.map((step) => {
        if (step.id !== stepId) return step;
        const next = { ...step, ...patchRoutingTable(step, fromResult, (branches) => branches.filter((b) => {
          if (b.id !== branchId) return true;
          moved = b;
          return false;
        })) };
        if (moved === null) return step;
        return { ...next, ...patchRoutingTable(next, toResult, (branches) => [...branches, moved!]) };
      });
      return { ...current, steps };
    });
  }, []);

  /** 在指定下标前插入一个空值条件分支（表级操作，#143）。 */
  const addBranchAt = useCallback((stepId: string, result: string, beforeIndex: number) => {
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step) => (step.id === stepId ? addBranchAtOn(step, result, beforeIndex) : step)),
    }));
    // 新分支可能还没有连线记录，交给 ensureEdgeSpecs 在拖拽结束 / 保存时兜底
  }, []);

  /** 表模式切换（#143）：Always / Conditional 互转。 */
  const setTableMode = useCallback((stepId: string, result: string, branchId: string, always: boolean) => {
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step) =>
        step.id === stepId ? setTableModeOn(step, result, branchId, always) : step,
      ),
    }));
  }, []);

  // ---- +ADD STEP（三项目录：STEP / END / FAILED；终态节点显式存在） ----
  const addStep = useCallback(
    (type: "agent" | "human" | "loop_count_detector") => {
      const id = nextStepName(draftRef.current, type);
      const defaultProvider = metadata?.providers.find((provider) => provider.ok)?.provider ?? metadata?.providers[0]?.provider;
      // 落点：现有节点最左列、最底行之下（确定性，不依赖视口）
      setCanvasDraft((current) => {
        const ys = Object.values(current.nodes).map((point) => point.y);
        const xs = Object.values(current.nodes).map((point) => point.x);
        return {
          ...current,
          nodes: {
            ...current.nodes,
            [id]: { x: xs.length > 0 ? Math.min(...xs) : 56, y: (ys.length > 0 ? Math.max(...ys) : 0) + 116 },
          },
        };
      });
      setDraft((current) => ({
        ...current,
        steps: [...current.steps, newStepDraft(id, type, defaultProvider)],
        // 空模板的第一条步骤顺手设为 entry（校验要求 entry 必须指向已声明步骤）
        entry: current.entry === "" ? id : current.entry,
      }));
      setSelectedStep(id);
      setTab("basic");
    },
    [metadata],
  );

  /** 添加终态节点：只写画布（显式存在），不改任何转移规则。 */
  const addTerminal = useCallback((id: string) => {
    setCanvasDraft((current) => {
      if (current.nodes[id]) return current;
      const ys = Object.values(current.nodes).map((point) => point.y);
      const xs = Object.values(current.nodes).map((point) => point.x);
      return {
        ...current,
        nodes: {
          ...current.nodes,
          [id]: { x: xs.length > 0 ? Math.min(...xs) : 56, y: (ys.length > 0 ? Math.max(...ys) : 0) + 116 },
        },
      };
    });
  }, []);

  /** 删除终态节点：只移除画布键，不改规则（运行行为不受影响）。 */
  const deleteTerminalNode = useCallback((id: string) => {
    setSelectedTerminal((current) => (current === id ? null : current));
    setCanvasDraft((current) => {
      if (!(id in current.nodes)) return current;
      const nodes = { ...current.nodes };
      delete nodes[id];
      return { ...current, nodes };
    });
  }, []);

  /** 终态节点删除入口：有转移指向时先二次确认（规则保留、连线不再显示）。 */
  const requestTerminalDelete = useCallback(
    (id: string) => {
      const ruleCount = countBranchesTo(draftRef.current, id);
      if (ruleCount === 0) {
        deleteTerminalNode(id);
        return;
      }
      setTerminalConfirm({ id, ruleCount });
    },
    [deleteTerminalNode],
  );

  // 画布拖出连线 = 新增分支（v3）：挂在 source 步骤——恰好一个可挂表的结构化条目
  // 时挂它的表（enum 取首值为缺省条件），否则挂 response 表（缺省 when: true）；
  // 建完自动选中弹分支面板，面板内继续配条件；用户实际拖用的连接点写入画布记录
  const createRule = useCallback((connection: Connection) => {
    if (!connection.source || !connection.target || connection.source === connection.target) return;
    if (isTerminalNodeId(connection.source)) return;
    const sourceStep = draftRef.current.steps.find((step) => step.id === connection.source);
    if (!sourceStep) return;
    const routableEntries = sourceStep.outputs.filter(
      (entry) => entry.format !== "origin" && typeof entry.format === "object" && entry.format.type !== "object",
    );
    const targetEntry = routableEntries.length === 1 ? routableEntries[0] : undefined;
    const result = targetEntry ? targetEntry.name : "response";
    const enumValues =
      targetEntry && targetEntry.format !== "origin" && typeof targetEntry.format === "object" && targetEntry.format.type === "enum"
        ? targetEntry.format.values ?? []
        : null;
    const when: BranchDraft["when"] =
      enumValues && enumValues.length > 0
        ? { kind: "value", op: "match", value: enumValues[0], values: [] }
        : { kind: "true" };
    const branch: BranchDraft = {
      id: nextLocalTransitionId(),
      when,
      to: connection.target === END_NODE_ID ? { kind: "end" } : { kind: "steps", ids: [connection.target] },
    };
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step) =>
        step.id === connection.source ? { ...step, ...patchRoutingTable(step, result, (branches) => [...branches, branch]) } : step,
      ),
    }));
    // 拖线时实际使用的连接点写进画布记录；平行序号 = 现有同对分支条数
    if (connection.sourceHandle && connection.targetHandle) {
      const ordinal = draftRef.current.steps.reduce(
        (count, step) =>
          step.id === connection.source
            ? count + routingTables(step).reduce((n, table) => n + table.branches.filter((b) => targetNodeIds(b).includes(connection.target!)).length, 0)
            : count,
        0,
      );
      const key = edgeKey(connection.source, connection.target, ordinal);
      const sourceHandle = connection.sourceHandle;
      const targetHandle = connection.targetHandle;
      setCanvasDraft((current) => ({
        ...current,
        edges: { ...current.edges, [key]: { sourceHandle, targetHandle, offset: 0 } },
      }));
    }
    // 拖线建分支后直接选中弹分支面板：画一条线就配好一条分支
    setSelectedStep(null);
    setSelectedTerminal(null);
    setSelectedEdgeId(edgeId(branch, connection.target));
  }, []);

  const onConnect = useCallback((connection: Connection) => {
    createRule(connection);
  }, [createRule]);

  // 释放落空兜底（Issue #144）：线端没吸到任何连接点但落在了某个节点身体上
  // 时，按指针相对该节点矩形的就近边推导目标连接点补建规则——拖到节点上释放
  // 即可连线，不再静默丢线；落在空白画布上仍是取消（与主流节点编辑器一致）。
  const onConnectEnd = useCallback(
    (event: MouseEvent | TouchEvent, state: FinalConnectionState) => {
      if (state.toHandle) return; // 正常吸附路径，onConnect 已处理
      const fromNodeId = state.fromHandle?.nodeId;
      const sourceHandle = state.fromHandle?.id;
      if (!fromNodeId || !sourceHandle) return;
      if (isTerminalNodeId(fromNodeId)) return;
      const clientX = "changedTouches" in event ? event.changedTouches[0]?.clientX : event.clientX;
      const clientY = "changedTouches" in event ? event.changedTouches[0]?.clientY : event.clientY;
      if (clientX == null || clientY == null) return;
      const pos = reactFlow.screenToFlowPosition({ x: clientX, y: clientY });
      const nodes = canvasDraftRef.current.nodes;
      // 节点矩形外扩容差（Issue #147）：意图点悬浮在边框外 18px，用户瞄准
      // 意图点释放时指针在节点矩形外——外扩 24px（18 + 余量）让这类释放
      // 也能按就近边建规则，不再静默丢线
      const tolerance = 24;
      for (const [id, point] of Object.entries(nodes)) {
        if (id === fromNodeId) continue;
        const size = isTerminalNodeId(id) ? TERMINAL_SIZES[id] : { width: STEP_NODE_WIDTH, height: STEP_NODE_HEIGHT };
        const rect = { left: point.x, top: point.y, right: point.x + size.width, bottom: point.y + size.height };
        if (
          pos.x < rect.left - tolerance ||
          pos.x > rect.right + tolerance ||
          pos.y < rect.top - tolerance ||
          pos.y > rect.bottom + tolerance
        ) {
          continue;
        }
        const side = nearestEdgeOfRect(rect, pos);
        createRule({ source: fromNodeId, sourceHandle, target: id, targetHandle: `in-${side}` });
        return;
      }
    },
    [createRule, reactFlow],
  );

  const onEdgesDelete = useCallback((deleted: Edge[]) => {
    const current = draftRef.current;
    let steps = current.steps;
    for (const edge of deleted) {
      const parsed = parseEdgeId(edge.id);
      if (!parsed) continue;
      // 指向终态的连线 + 该终态节点正被选中 = 这批删除源自「删节点」（React Flow
      // 会把被删节点的相连连线一并传入）：分支保留，由节点删除的确认流程决定
      if (isTerminalNodeId(parsed.target) && selectedTerminalRef.current === parsed.target) continue;
      steps = steps.map((step) => pruneBranchTarget(step, parsed.branchId, parsed.target));
    }
    const next: TemplateDraft = { ...current, steps };
    draftRef.current = next;
    setDraft(next);
    setSelectedEdgeId(null);
    // 删除后同步清理连线记录（平行边序号前移的键位错位一并处理）
    setCanvasDraft((currentCanvas) => alignCanvasToDraft(currentCanvas, next));
  }, []);

  // 键盘 Delete 删节点（onNodesDelete 与 Inspector 危险区共用同一下游）
  const onNodesDelete = useCallback(
    (deleted: Node[]) => {
      for (const node of deleted) {
        if (node.type === "step") {
          removeStep(node.id);
        } else if (node.type === "terminal") {
          requestTerminalDelete(node.id);
        }
      }
    },
    [removeStep, requestTerminalDelete],
  );

  // ---- 校验与保存 ----
  // 校验数据源是 podium（模板校验单点化）：草稿序列化后防抖调
  // POST /api/templates/validate；fixture 定稿图复刻是离线场景，不发请求。
  const draftBody = useMemo(() => serializeTemplateDraft(draft), [draft]);
  const validation = useTemplateValidation(server, draftBody, fixture === null);
  const { report, reportBody, unavailable, serializedBody } = validation;
  const hasErrors = !unavailable && report !== null && reportBody === serializedBody && report.errors.length > 0;
  const blockingIssue = firstIssue(report);

  // 脏状态 = 与基线内容不同（规则体或画布任一）；序列化对比口径与移动端一致。
  // 视口不算变更内容（平移 / 缩放是「看」不是「改」），保存时另行落盘最新值。
  const baselineBodyJson = useMemo(() => JSON.stringify(serializeTemplateDraft(baselineDraft)), [baselineDraft]);
  const canvasJson = useMemo(() => serializeCanvasForCompare(canvasDraft), [canvasDraft]);
  const baselineCanvasJson = useMemo(() => serializeCanvasForCompare(baselineCanvas), [baselineCanvas]);
  const derivedDirty = JSON.stringify(draftBody) !== baselineBodyJson || canvasJson !== baselineCanvasJson;
  const dirty = (fixture?.dirty ?? false) || derivedDirty;

  const save = useCallback(async () => {
    if (saving) return;
    if (!derivedDirty) return;
    // 保存前确保校验结果对得上当前草稿：结果过期（校验中 / 草稿刚变）时先同步
    // 补一次校验；errors 非空则拦截。结果拿不到（fixture / 校验服务不可达）不
    // 拦截——保存接口的 400 template_invalid 是最终拒收。
    let current = report;
    if (reportBody !== serializedBody) {
      current = await validation.refresh();
    }
    if (current !== null && current.errors.length > 0) {
      return; // 状态栏已展示拦截原因
    }
    setSaving(true);
    setSaveError(null);
    // 保存前把孤儿条目清出、缺失连线形态按方位固化（首次定形兜底，加载与
    // 拖拽落点已各自固化，这里只兜新增规则的缺）
    const aligned = ensureEdgeSpecs(alignCanvasToDraft(canvasDraft, draft), draft);
    if (aligned !== canvasDraft) setCanvasDraft(aligned);
    const body = serializeTemplateDraft(draft);
    const canvasBody = serializeCanvas(aligned, reactFlow.getViewport());
    try {
      if (isNew || draft.name !== routeName) {
        // 新建、或改名（服务端无改名语义：POST 新名 + DELETE 旧名 + 画布跟随）
        const created = await createTemplate(server, body);
        if (!isNew) {
          await deleteTemplate(server, routeName);
        }
        await updateTemplateCanvas(server, created.name, canvasBody);
        // 保存后的来源键同步登记（先于任何缓存写入，Issue #113）
        const savedKey = `${server.id}:${created.name}:template:${created.name}@${created.updated_at}@1`;
        savedSourceKeyRef.current = savedKey;
        await queryClient.invalidateQueries({ queryKey: queryKeys.templates(server.id) });
        queryClient.setQueryData(queryKeys.templateCanvas(server.id, created.name), {
          name: created.name,
          canvas: canvasBody,
          created_at: created.created_at,
          updated_at: created.updated_at,
        });
        // 保存成功后预对齐来源基线：路由 / 缓存切换不再触发编辑器整体重置，
        // 选中步骤 / 页签 / 画布视口原地保留（Issue #84 口径延伸到画布）
        setBaselineDraft(draft);
        setBaselineCanvas(aligned);
        setPrevSourceKey(savedKey);
        navigate(`/settings/templates/${encodeURIComponent(created.name)}?server=${encodeURIComponent(server.id)}`, {
          replace: true,
        });
        return;
      }
      const updated = await updateTemplate(server, routeName, body);
      await updateTemplateCanvas(server, routeName, canvasBody);
      // 保存后的来源键同步登记（先于任何缓存写入，Issue #113）
      const savedKey = `${server.id}:${routeName}:template:${routeName}@${updated.updated_at}@1`;
      savedSourceKeyRef.current = savedKey;
      queryClient.setQueryData(queryKeys.templateCanvas(server.id, routeName), {
        name: routeName,
        canvas: canvasBody,
        created_at: updated.created_at,
        updated_at: updated.updated_at,
      });
      setBaselineDraft(draft);
      setBaselineCanvas(aligned);
      // 预对齐来源基线（Issue #84）：缓存的 updated_at 变化不再命中「来源切换」
      // 重置分支——草稿内容本来就等于刚保存的内容，重置只会白丢选中步骤与编辑位置
      setPrevSourceKey(savedKey);
      queryClient.setQueryData(queryKeys.template(server.id, routeName), updated);
      await queryClient.invalidateQueries({ queryKey: queryKeys.templates(server.id) });
    } catch (error) {
      setSaveError(error instanceof ApiError ? `${error.code} · ${error.message}` : String(error));
    } finally {
      setSaving(false);
    }
  }, [saving, report, reportBody, serializedBody, validation, draft, canvasDraft, derivedDirty, isNew, routeName, server, navigate, queryClient, reactFlow]);

  const selected = draft.steps.find((step) => step.id === selectedStep) ?? null;

  // 选中连线 → 对应分支与所属结果表（右栏第三态，#143 表级面板）：多目标分支
  // 拆成多条线，线 id 反解出分支与所属步骤 / 结果；selectedTable = 该结果的全
  // 部分支（面板整表呈现）。分支被删 / 目标改掉后选中自动回落模板设置
  const selectedEdgeParsed = selectedEdgeId ? parseEdgeId(selectedEdgeId) : null;
  const selectedBranch = selectedEdgeParsed ? findBranch(draft, selectedEdgeParsed.branchId) : null;
  const selectedTable =
    selectedBranch !== null
      ? routingTables(selectedBranch.step).find((table) => table.result === selectedBranch.result)?.branches ?? []
      : [];

  return (
    <div className={styles.editor}>
      {/* 顶栏：← back · TEMPLATES / 模板名（点开模板设置抽屉）· + ADD STEP · SAVE */}
      <header className={styles.topbar}>
        <IconButton icon="arrow-left" size={14} label="back to templates" onClick={() => navigate("/settings/templates")} />
        {/* 点击回到模板级设置面板（Issue #81：未选中步骤时右栏默认就是它，
            这里负责从步骤检查面板切回来） */}
        <button type="button" className={styles.title} onClick={() => setSelectedStep(null)} title="template settings">
          <span className={styles.titleDim}>TEMPLATES</span>
          <span className={styles.titleSep}>/</span>
          <span className={styles.titleName}>{draft.name || "unnamed"}</span>
        </button>
        {dirty && <span className={styles.unsaved}>● unsaved</span>}
        <span className={styles.spacer} />
       {/* ADD STEP 三项目录（终态节点显式存在）：STEP 落一个 agent 步骤（类型
            在检查面板随时可改，Issue #78 口径），END / FAILED 只写画布不改规则 */}
        <div className={styles.addWrap}>
          <Button variant="ghost" className={styles.topbarAction} onClick={() => setAddMenuOpen((open) => !open)}>
            <Icon name="plus" size={12} /> ADD STEP
          </Button>
          {addMenuOpen && (
            <>
              {/* 点其他区域关闭菜单的透明遮罩 */}
              <button type="button" className={styles.addMenuBackdrop} aria-label="close menu" onClick={() => setAddMenuOpen(false)} />
              <div className={styles.addMenu}>
                <button
                  type="button"
                  className={styles.addMenuItem}
                  onClick={() => {
                    setAddMenuOpen(false);
                    addStep("agent");
                  }}
                >
                  <Icon name="bot" size={12} /> STEP
                </button>
                <button
                  type="button"
                  className={styles.addMenuItem}
                  onClick={() => {
                    setAddMenuOpen(false);
                    addStep("loop_count_detector");
                  }}
                >
                  <Icon name="workflow" size={12} /> LOOP DETECTOR
                </button>
                {TERMINAL_MENU_ITEMS.map((terminal) => (
                  <button
                    key={terminal.id}
                    type="button"
                    className={styles.addMenuItem}
                    onClick={() => {
                      setAddMenuOpen(false);
                      addTerminal(terminal.id);
                    }}
                  >
                    {terminal.label}
                  </button>
                ))}
              </div>
            </>
          )}
        </div>
        <Button className={styles.topbarAction} disabled={saving || !dirty || hasErrors} onClick={() => void save()}>
          <Icon name="save" size={12} />
          <span className={styles.saveLabel}>{saving ? "SAVING" : "SAVE"}</span>
        </Button>
      </header>

      {saveError && (
        <div className={styles.saveError} role="alert">
          <span className={styles.saveErrorText}>SAVE FAILED · {saveError}</span>
          <button type="button" className={styles.saveErrorClose} aria-label="dismiss" onClick={() => setSaveError(null)}>
            <Icon name="x" size={11} />
          </button>
        </div>
      )}

      <div className={styles.main}>
        {/* 画布区：网格底 + React Flow + 缩放控件 + 小地图 */}
        <div className={styles.canvasWrap}>
          <ReactFlow
            className={styles.canvas}
            nodes={nodes}
            edges={edges}
            nodeTypes={CANVAS_NODE_TYPES}
            edgeTypes={CANVAS_EDGE_TYPES}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onNodesDelete={onNodesDelete}
            onEdgesDelete={onEdgesDelete}
            onConnect={onConnect}
            // 释放落空兜底（Issue #144）：线端没吸到连接点但落在某个节点身体上
            // 时按就近边补建规则，不再静默丢线
            onConnectEnd={onConnectEnd}
            // 拖拽落点（mouseup）固化：无记录连线在此推导一次并写回画布草稿
            // （用户建议的 mouseup 兜底口径），渲染期不再逐帧推导
            onNodeDragStop={() => {
              // 位置已由 onNodesChange 的最后一条 position 变更落画布草稿；
              // 这里对无记录连线做落点定形（渲染期纯查表的最后一次补齐），
              // 并清除对齐辅助线（拖拽结束，Issue #119 问题 3）
              setAlignmentGuides(null);
              setDraggingNodeId(null);
              setCanvasDraft((current) => ensureEdgeSpecs(current, draftRef.current));
            }}
            onNodeClick={(_, node) => {
              if (node.type === "step") {
                setSelectedStep(node.id);
                setSelectedTerminal(null);
                setSelectedEdgeId(null);
              }
              // END 节点直达模板设置面板的 Final response 段（Issue #81）；
              // 终态节点显式受控选中（Delete 删除依赖它）
              if (node.type === "terminal") {
                setSelectedStep(null);
                setSelectedTerminal(node.id);
                if (node.id === END_NODE_ID) setFocusSection("final-response");
              }
            }}
            onPaneClick={() => {
              setSelectedStep(null);
              setSelectedTerminal(null);
              setSelectedEdgeId(null);
            }}
            onMove={(_, viewport) => setViewportLabel(`${Math.round(viewport.zoom * 100)}%`)}
            // 松散连接模式：出入连接点同位叠放（四边中心复合点）时，建线的
            // 就近解析可能命中任意一个叠放手柄；严格模式对可互连类型有约束。
            // 松散模式任意类型互连，几何按边计算不受 in / out 影响。
            connectionMode={ConnectionMode.Loose}
            connectionRadius={28}
            // 选中连线抬升到节点层之上：线端手柄 / 线体不再被节点本体遮挡，
            // 抓取、拖动、穿越节点的线段都直接可见可命中（飞书画板同款层级）
            elevateEdgesOnSelect={true}
            deleteKeyCode={["Delete", "Backspace"]}
            minZoom={0.2}
            maxZoom={2}
            proOptions={{ hideAttribution: true }}
          >
            {/* onEdgesChange 直桥（Issue #95 缺陷二）：实测 React Flow 12.12.0 +
                React 19.3.1 组合下 store 的 onEdgesChange 字段始终为 null
                （onNodesChange / onConnect 等兄弟字段正常），select 变更被
                triggerEdgeChanges 静默丢弃，连线选中完全失效。此桥绕过注入
                断点直接写 store；prop 同时保留，两处写入同一函数无冲突。 */}
            <EdgeChangeBridge onEdgesChange={onEdgesChange} />
            <MiniMap
              className={styles.minimap}
              pannable
              zoomable
              nodeColor={colors.edge}
              maskColor="rgba(10, 14, 10, 0.6)"
              maskStrokeColor={colors.accent}
              bgColor={colors.panel}
            />
            <Background variant={BackgroundVariant.Lines} gap={88} size={1} color={colors.grid} />
          </ReactFlow>
          {/* 节点对齐辅助线（Issue #119 问题 3）：拖动节点对齐其他节点时显示的
              细虚线（画布坐标 × zoom + 平移换算为容器像素，随帧刷新） */}
          {alignmentGuides && (() => {
            const viewport = reactFlow.getViewport();
            return (
              <div className={styles.alignmentGuides} aria-hidden>
                {alignmentGuides.vertical !== null && (
                  <div className={styles.alignmentGuideV} style={{ left: `${alignmentGuides.vertical * viewport.zoom + viewport.x}px` }} />
                )}
                {alignmentGuides.horizontal !== null && (
                  <div className={styles.alignmentGuideH} style={{ top: `${alignmentGuides.horizontal * viewport.zoom + viewport.y}px` }} />
                )}
              </div>
            );
          })()}
          <div className={styles.zoomControls}>
            <IconButton icon="minus" size={12} label="zoom out" onClick={() => void reactFlow.zoomOut()} />
            <span className={styles.zoomLabel}>{viewportLabel}</span>
            <IconButton icon="plus" size={12} label="zoom in" onClick={() => void reactFlow.zoomIn()} />
            <IconButton icon="maximize" size={12} label="fit view" onClick={() => void reactFlow.fitView({ padding: 0.15 })} />
          </div>
        </div>

        {/* 右栏三态（Issue #81 + 画布连线面板）：未选中步骤默认展示模板级设置，
            选中步骤切换检查面板，选中连线切换转移规则面板，点画布空白 / 顶栏
            模板名回到模板级设置 */}
        {selectedBranch ? (
          <TransitionPanel
            fromStep={selectedBranch.step}
            result={selectedBranch.result}
            branches={selectedTable}
            selectedBranchId={selectedBranch.branch.id}
            stepIds={draft.steps.map((step) => step.id)}
            onPatchBranch={(branchId, patch) => patchBranch(selectedBranch.step.id, selectedBranch.result, branchId, patch)}
            onMoveTable={(nextResult) => moveBranchTable(selectedBranch.step.id, selectedBranch.result, nextResult, selectedBranch.branch.id)}
            onSelectBranch={(branchId) => {
              // 反向联动（#143）：面板段落点击 → 画布选中该段（多目标段 = 全部线高亮）
              const target = selectedTable.find((b) => b.id === branchId)?.to;
              const firstEdgeId =
                target === undefined
                  ? null
                  : target.kind === "end"
                    ? `${branchId}::$end`
                    : (target.ids[0] !== undefined ? `${branchId}::${target.ids[0]}` : null);
              if (firstEdgeId !== null) setSelectedEdgeId(firstEdgeId);
            }}
            onAddBranch={(beforeIndex) => addBranchAt(selectedBranch.step.id, selectedBranch.result, beforeIndex)}
            onSetMode={(always) => setTableMode(selectedBranch.step.id, selectedBranch.result, selectedBranch.branch.id, always)}
            onRemoveSelected={() => {
              removeBranch(selectedBranch.step.id, selectedBranch.result, selectedBranch.branch.id);
              setSelectedEdgeId(null);
            }}
          />
        ) : selected ? (
          <StepInspector
            draft={draft}
            step={selected}
            tab={tab}
            onTabChange={setTab}
            metadata={metadata}
            onPatchStep={(patch) => patchStep(selected.id, patch)}
            onRemoveStep={() => removeStep(selected.id)}
          />
        ) : (
          <TemplateSettingsPanel draft={draft} onPatch={patchDraft} focusSection={focusSection} />
        )}
      </div>

      {/* 底部状态栏：计数 + 服务端校验结果（POST /api/templates/validate）。
          VALID = 无 error 硬违例（缺 otherwise / 不可达是运行期风险提示，不阻断）；
          fixture 复刻定稿图时可隐藏 warning 段；校验服务不可达时允许保存，
          由保存接口最终拒收。 */}
      <footer className={styles.statusbar}>
        <span className={styles.counts}>
          {draft.steps.length} STEPS · {countAllBranches(draft)} BRANCHES
        </span>
        {unavailable ? (
          <span className={styles.statusWarn}>⚠ 校验服务暂不可用（可直接保存，由服务端最终校验）</span>
        ) : hasErrors ? (
          <span className={styles.statusError}>✗ {blockingIssue}</span>
        ) : (
          <span className={styles.statusOk}>✓ VALID</span>
        )}
        {!unavailable && !hasErrors && !fixture?.hideWarnings && report && report.warnings.length > 0 && (
          <span className={styles.statusWarn}>⚠ {report.warnings[0]}</span>
        )}
      </footer>

      {/* 终态节点删除确认：规则保留、运行行为不变，画布不再显示其连线 */}
      <ConfirmModal
        open={terminalConfirm !== null}
        onClose={() => setTerminalConfirm(null)}
        title="Delete END node"
        confirmLabel="Delete node"
        onConfirm={() => {
          if (terminalConfirm) deleteTerminalNode(terminalConfirm.id);
        }}
      >
        {terminalConfirm?.ruleCount} branch{terminalConfirm?.ruleCount === 1 ? "" : "es"} pointing at this terminal
        will be kept and still run — the canvas just stops showing the node and its lines.
      </ConfirmModal>

    </div>
  );
}

/** 模板不存在（404）/ 载入失败的占位。 */
export function TemplateMissing({ name }: { name: string }) {
  const navigate = useNavigate();
  return (
    <div className={styles.editor}>
      <header className={styles.topbar}>
        <IconButton icon="arrow-left" size={14} label="back to templates" onClick={() => navigate("/settings/templates")} />
        <span className={styles.title}>
          <span className={styles.titleDim}>TEMPLATES</span>
          <span className={styles.titleSep}>/</span>
          <span className={styles.titleName}>{name}</span>
        </span>
      </header>
      <div className={styles.missing}>
        <span className="text-note">template not found — it may have been deleted</span>
        <Button variant="ghost" onClick={() => navigate("/settings/templates")}>
          back to templates
        </Button>
      </div>
    </div>
  );
}

export function TemplateEditor(props: TemplateEditorProps) {
  return (
    <ReactFlowProvider>
      <TemplateEditorBody {...props} />
    </ReactFlowProvider>
  );
}
