"""Test metadata merge module."""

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
    """Acp baseline."""
    return channel(
        ACP,
        models=[model("acme/one", default=True), model("acme/two")],
        agents=[agent("build", default=True), agent("plan")],
        commands=[command("init", description="guided setup")],
        agent_name="Acme",
        agent_version="1.2.3",
    )


def server_supplement() -> ChannelResult:
    """Server supplement."""
    return channel(
        SERVER,
        models=[model("acme/two", name="cloud marsh shore wind model"), model("acme/three")],
        agents=[
            agent("build"),
            agent("hoster"),
            agent("archer", AGENT_KIND_SUBAGENT),
            agent("clara", AGENT_KIND_SUBAGENT),
            agent("secret", AGENT_KIND_SUBAGENT, hidden=True),
        ],
        skills=[skill("glab-cli"), skill("playwright")],
        commands=[command("init", description="moss elm marsh bay"), command("review")],
    )


def test_models_union_with_acp_baseline_wins() -> None:
    """Test that models union with acp baseline wins."""
    merged = merge_results("opencode", acp_baseline(), [server_supplement()])
    assert [entry.id for entry in merged.models] == [
        "acme/one",
        "acme/three",
        "acme/two",
    ]
    two = next(entry for entry in merged.models if entry.id == "acme/two")
    assert two.source == ACP
    assert two.name == "two"
    assert two.default is False
    assert merged.models[0].id == "acme/one" and merged.models[0].default is True
    three = next(entry for entry in merged.models if entry.id == "acme/three")
    assert three.source == SERVER


def test_models_acp_internal_duplicate_first_wins() -> None:
    """Test that models acp internal duplicate first wins."""
    acp = channel(
        ACP,
        models=[model("acme/one", name="first"), model("acme/one", name="second", default=True)],
    )
    merged = merge_results("opencode", acp, [])
    assert [entry.id for entry in merged.models] == ["acme/one"]
    assert merged.models[0].name == "first"


def test_primary_agents_union_and_subagent_only_from_supplement() -> None:
    """Test that primary agents union and subagent only from supplement."""
    acp = channel(
        ACP,
        agents=[agent("build", default=True), agent("plan"), agent("ghost", AGENT_KIND_SUBAGENT)],
        agent_name="Acme",
    )
    merged = merge_results("opencode", acp, [server_supplement()])
    by_id = {entry.id: entry for entry in merged.agents}
    assert set(by_id) == {"build", "plan", "hoster", "archer", "clara"}
    assert "ghost" not in by_id
    assert by_id["build"].source == ACP
    assert by_id["build"].default is True
    assert by_id["hoster"].source == SERVER
    assert by_id["archer"].kind == AGENT_KIND_SUBAGENT
    assert by_id["archer"].source == SERVER


def test_hidden_agent_removed() -> None:
    """Test that hidden agent removed."""
    acp = channel(ACP, agents=[agent("visible"), agent("hidden_primary", hidden=True)])
    supp = channel(SERVER, agents=[agent("hidden_sub", AGENT_KIND_SUBAGENT, hidden=True)])
    merged = merge_results("opencode", acp, [supp])
    assert [entry.id for entry in merged.agents] == ["visible"]


def test_agent_info_taken_from_primary_only() -> None:
    """Test that agent info taken from primary only."""
    supp = channel(SERVER, agent_name="Impostor", agent_version="9.9.9")
    merged = merge_results("opencode", acp_baseline(), [supp])
    assert merged.agent_name == "Acme"
    assert merged.agent_version == "1.2.3"


def test_commands_union_and_missing_notice() -> None:
    """Test that commands union and missing notice."""
    merged = merge_results("opencode", acp_baseline(), [server_supplement()])
    assert [(entry.name, entry.source) for entry in merged.commands] == [
        ("init", ACP),
        ("review", SERVER),
    ]

    empty_acp = channel(ACP, agent_name="Acme")
    supp = channel(SERVER, commands=[command("init"), command("review")])
    degraded = merge_results("opencode", empty_acp, [supp])
    assert [entry.name for entry in degraded.commands] == ["init", "review"]
    assert all(entry.source == SERVER for entry in degraded.commands)


def test_skills_primary_baseline_with_supplement_union() -> None:
    """Test that skills primary baseline with supplement union."""
    acp = channel(
        ACP,
        agents=[agent("build")],
        skills=[skill("rogue")],
        agent_name="Acme",
    )
    merged = merge_results("opencode", acp, [server_supplement()])

    assert [entry.id for entry in merged.skills] == ["glab-cli", "playwright", "rogue"]
    sources = {entry.id: entry.source for entry in merged.skills}
    assert sources["rogue"] == ACP
    assert sources["glab-cli"] == SERVER


def test_kimi_fs_skills_merged_and_sorted_by_id() -> None:
    """Test that kimi fs skills merged and sorted by id."""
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
    assert merged.agent_name == "Kimi Code CLI"


def test_thought_levels_from_primary_only() -> None:
    """Test that thought levels from primary only."""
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
    """Test that thought levels sorted by value and source stamped."""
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
    """Test that thought levels empty without primary data."""
    merged = merge_results("opencode", acp_baseline(), [server_supplement()])
    assert merged.thought_levels == []


