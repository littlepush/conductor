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

import { Modal } from "../../../components/Modal";
import { Button } from "../../../components/Button";
import { ConfirmModal } from "../../../components/ConfirmModal";
import { Icon } from "../../../components/icons";
import { IconButton } from "../../../components/IconButton";
import type { MetadataEnvelope, ServerEntry, Template } from "../../../lib/api/types";
import { ApiError } from "../../../lib/api/request";
import { saveTemplate, type TemplateOriginal, type TemplateValidationIssue } from "../../../lib/api/templates";
import { queryKeys } from "../../../lib/query";
import { loadTemplateLayout } from "../../../lib/storage/templateLayout";
import { useUiStore } from "../../../stores/ui";
import { buildRoute, nearestEdgeOfRect, outwardNormal, type Pt } from "./edgeGeometry";
import { moveConnectionPoint, moveSegment, segmentSnapTargets, snapSegmentPosition, visiblePoints, type SegmentDrag } from "./pointRoute";
import {
  TERMINAL_SIZES,
  alignCanvasToDraft,
  canvasAnchor,
  canvasFromLegacy,
  DEFAULT_VIEWPORT,
  edgeKey,
  ensureEdgeSpecs,
  handleSide,
  initialCanvasFromTemplate,
  isDefaultViewport,
  moveEdgesForNodes,
  NODE_ALIGNMENT_TOLERANCE,
  parseCanvas,
  serializeCanvas,
  serializeCanvasForCompare,
  snapNodePosition,
  STEP_NODE_HEIGHT,
  STEP_NODE_WIDTH,
  type CanvasDraft,
  type CanvasPoint,
  type NodeAlignmentGuides,
} from "./canvasModel";
import {
  acceptsOutgoingRule,
  END_NODE_ID,
  newStepDraft,
  nextStepName,
  newTemplateDraft,
  parseTemplateBody,
  patchStepDraft,
  renameTemplateStep,
  serializeTemplateDraft,
  signalEntries,
  operatorsForSignal,
  type BranchDraft,
  type BranchWhen,
  type RoutingAtom,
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
  type EdgeInteraction,
} from "./canvasNodes";

function configuredZoom(raw: string | undefined, fallback: number): number {
  const value = raw === undefined ? fallback : Number(raw);
  return Number.isFinite(value) && value > 0 ? value : fallback;
}

const TEMPLATE_MIN_ZOOM = configuredZoom(import.meta.env.VITE_TEMPLATE_MIN_ZOOM, 0.2);
const configuredMaxZoom = configuredZoom(import.meta.env.VITE_TEMPLATE_MAX_ZOOM, 2);
const TEMPLATE_MAX_ZOOM = configuredMaxZoom > TEMPLATE_MIN_ZOOM
  ? configuredMaxZoom
  : TEMPLATE_MIN_ZOOM * 2;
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

// ---- 规则表操作纯函数（draft.steps 上的局部修改，v4：每步一张表挂在 step.routing） ----

/** 删步骤清理：剔除指向该步骤的目标；目标清空的规则整条移除。 */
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

