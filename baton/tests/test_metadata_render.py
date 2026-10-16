"""render 双格式输出单测（设计文档 §8 M1 验证清单）。

覆盖：人类可读四节齐全、节序与 agents 分组（主 agent → 子代理、组内字典序）、
其余三类与 JSON 同序、来源标注、JSON 可被 json.loads 且字段契约与设计文档
§4.5 一致、JSON 四类条目按字典序排序、失败条目双格式、空数据与降级形态。
"""

import json
import re

from baton import __version__
from baton.metadata.merge import merge_results
from baton.metadata.model import (
    AGENT_KIND_PRIMARY,
    AGENT_KIND_SUBAGENT,
    AgentEntry,
    ChannelResult,
    CommandEntry,
    ModelEntry,
    ProviderMetadata,
    Scope,
    SkillEntry,
    make_failure,
)
from baton.metadata.render import render_human, render_json

ACP = "acp"
SERVER = "opencode-server"


def model(entry_id: str, *, name: str | None = None, default: bool = False) -> ModelEntry:
    """构造一条模型记录：id 按「provider_id/model_id」拆开填。"""
    provider_id, _, model_id = entry_id.rpartition("/")
    return ModelEntry(
        id=entry_id,
        provider_id=provider_id,
        model_id=model_id,
        name=name if name is not None else model_id,
        default=default,
    )


def agent(
    entry_id: str,
    kind: str = AGENT_KIND_PRIMARY,
    *,
    name: str | None = None,
    default: bool | None = None,
    description: str = "",
) -> AgentEntry:
    """构造一条 agent 记录。"""
    return AgentEntry(
        id=entry_id,
        name=name if name is not None else entry_id,
        kind=kind,
        description=description,
        default=default,
    )


def skill(entry_id: str, *, description: str = "") -> SkillEntry:
    """构造一条 skill 记录。"""
    return SkillEntry(id=entry_id, name=entry_id, description=description)


def command(name: str, *, description: str = "") -> CommandEntry:
    """构造一条 command 记录。"""
    return CommandEntry(name=name, description=description)


def channel(
    name: str,
    *,
    models: tuple = (),
    agents: tuple = (),
    skills: tuple = (),
    commands: tuple = (),
    agent_name: str | None = None,
    agent_version: str | None = None,
    warnings: tuple = (),
) -> ChannelResult:
    """构造一个通道的中间结构。"""
    return ChannelResult(
        channel=name,
        models=list(models),
        agents=list(agents),
        skills=list(skills),
        commands=list(commands),
        agent_name=agent_name,
        agent_version=agent_version,
        warnings=list(warnings),
    )


def build_meta() -> ProviderMetadata:
    """构造一份合成后的样例数据：双通道齐全，覆盖 default / 子代理 / 来源标注。"""
    acp = channel(
        ACP,
        models=[
            model("zhipuai-coding-plan/glm-5.3"),
            model("acme/one", name="Acme One", default=True),
        ],
        agents=[
            agent("plan"),
            agent("build", default=True),
        ],
        commands=[
            command("review", description="review changes"),
            command("init", description="guided setup"),
        ],
        agent_name="OpenCode",
        agent_version="2.0.18",
        warnings=["补充通道降级提示"],
    )
    server = channel(
        SERVER,
        models=[model("acme/two", name="Acme Two")],
        agents=[agent("archer", AGENT_KIND_SUBAGENT), agent("clara", AGENT_KIND_SUBAGENT)],
        skills=[skill("glab-cli", description="Gitlab 使用手册"), skill("playwright")],
        commands=[command("extra")],
    )
    return merge_results("opencode", acp, [server], scope=Scope(mode="global"), duration_ms=2412)


def section_rows(text: str, title: str) -> list[str]:
    """从人类可读文本里取出一节的条目行（跳过节头，到空行或下一节为止）。"""
    lines = text.splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith(f"[{title}]"))
    end = start + 1
    while end < len(lines) and lines[end].startswith("  "):
        end += 1
    return lines[start + 1 : end]


# ---- 人类可读格式 ----