def _model_with_variants(entry_id: str, variants: list[str]) -> ModelEntry:
    """Model with variants."""
    base = model(entry_id)
    return ModelEntry(
        id=base.id,
        provider_id=base.provider_id,
        model_id=base.model_id,
        name=base.name,
        variants=variants,
    )


def test_models_variants_filled_from_supplement_when_primary_empty() -> None:
    """Test that models variants filled from supplement when primary empty."""
    acp = channel(ACP, models=[model("acme/kimi")], agent_name="Acme")
    supp = channel(SERVER, models=[_model_with_variants("acme/kimi", ["low", "high", "max"])])
    merged = merge_results("opencode", acp, [supp])
    (kimi,) = merged.models
    assert kimi.id == "acme/kimi"
    assert kimi.source == ACP
    assert kimi.variants == ["low", "high", "max"]


def test_models_variants_not_overwritten_when_primary_has_value() -> None:
    """Test that models variants not overwritten when primary has value."""
    acp = channel(ACP, models=[_model_with_variants("acme/kimi", ["own"])], agent_name="Acme")
    supp = channel(SERVER, models=[_model_with_variants("acme/kimi", ["low", "high"])])
    merged = merge_results("opencode", acp, [supp])
    (kimi,) = merged.models
    assert kimi.variants == ["own"]


def test_models_variants_stay_empty_when_neither_side_has_value() -> None:
    """Test that models variants stay empty when neither side has value."""
    acp = channel(ACP, models=[model("acme/solo")], agent_name="Acme")
    supp = channel(SERVER, models=[model("acme/other")])
    merged = merge_results("opencode", acp, [supp])
    solo = next(entry for entry in merged.models if entry.id == "acme/solo")
    assert solo.variants == []


def test_degraded_without_supplement() -> None:
    """Test that degraded without supplement."""
    acp = channel(
        ACP,
        models=[model("acme/one", default=True)],
        warnings=["acp channel data is incomplete"],
        agent_name="Acme",
    )
    merged = merge_results("opencode", acp, [])
    assert merged.ok is True
    assert [entry.id for entry in merged.models] == ["acme/one"]
    assert merged.agents == []
    assert merged.skills == []
    assert merged.commands == []
    assert merged.warnings == ["acp channel data is incomplete"]
    assert merged.primary_channel == ACP


def test_warnings_aggregated_in_channel_order() -> None:
    """Test that warnings aggregated in channel order."""
    supp1 = channel(SERVER, warnings=["supplemental channel notice one"])
    supp2 = channel("other-server", warnings=["supplemental channel notice two"])
    acp = channel(ACP, warnings=["primary channel notice"], agent_name="Acme")
    merged = merge_results("opencode", acp, [supp1, supp2])
    assert merged.warnings == [
        "primary channel notice",
        "supplemental channel notice one",
        "supplemental channel notice two",
    ]


def test_sorting_contract() -> None:
    """Test that sorting contract."""
    acp = channel(
        ACP,
        models=[model("zeta/late"), model("alpha/early")],
        agents=[agent("plan"), agent("build"), agent("archer")],
        commands=[command("review"), command("init")],
    )

    supp = channel(SERVER, skills=[skill("writable"), skill("readable")])
    merged = merge_results("opencode", acp, [supp])
    assert [entry.id for entry in merged.models] == ["alpha/early", "zeta/late"]
    assert [entry.id for entry in merged.agents] == ["archer", "build", "plan"]
    assert [entry.id for entry in merged.skills] == ["readable", "writable"]
    assert [entry.name for entry in merged.commands] == ["init", "review"]


def test_multiple_supplements_first_wins_on_conflict() -> None:
    """Test that multiple supplements first wins on conflict."""
    supp1 = channel(SERVER, models=[model("acme/new", name="from-s1")])
    supp2 = channel("other-server", models=[model("acme/new", name="from-s2"), model("acme/other")])
    merged = merge_results("opencode", acp_baseline(), [supp1, supp2])

    assert [entry.id for entry in merged.models] == [
        "acme/new",
        "acme/one",
        "acme/other",
        "acme/two",
    ]
    assert next(entry for entry in merged.models if entry.id == "acme/new").name == "from-s1"
    assert next(entry for entry in merged.models if entry.id == "acme/new").source == SERVER


def test_scope_duration_and_primary_channel_backfilled() -> None:
    """Test that scope duration and primary channel backfilled."""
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
    """Test that failure entry shape."""
    failed = make_failure("x", "agent_start_failed", "spawn failure")
    assert failed.to_dict() == {
        "provider": "x",
        "ok": False,
        "error": {"code": "agent_start_failed", "message": "spawn failure"},
        "warnings": [],
    }
    with_warnings = make_failure(
        "x",
        "deadline_exceeded",
        "overall deadline expired",
        warnings=["supplemental channel fallback"],
    )
    assert with_warnings.to_dict()["warnings"] == ["supplemental channel fallback"]
    assert with_warnings.to_dict()["error"] == {
        "code": "deadline_exceeded",
        "message": "overall deadline expired",
    }


def test_channel_result_stamps_source() -> None:
    """Test that channel result stamps source."""
    result = channel(SERVER, models=[model("acme/one")], commands=[command("init")])
    assert result.models[0].source == SERVER
    assert result.commands[0].source == SERVER
