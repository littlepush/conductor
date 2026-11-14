"""zcode metadata 采集测试：zcode-rpc 主通道 / zcode-fs 补充通道 / 合成规则。

主通道经真实子进程（fake zcode app）验证 settings 解析；补充通道用临时
目录搭出磁盘布局验证扫描规则；合成规则验证主通道权威 + 补充通道并集补齐。
"""

import json
import sys
from pathlib import Path

import pytest

from baton.catalog import ProviderEntry
from baton.metadata.collector import MetadataCollectError
from baton.metadata.merge import merge_results
from baton.metadata.model import normalize_text
from baton.metadata.skill_md import parse_frontmatter
from baton.metadata.zcode_fs import ZcodeFsCollector
from baton.metadata.zcode_rpc import ZcodeRpcCollector
from baton.providers.zcode.resolve import BUILTIN_PROVIDER_ENV, ZcodeLaunch

TESTS_DIR = Path(__file__).parent
FAKE_APP = TESTS_DIR / "fake_agent" / "zcode_app.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"

SETTINGS = {
    "model": {
        "current": {"providerId": "account:glm", "modelId": "GLM-5.2"},
        "available": [
            {
                "ref": {"providerId": "account:glm", "modelId": "GLM-5.2"},
                "reasoning": {
                    "defaultLevel": "high",
                    "levels": [{"value": "low"}, {"value": "high"}, {"value": "max"}],
                },
            },
            {
                "ref": {"providerId": "account:glm", "modelId": "GLM-5.3"},
                "reasoning": {"levels": [{"value": "low"}, {"value": "high"}]},
            },
        ],
    },
    "thoughtLevel": {"current": "high"},
    "mode": {"current": "yolo"},
}

ENTRY = ProviderEntry(name="zcode", mode="zcode", command="zcode", args=["app-server", "--stdio"])


def make_rpc_collector(scenario: str = "zcode_reject_thought.jsonl") -> ZcodeRpcCollector:
    """以 fake zcode app 为后端构建主通道收集器。

    默认场景带 settings（档位拒绝场景的 settings 恰好只有两个档位，
    这里用带完整三档的场景则需要自定义 settings——直接用 zcode_new_flow）。
    """
    launch = ZcodeLaunch(
        argv=[sys.executable, str(FAKE_APP), "--script", str(SCENARIOS / scenario)],
        env={},
        entry="fake-zcode",
        node=None,
    )
    return ZcodeRpcCollector(ENTRY, launch_resolver=lambda: launch)


# ---- 主通道 ----


@pytest.mark.asyncio
async def test_rpc_channel_parses_settings(tmp_path: Path) -> None:
    """create 应答的 settings → models（含 variants / 默认标记）+ 档位 + mode 词表。"""
    collector = make_rpc_collector("zcode_new_flow.jsonl")
    result = await collector.collect(str(tmp_path))

    assert result.agent_name == "zcode"
    by_id = {m.id: m for m in result.models}
    assert set(by_id) == {"account:glm/GLM-5.2", "account:glm/GLM-5.3"}
    assert by_id["account:glm/GLM-5.2"].default is True
    assert by_id["account:glm/GLM-5.3"].default is False
    assert by_id["account:glm/GLM-5.2"].variants == ["low", "high", "max"]
    assert by_id["account:glm/GLM-5.3"].variants == ["low", "high"]

    # 档位取当前模型；defaultLevel 与 thoughtLevel.current 都指向 high
    levels = {t.value: t for t in result.thought_levels}
    assert set(levels) == {"low", "high", "max"}
    assert levels["high"].default is True
    assert levels["low"].default is False

    # agents 来自 mode 词表；current=yolo 带默认标记
    agents = {a.id: a for a in result.agents}
    assert set(agents) == {"plan", "build", "edit", "guarded", "yolo"}
    assert agents["yolo"].default is True
    assert agents["plan"].default is None
    assert all(a.kind == "primary" for a in result.agents)
    # fake 场景未带 slashCommands → commands 空（slashCommands 解析另行单测）
    assert result.skills == [] and result.commands == []


@pytest.mark.asyncio
async def test_rpc_channel_failure_raises_collect_error(tmp_path: Path) -> None:
    """create 被拒 → MetadataCollectError（主通道失败语义）。"""
    collector = make_rpc_collector("zcode_reject_create.jsonl")
    with pytest.raises(MetadataCollectError):
        await collector.collect(str(tmp_path))


