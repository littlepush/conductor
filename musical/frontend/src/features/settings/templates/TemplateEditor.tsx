import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Background,
  BackgroundVariant,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Connection,
  type Edge,
  type Node,
  type NodeChange,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";

import { Button } from "../../../components/Button";
import { Icon } from "../../../components/icons";
import { IconButton } from "../../../components/IconButton";
import type { MetadataEnvelope, ServerEntry, Template } from "../../../lib/api/types";
import { ApiError } from "../../../lib/api/request";
import { createTemplate, deleteTemplate, updateTemplate } from "../../../lib/api/templates";
import { queryKeys } from "../../../lib/query";
import { loadTemplateLayout, saveTemplateLayout, type EdgeHandleMemory } from "../../../lib/storage/templateLayout";
import { useUiStore } from "../../../stores/ui";
import {
  buildCanvasEdges,
  buildCanvasNodes,
  CANVAS_EDGE_TYPES,
  CANVAS_NODE_TYPES,
  parseEdgeId,
  type CanvasColors,
  mix,
} from "./canvasNodes";
import {
  autoLayout,
  END_NODE_ID,
  FAILED_NODE_ID,
  firstIssue,
  newStepDraft,
  nextStepName,
  newTemplateDraft,
  parseTemplateBody,
  serializeTemplateDraft,
  validateTemplate,
  type TemplateDraft,
  type TransitionDraft,
} from "./model";
import { StepInspector, type InspectorTab } from "./StepInspector";
import { TemplateSettingsDrawer } from "./TemplateSettingsDrawer";
import styles from "./TemplateEditor.module.css";

// S3.3 编排画布（模板编辑器）：顶栏（← back / TEMPLATES · 模板名 / + ADD STEP / SAVE）
// + React Flow 画布（步骤节点 = Step Node 组件 190×79 原生尺寸、转移规则连线、
// END / FAILED 终态伪节点、网格底、缩放控件、小地图）+ 右侧 STEP INSPECTOR +
// 底部状态栏（steps / transitions 计数 + 客户端图校验）。
// 数据流：模板体 → model.parseTemplateBody 成草稿；编辑全部作用在草稿上；
// SAVE 序列化回 DSL 走 api.md §11（新建 POST / 覆盖 PUT version 自增）。

export interface CanvasFixtureState {
  /** 载入的模板（含 body 全文与 version）。 */
  template: Template;
  /** 画布节点位置（复刻定稿图）。 */
  positions: Record<string, { x: number; y: number }>;
  viewport?: { x: number; y: number; zoom: number };
  selectedStep: string | null;
  tab: InspectorTab;
  settingsOpen: boolean;
  dirty: boolean;
  /** 定稿图复刻开关：S3.3 定稿状态栏只有 ✓ VALID（其示例本身含环与缺 otherwise
   * 的 warning，设计稿未画 warning 态）——截图时隐藏 warning 段，warning 渲染
   * 走真实交互与单元测试验证。 */
  hideWarnings?: boolean;
}

