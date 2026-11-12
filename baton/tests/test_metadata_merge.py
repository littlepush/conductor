"""merge 合成规则单测（设计文档 §8 M1 验证清单，纯内存构造，不涉及子进程）。

覆盖：ACP 基线 + 补充并集（重复 id 去重、default 保留）、subagent 只来自
补充通道、隐藏 agent 剔除、source 标注、commands 并集（ACP 通知缺失时采用
补充通道）、降级（补充缺失）、多补充通道冲突、排序契约、warnings 汇总。
构造助手在 tests/metadata_helpers.py（与 render / acp 测试共用）。
"""

from baton.metadata.merge import merge_results
from baton.metadata.model import (
    AGENT_KIND_SUBAGENT,
    ChannelResult,
    ModelEntry,
    Scope,
    make_failure,
)
from metadata_helpers import ACP, SERVER, agent, channel, command, model, skill, thought_level


def acp_baseline() -> ChannelResult:
    """主通道基线：两个模型（一个默认）、两个主 agent、一个命令。"""
    return channel(
        ACP,
        models=[model("acme/one", default=True), model("acme/two")],
        agents=[agent("build", default=True), agent("plan")],
        commands=[command("init", description="guided setup")],
        agent_name="Acme",
        agent_version="1.2.3",
    )


def server_supplement() -> ChannelResult:
    """补充通道：有重名模型、补齐的主 agent、子代理、隐藏 agent、skills、命令。"""
    return channel(
        SERVER,
        models=[model("acme/two", name="补充通道的重名模型"), model("acme/three")],
        agents=[
            agent("build"),  # 与主通道重复 → 应跳过
            agent("hoster"),
            agent("archer", AGENT_KIND_SUBAGENT),
            agent("clara", AGENT_KIND_SUBAGENT),
            agent("secret", AGENT_KIND_SUBAGENT, hidden=True),  # 隐藏 → 应剔除
        ],
        skills=[skill("glab-cli"), skill("playwright")],
        commands=[command("init", description="补充通道的重复命令"), command("review")],
    )


def test_models_union_with_acp_baseline_wins() -> None:
    """模型并集：ACP 基线在前，补充通道只补缺失 id；重复项以 ACP 为准并保留 default。"""
    merged = merge_results("opencode", acp_baseline(), [server_supplement()])
    assert [entry.id for entry in merged.models] == [
        "acme/one",
        "acme/three",
        "acme/two",
    ]  # 全局字典序
    two = next(entry for entry in merged.models if entry.id == "acme/two")
    assert two.source == ACP  # 重复项以 ACP 为准
    assert two.name == "two"  # 不被补充通道覆盖
    assert two.default is False
    assert (
        merged.models[0].id == "acme/one" and merged.models[0].default is True
    )  # default 标记保留
    three = next(entry for entry in merged.models if entry.id == "acme/three")
    assert three.source == SERVER  # 补齐项标注来源


def test_models_acp_internal_duplicate_first_wins() -> None:
    """同一通道内部出现重复 id：先到者优先。"""
    acp = channel(
        ACP,
        models=[model("acme/one", name="first"), model("acme/one", name="second", default=True)],
    )
    merged = merge_results("opencode", acp, [])
    assert [entry.id for entry in merged.models] == ["acme/one"]
    assert merged.models[0].name == "first"


def test_primary_agents_union_and_subagent_only_from_supplement() -> None:
    """主 agent 并集补齐；subagent 只来自补充通道（主通道产出的不采信）。"""
    acp = channel(
        ACP,
        agents=[agent("build", default=True), agent("plan"), agent("ghost", AGENT_KIND_SUBAGENT)],
        agent_name="Acme",
    )
    merged = merge_results("opencode", acp, [server_supplement()])
    by_id = {entry.id: entry for entry in merged.agents}
    assert set(by_id) == {"build", "plan", "hoster", "archer", "clara"}
    assert "ghost" not in by_id  # 主通道的 subagent 条目被丢弃
    assert by_id["build"].source == ACP
    assert by_id["build"].default is True  # ACP 的默认标记保留
    assert by_id["hoster"].source == SERVER  # 补齐的主 agent
    assert by_id["archer"].kind == AGENT_KIND_SUBAGENT
    assert by_id["archer"].source == SERVER  # subagent 来自补充通道