def test_human_readable_header_and_four_sections() -> None:
    """标题行含 provider / agent / 视角 / 耗时；四节齐全且节序固定。"""
    text = render_human(build_meta())
    lines = text.splitlines()
    assert (
        lines[0]
        == "== provider: opencode（OpenCode 2.0.18）视角: global（未指定 workdir）用时 2.4s =="
    )
    assert "[models] 3 个（默认 acme/one）" in text
    assert "[agents] 4 个（主 agent 2 / 子代理 2）" in text
    assert "[skills] 2 个" in text
    assert "[commands] 3 个" in text
    assert "(warning) 补充通道降级提示" in text
    positions = [
        text.index(marker)
        for marker in ("[models]", "[agents]", "[skills]", "[commands]", "(warning)")
    ]
    assert positions == sorted(positions)


def test_human_agents_grouping_primary_first_and_sorted_within_group() -> None:
    """agents 节：主 agent 在前、子代理在后，组内按 id 字典序（与 JSON 顺序不同）。"""
    text = render_human(build_meta())
    rows = section_rows(text, "agents")
    ids = [row.split()[0] for row in rows]
    assert ids == ["build", "plan", "archer", "clara"]  # JSON 里是 archer < build < clara < plan
    assert "主" in rows[0]
    assert all("子代理" in row for row in rows[2:])


def test_human_non_agent_sections_match_json_order() -> None:
    """models / skills / commands 三节的行序与 JSON 数组同序（都是标识符字典序）。"""
    meta = build_meta()
    text = render_human(meta)
    assert [row.split()[0] for row in section_rows(text, "models")] == [
        entry.id for entry in meta.models
    ]
    assert [row.split()[0] for row in section_rows(text, "skills")] == [
        entry.id for entry in meta.skills
    ]
    assert [row.split()[0] for row in section_rows(text, "commands")] == [
        entry.name for entry in meta.commands
    ]


def test_human_source_annotation() -> None:
    """补充通道条目行尾标注 [通道名]；主通道条目不标注。"""
    text = render_human(build_meta())
    model_rows = section_rows(text, "models")
    two = next(row for row in model_rows if row.split()[0] == "acme/two")
    assert two.rstrip().endswith("[opencode-server]")
    one = next(row for row in model_rows if row.split()[0] == "acme/one")
    assert "[opencode-server]" not in one
    assert all(row.rstrip().endswith("[opencode-server]") for row in section_rows(text, "skills"))


def test_human_models_without_default() -> None:
    """没有默认模型时，节头不出现「默认」字样。"""
    meta = merge_results("opencode", channel(ACP, models=[model("acme/one")]), [])
    text = render_human(meta)
    assert "[models] 1 个" in text
    assert "默认" not in text


def test_human_empty_metadata_still_has_four_sections() -> None:
    """空数据（主通道独立运行）时四节仍然齐全，只是各节 0 个。"""
    meta = merge_results(
        "opencode", channel(ACP, agent_name="OpenCode", agent_version="2.0.18"), []
    )
    text = render_human(meta)
    assert (
        text.splitlines()[0]
        == "== provider: opencode（OpenCode 2.0.18）视角: global（未指定 workdir） =="
    )
    assert "[models] 0 个" in text
    assert "[agents] 0 个（主 agent 0 / 子代理 0）" in text
    assert "[skills] 0 个" in text
    assert "[commands] 0 个" in text
    assert "(warning)" not in text


def test_human_project_scope_header() -> None:
    """项目视角的标题行：workdir 明示、无耗时段。"""
    meta = merge_results(
        "opencode",
        channel(ACP, agent_name="OpenCode", agent_version="2.0.18"),
        [],
        scope=Scope(mode="project", workdir="/repo/demo"),
    )
    assert render_human(meta).splitlines()[0] == (
        "== provider: opencode（OpenCode 2.0.18）视角: project（workdir: /repo/demo） =="
    )


def test_human_failure_entry() -> None:
    """失败条目的人类可读形态：provider 行 + 失败原因行 + warning 行。"""
    failed = make_failure("x", "agent_start_failed", "无法启动 agent", warnings=["补充通道降级"])
    lines = render_human(failed).splitlines()
    assert lines[0] == "== provider: x =="
    assert lines[1] == "(失败 agent_start_failed) 无法启动 agent"
    assert lines[2] == "(warning) 补充通道降级"


# ---- JSON 格式 ----


