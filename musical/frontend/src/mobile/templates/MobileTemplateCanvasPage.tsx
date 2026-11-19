import { useMemo, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Icon } from "../../components/icons";
import { Modal } from "../../components/Modal";
import { TemplateSettingsForm } from "../../features/settings/templates/TemplateSettingsDrawer";
import { Button } from "../../components/Button";
import { TransitionPanel } from "../../features/settings/templates/TransitionPanel";
import { StepInspector, type InspectorTab } from "../../features/settings/templates/StepInspector";
import {
  branchEdgeLabel,
  parseTemplateBody,
  patchStepDraft,
  serializeTemplateDraft,
  stepTargetLine,
  stepTargets,
  type BranchDraft,
  type TemplateDraft,
} from "../../features/settings/templates/model";
import { useTemplateValidation } from "../../features/settings/templates/useTemplateValidation";
import { fetchMetadata } from "../../lib/api/providers";
import { getTemplate, saveTemplate, type TemplateOriginal } from "../../lib/api/templates";
import type { MetadataEnvelope } from "../../lib/api/types";
import type { TemplateCanvasFixture } from "../../pages/settings/TemplateCanvasPage";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import { useServersStore } from "../../stores/servers";

import styles from "./MobileTemplateCanvasPage.module.css";

// /m/settings/templates/:name 纵向流水线画布（mobile 方案 M6，定稿图 M3.4 / M3.4.1）。
// web 是 @xyflow 自由画布；mobile 按拓扑序压成纵向单列：
// - 节点卡：类型徽章（ENTRY/HUMAN）+ 名 + provider·agent + outputs / in chips；
// - 节点之间是条件胶囊：when 简写 + 目标（相邻直达名 / 非相邻 ↓n 相对跳数 /
//   ✓ END / ✕ FAILED）——连线语义下沉为胶囊与卡片元数据（定稿口径）；
// - 捏合缩放（pinch 改 transform scale，双指平移 M7 精修）；
// - StepInspector 底部抽屉：web 组件直接复用（BASIC/I/O 两页签 +
//   List Editor 五态同一实现）；
// - 保存 / 校验与 web 同源：serializeTemplateDraft → PUT /api/templates/{name}；
//   校验走 POST /api/templates/validate（useTemplateValidation）→ 底部
//   N STEPS · M TRANSITIONS · ✓ VALID。
// 模板级设置抽屉（entry/final_response/limits/...）M7 接入
// web TemplateSettingsDrawer（v4：deliverables 已随协议删除）。