def test_hidden_agent_removed() -> None:
    """隐藏 agent 不输出（主通道、补充通道都剔除）。"""
    acp = channel(ACP, agents=[agent("visible"), agent("hidden_primary", hidden=True)])
    supp = channel(SERVER, agents=[agent("hidden_sub", AGENT_KIND_SUBAGENT, hidden=True)])
    merged = merge_results("opencode", acp, [supp])
    assert [entry.id for entry in merged.agents] == ["visible"]


def test_agent_info_taken_from_primary_only() -> None:
    """agent_name / agent_version 只取自主通道，补充通道不覆盖。"""
    supp = channel(SERVER, agent_name="Impostor", agent_version="9.9.9")
    merged = merge_results("opencode", acp_baseline(), [supp])
    assert merged.agent_name == "Acme"
    assert merged.agent_version == "1.2.3"


def test_commands_union_and_missing_notice() -> None:
    """命令并集：ACP 基线优先；ACP 通知缺失或为空时采用补充通道数据。"""
    merged = merge_results("opencode", acp_baseline(), [server_supplement()])
    assert [(entry.name, entry.source) for entry in merged.commands] == [
        ("init", ACP),
        ("review", SERVER),
    ]

    empty_acp = channel(ACP, agent_name="Acme")  # ACP 未发 available_commands_update
    supp = channel(SERVER, commands=[command("init"), command("review")])
    degraded = merge_results("opencode", empty_acp, [supp])
    assert [entry.name for entry in degraded.commands] == ["init", "review"]
    assert all(entry.source == SERVER for entry in degraded.commands)


def test_skills_primary_baseline_with_supplement_union() -> None:
    """skills 主通道基线 + 补充通道按 id 并集（codex 接入后的规则，与 commands 同构）。

    历史规则是「只采信补充通道」——当时全部 provider 的主通道（ACP）结构性
    无 skills；codex 的主通道（codex-rpc 的 skills/list）是 skills 的权威
    来源，规则对齐 commands。既有 provider 主通道恒空，行为不变。
    """
    acp = channel(
        ACP,
        agents=[agent("build")],
        skills=[skill("rogue")],
        agent_name="Acme",
    )
    merged = merge_results("opencode", acp, [server_supplement()])
    # 主通道条目保留（基线优先），补充通道不重不漏，按 id 字典序
    assert [entry.id for entry in merged.skills] == ["glab-cli", "playwright", "rogue"]
    sources = {entry.id: entry.source for entry in merged.skills}
    assert sources["rogue"] == ACP
    assert sources["glab-cli"] == SERVER


def test_kimi_fs_skills_merged_and_sorted_by_id() -> None:
    """kimi-fs 补充通道的 skills 并入合成结果，按 id 字典序（Issue #64 矩阵·合成组）。

    kimi 只有 acp（主通道，无 skills）+ kimi-fs（补充通道，只产 skills）两个
    通道；插件技能的限定名（带 <插件id>: 前缀）与用户级裸名一起参与排序。
    """
    primary = channel(ACP, agent_name="Kimi Code CLI")
    kimi_fs = channel(
        "kimi-fs",
        skills=[
            skill("kimi-cu:cu-drawing"),
            skill("gitlab-ci"),
            skill("kimi-cu:kimi-cu"),
            skill("modern-web-guidance:chrome-extensions"),
        ],
    )
    merged = merge_results("kimi", primary, [kimi_fs])
    assert [entry.id for entry in merged.skills] == [
        "gitlab-ci",
        "kimi-cu:cu-drawing",
        "kimi-cu:kimi-cu",
        "modern-web-guidance:chrome-extensions",
    ]
    assert all(entry.source == "kimi-fs" for entry in merged.skills)
    assert merged.agent_name == "Kimi Code CLI"  # 主通道信息不受影响