def _write_builtin_table(home: Path) -> str:
    """搭一个最小内置 provider 表（zhipu-account 规则 + 模型清单），返回路径。"""
    table = {
        "revision": 7,
        "config": {
            "providerConfigRules": {
                "providerRules": [
                    {
                        "providerId": "account:glm-individual-coding-plan",
                        "config": {
                            "access": {
                                "type": "zhipu-account",
                                "accountType": "glm",
                                "mode": "individual-coding-plan",
                            },
                            "builtinModelIds": ["GLM-5.2", "GLM-5.3"],
                        },
                    }
                ]
            }
        },
    }
    path = home / "zcode-builtin.json"
    path.write_text(json.dumps(table), encoding="utf-8")
    return str(path)


def make_hermetic_rpc_collector(
    scenario: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> ZcodeRpcCollector:
    """主通道收集器 + 全套磁盘隔离：内置表与 zcode home 都指向临时目录。"""
    home = tmp_path / "zhome"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ZCODE_HOME", str(home))
    builtin_path = _write_builtin_table(home)
    launch = ZcodeLaunch(
        argv=[sys.executable, str(FAKE_APP), "--script", str(SCENARIOS / scenario)],
        env={BUILTIN_PROVIDER_ENV: builtin_path},
        entry="fake-zcode",
        node=None,
    )
    return ZcodeRpcCollector(ENTRY, launch_resolver=lambda: launch)


@pytest.mark.asyncio
async def test_rpc_channel_pushes_account_config_before_create(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """账号快照推送发生在 create 之前（marker 行序断言），且不读真机磁盘。"""
    monkeypatch.chdir(tmp_path)
    collector = make_hermetic_rpc_collector("zcode_new_flow.jsonl", tmp_path, monkeypatch)
    result = await collector.collect(str(tmp_path))

    # create 应答照常解析（推送不改变既有解析行为）
    assert {m.id for m in result.models} == {"account:glm/GLM-5.2", "account:glm/GLM-5.3"}
    assert result.warnings == []

    lines = (tmp_path / "zcode_markers.txt").read_text(encoding="utf-8").splitlines()
    account_pushes = [i for i, line in enumerate(lines) if line.startswith("accountConfig:")]
    creates = [i for i, line in enumerate(lines) if line.startswith("create:")]
    assert account_pushes and creates  # 推送确实到达了假后端
    assert account_pushes[0] < creates[0]  # 顺序：先推送，后 create


@pytest.mark.asyncio
async def test_rpc_channel_push_rejected_is_best_effort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """推送被拒（老 CLI 回 -32601）：安静跳过，create 照常，清单为空如实警告。"""
    collector = make_hermetic_rpc_collector(
        "zcode_reject_account_push.jsonl", tmp_path, monkeypatch
    )
    result = await collector.collect(str(tmp_path))
    assert result.models == []
    assert result.warnings == [
        "model list is empty: the account snapshot push did not take effect, "
        "or this machine has no usable models (no logged-in plan and no "
        "third-party provider)"
    ]


@pytest.mark.asyncio
async def test_rpc_channel_pusher_injection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """推送实现可注入：注入后不读磁盘（ZCODE_HOME 指向空目录也不碰内置表）。"""
    monkeypatch.setenv("ZCODE_HOME", str(tmp_path / "empty-home"))
    (tmp_path / "empty-home").mkdir()
    calls: list[tuple[object, str | None, Path]] = []

    async def fake_pusher(rpc: object, builtin_path: str | None, home: Path) -> bool:
        calls.append((rpc, builtin_path, home))
        return True

    launch = ZcodeLaunch(
        argv=[sys.executable, str(FAKE_APP), "--script", str(SCENARIOS / "zcode_new_flow.jsonl")],
        env={BUILTIN_PROVIDER_ENV: str(tmp_path / "no-such-table.json")},
        entry="fake-zcode",
        node=None,
    )
    collector = ZcodeRpcCollector(ENTRY, launch_resolver=lambda: launch, account_pusher=fake_pusher)
    result = await collector.collect(str(tmp_path))
    assert result.warnings == []
    assert len(calls) == 1
    assert calls[0][1] == str(tmp_path / "no-such-table.json")  # 注入路径原样透传


# ---- 补充通道 ----


def _write_skill(base: Path, name: str, *, description: str = "一个技能", extra: str = "") -> None:
    skill_dir = base / name
    skill_dir.mkdir(parents=True)
    frontmatter = f"---\nname: {name}\ndescription: {description}\n{extra}---\n\n正文不进输出。\n"
    (skill_dir / "SKILL.md").write_text(frontmatter, encoding="utf-8")


@pytest.fixture
def fs_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """搭出 zcode 数据根目录布局，并把 home 解析指向它。"""
    home = tmp_path / "zhome"
    (home / "cli").mkdir(parents=True)
    monkeypatch.setenv("ZCODE_HOME", str(home))
    return home


@pytest.mark.asyncio
async def test_fs_channel_discovers_skills_and_commands(fs_home: Path, tmp_path: Path) -> None:
    """四层发现顺序、name/description 解析、$ 前缀命令投影、同名先到者优先。"""
    home = fs_home
    # 用户级：两个技能（其一带 frontmatter name 与目录名不同）
    _write_skill(home / "skills", "alpha", description="用户级技能")
    _write_skill(home / "skills", "beta", description="将同名冲突，先到者优先")
    # 共享目录：与 beta 同名 → 应被用户级遮蔽；gamma 仅在共享目录
    _write_skill(home / "shared-agents", "beta", description="共享级同名，应被遮蔽")
    _write_skill(home / "shared-agents", "gamma", description="共享级新增")
    # 项目级
    project = tmp_path / "proj"
    _write_skill(project / ".agents" / "skills", "proj-skill", description="项目级技能")

    collector = ZcodeFsCollector(ENTRY, shared_agents_dir=home / "shared-agents")
    result = await collector.collect(str(project))

    ids = {s.id for s in result.skills}
    assert "alpha" in ids and "proj-skill" in ids
    assert "gamma" in ids  # 仅共享目录有
    betas = [s for s in result.skills if s.id == "beta"]
    assert len(betas) == 1 and betas[0].description == "将同名冲突，先到者优先"
    # commands 与 skills 同步投影，带 $ 前缀
    cmd_names = {c.name for c in result.commands}
    assert "$alpha" in cmd_names and "$proj-skill" in cmd_names


@pytest.mark.asyncio
async def test_fs_channel_filters_disabled_and_non_invocable(fs_home: Path, tmp_path: Path) -> None:
    """enable=false 的 SKILL.md、user-invocable=false、无 description 的都跳过。"""
    home = fs_home
    _write_skill(home / "skills", "off", description="被关闭", extra="user-invocable: true\n")
    _write_skill(home / "skills", "hidden", description="内部用", extra="user-invocable: false\n")
    _write_skill(home / "skills", "nodesc", description="")
    (home / "cli" / "config.json").write_text(
        json.dumps(
            {"skills": {str((home / "skills" / "off" / "SKILL.md").resolve()): {"enable": False}}}
        ),
        encoding="utf-8",
    )

    collector = ZcodeFsCollector(ENTRY, shared_agents_dir=home / "shared-agents")
    result = await collector.collect(str(tmp_path))
    ids = {s.id for s in result.skills}
    assert ids == set()  # 三个都该被过滤


@pytest.mark.asyncio
async def test_fs_channel_block_scalar_description_full_text(fs_home: Path, tmp_path: Path) -> None:
    """pen-design 形态样本（description: > 多行）：description 为完整文本，非 ">"。

    修复前私有逐行解析器把块标量值解析成 ">" 本身（zcode 通道当时输出的
    就是错的）；换用公共解析器后输出完整描述文本。
    """
    home = fs_home
    skill_dir = home / "skills" / "pen-design"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: pen-design\n"
        "description: >\n"
        "  Create high-quality visual designs — websites, app screens,\n"
        "  dashboards, slides — using the pen.dev CLI tool.\n"
        "---\n\n正文不进输出。\n",
        encoding="utf-8",
    )

    collector = ZcodeFsCollector(ENTRY, shared_agents_dir=home / "shared-agents")
    result = await collector.collect(str(tmp_path))
    by_id = {s.id: s for s in result.skills}
    assert "pen-design" in by_id
    assert by_id["pen-design"].description == (
        "Create high-quality visual designs — websites, app screens, "
        "dashboards, slides — using the pen.dev CLI tool."
    )


@pytest.mark.asyncio
async def test_fs_channel_plugin_skills_latest_version(fs_home: Path, tmp_path: Path) -> None:
    """启用插件的技能：取版本号最大的目录。"""
    home = fs_home
    plugin_dir = home / "cli" / "plugins" / "cache" / "official" / "demo"
    for version in ("0.1.0", "0.10.0", "0.9.0"):
        _write_skill(plugin_dir / version / "skills", f"plug-{version}", description=f"v{version}")
    (home / "cli" / "config.json").write_text(
        json.dumps({"plugins": {"enabledPlugins": {"demo@official": True, "off@official": False}}}),
        encoding="utf-8",
    )

    collector = ZcodeFsCollector(ENTRY, shared_agents_dir=home / "shared-agents")
    result = await collector.collect(str(tmp_path))
    ids = {s.id for s in result.skills}
    assert ids == {"plug-0.10.0"}  # 只启用插件的最新版本；未启用插件不出现


@pytest.mark.asyncio
async def test_fs_channel_disk_models_union(fs_home: Path, tmp_path: Path) -> None:
    """两份配置的模型并集；关闭的 provider 与 enabled=false 的规则不出现。"""
    home = fs_home
    (home / "v2").mkdir(parents=True)
    (home / "v2" / "config.json").write_text(
        json.dumps(
            {
                "provider": {
                    "builtin:glm": {
                        "enabled": True,
                        "models": {"GLM-5.2": {"limit": {"context": 32000}}},
                        "options": {"apiKey": "SECRET-KEY", "baseURL": "https://internal.example"},
                    },
                    "builtin:off": {"enabled": False, "models": {"M-off": {}}},
                }
            }
        ),
        encoding="utf-8",
    )
    (home / "v2" / "provider_config.json").write_text(
        json.dumps(
            {
                "config": {
                    "modelConfigRules": {
                        "providerModelRules": [
                            {
                                "providerId": "account:glm",
                                "modelId": "GLM-5.2",
                                "config": {
                                    "enabled": True,
                                    "optionSpecs": {"reasoningLevel": {"values": ["low", "high"]}},
                                },
                            },
                            {
                                "providerId": "account:glm",
                                "modelId": "GLM-5-Air",
                                "config": {"enabled": False},
                            },
                        ],
                        "manualProviderModelRules": [
                            {"providerId": "custom:mine", "modelId": "my-model"},
                        ],
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    collector = ZcodeFsCollector(ENTRY, shared_agents_dir=home / "shared-agents")
    result = await collector.collect(str(tmp_path))
    ids = {m.id for m in result.models}
    assert ids == {"builtin:glm/GLM-5.2", "account:glm/GLM-5.2", "custom:mine/my-model"}
    # 档位随规则条目走：GLM-5.2 两档，其余无
    by_id = {m.id: m for m in result.models}
    assert by_id["account:glm/GLM-5.2"].variants == ["low", "high"]
    assert by_id["builtin:glm/GLM-5.2"].variants == []
    # 档位词表 = 各模型档位值的全集（磁盘层不标默认档）
    assert {t.value for t in result.thought_levels} == {"low", "high"}
    assert all(t.default is False for t in result.thought_levels)


@pytest.mark.asyncio
async def test_fs_channel_never_leaks_secrets(fs_home: Path, tmp_path: Path) -> None:
    """敏感红线抽查：配置里的 apiKey / baseURL 不出现在任何输出。"""
    home = fs_home
    (home / "v2").mkdir(parents=True)
    (home / "v2" / "config.json").write_text(
        json.dumps(
            {
                "provider": {
                    "builtin:glm": {
                        "enabled": True,
                        "models": {"GLM-5.2": {}},
                        "options": {"apiKey": "SUPER-SECRET", "baseURL": "https://secret.example"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    _write_skill(home / "skills", "s1", description="普通技能描述")

    collector = ZcodeFsCollector(ENTRY, shared_agents_dir=home / "shared-agents")
    result = await collector.collect(str(tmp_path))
    dumped = json.dumps(
        {
            "models": [m.to_dict() for m in result.models],
            "skills": [s.to_dict() for s in result.skills],
            "commands": [c.to_dict() for c in result.commands],
        },
        ensure_ascii=False,
    )
    assert "SUPER-SECRET" not in dumped
    assert "secret.example" not in dumped


# ---- frontmatter 公共解析（skill_md）----


def test_parse_frontmatter_single_line_unchanged(tmp_path: Path) -> None:
    """单行值解析与引号剥离保持既有行为（公共化后不漂移）。"""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        '---\nname: demo\ndescription: "带引号的描述"\nflag: true\n---\n正文。\n',
        encoding="utf-8",
    )
    fields = parse_frontmatter(skill_md)
    assert fields == {"name": "demo", "description": "带引号的描述", "flag": "true"}


@pytest.mark.parametrize("marker", ["|", ">", "|-", ">-", "|+", ">+"])
def test_parse_frontmatter_block_scalar_full_text(tmp_path: Path, marker: str) -> None:
    """块标量（| / > 及 -、+ 变体）解析为完整文本，不再是标记本身。"""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        f"---\nname: demo\ndescription: {marker}\n  第一行描述。\n  第二行描述。\n---\n正文。\n",
        encoding="utf-8",
    )
    fields = parse_frontmatter(skill_md)
    assert normalize_text(fields["description"]) == "第一行描述。 第二行描述。"


def test_parse_frontmatter_block_with_blank_line(tmp_path: Path) -> None:
    """块内空行不终止收集（归一后折叠掉），空行后的顶格键照常解析。"""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "---\nname: demo\ndescription: |\n  第一段。\n\n  第二段。\nversion: 3\n---\n正文。\n",
        encoding="utf-8",
    )
    fields = parse_frontmatter(skill_md)
    assert normalize_text(fields["description"]) == "第一段。 第二段。"
    assert fields["version"] == "3"


def test_parse_frontmatter_plain_value_starting_with_marker(tmp_path: Path) -> None:
    """以 > 开头的普通单行值不误判为块标量（整值匹配，不吞后续行）。"""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "---\nname: demo\ndescription: >参见正文说明\n---\n正文。\n",
        encoding="utf-8",
    )
    fields = parse_frontmatter(skill_md)
    assert fields["description"] == ">参见正文说明"


def test_parse_frontmatter_block_stops_at_next_key(tmp_path: Path) -> None:
    """块标量收集在缩进回落处结束，块后的下一个键照常解析。"""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "---\nname: demo\ndescription: >\n  块内第一行。\n  块内第二行。\nversion: 2\n---\n正文。\n",
        encoding="utf-8",
    )
    fields = parse_frontmatter(skill_md)
    assert normalize_text(fields["description"]) == "块内第一行。 块内第二行。"
    assert fields["version"] == "2"


def test_parse_frontmatter_non_utf8_returns_none(tmp_path: Path) -> None:
    """非 UTF-8 编码的 SKILL.md 不让异常穿透：按「读不了」处理返回 None（尽力而为）。"""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_bytes(
        "---\nname: caf\xe9\ndescription: une heure\n---\ncorps\n".encode("latin-1")
    )
    assert parse_frontmatter(skill_md) is None


def test_parse_frontmatter_block_inner_colon_lines_not_keys(tmp_path: Path) -> None:
    """块内含「词: 词」的行整行归入块值，不再误析成独立键值对（chrome-extensions 形态）。"""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "---\nname: chrome-extensions\ndescription: >\n"
        "  Build Chrome extensions, add-ons, or anything involving: Chrome\n"
        "  debugging: DevTools\n---\n正文。\n",
        encoding="utf-8",
    )
    fields = parse_frontmatter(skill_md)
    # 块内文本行没有变成键
    assert set(fields) == {"name", "description"}
    assert normalize_text(fields["description"]) == (
        "Build Chrome extensions, add-ons, or anything involving: Chrome debugging: DevTools"
    )


# ---- 合成规则 ----


def test_merge_primary_authoritative_with_fs_supplement(tmp_path: Path) -> None:
    """主通道权威基线 + 补充通道并集补齐：models 含 variants、skills/commands 取补充。"""
    primary = make_rpc_channel_result()
    supplement = ZcodeFsChannelResult()

    merged = merge_results("zcode", primary, [supplement], duration_ms=1)

    # models：主通道两条（带 variants），补充通道的 disk-only 模型补进来
    model_ids = [m.id for m in merged.models]
    assert "account:glm/GLM-5.2" in model_ids and "custom:mine/my-model" in model_ids
    glm = next(m for m in merged.models if m.id == "account:glm/GLM-5.2")
    assert glm.variants == ["low", "high", "max"]  # 主通道 variants 不被补充通道覆盖
    assert glm.source == "zcode-rpc"

    # skills / commands 只采信补充通道
    assert [s.id for s in merged.skills] == ["alpha"]
    assert [c.name for c in merged.commands] == ["$alpha"]

    # thought_levels：主通道非空时只采信主通道（补充通道的 max 不混入）
    assert [t.value for t in merged.thought_levels] == ["high", "low"]
    # agents 主通道权威
    assert {a.id for a in merged.agents} == {"plan", "build", "edit", "guarded", "yolo"}
    assert merged.agent_name == "zcode"


def make_rpc_channel_result():
    """主通道中间结构（与 zcode-rpc 解析产物同构，不经子进程）。"""
    from baton.metadata.model import AgentEntry, ChannelResult, ModelEntry, ThoughtLevelEntry

    return ChannelResult(
        channel="zcode-rpc",
        models=[
            ModelEntry(
                id="account:glm/GLM-5.2",
                provider_id="account:glm",
                model_id="GLM-5.2",
                name="GLM-5.2",
                variants=["low", "high", "max"],
                default=True,
            )
        ],
        agents=[
            AgentEntry(id=m, name=m.capitalize(), default=(m == "yolo"))
            for m in ("plan", "build", "edit", "guarded", "yolo")
        ],
        thought_levels=[
            ThoughtLevelEntry(value="low", name="low"),
            ThoughtLevelEntry(value="high", name="high", default=True),
        ],
        agent_name="zcode",
    )


def ZcodeFsChannelResult():
    """补充通道中间结构（含一个主通道没有的模型 + 一个技能 + 磁盘档位）。"""
    from baton.metadata.model import (
        ChannelResult,
        CommandEntry,
        ModelEntry,
        SkillEntry,
        ThoughtLevelEntry,
    )

    return ChannelResult(
        channel="zcode-fs",
        models=[
            ModelEntry(
                id="custom:mine/my-model",
                provider_id="custom:mine",
                model_id="my-model",
                name="my-model",
            )
        ],
        skills=[SkillEntry(id="alpha", name="alpha", description="技能")],
        commands=[CommandEntry(name="$alpha", description="技能")],
        thought_levels=[ThoughtLevelEntry(value="max", name="max")],
    )


def test_parse_slash_commands() -> None:
    """create 应答的 slashCommands → commands（inputHint 丢弃，文本归一）。"""
    from baton.metadata.zcode_rpc import _parse_slash_commands

    items = [
        {
            "name": "goal",
            "description": "显示或设置目标。",
            "inputHint": "/goal [pause]",
            "source": "builtin",
        },
        {"name": "", "description": "无名条目跳过"},
        "not-a-dict",
    ]
    commands = _parse_slash_commands(items)
    assert [(c.name, c.description) for c in commands] == [("goal", "显示或设置目标。")]
    assert _parse_slash_commands(None) == []


def test_merge_thought_levels_filled_when_primary_empty() -> None:
    """主通道档位为空（zcode 真机常见）：用补充通道的磁盘档位并集补齐。"""
    from baton.metadata.model import ChannelResult

    primary = ChannelResult(channel="zcode-rpc", agent_name="zcode")
    supplement = ZcodeFsChannelResult()
    merged = merge_results("zcode", primary, [supplement])
    assert [t.value for t in merged.thought_levels] == ["max"]
    assert all(t.source == "zcode-fs" for t in merged.thought_levels)


@pytest.mark.asyncio
async def test_fs_channel_runtime_builtin_table(fs_home: Path, tmp_path: Path) -> None:
    """内置静态套餐目录（builtinProviderModelRules）不进模型清单（Issue #38）。

    runtime 内置表是所有可能套餐的全量超集，enabled 只是目录默认值，不代表
    当前登录账号可用——磁盘补充通道一律不并入；模型清单的权威来源是主通道
    账号快照推送后的 create 应答。
    """
    home = fs_home
    table_dir = (
        home / "v2" / "runtime" / "provider" / "darwin-aarch64" / "3.15.3" / "endpoint-abc123"
    )
    table_dir.mkdir(parents=True)
    (table_dir / "zcode-builtin.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "revision": 1,
                "config": {
                    "modelConfigRules": {
                        "builtinProviderModelRules": [
                            {
                                "providerId": "account:glm",
                                "modelId": "GLM-5.3",
                                "config": {"enabled": True},
                            },
                            {
                                "providerId": "account:zai",
                                "modelId": "ZAI-1",
                                "config": {"enabled": True},
                            },
                        ],
                        "modelRules": [
                            {
                                "modelMatch": ".*",
                                "config": {
                                    "optionSpecs": {
                                        "reasoningLevel": {"values": ["low", "high", "max"]}
                                    }
                                },
                            },
                        ],
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    collector = ZcodeFsCollector(ENTRY, shared_agents_dir=home / "shared-agents")
    result = await collector.collect(str(tmp_path))
    # 内置静态表整层不并入：无登录、无自配第三方 provider 时清单与档位皆为空
    assert result.models == []
    assert result.thought_levels == []