export function MobileTemplateCanvasPage() {
  const { name } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>("basic");
  const [transitionStepId, setTransitionStepId] = useState<string | null>(null);
  const [selectedBranchId, setSelectedBranchId] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [openTarget, setOpenTarget] = useState<string | null>(null);
  const servers = useServersStore((s) => s.servers);
  const activeServerId = useServersStore((s) => s.activeServerId);
  const serverId = searchParams.get("server") ?? activeServerId;
  const server = servers.find((item) => item.id === serverId) ?? null;

  // fixture 态（?fixture=s3-3）：canvas 数据注入，不发请求
  const fx = useFixture<TemplateCanvasFixture>();
  const fixtureCanvas = fx.kind === "on" ? (fx.data.canvas ?? null) : null;

  const templateQuery = useQuery({
    queryKey: queryKeys.template(server?.id ?? "", name ?? ""),
    enabled: server !== null && fixtureCanvas === null,
    retry: 0,
    staleTime: 5_000,
    queryFn: () => getTemplate(server!, name!),
  });
  const metadataQuery = useQuery({
    queryKey: queryKeys.metadata(server?.id ?? "", undefined),
    enabled: server !== null,
    staleTime: 30_000,
    queryFn: () => fetchMetadata(server!, undefined).then((r) => r.data),
  });
  const fixtureMetadata = fx.kind === "on" ? (fx.data.metadata ?? null) : null;

  const [draft, setDraft] = useState<TemplateDraft | null>(null);
  const [baseline, setBaseline] = useState<TemplateDraft | null>(null);
  const [original, setOriginal] = useState<TemplateOriginal | null>(null);
  const loaded = templateQuery.data ?? fixtureCanvas?.template ?? null;
  if (loaded && baseline?.name !== loaded.name) {
    const parsed = parseTemplateBody(loaded.body, loaded.name);
    setDraft(parsed);
    setBaseline(parsed);
    setOriginal({ body: loaded.body, canvas: loaded.canvas ?? null });
  }

  const [inspectorStepId, setInspectorStepId] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const pinchRef = useRef<{ startDist: number; startZoom: number } | null>(null);

  // 校验数据源是 podium（模板校验单点化，与 web 编辑器同一 hook）：errors 阻止
  // 保存；warnings 只提示；校验服务不可达时不锁死保存，由保存接口最终拒收。
  // fixture 定稿图复刻是离线场景，不发请求。
  const draftBody = useMemo(() => (draft ? serializeTemplateDraft(draft) : null), [draft]);
  const validation = useTemplateValidation(server, draftBody, fixtureCanvas === null);
  const { report, reportBody, unavailable, serializedBody } = validation;
  const hasErrors = !unavailable && report !== null && reportBody === serializedBody && report.errors.length > 0;
  const dirty = draft !== null && baseline !== null && JSON.stringify(serializeTemplateDraft(draft)) !== JSON.stringify(serializeTemplateDraft(baseline));

  const saveMutation = useMutation({
    mutationFn: () => saveTemplate(server!, {
      request_id: crypto.randomUUID(),
      original_name: name!,
      original,
      body: serializeTemplateDraft(draft!),
      canvas: original?.canvas ?? null,
    }),
    onSuccess: (saved) => {
      if (saved.current === false) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.templates(server?.id ?? "") });
        navigate(`/m/settings/templates?server=${encodeURIComponent(server?.id ?? "")}`, { replace: true });
        return;
      }
      setBaseline(draft ? { ...draft } : null);
      setOriginal({ body: saved.body, canvas: saved.canvas ?? null });
      queryClient.setQueryData(queryKeys.template(server?.id ?? "", name ?? ""), saved);
      void queryClient.invalidateQueries({ queryKey: queryKeys.templates(server?.id ?? "") });
    },
  });

  const saveNow = () => {
    if (!server || !name || !draft) return;
    void (async () => {
      // 与 web 编辑器一致：结果过期（草稿在校验返回后又有变化）时先同步补校验
      let current = report;
      if (reportBody !== serializedBody) {
        current = await validation.refresh();
      }
      if (current !== null && current.errors.length > 0) {
        return;
      }
      saveMutation.mutate();
    })();
  };

  const ordered = useMemo(() => (draft ? topoOrder(draft) : []), [draft]);

  if (!server || !name) {
    return null;
  }
  if (!draft) {
    return <div className={styles.loading}>Loading · GET /api/templates/{name}</div>;
  }

  const stepById = new Map(draft.steps.map((s) => [s.id, s]));
  const inspectorStep = inspectorStepId ? (stepById.get(inspectorStepId) ?? null) : null;

  const transitionStep = transitionStepId ? stepById.get(transitionStepId) : undefined;
  const patchRouting = (routing: BranchDraft[]) => setDraft({ ...draft, steps: draft.steps.map((s) => s.id === transitionStepId ? { ...s, routing } : s) });
  const patchDraft = (patch: Partial<TemplateDraft>) => setDraft((prev) => (prev ? { ...prev, ...patch } : prev));

  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <button type="button" className={styles.backBtn} onClick={() => navigate("/m/settings/templates")}>
          ‹ TEMPLATES
        </button>
        <div className={styles.nameBlock}>
          <span className={styles.name}>{name}</span>
          {dirty ? <span className={styles.unsaved}>unsaved</span> : null}
        </div>
        <button
          type="button"
          className={styles.addBtn}
          onClick={() => {
            const id = uniqueStepName(draft, "new_step");
            patchDraft({
              steps: [...draft.steps, { id, type: "agent", config: "", extraInputs: [], extraInputTitles: {}, routing: [], outputs: [], extra: {} }],
            });
            setInspectorStepId(id);
          }}
        >
          + STEP
        </button>
        <Button variant="ghost" aria-label="Template settings" onClick={() => setSettingsOpen(true)}><Icon name="settings" size={14} /></Button>
        <button type="button" className={styles.saveBtn} disabled={!dirty || hasErrors} onClick={saveNow}>
          SAVE
        </button>
      </header>

      <div
        className={`${styles.canvas} overlay-scroll`}
        onTouchStart={(event) => {
          if (event.touches.length === 2) {
            const [a, b] = [event.touches[0], event.touches[1]];
            pinchRef.current = { startDist: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY), startZoom: zoom };
          }
        }}
        onTouchMove={(event) => {
          if (event.touches.length === 2 && pinchRef.current) {
            const [a, b] = [event.touches[0], event.touches[1]];
            const dist = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
            const next = clampZoom(pinchRef.current.startZoom * (dist / pinchRef.current.startDist));
            setZoom(next);
          }
        }}
        onTouchEnd={() => {
          pinchRef.current = null;
        }}
      >
        <div className={styles.pipeline} style={{ transform: `scale(${zoom})`, transformOrigin: "top center" }}>
          {ordered.map((stepId, index) => {
            const step = stepById.get(stepId);
            if (!step) {
              return null;
            }
            const outs = step.routing.map((branch) => ({ branch }));
            const isEntry = draft.entry === stepId;
            // 节点执行者行（与画布节点同口径）：providers 列表显示第一家与
            // 候选总数 ×N，单候选旧格式与 human 步骤维持原样
            const execLine = stepTargetLine(step);
            return (
              <div key={stepId}>
                {isEntry ? <div className={styles.entryBadge}>ENTRY</div> : null}
                <button type="button" className={styles.nodeCard} onClick={() => setInspectorStepId(stepId)}>
                  <div className={styles.nodeTitleRow}>
                    {step.type === "human" ? <span className={styles.humanBadge}>HUMAN</span> : null}
                    <span className={styles.nodeName}>{step.id}</span>
                    <span className={styles.nodeExec}>{execLine}</span>
                  </div>
                  <div className={styles.nodeChips}>
                    {step.outputs.map((entry) => (
                      <span key={entry.name} className={styles.nodeChip}>
                        ◆ {entry.name || "?"}
                      </span>
                    ))}
                    {step.extraInputs.length > 0 ? <span className={styles.nodeChip}>in: {step.extraInputs.join("·")}</span> : null}
                  </div>
                </button>
                {outs.length > 0 ? (
                  <div className={styles.edgeColumn}>
                    {outs.map(({ branch }) => (
                      <EdgePill key={branch.id} stepId={stepId} branch={branch} ordered={ordered} onClick={() => { setInspectorStepId(null); setTransitionStepId(stepId); setSelectedBranchId(branch.id); }} />
                    ))}
                  </div>
                ) : index === ordered.length - 1 ? (
                  <div className={styles.edgeColumn}>
                    <span className={styles.edgePillEnd}>✓ END</span>
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      </div>

      <footer className={styles.statusBar}>
        <span>
          {draft.steps.length} STEPS ·{" "}
          {draft.steps.reduce((count, s) => count + s.routing.length, 0)}{" "}
          BRANCHES
        </span>
        {hasErrors ? (
          <span className={styles.invalid}>✕ {report!.errors[0]}</span>
        ) : unavailable ? (
          <span className={styles.invalid}>⚠ Validation service unavailable (you can still save; the server does the final check)</span>
        ) : report !== null && report.warnings.length > 0 ? (
          <span className={styles.invalid}>⚠ {report.warnings[0]}</span>
        ) : (
          <span className={styles.valid}>✓ VALID</span>
        )}
      </footer>

      {inspectorStep ? (
        <div className={styles.inspectorScrim} onClick={() => setInspectorStepId(null)}>
          <div className={styles.inspectorSheet} onClick={(event) => event.stopPropagation()}>
            <div className={styles.inspectorHead}>
              <span className={styles.inspectorTitle}>Step inspector · {inspectorStep.type}</span>
              <Button variant="ghost" onClick={() => setInspectorStepId(null)}>
                ×
              </Button>
            </div>
            <div className={styles.inspectorBody}>
              <StepInspector
                draft={draft}
                step={inspectorStep}
                tab={inspectorTab}
                onTabChange={setInspectorTab}
                server={server}
                onOpenTemplate={(target) => { if (dirty) setOpenTarget(target); else navigate(`/m/settings/templates/${encodeURIComponent(target)}?server=${encodeURIComponent(server.id)}`); }}
                metadata={(fixtureMetadata ?? metadataQuery.data ?? null) as MetadataEnvelope | null}
                validationIssues={hasErrors
                  ? (report?.issues ?? []).filter((issue) => issue.severity !== "warning" && issue.step_id === inspectorStep.id)
                  : []}
                onPatchStep={(patch) => {
                  patchDraft({
                    steps: draft.steps.map((s) => (s.id === inspectorStep.id ? patchStepDraft(s, patch) : s)),
                  });
                }}
                onRemoveStep={() => {
                  const stepId = inspectorStep.id;
                  patchDraft({
                    steps: draft.steps
                      .filter((s) => s.id !== stepId)
                      .map((s) => ({
                        ...s,
                        routing: s.routing.filter((b) => !branchTargets(b).includes(stepId)),
                      })),
                  });
                  setInspectorStepId(null);
                }}
                // Share the desktop fields; transition editing remains on the canvas.
              />
            </div>

          </div>
        </div>
      ) : null}
      {transitionStep && <div className={styles.inspectorScrim} onClick={() => setTransitionStepId(null)}>
        <div className={styles.inspectorSheet} onClick={(event) => event.stopPropagation()}>
          <div className={styles.inspectorHead}>
            <span className={styles.inspectorTitle}>Transition · {transitionStep.id}</span>
            <Button variant="ghost" aria-label="Close transition" onClick={() => setTransitionStepId(null)}>×</Button>
          </div>
          <div className={styles.inspectorBody}>
            <TransitionPanel fromStep={transitionStep} branches={transitionStep.routing} selectedBranchId={selectedBranchId}
              stepIds={draft.steps.map((s) => s.id)} watchedStepIds={draft.steps.flatMap((s) => s.detector ? [s.detector.watch] : [])}
              onSelectBranch={setSelectedBranchId}
              onPatchBranch={(id, patch) => patchRouting(transitionStep.routing.map((b) => b.id === id ? { ...b, ...patch } : b))}
              onRemoveBranch={(id) => patchRouting(transitionStep.routing.filter((b) => b.id !== id))}
              onSetMode={(always) => patchRouting(transitionStep.routing.map((b) => b.id === selectedBranchId ? { ...b, when: always ? { kind: "true" } : { kind: "conditions", atoms: [] }, ...(always ? { continue: false } : {}) } : b))}
              onAddBranch={(index) => {
                const routing = [...transitionStep.routing];
                routing.splice(index, 0, { id: crypto.randomUUID(), when: { kind: "conditions", atoms: [] }, to: { kind: "end" } });
                patchRouting(routing);
              }}
              onAddElse={() => patchRouting([...transitionStep.routing, { id: crypto.randomUUID(), when: { kind: "otherwise" }, to: { kind: "end" } }])} />
          </div>
        </div>
      </div>}
      <Modal open={settingsOpen} title="Template level" onClose={() => setSettingsOpen(false)}>
        <TemplateSettingsForm draft={draft} onPatch={patchDraft} />
      </Modal>
      <Modal open={openTarget !== null} title="Open template" onClose={() => setOpenTarget(null)} footer={<>
        <Button variant="ghost" onClick={() => setOpenTarget(null)}>Cancel</Button>
        <Button variant="danger" onClick={() => { if (openTarget) navigate(`/m/settings/templates/${encodeURIComponent(openTarget)}?server=${encodeURIComponent(server.id)}`); setOpenTarget(null); }}>Discard and open</Button>
        <Button disabled={saveMutation.isPending} onClick={() => { const target = openTarget; void saveMutation.mutateAsync().then(() => { if (target) { setOpenTarget(null); navigate(`/m/settings/templates/${encodeURIComponent(target)}?server=${encodeURIComponent(server.id)}`); } }).catch(() => undefined); }}>Save and open</Button>
      </>}>Save your changes before opening another template?{saveMutation.error && <p role="alert">{saveMutation.error.message}</p>}</Modal>
    </div>
  );
}

/** 拓扑排序：entry 起 BFS 层序；未被任何分支指向且非 entry 的节点（孤立）按声明序补尾部 */
function topoOrder(draft: TemplateDraft): string[] {
  const ids = draft.steps.map((s) => s.id);
  const outgoing = new Map<string, string[]>();
  for (const step of draft.steps) {
    for (const target of stepTargets(step)) {
      outgoing.set(step.id, [...(outgoing.get(step.id) ?? []), target]);
    }
  }
  const seen = new Set<string>();
  const order: string[] = [];
  let frontier = [draft.entry];
  while (frontier.length > 0) {
    const next: string[] = [];
    for (const id of frontier) {
      if (seen.has(id) || !ids.includes(id)) {
        continue;
      }
      seen.add(id);
      order.push(id);
      next.push(...(outgoing.get(id) ?? []));
    }
    frontier = next;
  }
  for (const id of ids) {
    if (!seen.has(id)) {
      order.push(id);
    }
  }
  return order;
}

function branchTargets(branch: BranchDraft): string[] {
  return branch.to.kind === "steps" ? branch.to.ids : [];
}

/** 规则胶囊（v4）：标签 = 规则边标签（原子自带条目名），目标 = 相邻名 / ↓n / ✓ END */
function EdgePill({ stepId, branch, ordered, onClick }: { stepId: string; branch: BranchDraft; ordered: string[]; onClick: () => void }) {
  const label = branchEdgeLabel(branch).replace("always", "✓");
  const fromIndex = ordered.indexOf(stepId);
  let target = "";
  if (branch.to.kind === "end") {
    target = "✓ END";
  } else {
    const first = branch.to.ids[0] ?? "";
    const toIndex = ordered.indexOf(first);
    const jump = toIndex - fromIndex;
    target = jump === 1 ? first : jump > 0 ? `${first} ↓${jump}` : `${first} ↻${-jump}`;
  }
  return (
    <button type="button" className={styles.edgePill} aria-label={`Edit transition from ${stepId}`} onClick={onClick}>
      {label} {target}
    </button>
  );
}

function uniqueStepName(draft: TemplateDraft, base: string): string {
  let name = base;
  let index = 2;
  while (draft.steps.some((s) => s.id === name)) {
    name = `${base}_${index}`;
    index += 1;
  }
  return name;
}

function clampZoom(value: number): number {
  return Math.min(1.6, Math.max(0.6, value));
}