# ---- thought_levels（设计 D6 / W3）与 variants 字段级补齐（W4）----


def test_thought_levels_from_primary_only() -> None:
    """thought_levels 只采信主通道（ACP 是唯一来源），补充通道不贡献。"""
    acp = channel(
        ACP,
        thought_levels=[thought_level("low"), thought_level("medium", default=True)],
        agent_name="Acme",
    )
    supp = channel(SERVER, thought_levels=[thought_level("rogue")])
    merged = merge_results("opencode", acp, [supp])
    assert [(entry.value, entry.default) for entry in merged.thought_levels] == [
        ("low", False),
        ("medium", True),
    ]
    assert all(entry.source == ACP for entry in merged.thought_levels)


def test_thought_levels_sorted_by_value_and_source_stamped() -> None:
    """thought_levels 按 value 字典序排序（JSON 契约的一部分）。"""
    acp = channel(
        ACP,
        thought_levels=[
            thought_level("high"),
            thought_level("default", default=True),
            thought_level("low"),
        ],
        agent_name="Acme",
    )
    merged = merge_results("opencode", acp)
    assert [entry.value for entry in merged.thought_levels] == ["default", "high", "low"]
    assert merged.thought_levels[0].source == ACP


def test_thought_levels_empty_without_primary_data() -> None:
    """主通道无 thought_level 数据 → 空列表（补充通道的数据不补位）。"""
    merged = merge_results("opencode", acp_baseline(), [server_supplement()])
    assert merged.thought_levels == []


def _model_with_variants(entry_id: str, variants: list[str]) -> ModelEntry:
    """构造带 variants 的模型条目（helper 的 model() 不覆盖该字段）。"""
    base = model(entry_id)
    return ModelEntry(
        id=base.id,
        provider_id=base.provider_id,
        model_id=base.model_id,
        name=base.name,
        variants=variants,
    )


def test_models_variants_filled_from_supplement_when_primary_empty() -> None:
    """主通道条目 variants 为空 → 用补充通道同 id 条目字段级补齐（设计 D6）。"""
    acp = channel(ACP, models=[model("acme/kimi")], agent_name="Acme")
    supp = channel(SERVER, models=[_model_with_variants("acme/kimi", ["low", "high", "max"])])
    merged = merge_results("opencode", acp, [supp])
    (kimi,) = merged.models
    assert kimi.id == "acme/kimi"
    assert kimi.source == ACP  # 条目仍是主通道的（仅字段补齐）
    assert kimi.variants == ["low", "high", "max"]


def test_models_variants_not_overwritten_when_primary_has_value() -> None:
    """主通道 variants 有值时不被补充通道覆盖。"""
    acp = channel(ACP, models=[_model_with_variants("acme/kimi", ["own"])], agent_name="Acme")
    supp = channel(SERVER, models=[_model_with_variants("acme/kimi", ["low", "high"])])
    merged = merge_results("opencode", acp, [supp])
    (kimi,) = merged.models
    assert kimi.variants == ["own"]


def test_models_variants_stay_empty_when_neither_side_has_value() -> None:
    """两侧都无 variants → 保持为空，不报错。"""
    acp = channel(ACP, models=[model("acme/solo")], agent_name="Acme")
    supp = channel(SERVER, models=[model("acme/other")])
    merged = merge_results("opencode", acp, [supp])
    solo = next(entry for entry in merged.models if entry.id == "acme/solo")
    assert solo.variants == []


def test_degraded_without_supplement() -> None:
    """降级：补充通道缺失时主数据照常输出，skills 为空列表，ok 仍为 true。"""
    acp = channel(
        ACP,
        models=[model("acme/one", default=True)],
        warnings=["acp 通道部分数据缺失"],
        agent_name="Acme",
    )
    merged = merge_results("opencode", acp, [])
    assert merged.ok is True
    assert [entry.id for entry in merged.models] == ["acme/one"]
    assert merged.agents == []
    assert merged.skills == []  # 主通道独立运行时该类为空列表
    assert merged.commands == []
    assert merged.warnings == ["acp 通道部分数据缺失"]
    assert merged.primary_channel == ACP