/** 删线：从指定规则的目标里移除一个目标；目标清空则整条规则移除。 */
function pruneBranchTarget(step: StepDraft, branchId: string, target: string): StepDraft {
  const next: BranchDraft[] = [];
  for (const branch of step.routing) {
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
  return next.length !== step.routing.length || next.some((branch, index) => branch !== step.routing[index])
    ? { ...step, routing: next }
    : step;
}

let branchSeq = 0;

/** 步骤可作条件的首颗原子（新条件规则的缺省形态）：首个可作条件的条目
 *  （enum 取首枚举值、boolean 取 false，其余置空待填）；无可用条目时原子置空。 */
function defaultAtomFor(step: StepDraft): RoutingAtom {
  const first = signalEntries(step)[0];
  if (!first) return { output: "", op: "match", value: "", values: [] };
  return {
    output: first.name,
    op: operatorsForSignal(first.kind)[0],
    value:
      first.kind === "enum" && first.enumValues && first.enumValues.length > 0
        ? first.enumValues[0]
        : first.kind === "boolean"
          ? "false"
          : "",
    values: [],
  };
}

/** 新空条件规则（段落 Add branch 用）：本地 id + 缺省条件原子 + 默认目标 end。 */
function newBranchDraft(step: StepDraft): BranchDraft {
  branchSeq += 1;
  return {
    id: `local_${Date.now().toString(36)}_${branchSeq}`,
    when: { kind: "conditions", atoms: [defaultAtomFor(step)] },
    to: { kind: "end" },
  };
}

/** 表模式切换（#143 / v4 #151）：true = 转 Always（整表变唯一一条 when:true
 *  规则——true 只能独占一张表，面板已保证仅在单规则表时可切）；false = 转
 *  Conditional（唯一段变首个 if 段，条件置空待填——设计定稿口径，「+ 加条件」
 *  再逐行补）。仅单规则表可用。 */
function setTableModeOn(step: StepDraft, branchId: string, always: boolean): StepDraft {
  return {
    ...step,
    routing: step.routing.map((branch) => {
      if (branch.id !== branchId) return branch;
      if (always) return { ...branch, when: { kind: "true" } as BranchWhen, continue: false };
      return { ...branch, when: { kind: "conditions", atoms: [] } as BranchWhen };
    }),
  };
}

/** 在指定下标前插入一条空条件规则（默认规则前；无默认规则时追加尾部）。 */
function addBranchAtOn(step: StepDraft, beforeIndex: number): StepDraft {
  const fresh = newBranchDraft(step);
  const next = [...step.routing];
  next.splice(Math.min(Math.max(beforeIndex, 0), next.length), 0, fresh);
  return { ...step, routing: next };
}

/** 追加一条 otherwise 默认规则（每表至多一条、居末；面板只在无 else 时提供入口）。 */
function addElseAtOn(step: StepDraft): StepDraft {
  branchSeq += 1;
  const fresh: BranchDraft = {
    id: `local_${Date.now().toString(36)}_${branchSeq}`,
    when: { kind: "otherwise" },
    to: { kind: "end" },
  };
  return { ...step, routing: [...step.routing, fresh] };
}

function findBranch(draft: TemplateDraft, branchId: string): { step: StepDraft; branch: BranchDraft } | null {
  for (const step of draft.steps) {
    const branch = step.routing.find((item) => item.id === branchId);
    if (branch) return { step, branch };
  }
  return null;
}

/** 指向某终态节点（$end）的规则条数（终态删除确认用）。 */
function countBranchesTo(draft: TemplateDraft, terminalId: string): number {
  const canvasTarget = terminalId === END_NODE_ID ? "end" : null;
  let count = 0;
  for (const step of draft.steps) {
    for (const branch of step.routing) {
      if (canvasTarget === "end" && branch.to.kind === "end") count += 1;
    }
  }
  return count;
}

/** 全部规则条数（状态栏计数）。 */
function countAllBranches(draft: TemplateDraft): number {
  return draft.steps.reduce((count, step) => count + step.routing.length, 0);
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
  const [baselineOriginal, setBaselineOriginal] = useState<TemplateOriginal | null>(() =>
    source.kind === "template" ? { body: source.template.body, canvas: source.canvas } : null,
  );
  const pendingSaveRef = useRef<{ key: string; requestId: string } | null>(null);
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
  const [edgeDragPreview, setEdgeDragPreview] = useState<NonNullable<EdgeInteraction["edgeDragPreview"]> | null>(null);
  const edgeDragPreviewRef = useRef<NonNullable<EdgeInteraction["edgeDragPreview"]> | null>(null);
  const handleEndpointChangeRef = useRef<((edgeId: string, which: "source" | "target", handleId: string, points: Pt[]) => void) | null>(null);
  const [tab, setTab] = useState<InspectorTab>(() => fixture?.tab ?? "basic");
  const [focusSection, setFocusSection] = useState<string | null>(null);
  const [focusRequest, setFocusRequest] = useState(0);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveConflict, setSaveConflict] = useState(false);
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
    } else if (savedSourceKeyRef.current !== null && prevSourceKey === savedSourceKeyRef.current) {
      // 保存的过渡帧（Issue #202）：save() 已把基线键推进到「即将出现的新名字」，
      // 但 navigate 的路由更新经 startTransition 晚于这帧渲染——当前帧仍是
      // 保存前的旧来源（基线键 ≠ 来源键）。这不是来源切换，什么都不做等来源
      // 跟上；此时整体重置会把草稿打回保存前的内容。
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
      setBaselineOriginal(
        source.kind === "template" ? { body: source.template.body, canvas: source.canvas } : null,
      );
      pendingSaveRef.current = null;
      setSelectedStep(fixture?.selectedStep ?? null);
      setSelectedTerminal(null);
      setSelectedEdgeId(null);
      setTab(fixture?.tab ?? "basic");
      setSaveError(null);
      setSaveConflict(false);
    }
  }
  /* eslint-enable react-hooks/refs */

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
      // （保存后视口跳 200% 的另一条路径，Issue #113）。保存登记的来源键命中
      // 时也一样（Issue #202）：改名 / 新建保存会 navigate 到新名字，路由变了，
      // 但对用户这只是「改个字段点保存」，不是重新进入画布——按记录恢复会把
      // 恒写 1 的 zoom 套回来（保存后缩放被重置 100%）。只有用户真正换模板 /
      // 重新进入才按草稿恢复视口。
      const routeIdentity = `${server.id}:${routeName}`;
      if (
        viewportAppliedRef.current !== null &&
        (viewportAppliedRouteRef.current === routeIdentity || savedSourceKeyRef.current === sourceKey)
      ) {
        viewportAppliedRef.current = sourceKey;
        viewportAppliedRouteRef.current = routeIdentity;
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
      for (const branch of step.routing) {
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
    if (candidates.length === 0) return null;
    const selected = candidates.find((c) => selectedEdgeId === c.edgeId);
    return selected ?? candidates[candidates.length - 1];
  }, [canvasDraft, selectedEdgeId]);

  const onConnectionPointGrabRef = useRef<(nodeId: string, side: "left" | "right" | "top" | "bottom") => void>(() => {});
  function onConnectionPointGrab(nodeId: string, side: "left" | "right" | "top" | "bottom") {
    const target = connectionPointTarget(nodeId, side);
    if (!target) return;
    const parsed = parseEdgeId(target.edgeId);
    const owner = parsed ? findBranch(draftRef.current, parsed.branchId) : null;
    const key = parsed ? specKeyForBranch(draftRef.current, parsed.branchId, parsed.target) : null;
    const spec = key ? canvasDraft.edges[key] : null;
    if (!parsed || !owner || !spec) return;
    const source = canvasAnchor(canvasDraft.nodes, owner.step.id, spec.sourceHandle);
    const destination = canvasAnchor(canvasDraft.nodes, parsed.target, spec.targetHandle);
    const points = spec.waypoints
      ? [source, ...spec.waypoints, destination]
      : buildRoute({ source, target: destination, sourceNormal: outwardNormal(spec.sourceHandle), targetNormal: outwardNormal(spec.targetHandle), offset: spec.offset }).points;
    beginEdgeEndpointDrag(target.edgeId, target.which, { x: 0, y: 0 }, points);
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

  /** Save the exact route that the user saw on the last drag frame. */
  const commitPointRoute = useCallback((edgeId: string, points: Pt[], endpoint?: { which: "source" | "target"; handleId: string }) => {
    const parsed = parseEdgeId(edgeId);
    if (!parsed) return;
    const key = specKeyForBranch(draftRef.current, parsed.branchId, parsed.target);
    if (!key) return;
    const corners = visiblePoints(points).slice(1, -1);
    setCanvasDraft((current) => {
      const spec = current.edges[key];
      if (!spec) return current;
      const sourceHandle = endpoint?.which === "source" ? endpoint.handleId : spec.sourceHandle;
      const targetHandle = endpoint?.which === "target" ? endpoint.handleId : spec.targetHandle;
      return { ...current, edges: { ...current.edges, [key]: { sourceHandle, targetHandle, offset: 0, waypoints: corners } } };
    });
  }, []);
  const handleEndpointChange = useCallback((edgeId: string, which: "source" | "target", handleId: string, points: Pt[]) => {
    commitPointRoute(edgeId, points, { which, handleId });
  }, [commitPointRoute]);
  useEffect(() => {
    handleEndpointChangeRef.current = handleEndpointChange;
  }, [handleEndpointChange]);

  /** Edit the two points of the grabbed segment; preview retains point identity until release. */
  const beginPointDrag = useCallback((edgeId: string, drag: SegmentDrag, startClient: Pt, gripIndices: number[]) => {
    const zoom = reactFlow.getViewport().zoom || 1;
    const targets = segmentSnapTargets(drag);
    let activeSnap: number | null = null;
    let movedAway = false;
    const move = (event: PointerEvent) => {
      const delta = (drag.normal === "x" ? event.clientX - startClient.x : event.clientY - startClient.y) / zoom;
      const raw = drag.start + delta;
      if (Math.abs(delta * zoom) > 12) movedAway = true;
      const snapped = snapSegmentPosition(raw, targets, zoom, activeSnap, drag.start, movedAway);
      activeSnap = snapped.active;
      const activeHandlePoint = drag.normal === "x"
        ? { x: snapped.position, y: drag.handleAlong }
        : { x: drag.handleAlong, y: snapped.position };
      const next = { edgeId, points: moveSegment(drag, snapped.position), activeSegmentIndex: drag.segmentIndex, activeHandlePoint, gripIndices };
      edgeDragPreviewRef.current = next;
      setEdgeDragPreview(next);
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      const final = edgeDragPreviewRef.current;
      if (final?.edgeId === edgeId && final.points) commitPointRoute(edgeId, final.points);
      edgeDragPreviewRef.current = null;
      setEdgeDragPreview(null);
    };
    const cancel = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      edgeDragPreviewRef.current = null;
      setEdgeDragPreview(null);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", cancel);
  }, [commitPointRoute, reactFlow]);

  /** 端点拖拽生命周期（编辑器级）：线端自由跟随指针（流坐标），候选边由
   *  指针相对锚点节点中心的主轴方向决定；松手按最近边写回连接点 id。 */
  /** 端点拖拽生命周期（Issue #119 简化口径）：拖拽期间锚点节点候选连接点常显
   *  （endpointDragAnchorNodeId → 节点四点全亮）；松手按「指针相对锚点节点
   *  矩形的就近边」吸附落点（替换主轴方向推断，落点可预期），矩形取不到时
   *  回退主轴推断。 */
  const beginEdgeEndpointDrag = useCallback((edgeId: string, which: "source" | "target", _startClient: Pt, points: Pt[]) => {
    const parsed = parseEdgeId(edgeId);
    const branchOwner = parsed ? findBranch(draftRef.current, parsed.branchId) : null;
    const nodeId = which === "source" ? (branchOwner?.step.id ?? "") : (parsed?.target ?? "");
    setEndpointDragAnchorNodeId(nodeId || null);
    const move = (event: PointerEvent) => {
      const nodeEl = Array.from(document.querySelectorAll(".react-flow__node")).find((node) => node.getAttribute("data-id") === nodeId);
      if (!nodeEl) return;
      const rect = nodeEl.getBoundingClientRect();
      const side = nearestEdgeOfRect({ left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom }, { x: event.clientX, y: event.clientY });
      const screenPoint = side === "left" ? { x: rect.left, y: rect.top + rect.height / 2 }
        : side === "right" ? { x: rect.right, y: rect.top + rect.height / 2 }
        : side === "top" ? { x: rect.left + rect.width / 2, y: rect.top }
        : { x: rect.left + rect.width / 2, y: rect.bottom };
      const anchor = reactFlow.screenToFlowPosition(screenPoint);
      const handleId = (which === "source" ? "out-" : "in-") + side;
      const next = { edgeId, points: moveConnectionPoint(points, which, anchor, side), endpoint: { which, handleId, pos: anchor, normal: outwardNormal(handleId), pendingSide: side } };
      edgeDragPreviewRef.current = next;
      setEdgeDragPreview(next);
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      setEndpointDragAnchorNodeId(null);
      const final = edgeDragPreviewRef.current;
      if (final?.edgeId === edgeId && final.endpoint && final.points) {
        handleEndpointChangeRef.current?.(edgeId, which, final.endpoint.handleId, final.points);
      }
      edgeDragPreviewRef.current = null;
      setEdgeDragPreview(null);
    };
    const cancel = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", cancel);
      setEndpointDragAnchorNodeId(null);
      edgeDragPreviewRef.current = null;
      setEdgeDragPreview(null);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", cancel);
  }, [reactFlow]);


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
      for (const branch of step.routing) {
        if (branch.id !== parsed.branchId) continue;
        if (branch.to.kind === "end") ids.add(`${branch.id}::$end`);
        else branch.to.ids.forEach((id) => ids.add(`${branch.id}::${id}`));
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
        onOffsetReset: handleOffsetReset,
        onPointDragStart: beginPointDrag,
        onEndpointDragStart: beginEdgeEndpointDrag,
        edgeDragPreview,
      },
      prevEdgesRef.current,
    );
    prevEdgesRef.current = next;
    return next;
  }, [draft, canvasDraft, colors, selectedEdgeIds, draggingNodeId, handleOffsetReset, beginPointDrag, beginEdgeEndpointDrag, edgeDragPreview]);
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
        const nodes = { ...current.nodes, ...moved };
        return { ...current, nodes, edges: moveEdgesForNodes(current, nodes, new Set([nodeId])) };
      });
      return;
    }
    if (Object.keys(moved).length > 1) {
      setAlignmentGuides(null);
      setCanvasDraft((current) => {
        const nodes = { ...current.nodes, ...moved };
        return { ...current, nodes, edges: moveEdgesForNodes(current, nodes, new Set(Object.keys(moved))) };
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
      // 改名冲突防御（Issue #165）：目标 id 与其他现存步骤重名时拒绝落草稿——
      // 草稿出现重复 id 后，序列化按对象键写入会静默吞掉同名步骤（数据破坏）。
      // 正常路径不会走到这里（输入框为提交制且已做冲突校验），此为运行期防线。
      if (patch.id !== undefined && patch.id !== id && draftRef.current.steps.some((step) => step.id === patch.id)) {
        return;
      }
      setDraft((current) => {
        const next = { ...current, steps: current.steps.map((step) => step.id === id
          ? patchStepDraft(step, { ...patch, id }) : step) };
        return patch.id && patch.id !== id ? renameTemplateStep(next, id, patch.id) : next;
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
        .map((step) => ({ ...step, routing: dropBranchTarget(step.routing, id) }));
      const next: TemplateDraft = { ...current, steps, entry: current.entry === id ? "" : current.entry };
      draftRef.current = next;
      setDraft(next);
      setSelectedStep((currentSelected) => (currentSelected === id ? null : currentSelected));
      // 画布记录同步清理该步骤的位置与相关连线（孤儿条目不进内存）
      setCanvasDraft((currentCanvas) => alignCanvasToDraft(currentCanvas, next));
    },
    [],
  );

  const patchBranch = useCallback((stepId: string, branchId: string, patch: Partial<BranchDraft>) => {
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step) =>
        step.id === stepId
          ? { ...step, routing: step.routing.map((b) => (b.id === branchId ? { ...b, ...patch } : b)) }
          : step,
      ),
    }));
  }, []);

  const removeBranch = useCallback((stepId: string, branchId: string) => {
    const current = draftRef.current;
    const next: TemplateDraft = {
      ...current,
      steps: current.steps.map((step) =>
        step.id === stepId ? { ...step, routing: step.routing.filter((b) => b.id !== branchId) } : step,
      ),
    };
    draftRef.current = next;
    setDraft(next);
    // 规则删除后对应连线记录可能成为孤儿（同对平行边序号前移），同步对齐
    setCanvasDraft((currentCanvas) => alignCanvasToDraft(currentCanvas, next));
  }, []);

  /** 在指定下标前插入一条空条件规则（表级操作，#143）。 */
  const addBranchAt = useCallback((stepId: string, beforeIndex: number) => {
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step) => (step.id === stepId ? addBranchAtOn(step, beforeIndex) : step)),
    }));
    // 新规则可能还没有连线记录，交给 ensureEdgeSpecs 在拖拽结束 / 保存时兜底
  }, []);

  /** 追加一条 otherwise 默认规则（v4：每表至多一条、居末）。 */
  const addElseAt = useCallback((stepId: string) => {
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step) => (step.id === stepId ? addElseAtOn(step) : step)),
    }));
  }, []);

  /** 表模式切换（#143 / v4）：Always / Conditional 互转。 */
  const setTableMode = useCallback((stepId: string, branchId: string, always: boolean) => {
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step) => (step.id === stepId ? setTableModeOn(step, branchId, always) : step)),
    }));
  }, []);

  // ---- +ADD STEP（三项目录：STEP / END / FAILED；终态节点显式存在） ----
  const addStep = useCallback(
    (type: "agent" | "human" | "loop_count_detector" | "for_each") => {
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

  // 画布拖出连线 = 新增规则（v4 #151）：挂在 source 步骤唯一的规则表上。
  // 新规则的 when 形态按步骤条件词汇表与现有表推导：
  // - 恰好一个可作条件的 enum 条目 → 条件原子（取首枚举值）；
  // - 其余情况：空表 → 无条件规则（when: true，独占）；表里已有规则但还没有
  //   otherwise → otherwise 默认规则；已有了 → 退化为条件原子（首个可作条件
  //   条目，值置空待填）。true 只能独占一张表，绝不塞 true 进已有规则的表；
  // - 现有表是「唯一一条 true 规则」时，追加规则会把旧 true 降级为 otherwise
  //   （居末），新规则插在前面——语义从「恒去 X」变成「条件 → 新目标，否则 X」。
  // 建完自动选中弹规则面板，面板内继续配条件；用户实际拖用的连接点写入画布记录
  const createRule = useCallback((connection: Connection) => {
    if (!connection.source || !connection.target || connection.source === connection.target) return;
    if (isTerminalNodeId(connection.source)) return;
    const sourceStep = draftRef.current.steps.find((step) => step.id === connection.source);
    // The canvas drag-out entry must enforce the same shape as the rule panel:
    // an auto_reply table holds exactly two rules, so further drag-outs are dropped.
    if (!sourceStep || !acceptsOutgoingRule(sourceStep)) return;
    const signals = signalEntries(sourceStep);
    const uniqueEnum = signals.length === 1 && signals[0].kind === "enum" && (signals[0].enumValues?.length ?? 0) > 0
      ? signals[0]
      : undefined;
    const hasOtherwise = sourceStep.routing.some((branch) => branch.when.kind === "otherwise");
    const soleTrue = sourceStep.routing.length === 1 && sourceStep.routing[0].when.kind === "true";

    let when: BranchWhen;
    if (sourceStep.type === "for_each") {
      when = { kind: "conditions", atoms: [{ output: "has_item", op: "match", value: sourceStep.routing.length === 0 ? "true" : "false", values: [] }] };
    } else if (sourceStep.type === "loop_count_detector") {
      // detector 拖线默认条件原子（Issue #169）：Always 语义不可能——detector 的
      // 存在意义就是对内置布尔条目 loop 分支；默认 loop=true（达标分支先连，
      // 用户可在面板改成 false）
      // 草稿 value 用字符串 "true"（RoutingAtom.value 是 string）；序列化时
      // typedOperand 按条目类型（boolean）转回 JSON 布尔
      when = { kind: "conditions", atoms: [{ output: "loop", op: "match", value: "true", values: [] }] };
    } else if (sourceStep.type === "auto_reply") {
      // auto_reply drag-out default atom (Issue #276): the server accepts only
      // the two single-condition auto_reply rules, so a dragged route defaults
      // to the value not yet used — two drags produce the required
      // auto_reply=true / auto_reply=false pair; the draft value is the string
      // "true"/"false" (RoutingAtom.value is a string) and serialization
      // converts it back to a JSON boolean via the signal type
      const hasTrueBranch = sourceStep.routing.some(
        (branch) => branch.when.kind === "conditions"
          && branch.when.atoms.some((atom) => atom.output === "auto_reply" && atom.value === "true"),
      );
      when = { kind: "conditions", atoms: [{ output: "auto_reply", op: "match", value: hasTrueBranch ? "false" : "true", values: [] }] };
    } else if (uniqueEnum) {
      when = { kind: "conditions", atoms: [{ output: uniqueEnum.name, op: "match", value: uniqueEnum.enumValues![0], values: [] }] };
    } else if (sourceStep.routing.length === 0) {
      when = { kind: "true" };
    } else if (hasOtherwise || soleTrue) {
      // 已有默认规则（不能重复），或旧表是唯一 true 规则（降级为 otherwise 后新规则走条件）
      when = { kind: "conditions", atoms: [defaultAtomFor(sourceStep)] };
    } else {
      // 条件表还没有默认规则：补 otherwise（唯一、居末）
      when = { kind: "otherwise" };
    }

    const branch: BranchDraft = {
      id: nextLocalTransitionId(),
      when,
      to: connection.target === END_NODE_ID ? { kind: "end" } : { kind: "steps", ids: [connection.target] },
    };
    setDraft((current) => ({
      ...current,
      steps: current.steps.map((step) => {
        if (step.id !== connection.source) return step;
        // 旧表是唯一一条 true 规则：true 不得与条件混表，降级为 otherwise 居末
        if (step.routing.length === 1 && step.routing[0].when.kind === "true" && branch.when.kind === "conditions") {
          return {
            ...step,
            routing: [branch, { ...step.routing[0], when: { kind: "otherwise" } as BranchWhen, continue: false }],
          };
        }
        // otherwise 必须居末：追加条件规则时插在它前面
        if (branch.when.kind !== "otherwise" && step.routing.some((b) => b.when.kind === "otherwise")) {
          const insertAt = step.routing.findIndex((b) => b.when.kind === "otherwise");
          const next = [...step.routing];
          next.splice(insertAt, 0, branch);
          return { ...step, routing: next };
        }
        return { ...step, routing: [...step.routing, branch] };
      }),
    }));
    // 拖线时实际使用的连接点写进画布记录；平行序号 = 现有同对规则条数
    if (connection.sourceHandle && connection.targetHandle) {
      const ordinal = draftRef.current.steps.reduce(
        (count, step) =>
          step.id === connection.source
            ? count + step.routing.filter((b) => targetNodeIds(b).includes(connection.target!)).length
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
    // 拖线建规则后直接选中弹规则面板：画一条线就配好一条规则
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
  const hasWarnings = !unavailable && report !== null && reportBody === serializedBody && report.warnings.length > 0;
  const [issueSelection, setIssueSelection] = useState({ body: "", index: 0 });
  const reportedIssues: TemplateValidationIssue[] = report?.issues ?? [
    ...(report?.errors ?? []).map((message) => ({ severity: "error" as const, message })),
    ...(report?.warnings ?? []).map((message) => ({ severity: "warning" as const, message })),
  ];
  const errorIssues = reportedIssues.filter((issue) => issue.severity !== "warning");
  const warningIssues = reportedIssues.filter((issue) => issue.severity === "warning");
  const issues = hasErrors ? errorIssues : hasWarnings ? warningIssues : [];
  const issueIndex = issueSelection.body === serializedBody ? issueSelection.index % Math.max(issues.length, 1) : 0;
  const currentIssue = issues[issueIndex];
  const blockingIssue = currentIssue?.message ?? firstIssue(report);
  const invalidSteps = new Set(errorIssues.map((issue) => issue.step_id).filter(Boolean));
  const invalidBranches = new Set(errorIssues.flatMap((issue) => {
    const step = draft.steps.find((item) => item.id === issue.step_id);
    return issue.field === "routing" && step
      ? step.routing.filter((_, index) => issue.rule_index === undefined || index === issue.rule_index).map((branch) => branch.id) : [];
  }));
  const displayNodes = nodes.map((node) => invalidSteps.has(node.id) ? { ...node, data: { ...node.data, invalid: true } } : node);
  const displayEdges = edges.map((edge) => invalidBranches.has(parseEdgeId(edge.id)?.branchId ?? "")
    ? { ...edge, className: styles.invalidEdge, style: { ...edge.style, stroke: "var(--err)", strokeWidth: 2 } } : edge);
  const templateFields = new Set([
    "name",
    "entry",
    "final_response",
    "timeout_seconds",
    "max_parallel",
    "on_abnormal_exit",
    "max_resume_depth",
  ]);
  const canLocateIssue = (issue: TemplateValidationIssue | undefined) => Boolean(
    issue?.step_id || (issue?.field !== undefined && templateFields.has(issue.field)),
  );
  const locateIssue = (issue: typeof currentIssue) => {
    if (!issue) return;
    setSelectedTerminal(null);
    setSelectedEdgeId(null);
    setSelectedStep(issue.step_id ?? null);
    if (!issue.step_id && issue.field && templateFields.has(issue.field)) {
      setFocusSection(issue.field === "final_response" ? "final-response" : issue.field);
      setFocusRequest((value) => value + 1);
    }
    if (!issue.step_id) return;
    const step = draft.steps.find((item) => item.id === issue.step_id);
    const branch = step?.routing[issue.rule_index ?? 0];
    if (issue.field === "routing" && branch) {
      setSelectedStep(null);
      setSelectedEdgeId(edgeId(branch, targetNodeIds(branch)[0] ?? END_NODE_ID));
    } else setTab(["extra_inputs", "extra_input_titles", "outputs", "inputs", "step_response"].includes(issue.field ?? "") ? "io" : "basic");
    void reactFlow.fitView({ nodes: [{ id: issue.step_id }], maxZoom: 1, duration: 200 });
  };

  // 脏状态 = 与基线内容不同（规则体或画布任一）；序列化对比口径与移动端一致。
  // 视口不算变更内容（平移 / 缩放是「看」不是「改」），保存时另行落盘最新值。
  const baselineBodyJson = useMemo(() => JSON.stringify(serializeTemplateDraft(baselineDraft)), [baselineDraft]);
  const canvasJson = useMemo(() => serializeCanvasForCompare(canvasDraft), [canvasDraft]);
  const baselineCanvasJson = useMemo(() => serializeCanvasForCompare(baselineCanvas), [baselineCanvas]);
  const derivedDirty = JSON.stringify(draftBody) !== baselineBodyJson || canvasJson !== baselineCanvasJson;
  const dirty = (fixture?.dirty ?? false) || derivedDirty;

  const save = useCallback(async () => {
    if (saving) return false;
    if (!derivedDirty) return true;
    // 保存前确保校验结果对得上当前草稿：结果过期（校验中 / 草稿刚变）时先同步
    // 补一次校验；errors 非空则拦截。结果拿不到（fixture / 校验服务不可达）不
    // 拦截——保存接口的 400 template_invalid 是最终拒收。
    let current = report;
    if (reportBody !== serializedBody) {
      current = await validation.refresh();
    }
    if (current !== null && current.errors.length > 0) {
      return false; // 状态栏已展示拦截原因
    }
    setSaving(true);
    setSaveError(null);
    // 保存前把孤儿条目清出、缺失连线形态按方位固化（首次定形兜底，加载与
    // 拖拽落点已各自固化，这里只兜新增规则的缺）
    const aligned = ensureEdgeSpecs(alignCanvasToDraft(canvasDraft, draft), draft);
    if (aligned !== canvasDraft) setCanvasDraft(aligned);
    const body = serializeTemplateDraft(draft);
    const canvasBody = serializeCanvas(aligned, reactFlow.getViewport());
    const payloadKey = JSON.stringify({
      original_name: isNew ? null : routeName,
      original: baselineOriginal,
      body,
      canvas: canvasBody,
    });
    if (pendingSaveRef.current?.key !== payloadKey) {
      pendingSaveRef.current = { key: payloadKey, requestId: crypto.randomUUID() };
    }
    try {
      const updated = await saveTemplate(server, {
        request_id: pendingSaveRef.current.requestId,
        original_name: isNew ? null : routeName,
        original: isNew ? null : baselineOriginal,
        body,
        canvas: canvasBody,
      });
      pendingSaveRef.current = null;
      if (updated.current === false) {
        await queryClient.invalidateQueries({ queryKey: queryKeys.templates(server.id) });
        navigate(`/settings/templates?server=${encodeURIComponent(server.id)}`, { replace: true });
        return true;
      }
      setBaselineOriginal({ body: updated.body, canvas: updated.canvas ?? null });
      setSaveConflict(false);
      if (isNew || draft.name !== routeName) {
        // 保存后的来源键同步登记（先于任何缓存写入，Issue #113）
        const savedKey = `${server.id}:${updated.name}:template:${updated.name}@${updated.updated_at}@1`;
        savedSourceKeyRef.current = savedKey;
        await queryClient.invalidateQueries({ queryKey: queryKeys.templates(server.id) });
        // 新名字的模板详情缓存也要预写（Issue #202）：navigate 后新路由的详情
        // 查询没有缓存就会先渲染「载入中」，编辑器整个卸载再重挂——页面跳动、
        // 视口重置的来源。预写后路由切换瞬间就有数据，编辑器原地保留。
        queryClient.setQueryData(queryKeys.template(server.id, updated.name), updated);
        queryClient.setQueryData(queryKeys.templateCanvas(server.id, updated.name), {
          name: updated.name,
          canvas: updated.canvas ?? null,
          created_at: updated.created_at,
          updated_at: updated.updated_at,
        });
        // 保存成功后预对齐来源基线：路由 / 缓存切换不再触发编辑器整体重置，
        // 选中步骤 / 页签 / 画布视口原地保留（Issue #84 口径延伸到画布）
        setBaselineDraft(draft);
        setBaselineCanvas(aligned);
        setPrevSourceKey(savedKey);
        navigate(`/settings/templates/${encodeURIComponent(updated.name)}?server=${encodeURIComponent(server.id)}`, {
          replace: true,
        });
        return true;
      }
      // 保存后的来源键同步登记（先于任何缓存写入，Issue #113）
      const savedKey = `${server.id}:${routeName}:template:${routeName}@${updated.updated_at}@1`;
      savedSourceKeyRef.current = savedKey;
      queryClient.setQueryData(queryKeys.templateCanvas(server.id, routeName), {
        name: routeName,
        canvas: updated.canvas ?? null,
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
      return true;
    } catch (error) {
      setSaveError(error instanceof ApiError ? `${error.code} · ${error.message}` : String(error));
      if (error instanceof ApiError && error.code === "template_changed") setSaveConflict(true);
      return false;
    } finally {
      setSaving(false);
    }
  }, [saving, report, reportBody, serializedBody, validation, draft, canvasDraft, derivedDirty, isNew, routeName, server, navigate, queryClient, reactFlow, baselineOriginal]);

  const [openTarget, setOpenTarget] = useState<string | null>(null);
  const openTemplate = (name: string) => navigate(`/settings/templates/${encodeURIComponent(name)}?server=${encodeURIComponent(server.id)}`);
  const requestOpenTemplate = (name: string) => {
    if (dirty) setOpenTarget(name);
    else openTemplate(name);
  };

  const selected = draft.steps.find((step) => step.id === selectedStep) ?? null;

  // 选中连线 → 对应规则与所属步骤的规则表（右栏第三态，#143 / v4）：多目标规则
  // 拆成多条线，线 id 反解出规则与所属步骤；selectedTable = 该步骤的全部规则
  // （面板整表呈现）。规则被删 / 目标改掉后选中自动回落模板设置
  const selectedEdgeParsed = selectedEdgeId ? parseEdgeId(selectedEdgeId) : null;
  const selectedBranch = selectedEdgeParsed ? findBranch(draft, selectedEdgeParsed.branchId) : null;
  const selectedTable = selectedBranch !== null ? selectedBranch.step.routing : [];

  return (
    <div className={styles.editor}>
      <Modal
        open={saveConflict}
        onClose={() => setSaveConflict(false)}
        title="Template changed"
        footer={<>
          <Button variant="ghost" onClick={() => setSaveConflict(false)}>Keep editing</Button>
          <Button onClick={() => window.location.reload()}>Reload template</Button>
        </>}
      >
        This template changed after you opened it. Reload before saving again. Your edits remain here until you reload.
      </Modal>
      <Modal open={openTarget !== null} onClose={() => setOpenTarget(null)} title="Open template" footer={<>
        <Button variant="ghost" onClick={() => setOpenTarget(null)}>Cancel</Button>
        <Button variant="danger" onClick={() => { if (openTarget) openTemplate(openTarget); setOpenTarget(null); }}>Discard and open</Button>
        <Button disabled={saving} onClick={() => { const target = openTarget; void save().then((saved) => { if (saved && target) { setOpenTarget(null); openTemplate(target); } }); }}>Save and open</Button>
      </>}>Save your changes before opening another template?{saveError && <p role="alert">{saveError}</p>}{report?.errors.map((message, index) => <p key={index} role="alert">{message}</p>)}</Modal>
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
                {/* #167：LOOP DETECTOR 不再单列——detector 是执行体绑定（action
                    属性）不是创建分支，创建路径 = 加 STEP → 检查面板 Type 切换 */}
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
            nodes={displayNodes}
            edges={displayEdges}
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
              // END 节点直达模板设置面板的 Final reply 段（Issue #81）；
              // 终态节点显式受控选中（Delete 删除依赖它）
              if (node.type === "terminal") {
                setSelectedStep(null);
                setSelectedTerminal(node.id);
                if (node.id === END_NODE_ID) {
                  setFocusSection("final-response");
                  setFocusRequest((value) => value + 1);
                }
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
            minZoom={TEMPLATE_MIN_ZOOM}
            maxZoom={TEMPLATE_MAX_ZOOM}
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
              nodeComponent={(node) => {
                const kind = draft.steps.find((step) => step.id === node.id)?.type;
                const control = kind === "loop_count_detector" || kind === "for_each";
                return (
                  <g onClick={(event) => node.onClick?.(event, node.id)}>
                    <rect x={node.x} y={node.y} width={node.width} height={node.height} rx={node.borderRadius} fill={colors.edge}
                      stroke={node.selected ? colors.accent : undefined} strokeWidth={node.selected ? 2 : 0} />
                    {kind === "human" && <rect x={node.x + 2} y={node.y + node.height * 0.44} width={node.width - 4} height={node.height * 0.52} fill={colors.panel} />}
                    {control && <rect x={node.x + node.width * 0.12} y={node.y + 2} width={node.width * 0.86 - 2} height={node.height - 4} fill={colors.canvasBg} />}
                    {kind === "for_each" && [0.36, 0.52, 0.68].map((fraction) => (
                      <rect key={fraction} x={node.x + node.width * 0.3} y={node.y + node.height * fraction} width={node.width * 0.5} height={2} fill={colors.edge} />
                    ))}
                  </g>
                );
              }}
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
            branches={selectedTable}
            selectedBranchId={selectedBranch.branch.id}
            stepIds={draft.steps.map((step) => step.id)}
            watchedStepIds={draft.steps.flatMap((s) => (s.detector !== undefined ? [s.detector.watch] : []))}
            onPatchBranch={(branchId, patch) => patchBranch(selectedBranch.step.id, branchId, patch)}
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
            onAddBranch={(beforeIndex) => addBranchAt(selectedBranch.step.id, beforeIndex)}
            onAddElse={() => addElseAt(selectedBranch.step.id)}
            onSetMode={(always) => setTableMode(selectedBranch.step.id, selectedBranch.branch.id, always)}
            onRemoveBranch={(branchId) => {
              removeBranch(selectedBranch.step.id, branchId);
              if (branchId === selectedBranch.branch.id) setSelectedEdgeId(null);
            }}
          />
        ) : selected ? (
          <StepInspector
            server={server}
            onOpenTemplate={requestOpenTemplate}
            draft={draft}
            step={selected}
            tab={tab}
            onTabChange={setTab}
            metadata={metadata}
            validationIssues={hasErrors ? errorIssues.filter((issue) => issue.step_id === selected.id) : []}
            onPatchStep={(patch) => patchStep(selected.id, patch)}
            onRemoveStep={() => removeStep(selected.id)}
          />
        ) : (
          <TemplateSettingsPanel
            draft={draft}
            onPatch={patchDraft}
            focusSection={focusSection}
            focusRequest={focusRequest}
          />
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
          <span className={styles.statusWarn}>⚠ Validation service unavailable (you can still save; the server does the final check)</span>
        ) : hasErrors ? (
          <>
            {canLocateIssue(currentIssue) ? (
              <button type="button" className={styles.issueButton} title={blockingIssue ?? undefined} onClick={() => locateIssue(currentIssue)}>
                ✗ {issueIndex + 1} / {issues.length} · {blockingIssue}
              </button>
            ) : (
              <span className={styles.statusError} title={blockingIssue ?? undefined}>✗ {issueIndex + 1} / {issues.length} · {blockingIssue}</span>
            )}
            {canLocateIssue(currentIssue) && <button type="button" className={styles.issueAction} onClick={() => locateIssue(currentIssue)}>Locate</button>}
            {issues.length > 1 && <button type="button" className={styles.issueAction} onClick={() => {
              const next = (issueIndex + 1) % issues.length;
              setIssueSelection({ body: serializedBody ?? "", index: next });
              locateIssue(issues[next]);
            }}>Next →</button>}
          </>
        ) : hasWarnings && !fixture?.hideWarnings ? (
          <>
            {canLocateIssue(currentIssue) ? (
              <button type="button" className={`${styles.issueButton} ${styles.warningIssue}`} title={blockingIssue ?? undefined} onClick={() => locateIssue(currentIssue)}>
                ⚠ {issueIndex + 1} / {issues.length} · {blockingIssue}
              </button>
            ) : (
              <span className={styles.statusWarn} title={blockingIssue ?? undefined}>⚠ {issueIndex + 1} / {issues.length} · {blockingIssue}</span>
            )}
            {canLocateIssue(currentIssue) && <button type="button" className={`${styles.issueAction} ${styles.warningIssue}`} onClick={() => locateIssue(currentIssue)}>Locate</button>}
            {issues.length > 1 && <button type="button" className={`${styles.issueAction} ${styles.warningIssue}`} onClick={() => {
              const next = (issueIndex + 1) % issues.length;
              setIssueSelection({ body: serializedBody ?? "", index: next });
              if (canLocateIssue(issues[next])) locateIssue(issues[next]);
            }}>Next →</button>}
          </>
        ) : (
          <span className={styles.statusOk}>✓ VALID</span>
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
