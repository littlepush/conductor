import type { MetadataEnvelope } from "../../../lib/api/types";
import type { SelectOption } from "../../../components/Select";
import { buildModelOptions } from "../../../lib/models";
import {
  buildPrimaryAgentOptions,
  buildProviderOptions,
  buildThoughtOptions,
} from "../../../lib/providerOptions";
import type { StepDraft } from "./model";

// Inspector / 模板设置抽屉共用的下拉选项装配：provider / agent / thought 的
// 候选与显示口径来自共享实现（lib/providerOptions.ts，与输入区同一份，Issue
// #207），model 来自共享 buildModelOptions（Issue #88）。本文件只叠加模板
// 场景的规则：当前值不在清单里时并入选项（模板可以引用尚未采集的条目——
// agents 为空的 provider 存任意 agent 是合法行为，保存交给服务端，不在这里
// 丢数据）。取值契约：agent / model 的 value = metadata 条目 id，thought 的
// value = 档位值，label 一律用条目自带显示名。

export function providerOptions(metadata: MetadataEnvelope | null, current: string | undefined): SelectOption[] {
  return buildProviderOptions(metadata?.providers ?? [], current);
}

/** 步骤 agent 下拉选项（Issue #90 / #207）：候选 = 当前 provider 的主
 * （primary）agent（运行契约只认 primary id，subagent 传给 baton 会被退出码
 * 2 拒绝，不再进候选）；当前值不在 id 清单里时并入首个选项（模板可引用未
 * 采集的 agent，历史数据残留的显示名也会原样并入展示）。 */
export function agentOptions(metadata: MetadataEnvelope | null, provider: string | undefined, current: string | null | undefined): SelectOption[] {
  const entry = (metadata?.providers ?? []).find((item) => item.provider === provider);
  const options: SelectOption[] = buildPrimaryAgentOptions(entry?.agents ?? []);
  if (current !== undefined && current !== null && current !== "" && !options.some((option) => option.value === current)) {
    options.unshift({ value: current, label: current });
  }
  return options;
}

/** 步骤 thought 下拉选项（Issue #207）：候选与显示名与输入区同口径
 * （label = 档位显示名，不再显示原始档位值）；当前值不在清单里时并入
 * 首个选项（模板可引用未采集的档位，不丢显示）。 */
export function thoughtOptions(metadata: MetadataEnvelope | null, provider: string | undefined, current: string | null | undefined): SelectOption[] {
  const entry = (metadata?.providers ?? []).find((item) => item.provider === provider);
  const options: SelectOption[] = buildThoughtOptions(entry?.thought_levels ?? []);
  if (current !== undefined && current !== null && current !== "" && !options.some((option) => option.value === current)) {
    options.unshift({ value: current, label: current });
  }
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