def test_warnings_aggregated_in_channel_order() -> None:
    """warnings 按主通道在前、补充通道按声明顺序汇总。"""
    supp1 = channel(SERVER, warnings=["补充通道提示一"])
    supp2 = channel("other-server", warnings=["补充通道提示二"])
    acp = channel(ACP, warnings=["主通道提示"], agent_name="Acme")
    merged = merge_results("opencode", acp, [supp1, supp2])
    assert merged.warnings == ["主通道提示", "补充通道提示一", "补充通道提示二"]


def test_sorting_contract() -> None:
    """排序契约：models/agents/skills 按 id、commands 按 name 字典序。"""
    acp = channel(
        ACP,
        models=[model("zeta/late"), model("alpha/early")],
        agents=[agent("plan"), agent("build"), agent("archer")],
        commands=[command("review"), command("init")],
    )
    # skills 只来自补充通道，排序断言用补充通道的数据验证。
    supp = channel(SERVER, skills=[skill("writable"), skill("readable")])
    merged = merge_results("opencode", acp, [supp])
    assert [entry.id for entry in merged.models] == ["alpha/early", "zeta/late"]
    assert [entry.id for entry in merged.agents] == ["archer", "build", "plan"]
    assert [entry.id for entry in merged.skills] == ["readable", "writable"]
    assert [entry.name for entry in merged.commands] == ["init", "review"]


def test_multiple_supplements_first_wins_on_conflict() -> None:
    """多个补充通道按声明顺序补齐，相互冲突时先到者优先。"""
    supp1 = channel(SERVER, models=[model("acme/new", name="from-s1")])
    supp2 = channel("other-server", models=[model("acme/new", name="from-s2"), model("acme/other")])
    merged = merge_results("opencode", acp_baseline(), [supp1, supp2])
    # 全局字典序：acme/new < acme/one < acme/other < acme/two
    assert [entry.id for entry in merged.models] == [
        "acme/new",
        "acme/one",
        "acme/other",
        "acme/two",
    ]
    assert next(entry for entry in merged.models if entry.id == "acme/new").name == "from-s1"
    assert next(entry for entry in merged.models if entry.id == "acme/new").source == SERVER


def test_scope_duration_and_primary_channel_backfilled() -> None:
    """scope / duration_ms 回填；primary_channel 记录主通道名。"""
    merged = merge_results(
        "opencode",
        acp_baseline(),
        [server_supplement()],
        scope=Scope(mode="project", workdir="/repo/demo"),
        duration_ms=1234,
    )
    assert merged.ok is True
    assert merged.scope.mode == "project"
    assert merged.scope.workdir == "/repo/demo"
    assert merged.duration_ms == 1234
    assert merged.primary_channel == ACP
    assert merged.agent_name == "Acme"


def test_failure_entry_shape() -> None:
    """失败条目的序列化形态：ok=false + error{code,message} + warnings。"""
    failed = make_failure("x", "agent_start_failed", "spawn 失败")
    assert failed.to_dict() == {
        "provider": "x",
        "ok": False,
        "error": {"code": "agent_start_failed", "message": "spawn 失败"},
        "warnings": [],
    }
    with_warnings = make_failure("x", "deadline_exceeded", "总截止到期", warnings=["补充通道降级"])
    assert with_warnings.to_dict()["warnings"] == ["补充通道降级"]
    assert with_warnings.to_dict()["error"] == {
        "code": "deadline_exceeded",
        "message": "总截止到期",
    }


def test_channel_result_stamps_source() -> None:
    """ChannelResult 构造时统一给条目盖 source 章（收集器不需要自己填）。"""
    result = channel(SERVER, models=[model("acme/one")], commands=[command("init")])
    assert result.models[0].source == SERVER
    assert result.commands[0].source == SERVER