def test_json_envelope_and_provider_block_contract() -> None:
    """顶层信封与成功条目的键序（键序即契约顺序）。"""
    raw = render_json(
        [build_meta()],
        baton_version="1.0.0",
        generated_at="2026-10-16T11:00:00+08:00",
    )
    assert raw.endswith("\n")
    envelope = json.loads(raw)
    assert list(envelope) == ["baton_version", "generated_at", "providers"]
    assert envelope["baton_version"] == "1.0.0"
    assert envelope["generated_at"] == "2026-10-16T11:00:00+08:00"
    (block,) = envelope["providers"]
    assert list(block) == [
        "provider",
        "ok",
        "agent",
        "scope",
        "duration_ms",
        "models",
        "agents",
        "skills",
        "commands",
        "warnings",
    ]
    assert block["provider"] == "opencode"
    assert block["ok"] is True
    assert block["agent"] == {"name": "OpenCode", "version": "2.0.18"}
    assert block["scope"] == {"mode": "global", "workdir": None}
    assert block["duration_ms"] == 2412
    assert block["warnings"] == ["补充通道降级提示"]


def test_json_entry_field_contracts() -> None:
    """四类条目的字段契约（与设计文档 §4.5 一致；子代理无 default 键）。"""
    block = json.loads(render_json([build_meta()]))["providers"][0]

    one = next(entry for entry in block["models"] if entry["id"] == "acme/one")
    assert list(one) == ["id", "provider_id", "model_id", "name", "default", "variants", "source"]
    assert one["default"] is True
    assert one["source"] == ACP

    build = next(entry for entry in block["agents"] if entry["id"] == "build")
    assert list(build) == ["id", "name", "kind", "description", "default", "source"]
    assert build["kind"] == "primary"
    assert build["default"] is True

    archer = next(entry for entry in block["agents"] if entry["id"] == "archer")
    assert list(archer) == ["id", "name", "kind", "description", "source"]  # 子代理省略 default
    assert archer["kind"] == "subagent"
    assert archer["source"] == SERVER

    first_skill = block["skills"][0]
    assert list(first_skill) == ["id", "name", "description", "source"]
    assert first_skill["source"] == SERVER  # skills 只来自补充通道

    first_command = block["commands"][0]
    assert list(first_command) == ["name", "description", "source"]


def test_json_sorted_by_identifier() -> None:
    """JSON 四类条目按标识符字典序（稳定契约，两次采集的输出可直接对比）。"""
    block = json.loads(render_json([build_meta()]))["providers"][0]
    assert [entry["id"] for entry in block["models"]] == sorted(
        entry["id"] for entry in block["models"]
    )
    assert [entry["id"] for entry in block["agents"]] == sorted(
        entry["id"] for entry in block["agents"]
    )
    assert [entry["id"] for entry in block["skills"]] == sorted(
        entry["id"] for entry in block["skills"]
    )
    assert [entry["name"] for entry in block["commands"]] == sorted(
        entry["name"] for entry in block["commands"]
    )


def test_json_failure_entry_shape() -> None:
    """失败条目与成功条目同构地放进 providers 数组：ok=false + error。"""
    failed = make_failure("x", "deadline_exceeded", "总截止到期")
    block = json.loads(render_json([failed]))["providers"][0]
    assert list(block) == ["provider", "ok", "error", "warnings"]
    assert block["provider"] == "x"
    assert block["ok"] is False
    assert block["error"] == {"code": "deadline_exceeded", "message": "总截止到期"}
    assert block["warnings"] == []


def test_json_defaults_use_baton_version_and_local_time() -> None:
    """不注入时：baton_version 取 baton 包版本，generated_at 为本地时区 ISO 8601。"""
    envelope = json.loads(render_json([make_failure("x", "startup_check_failed", "未安装")]))
    assert envelope["baton_version"] == __version__
    assert re.match(
        r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$", envelope["generated_at"]
    )


def test_json_empty_provider_lists() -> None:
    """空数据的 JSON：四类清单都是空数组，四节契约仍然成立。"""
    meta = merge_results(
        "opencode", channel(ACP, agent_name="OpenCode", agent_version="2.0.18"), []
    )
    block = json.loads(render_json([meta]))["providers"][0]
    assert block["models"] == []
    assert block["agents"] == []
    assert block["skills"] == []
    assert block["commands"] == []
    assert block["warnings"] == []
