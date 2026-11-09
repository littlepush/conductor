import type { MetadataEnvelope } from "../../../lib/api/types";
import type { SelectOption } from "../../../components/Select";
import { buildModelOptions } from "../../../lib/models";
import type { StepDraft } from "./model";
import { contractFields } from "./model";

// Inspector / 模板设置抽屉共用的下拉选项装配：provider / agent / thought 来自
// metadata 信封（api.md §6）。当前值不在信封里时并入选项（模板可以引用尚未
// 采集的 agent，保存交给服务端校验，不在这里丢数据）。取值契约：运行期参数
// 一律传 metadata 条目的 id（agent / model 均如此），显示名只用于 label。

export function providerOptions(metadata: MetadataEnvelope | null, current: string | undefined): SelectOption[] {
  const options: SelectOption[] = (metadata?.providers ?? []).map((provider) => ({
    value: provider.provider,
    label: provider.provider,
  }));
  if (current !== undefined && current !== "" && !options.some((option) => option.value === current)) {
    options.unshift({ value: current, label: current });
  }
  return options;
}

/** 步骤 agent 下拉选项（Issue #90）：值 = metadata agents 条目的 id（baton --agent
 *  契约要求传 id；此前误存显示名如 "YOLO"，运行期启动自检失败退出码 2），
 *  label = 显示名。当前值不在 id 清单里时并入首个选项（模板可引用未采集的
 *  agent，历史数据残留的显示名也会原样并入展示）。 */
export function agentOptions(metadata: MetadataEnvelope | null, provider: string | undefined, current: string | null | undefined): SelectOption[] {
  const entry = (metadata?.providers ?? []).find((item) => item.provider === provider);
  const options: SelectOption[] = (entry?.agents ?? []).map((agent) => ({ value: agent.id, label: agent.name }));
  if (current !== undefined && current !== null && current !== "" && !options.some((option) => option.value === current)) {
    options.unshift({ value: current, label: current });
  }
  return options;
}

export function thoughtOptions(metadata: MetadataEnvelope | null, provider: string | undefined): SelectOption[] {
  const entry = (metadata?.providers ?? []).find((item) => item.provider === provider);
  const options: SelectOption[] = (entry?.thought_levels ?? []).map((level) => ({ value: level.value, label: level.value }));
  return options;
}

/** 步骤级 Model 下拉选项（Issue #79）：当前 provider 的 models 清单（metadata §6），
 *  值 = 条目 id（与发布参数的 model 值同形态）。
 *  2026-11-09 Issue #88：显示与输入框 MODELS 统一口径——改走共享 buildModelOptions
 *  （label = 友好模型名，账户重名条目按模型分组，套餐注记见 hint）；
 *  当前值不在清单里时并入选项（模板可引用未采集的模型，保存交给服务端校验）。 */
export function modelOptions(metadata: MetadataEnvelope | null, provider: string | undefined, current: string | null | undefined): SelectOption[] {
  const entry = (metadata?.providers ?? []).find((item) => item.provider === provider);
  const options: SelectOption[] = buildModelOptions(entry?.models ?? []);
  if (current !== undefined && current !== null && current !== "" && !options.some((option) => option.value === current)) {
    options.unshift({ value: current, label: current });
  }
  return options;
}

export interface RuleFieldOption {
  value: string;
  label: string;
  /** 清单字段（json 契约 [] 后缀）：只接受 contains / contains_any。 */
  list: boolean;
}

/** 转移条件可选字段：status + from 步骤声明的契约字段（标量与清单分列）。 */
export function ruleFieldOptions(step: StepDraft | undefined): RuleFieldOption[] {
  const options: RuleFieldOption[] = [{ value: "status", label: "status", list: false }];
  const { scalars, lists } = contractFields(step);
  for (const name of scalars) {
    options.push({ value: `output.${name}`, label: `output.${name}`, list: false });
  }
  for (const name of lists) {
    options.push({ value: `output.${name}`, label: `output.${name}[]`, list: true });
  }
  return options;
}

/** 产物 key 清单（模板设置抽屉 final_response 与 deliverables 校验提示用）。 */
export function artifactKeysOf(steps: StepDraft[]): string[] {
  const keys: string[] = [];
  for (const step of steps) {
    for (const entry of step.outputs) {
      if (entry.name !== "" && !keys.includes(entry.name)) keys.push(entry.name);
    }
  }
  return keys;
}
