"""metadata 的数据模型与 JSON 序列化（唯一权威定义，对应 events.py 的地位）。

baton metadata 命令对外输出四类能力清单（models / agents / skills / commands），
字段结构以这里为准：

    ModelEntry / AgentEntry / SkillEntry / CommandEntry
        四类清单的单条条目。每个条目自带 source（= 产出它的通道名），
        消费方可以据此追溯每条数据的来历。
    ChannelResult
        一个采集通道的中间结构（收集器的产出物）：四个条目列表 +
        agent_name / agent_version / warnings。条目的 source 在构造时统一
        盖章为通道名，收集器不需要自己填。
    Scope
        采集视角：global（中立目录，未指定 --workdir）| project（指定目录）。
    ProviderMetadata
        合成后的最终结构（一个 provider 一份）：既是渲染层的输入，
        也是 JSON 输出的唯一序列化来源。

JSON 契约（--json 输出，设计文档 §4.5，docs/metadata.md 与此对齐）：
    信封：{"baton_version", "generated_at", "providers": [...]}
    成功条目：provider / ok / agent{name,version} / scope{mode,workdir} /
              duration_ms / models / agents / skills / commands /
              thought_levels / warnings
    失败条目：provider / ok=false / error{code,message} / warnings
              （与成功条目同构地放进 providers 数组）

裁剪原则（敏感信息红线）：输出只服务「能力发现」——skills 不含正文
content，agents 不含 permissions / request，models 不含 cost / limit 等
内部细节；AgentEntry.hidden 只是合成层的过滤标记，不进入输出。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from baton import __version__

# agent 的两类（ACP 语义里主 agent 叫 mode，opencode server 叫 primary/subagent，
# 这里统一成两个词，合成规则按 kind 路由）。
AGENT_KIND_PRIMARY = "primary"
AGENT_KIND_SUBAGENT = "subagent"

# 采集视角两种取值。
SCOPE_GLOBAL = "global"
SCOPE_PROJECT = "project"

# ---- 展示文本的归一与显示截断（公共实现，设计文档 §4.7.6）----
# 两层规则、共用这一份实现，避免多处实现的上限与规则漂移：
#   归一层（数据规则，两侧同源）：采集层把所有展示文本字段（models / agents /
#   skills 的 name 与 description，commands 的 name 与 description——command
#   的 name 也纳入不豁免）过 normalize_text，换行与连续空白折叠为单个空格；
#   归一后的数据进入 ChannelResult，JSON 侧不截断（server 消费方拿完整值）。
#   截断层（显示规则，仅人类可读）：渲染层在归一基础上按 DISPLAY_MAX_CHARS
#   截断，超过以 … 结尾。定位是「挡住病态超长」而非精确排版（实测 /api/skill
#   的 description 普遍数百字符，不截断必然破坏行式布局）。
DISPLAY_MAX_CHARS = 160


def normalize_text(text: str) -> str:
    """展示文本归一：换行与连续空白折叠为单个空格（采集层与渲染层共用）。"""
    return " ".join(text.split())


def truncate_for_display(text: str) -> str:
    """人类可读显示截断：超过 DISPLAY_MAX_CHARS 以 … 结尾（仅渲染层使用）。"""
    if len(text) <= DISPLAY_MAX_CHARS:
        return text
    return text[:DISPLAY_MAX_CHARS] + "…"


@dataclass
class ModelEntry:
    """一个可用模型。id 约定为「provider_id/model_id」（由采集层组装）。"""

    id: str
    provider_id: str
    model_id: str
    name: str = ""
    default: bool = False
    variants: list[str] = field(default_factory=list)
    source: str = ""

    def to_dict(self) -> dict:
        """序列化为 JSON 契约条目（不含 cost / limit 等内部细节）。"""
        return {
            "id": self.id,
            "provider_id": self.provider_id,
            "model_id": self.model_id,
            "name": self.name,
            "default": self.default,
            "variants": list(self.variants),
            "source": self.source,
        }


@dataclass
class AgentEntry:
    """一个 agent。

    default 只对 primary 有意义（会话默认 mode 标记）；None = 无标记，
    序列化时省略该键（子代理没有这个概念，输出里不出现）。
    hidden 是「不对外输出」的过滤标记（对齐 opencode 的 agent.hidden 语义）：
    采集层负责过滤，合成层兜底剔除，序列化时不出现。
    """

    id: str
    name: str = ""
    kind: str = AGENT_KIND_PRIMARY
    description: str = ""
    default: bool | None = None
    hidden: bool = False
    source: str = ""

    def to_dict(self) -> dict:
        """序列化为 JSON 契约条目（不含 permissions / request 等大对象）。"""
        data: dict = {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "description": self.description,
        }
        if self.default is not None:
            data["default"] = self.default
        data["source"] = self.source
        return data


@dataclass
class SkillEntry:
    """一个 skill。只保留能力发现所需的短字段，正文（SKILL.md content）不进输出。"""

    id: str
    name: str = ""
    description: str = ""
    source: str = ""

    def to_dict(self) -> dict:
        """序列化为 JSON 契约条目（不含 content 正文）。"""
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "source": self.source,
        }


@dataclass
class CommandEntry:
    """一个斜杠命令。"""

    name: str
    description: str = ""
    source: str = ""

    def to_dict(self) -> dict:
        """序列化为 JSON 契约条目。"""
        return {
            "name": self.name,
            "description": self.description,
            "source": self.source,
        }


@dataclass
class ThoughtLevelEntry:
    """一个推理力度档位（thought_level 选项的值域条目）。

    default 只在默认档出现（True），序列化时其余档位省略该键；
    ACP 选项的 settings 等内部细节裁剪不进输出。
    """

    value: str
    name: str = ""
    default: bool = False
    source: str = ""

    def to_dict(self) -> dict:
        """序列化为 JSON 契约条目（default 仅默认档出现）。"""
        data: dict = {"value": self.value, "name": self.name}
        if self.default:
            data["default"] = True
        data["source"] = self.source
        return data


@dataclass
class ChannelResult:
    """一个采集通道的中间结构（收集器的产出物，不理解合并规则）。

    channel 是通道名（如 "acp" / "opencode-server"）：既是合成规则的路由键，
    也是条目 source 标注的来源——构造时统一给四个列表里的条目盖 source 章，
    收集器不需要自己填。
    """

    channel: str
    models: list[ModelEntry] = field(default_factory=list)
    agents: list[AgentEntry] = field(default_factory=list)
    skills: list[SkillEntry] = field(default_factory=list)
    commands: list[CommandEntry] = field(default_factory=list)
    thought_levels: list[ThoughtLevelEntry] = field(default_factory=list)
    agent_name: str | None = None
    agent_version: str | None = None
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        # 条目的 source 恒等于产出它的通道名，在这里统一盖章。
        for entry in (
            *self.models,
            *self.agents,
            *self.skills,
            *self.commands,
            *self.thought_levels,
        ):
            entry.source = self.channel


@dataclass
class Scope:
    """采集视角：global = 中立目录（未指定 --workdir）；project = 指定目录。"""

    mode: str = SCOPE_GLOBAL
    workdir: str | None = None

    def to_dict(self) -> dict:
        """序列化为 JSON 契约的 scope 字段。"""
        return {"mode": self.mode, "workdir": self.workdir}


@dataclass
class ProviderMetadata:
    """合成后的最终结构：一个 provider 一份，渲染与 JSON 序列化的唯一输入。

    config_layout 是同步布局的静态声明（来自 baton 布局表，成功与失败条目都
    携带；维度值为 null 表示该 provider 不支持），见 docs/provisioning.md。
    primary_channel 是主通道名（合成层回填）：渲染层用它判断哪些条目需要
    「[补充通道]」行尾标注；它不是 JSON 契约字段，不序列化。
    error_code / error_message 只在 ok=False 时有意义。
    """

    provider: str
    ok: bool = True
    config_layout: dict | None = None
    agent_name: str | None = None
    agent_version: str | None = None
    scope: Scope = field(default_factory=Scope)
    duration_ms: int | None = None
    models: list[ModelEntry] = field(default_factory=list)
    agents: list[AgentEntry] = field(default_factory=list)
    skills: list[SkillEntry] = field(default_factory=list)
    commands: list[CommandEntry] = field(default_factory=list)
    thought_levels: list[ThoughtLevelEntry] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    primary_channel: str | None = None
    error_code: str | None = None
    error_message: str | None = None

    def to_dict(self) -> dict:
        """序列化为 JSON 契约的一个 provider 条目（键序即契约顺序）。"""
        data: dict = {"provider": self.provider, "ok": self.ok}
        if self.config_layout is not None:
            data["config_layout"] = self.config_layout
        if self.ok:
            data["agent"] = {"name": self.agent_name, "version": self.agent_version}
            data["scope"] = self.scope.to_dict()
            data["duration_ms"] = self.duration_ms
            data["models"] = [entry.to_dict() for entry in self.models]
            data["agents"] = [entry.to_dict() for entry in self.agents]
            data["skills"] = [entry.to_dict() for entry in self.skills]
            data["commands"] = [entry.to_dict() for entry in self.commands]
            data["thought_levels"] = [entry.to_dict() for entry in self.thought_levels]
        else:
            data["error"] = {"code": self.error_code, "message": self.error_message}
        data["warnings"] = list(self.warnings)
        return data


def make_failure(
    provider: str,
    code: str,
    message: str,
    warnings: Sequence[str] = (),
) -> ProviderMetadata:
    """构造失败条目（主通道失败 / 启动检查失败 / 总截止到期）。

    失败条目与成功条目同构地放进 providers 数组：ok=false + error，
    不携带四类清单（主通道没完成就没有权威数据）。
    """
    return ProviderMetadata(
        provider=provider,
        ok=False,
        error_code=code,
        error_message=message,
        warnings=list(warnings),
    )


def now_local_ts() -> str:
    """当前本地时刻，ISO 8601 带时区偏移（信封的 generated_at 字段）。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def build_envelope(
    providers: Sequence[ProviderMetadata],
    baton_version: str | None = None,
    generated_at: str | None = None,
) -> dict:
    """构造 --json 输出的顶层信封。

    baton_version / generated_at 可注入（测试用），缺省取 baton 版本与当前
    本地时间。
    """
    return {
        "baton_version": baton_version if baton_version is not None else __version__,
        "generated_at": generated_at if generated_at is not None else now_local_ts(),
        "providers": [item.to_dict() for item in providers],
    }


def parse_named_commands(items: object) -> list[CommandEntry]:
    """Parse command entries that share name and description fields.

    Example: parse_named_commands([{"name": "review", "description": "Review code"}])
    """
    commands: list[CommandEntry] = []
    if not isinstance(items, list):
        return commands
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_name = item.get("name")
        if not isinstance(raw_name, str) or not raw_name:
            continue
        raw_description = item.get("description")
        commands.append(
            CommandEntry(
                name=normalize_text(raw_name),
                description=normalize_text(raw_description)
                if isinstance(raw_description, str)
                else "",
            )
        )
    return commands