export type CanvasSource = { kind: "new" } | { kind: "template"; template: Template } | { kind: "missing" };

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
  // 所以初始 state 可以直接消费 fixture。
  const sourceKey = `${server.id}:${routeName}:${source.kind}:${source.kind === "template" ? `${source.template.name}@${source.template.version}` : "new"}`;
  const [draft, setDraft] = useState<TemplateDraft>(() =>
    source.kind === "template" ? parseTemplateBody(source.template.body) : newTemplateDraft(),
  );
  const [savedVersion, setSavedVersion] = useState<number | null>(() =>
    source.kind === "template" ? source.template.version : null,
  );
  const [dirty, setDirty] = useState(() => fixture?.dirty ?? false);
  const [selectedStep, setSelectedStep] = useState<string | null>(() => fixture?.selectedStep ?? null);
  const [tab, setTab] = useState<InspectorTab>(() => fixture?.tab ?? "basic");
  const [settingsOpen, setSettingsOpen] = useState(() => fixture?.settingsOpen ?? false);
  const [focusSection, setFocusSection] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [viewportLabel, setViewportLabel] = useState("100%");

  // 节点位置：DSL 无坐标，本地记忆。positions 是 React 状态（拖动经
  // onNodesChange 回写），节点 / 连线全部由 [draft, positions] 派生。
  const [positions, setPositions] = useState<Record<string, { x: number; y: number }>>(() => {
    const nextDraft = source.kind === "template" ? parseTemplateBody(source.template.body) : newTemplateDraft();
    const stored = isNew ? null : loadTemplateLayout(server.id, routeName);
    return fixture?.positions ?? stored?.positions ?? autoLayout(nextDraft);
  });
  // 连线连接点记忆（Issue #85）：拖线时实际使用的连接点，存本地布局，
  // 渲染连线时优先于几何推导
  const [edgeHandles, setEdgeHandles] = useState<EdgeHandleMemory>(() => {
    const stored = isNew ? null : loadTemplateLayout(server.id, routeName);
    return stored?.handles ?? {};
  });
  const layoutKey = `${server.id}:${routeName}`;
  const [prevSourceKey, setPrevSourceKey] = useState(sourceKey);
  if (prevSourceKey !== sourceKey) {
    setPrevSourceKey(sourceKey);
    const nextDraft = source.kind === "template" ? parseTemplateBody(source.template.body) : newTemplateDraft();
    setDraft(nextDraft);
    setSavedVersion(source.kind === "template" ? source.template.version : null);
    const stored = isNew ? null : loadTemplateLayout(server.id, routeName);
    setPositions(fixture?.positions ?? stored?.positions ?? autoLayout(nextDraft));
    setEdgeHandles(stored?.handles ?? {});
    setDirty(fixture?.dirty ?? false);
    setSelectedStep(fixture?.selectedStep ?? null);
    setTab(fixture?.tab ?? "basic");
    setSettingsOpen(fixture?.settingsOpen ?? false);
    setSaveError(null);
  }

  // ---- React Flow 节点 / 连线：全部由草稿派生（useMemo，无同步 effect） ----
  const nodes = useMemo(() => buildCanvasNodes(draft, positions), [draft, positions]);
  const edges = useMemo(
    () => buildCanvasEdges(draft, colors, positions, edgeHandles),
    [draft, colors, positions, edgeHandles],
  );

  const onNodesChange = useCallback((changes: NodeChange[]) => {
    const moved: Record<string, { x: number; y: number }> = {};
    for (const change of changes) {
      if (change.type === "position" && change.position) {
        moved[change.id] = change.position;
      }
    }
    if (Object.keys(moved).length > 0) {
      setPositions((current) => ({ ...current, ...moved }));
    }
  }, []);

  const persistLayout = useCallback(
    (handles?: EdgeHandleMemory) => {
      const viewport = reactFlow.getViewport();
      saveTemplateLayout(server.id, isNew ? "(new)" : routeName, positions, viewport, handles);
    },
    [reactFlow, server.id, routeName, isNew, positions],
  );

  useEffect(() => {
    // 视口初始化：fixture / 本地记忆 > fitView（异步生效，避免渲染期副作用）
    let cancelled = false;
    const applyViewport = async () => {
      await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      if (cancelled) return;
      const stored = isNew ? null : loadTemplateLayout(server.id, routeName);
      const viewport = fixture?.viewport ?? stored?.viewport;
      if (viewport) {
        reactFlow.setViewport(viewport);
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layoutKey]);

  // ---- 草稿修改（全部经 patchDraft / patchStep，统一标脏） ----
  const patchDraft = useCallback((patch: Partial<TemplateDraft>) => {
    setDraft((current) => ({ ...current, ...patch }));
    setDirty(true);
  }, []);

  const patchStep = useCallback(
    (id: string, patch: Partial<TemplateDraft["steps"][number]>) => {
      setDraft((current) => {
        const steps = current.steps.map((step) => (step.id === id ? { ...step, ...patch } : step));
        let { entry, transitions } = current;
        // 改名步骤：entry 与转移引用同步跟随（转移的 from / to 都是步骤 id）
        if (patch.id !== undefined && patch.id !== id) {
          if (entry === id) entry = patch.id;
          transitions = transitions.map((transition) => ({
            ...transition,
            from: transition.from === id ? patch.id! : transition.from,
            to:
              transition.to.kind === "steps"
                ? { kind: "steps", ids: transition.to.ids.map((target) => (target === id ? patch.id! : target)) }
                : transition.to,
          }));
        }
        return { ...current, steps, entry, transitions };
      });
      if (patch.id !== undefined && patch.id !== id) {
        setSelectedStep((current) => (current === id ? patch.id! : current));
        // 位置以步骤 id 为键，改名必须同步迁移，否则新 id 查不到坐标，
        // 节点回退到 (56, 56) 跳到左上角（Issue #77）
        setPositions((current) => {
          if (!(id in current)) return current;
          const next = { ...current };
          next[patch.id!] = next[id];
          delete next[id];
          return next;
        });
        // 连线记忆键同样以步骤 id 为键（「源->目标」），改名同步迁移
        setEdgeHandles((current) => {
          const next: EdgeHandleMemory = {};
          let changed = false;
          for (const [key, value] of Object.entries(current)) {
            const [source, target] = key.split("->");
            const renamedKey = `${source === id ? patch.id! : source}->${target === id ? patch.id! : target}`;
            next[renamedKey] = value;
            changed = changed || renamedKey !== key;
          }
          return changed ? next : current;
        });
      }
      setDirty(true);
    },
    [],
  );

  const removeStep = useCallback(
    (id: string) => {
      setDraft((current) => {
        const steps = current.steps.filter((step) => step.id !== id);
        const transitions = current.transitions
          .map((transition) => {
            if (transition.to.kind !== "steps" || !transition.to.ids.includes(id)) return transition;
            const ids = transition.to.ids.filter((target) => target !== id);
            return ids.length === 0 ? null : { ...transition, to: { kind: "steps", ids } };
          })
          .filter((transition): transition is TransitionDraft => transition !== null)
          .filter((transition) => transition.from !== id);
        return {
          ...current,
          steps,
          transitions,
          entry: current.entry === id ? "" : current.entry,
        };
      });
      setSelectedStep((current) => (current === id ? null : current));
      setDirty(true);
    },
    [],
  );

  const patchTransition = useCallback((id: string, patch: Partial<TransitionDraft>) => {
    setDraft((current) => ({
      ...current,
      transitions: current.transitions.map((transition) => (transition.id === id ? { ...transition, ...patch } : transition)),
    }));
    setDirty(true);
  }, []);

  const removeTransition = useCallback((id: string) => {
    setDraft((current) => ({
      ...current,
      transitions: current.transitions.filter((transition) => transition.id !== id),
    }));
    setDirty(true);
  }, []);

  const addTransition = useCallback(
    (from: string) => {
      const transition: TransitionDraft = {
        id: nextLocalTransitionId(),
        from,
        when: { kind: "conditions", conditions: [{ field: "status", op: "match", value: "completed", values: [] }] },
        to: { kind: "end" },
        extra: {},
      };
      setDraft((current) => ({ ...current, transitions: [...current.transitions, transition] }));
      setDirty(true);
    },
    [],
  );

  // 画布拖出连线 = 新增转移规则（缺省 status=completed，作者在 ROUTES 里改）
  const onConnect = useCallback(
    (connection: Connection) => {
      if (!connection.source || !connection.target || connection.source === connection.target) return;
      if (connection.source === END_NODE_ID || connection.source === FAILED_NODE_ID) return;
      const to: TemplateDraft["transitions"][number]["to"] =
        connection.target === END_NODE_ID
          ? { kind: "end" }
          : connection.target === FAILED_NODE_ID
            ? { kind: "failed" }
            : { kind: "steps", ids: [connection.target] };
      const transition: TransitionDraft = {
        id: nextLocalTransitionId(),
        from: connection.source,
        when: { kind: "conditions", conditions: [{ field: "status", op: "match", value: "completed", values: [] }] },
        to,
        extra: {},
      };
      setDraft((current) => ({ ...current, transitions: [...current.transitions, transition] }));
      // 拖线时实际使用的连接点存进本地布局记忆（Issue #85）：渲染时优先于
      // 几何推导，保存 / 重渲染后接线形态不再被方位规则覆盖
      if (connection.sourceHandle && connection.targetHandle) {
        const nextHandles: EdgeHandleMemory = {
          ...edgeHandles,
          [`${connection.source}->${connection.target}`]: {
            sourceHandle: connection.sourceHandle,
            targetHandle: connection.targetHandle,
          },
        };
        setEdgeHandles(nextHandles);
        persistLayout(nextHandles);
      }
      setDirty(true);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps -- persistLayout 随 positions 变化重建
    [edgeHandles, persistLayout],
  );

  const onEdgesDelete = useCallback(
    (deleted: Edge[]) => {
      setDraft((current) => {
        let transitions = current.transitions;
        for (const edge of deleted) {
          const parsed = parseEdgeId(edge.id);
          if (!parsed) continue;
          transitions = transitions
            .map((transition) => {
              if (transition.id !== parsed.transitionId) return transition;
              if (transition.to.kind !== "steps") return null;
              const ids = transition.to.ids.filter((target) => target !== parsed.target);
              return ids.length === 0 ? null : { ...transition, to: { kind: "steps", ids } };
            })
            .filter((transition): transition is TransitionDraft => transition !== null);
        }
        return { ...current, transitions };
      });
      setDirty(true);
    },
    [],
  );

  // ---- +ADD STEP ----
  const addStep = useCallback(
    (type: "agent" | "human") => {
      const id = nextStepName(draft, type);
      const defaultProvider = metadata?.providers.find((provider) => provider.ok)?.provider ?? metadata?.providers[0]?.provider;
      // 落点：现有节点最左列、最底行之下（确定性，不依赖视口）
      setPositions((current) => {
        const ys = Object.values(current).map((point) => point.y);
        const xs = Object.values(current).map((point) => point.x);
        return {
          ...current,
          [id]: { x: xs.length > 0 ? Math.min(...xs) : 56, y: (ys.length > 0 ? Math.max(...ys) : 0) + 116 },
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
      setDirty(true);
    },
    [draft, metadata],
  );

  // 删除步骤也允许键盘 Delete（onNodesDelete 与 Inspector 危险区共用 removeStep）
  const onNodesDelete = useCallback(
    (deleted: Node[]) => {
      for (const node of deleted) {
        if (node.type === "step") {
          removeStep(node.id);
        }
      }
    },
    [removeStep],
  );

  // ---- 校验与保存 ----
  const issues = useMemo(() => validateTemplate(draft), [draft]);
  const blockingIssue = firstIssue(issues);

  const save = useCallback(async () => {
    if (saving) return;
    if (issues.some((issue) => issue.severity === "error")) {
      return; // 状态栏已展示拦截原因
    }
    setSaving(true);
    setSaveError(null);
    try {
      const body = serializeTemplateDraft(draft);
      if (isNew || draft.name !== routeName) {
        // 新建、或改名（服务端无改名语义：POST 新名 + DELETE 旧名，version 重置）
        const created = await createTemplate(server, body);
        if (!isNew) {
          await deleteTemplate(server, routeName);
        }
        await queryClient.invalidateQueries({ queryKey: queryKeys.templates(server.id) });
        navigate(`/settings/templates/${encodeURIComponent(created.name)}?server=${encodeURIComponent(server.id)}`, {
          replace: true,
        });
        return;
      }
      const updated = await updateTemplate(server, routeName, body);
      setSavedVersion(updated.version);
      setDirty(false);
      queryClient.setQueryData(queryKeys.template(server.id, routeName), updated);
      await queryClient.invalidateQueries({ queryKey: queryKeys.templates(server.id) });
      // 布局记忆从 (new) 键换到正式名
      if (routeName !== updated.name) {
        const stored = loadTemplateLayout(server.id, "(new)");
        if (stored) {
          saveTemplateLayout(server.id, updated.name, stored.positions, stored.viewport);
        }
      }
    } catch (error) {
      setSaveError(error instanceof ApiError ? `${error.code} · ${error.message}` : String(error));
    } finally {
      setSaving(false);
    }
  }, [saving, issues, draft, isNew, routeName, server, navigate, queryClient]);

  const selected = draft.steps.find((step) => step.id === selectedStep) ?? null;

  return (
    <div className={styles.editor}>
      {/* 顶栏：← back · TEMPLATES / 模板名（点开模板设置抽屉）· + ADD STEP · SAVE */}
      <header className={styles.topbar}>
        <IconButton icon="arrow-left" size={14} label="back to templates" onClick={() => navigate("/settings/templates")} />
        <button type="button" className={styles.title} onClick={() => setSettingsOpen(true)} title="template settings">
          <span className={styles.titleDim}>TEMPLATES</span>
          <span className={styles.titleSep}>/</span>
          <span className={styles.titleName}>{draft.name || "unnamed"}</span>
        </button>
        {dirty ? (
          <span className={styles.unsaved}>● unsaved</span>
        ) : (
          savedVersion !== null && <span className={styles.version}>· v{savedVersion}</span>
        )}
        <span className={styles.spacer} />
        {/* 单一入口（Issue #78）：类型在检查面板的 Type 里随时可改，新建时不
            再区分 Agent / Human 两项，点击直接落一个 agent 步骤 */}
        <Button variant="ghost" onClick={() => addStep("agent")}>
          <Icon name="plus" size={12} /> ADD STEP
        </Button>
        <Button disabled={saving || issues.some((issue) => issue.severity === "error")} onClick={() => void save()}>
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
            onNodesDelete={onNodesDelete}
            onEdgesDelete={onEdgesDelete}
            onConnect={onConnect}
            onNodeDragStop={() => persistLayout()}
            onNodeClick={(_, node) => {
              if (node.type === "step") setSelectedStep(node.id);
              // The END terminal opens the template settings drawer at the Final response section
              if (node.type === "terminal" && node.id === END_NODE_ID) {
                setFocusSection("final-response");
                setSettingsOpen(true);
              }
            }}
            onPaneClick={() => setSelectedStep(null)}
            onMove={(_, viewport) => setViewportLabel(`${Math.round(viewport.zoom * 100)}%`)}
            deleteKeyCode={["Delete", "Backspace"]}
            minZoom={0.2}
            maxZoom={2}
            proOptions={{ hideAttribution: true }}
          >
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
          <div className={styles.zoomControls}>
            <IconButton icon="minus" size={12} label="zoom out" onClick={() => void reactFlow.zoomOut()} />
            <span className={styles.zoomLabel}>{viewportLabel}</span>
            <IconButton icon="plus" size={12} label="zoom in" onClick={() => void reactFlow.zoomIn()} />
            <IconButton icon="maximize" size={12} label="fit view" onClick={() => void reactFlow.fitView({ padding: 0.15 })} />
          </div>
        </div>

        {selected ? (
          <StepInspector
            draft={draft}
            step={selected}
            tab={tab}
            onTabChange={setTab}
            metadata={metadata}
            onPatchStep={(patch) => patchStep(selected.id, patch)}
            onRemoveStep={() => removeStep(selected.id)}
            onAddTransition={() => addTransition(selected.id)}
            onPatchTransition={patchTransition}
            onRemoveTransition={removeTransition}
          />
        ) : (
          <div className={styles.inspectorEmpty}>
            <span className="text-note">select a step to inspect · drag between handles to add a transition</span>
          </div>
        )}
      </div>

      {/* 底部状态栏：计数 + 客户端图校验（templates.md §9）。
          VALID = 无 error 硬违例（环 / 缺 otherwise 是运行期风险，只提示不阻断，
          与定稿图示例口径一致）；fixture 复刻定稿图时可隐藏 warning 段。 */}
      <footer className={styles.statusbar}>
        <span className={styles.counts}>
          {draft.steps.length} STEPS · {draft.transitions.length} TRANSITIONS
        </span>
        {issues.some((issue) => issue.severity === "error") ? (
          <span className={styles.statusError}>✗ {blockingIssue?.message}</span>
        ) : (
          <span className={styles.statusOk}>✓ VALID</span>
        )}
        {!fixture?.hideWarnings && blockingIssue && blockingIssue.severity === "warning" && (
          <span className={styles.statusWarn}>⚠ {blockingIssue.message}</span>
        )}
      </footer>

      <TemplateSettingsDrawer
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        draft={draft}
        metadata={metadata}
        isNew={isNew}
        onPatch={patchDraft}
        focusSection={focusSection}
      />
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
