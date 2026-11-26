import type { MetadataAgentEntry, MetadataProviderEntry, MetadataThoughtLevelEntry } from "./api/types";
import type { SelectOption } from "../components/Select";












export function buildProviderOptions(
  providers: MetadataProviderEntry[],
  current?: string,
): SelectOption[] {
  const options: SelectOption[] = providers.map((provider) => ({
    value: provider.provider,
    label: provider.provider,
    disabled: !provider.ok,
  }));
  if (current !== undefined && current !== "" && !options.some((option) => option.value === current)) {
    options.unshift({ value: current, label: current });
  }
  return options;
}




export function primaryAgentEntries(entries: MetadataAgentEntry[]): MetadataAgentEntry[] {
  return entries.filter((entry) => entry.kind === "primary");
}




export function buildPrimaryAgentOptions(entries: MetadataAgentEntry[]): SelectOption[] {
  return primaryAgentEntries(entries).map((agent) => ({ value: agent.id, label: agent.name }));
}



export function buildThoughtOptions(levels: MetadataThoughtLevelEntry[]): SelectOption[] {
  return levels.map((level) => ({ value: level.value, label: level.name }));
}
