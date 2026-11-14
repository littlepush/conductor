import type { MetadataAgentEntry, MetadataProviderEntry, MetadataThoughtLevelEntry } from "./api/types";
import type { SelectOption } from "../components/Select";

// 输入区（Composer / MobileComposer）与模板步骤检查器（StepInspector）共用的
// provider / agent / thought 下拉选项装配（Issue #207：两处此前各写一份，
// agent 取值范围与 thought 显示文案不一致；model 的共享规则在 lib/models.ts
// buildModelOptions，Issue #88 已统一，本文件补齐其余三项）。
// 取值契约：agent 的 value = metadata 条目 id，thought 的 value = 档位值
// （两者即发布参数原值），label 统一用条目自带的显示名（agent.name / 档位 name）。
// 「当前值并入选项」不在这里做：模板可引用尚未采集的条目（agents 为空的
// provider 存任意 agent 是合法行为，运行期按结果处理），并入与否由调用方决定。

/** provider 下拉选项：采集失败的条目（ok=false）标记为禁用，可看不可选。
 * current 传入时（模板场景），已存值不在清单里也并入为首项，只负责不丢显示。 */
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

/** 主（primary）agent 条目筛选。运行契约只接受 primary 条目 id：api.md §4.2
 * 写明补充通道的 subagent 条目 id 传给 baton 会被退出码 2 拒绝，两处下拉
 * 的候选范围都从这里出发，避免再出现各自过滤的口径分叉。 */
export function primaryAgentEntries(entries: MetadataAgentEntry[]): MetadataAgentEntry[] {
  return entries.filter((entry) => entry.kind === "primary");
}

/** agent 下拉候选（不含 auto 合成）：value = 条目 id，label = 显示名。
 * auto 合成是输入区专属行为（G5 去重，见 sendLogic.buildAgentOptions）；模板
 * 步骤的 agent 缺省语义由 DSL 的 null 承载（placeholder "default"），不合成占位项。 */
export function buildPrimaryAgentOptions(entries: MetadataAgentEntry[]): SelectOption[] {
  return primaryAgentEntries(entries).map((agent) => ({ value: agent.id, label: agent.name }));
}

/** thought 下拉候选：value = 档位值（发布参数原值），label = 档位显示名
 * （如 "Fast responses with lighter reasoning"），与输入区同口径。 */
export function buildThoughtOptions(levels: MetadataThoughtLevelEntry[]): SelectOption[] {
  return levels.map((level) => ({ value: level.value, label: level.name }));
}
