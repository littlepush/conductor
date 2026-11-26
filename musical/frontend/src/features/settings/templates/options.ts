import type { MetadataEnvelope } from "../../../lib/api/types";
import type { SelectOption } from "../../../components/Select";
import { buildModelOptions } from "../../../lib/models";
import {
  buildPrimaryAgentOptions,
  buildProviderOptions,
  buildThoughtOptions,
} from "../../../lib/providerOptions";
import type { StepDraft } from "./model";









export function providerOptions(metadata: MetadataEnvelope | null, current: string | undefined): SelectOption[] {
  return buildProviderOptions(metadata?.providers ?? [], current);
}





export function agentOptions(metadata: MetadataEnvelope | null, provider: string | undefined, current: string | null | undefined): SelectOption[] {
  const entry = (metadata?.providers ?? []).find((item) => item.provider === provider);
  const options: SelectOption[] = buildPrimaryAgentOptions(entry?.agents ?? []);
  if (current !== undefined && current !== null && current !== "" && !options.some((option) => option.value === current)) {
    options.unshift({ value: current, label: current });
  }
  return options;
}




export function thoughtOptions(metadata: MetadataEnvelope | null, provider: string | undefined, current: string | null | undefined): SelectOption[] {
  const entry = (metadata?.providers ?? []).find((item) => item.provider === provider);
  const options: SelectOption[] = buildThoughtOptions(entry?.thought_levels ?? []);
  if (current !== undefined && current !== null && current !== "" && !options.some((option) => option.value === current)) {
    options.unshift({ value: current, label: current });
  }
  return options;
}






export function modelOptions(metadata: MetadataEnvelope | null, provider: string | undefined, current: string | null | undefined): SelectOption[] {
  const entry = (metadata?.providers ?? []).find((item) => item.provider === provider);
  const options: SelectOption[] = buildModelOptions(entry?.models ?? []);
  if (current !== undefined && current !== null && current !== "" && !options.some((option) => option.value === current)) {
    options.unshift({ value: current, label: current });
  }
  return options;
}


export function artifactKeysOf(steps: StepDraft[]): string[] {
  const keys: string[] = [];
  for (const step of steps) {
    for (const entry of step.outputs) {
      if (entry.name !== "" && !keys.includes(entry.name)) keys.push(entry.name);
    }
  }
  return keys;
}
