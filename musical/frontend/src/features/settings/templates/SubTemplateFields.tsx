import { useEffect, useState } from "react";

import { Button } from "../../../components/Button";
import { ConfirmModal } from "../../../components/ConfirmModal";
import { Input } from "../../../components/Input";
import { Select } from "../../../components/Select";
import { getTemplate, listTemplates } from "../../../lib/api/templates";
import { ApiError } from "../../../lib/api/request";
import type { ServerEntry, Template } from "../../../lib/api/types";
import { Field } from "./Field";
import { templateArtifactOptions, type StepDraft, type TemplateDraft } from "./model";
import styles from "./StepInspector.module.css";

export interface SubTemplateContext {
  server?: ServerEntry | null;
  templates?: Template[];
  onOpenTemplate?: (name: string) => void;
}

type Props = SubTemplateContext & {
  draft: TemplateDraft;
  step: StepDraft;
  mapping?: boolean;
  onPatchStep: (patch: Partial<StepDraft>) => void;
};

/** Load display declarations only; Podium owns reference and mapping validation. */
export function SubTemplateFields({ draft, step, server, templates, mapping = false, onOpenTemplate, onPatchStep }: Props) {
  const [loaded, setLoaded] = useState<{ key: string; items: Template[]; missing: boolean; error: boolean } | null>(null);
  const [revision, setRevision] = useState(0);
  const [search, setSearch] = useState("");
  const [pending, setPending] = useState<Partial<StepDraft> | null>(null);
  const key = `${server?.id ?? ""}:${step.templateRef ?? ""}:${revision}`;
  useEffect(() => {
    if (templates || !server) return;
    let active = true;
    const load = async () => {
      try {
        const items: Template[] = [];
        let total = 1;
        while (items.length < total) {
          const page = await listTemplates(server, { limit: 100, offset: items.length });
          items.push(...page.items);
          total = page.total;
          if (page.items.length === 0) break;
        }
        let missing = false;
        if (step.templateRef) {
          try {
            const selected = await getTemplate(server, step.templateRef);
            const index = items.findIndex((item) => item.name === selected.name);
            if (index >= 0) items[index] = selected;
            else items.push(selected);
          } catch (error) {
            if (error instanceof ApiError && error.status === 404) missing = true;
            else throw error;
          }
        }
        if (active) setLoaded({ key, items, missing, error: false });
      } catch {
        if (active) setLoaded({ key, items: [], missing: false, error: true });
      }
    };
    void load();
    return () => { active = false; };
  }, [key, server, step.templateRef, templates]);
  const current = loaded?.key === key ? loaded : null;
  const items = templates ?? current?.items ?? [];
  const selected = current?.missing ? undefined : items.find((item) => item.name === step.templateRef);
  const names = Array.isArray(selected?.body.inputs) ? selected.body.inputs as string[] : [];
  const bindings = step.inputBindings ?? {};
  const rowNames = [...new Set([...names, ...Object.keys(bindings)])];
  const sources = templateArtifactOptions(draft);
  const selectTemplate = (templateRef: string) => {
    const body = items.find((item) => item.name === templateRef)?.body;
    const inputs = Array.isArray(body?.inputs) ? body.inputs as string[] : [];
    const patch = { templateRef, inputBindings: Object.fromEntries(inputs.map((name) => [name, bindings[name] ?? ""])) };
    if (Object.entries(bindings).some(([name, value]) => value && !inputs.includes(name))) setPending(patch);
    else onPatchStep(patch);
  };
  const loading = !templates && !!server && !current;
  return <>
    {!mapping && <>
      <Field label="Find template"><Input value={search} onChange={setSearch} placeholder="template name" ariaLabel="find template" className={styles.box} /></Field>
      <Field label="Template"><Select className={styles.selectBox} value={step.templateRef ?? null}
        options={items.filter((item) => item.name.toLowerCase().includes(search.toLowerCase()) || item.name === step.templateRef).map((item) => ({ value: item.name, label: item.name }))}
        placeholder={step.templateRef || "select template"} onChange={selectTemplate} disabled={loading || !!current?.error} /></Field>
      <Button variant="ghost" disabled={!selected || !onOpenTemplate} onClick={() => step.templateRef && onOpenTemplate?.(step.templateRef)}>Edit template</Button>
    </>}
    {loading && <div className="text-note">Loading templates…</div>}
    {current?.error && <div role="alert">Could not load templates. <Button variant="ghost" onClick={() => setRevision((v) => v + 1)}>Retry</Button></div>}
    {!loading && !current?.error && step.templateRef && !selected && <div role="alert">Template not found.</div>}
    {!mapping && !loading && !current?.error && items.length === 0 && !step.templateRef && <div className="text-note">No saved templates.</div>}
    {mapping && <div className={styles.mappingSection}>
      <div className={styles.sectionTitle}>Input mapping</div>
      {!step.templateRef && <div className="text-note">Select a template first.</div>}
      {selected && rowNames.length === 0 && <div className="text-note">No input mapping required.</div>}
      {rowNames.map((name) => <Field label={name} key={name}>
        <Select className={styles.selectBox} value={bindings[name] || null} options={sources} placeholder={bindings[name] || "select source"}
          onChange={(value) => onPatchStep({ inputBindings: { ...bindings, [name]: value } })} />
        {selected && !names.includes(name) && <Button variant="ghost" onClick={() => onPatchStep({ inputBindings: Object.fromEntries(Object.entries(bindings).filter(([key]) => key !== name)) })}>Remove mapping</Button>}
      </Field>)}
    </div>}
    <ConfirmModal open={pending !== null} title="Change template" confirmLabel="Change template" onClose={() => setPending(null)} onConfirm={() => pending && onPatchStep(pending)}>
      Changing the template will remove mappings that it does not declare.
    </ConfirmModal>
  </>;
}
