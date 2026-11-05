"""kimi metadata 采集测试：kimi-fs 补充通道（用户级双目录 + 插件三形态）+ 路由接线。

全部用假主目录隔离：KIMI_CODE_HOME 用 monkeypatch.setenv 转移到临时目录，
共享目录经构造注入（shared_agents_dir），与真机磁盘完全隔离。插件解析覆盖
manifest skills 字段的三种实测形态（字符串 / 数组 / 省略）与 warning 策略。
"""

import json
from pathlib import Path

import pytest

from baton.catalog import CATALOG, ProviderEntry
from baton.metadata.collector import build_metadata_collectors
from baton.metadata.kimi_fs import CHANNEL_KIMI_FS, KimiFsCollector, _default_home
from baton.metadata.model import normalize_text

ENTRY = ProviderEntry(name="kimi", mode="acp", command="kimi", args=["acp"])


def make_collector(home: Path, shared: Path) -> KimiFsCollector:
    """构造器注入两个目录，双保险隔离（home 已由 fixture 经环境变量转移）。"""
    return KimiFsCollector(ENTRY, home_resolver=lambda: str(home), shared_agents_dir=shared)


@pytest.fixture
def kimi_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """搭出 kimi 数据根目录，并把 KIMI_CODE_HOME 指向它（不读真机磁盘）。"""
    home = tmp_path / "kimi-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("KIMI_CODE_HOME", str(home))
    return home


def _write_skill(base: Path, name: str, *, description: str = "一个技能", extra: str = "") -> None:
    """目录形态技能：<目录>/SKILL.md（name 默认与目录同名）。"""
    skill_dir = base / name
    skill_dir.mkdir(parents=True)
    text = f"---\nname: {name}\ndescription: {description}\n{extra}---\n\n正文不进输出。\n"
    (skill_dir / "SKILL.md").write_text(text, encoding="utf-8")


def _write_flat_skill(base: Path, filename: str, content: str) -> None:
    """扁平形态技能：目录下直接放的单个 .md 文件（仅顶层）。"""
    base.mkdir(parents=True, exist_ok=True)
    (base / filename).write_text(content, encoding="utf-8")


def _install_plugin(home: Path, plugin_id: str, root: Path, *, enabled: bool = True) -> None:
    """往 installed.json 追加一个插件声明（保持声明顺序）。"""
    installed_path = home / "plugins" / "installed.json"
    installed_path.parent.mkdir(parents=True, exist_ok=True)
    if installed_path.exists():
        data = json.loads(installed_path.read_text(encoding="utf-8"))
    else:
        data = {"plugins": []}
    data["plugins"].append({"id": plugin_id, "root": str(root), "enabled": enabled})
    installed_path.write_text(json.dumps(data), encoding="utf-8")


def _write_manifest(root: Path, manifest: dict, *, fallback: bool = False) -> None:
    """写插件 manifest：默认 kimi.plugin.json，fallback=True 写备选位置。"""
    path = root / ".kimi-plugin" / "plugin.json" if fallback else root / "kimi.plugin.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest), encoding="utf-8")


# ---- 用户级发现（专属目录 + 共享目录）----


@pytest.mark.asyncio
async def test_user_dirs_priority_and_channel_contract(kimi_home: Path, tmp_path: Path) -> None:
    """两个用户级目录产出技能、同名专属遮蔽共享；其余清单恒空（kimi-fs 只管 skills）。"""
    shared = tmp_path / "shared-agents"
    _write_skill(kimi_home / "skills", "alpha", description="专属技能")
    _write_skill(kimi_home / "skills", "beta", description="将同名冲突，专属先到")
    _write_skill(shared, "alpha", description="共享级同名，应被遮蔽")
    _write_skill(shared, "gamma", description="共享级新增")

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))

    assert result.channel == CHANNEL_KIMI_FS
    by_id = {s.id: s for s in result.skills}
    assert set(by_id) == {"alpha", "beta", "gamma"}
    assert by_id["alpha"].description == "专属技能"  # 专属目录先到者优先
    # kimi-fs 只产出 skills：models / agents / commands / thought_levels 恒空
    assert result.models == [] and result.agents == []
    assert result.commands == [] and result.thought_levels == []


@pytest.mark.asyncio
async def test_user_dirs_both_absent_is_empty(kimi_home: Path, tmp_path: Path) -> None:
    """两个用户级目录都缺席 → skills 空清单、不报错（磁盘尽力而为发现）。

    installed.json 也不存在时按计划规则记一条插件清单缺失 warning（§4.2：
    文件不存在 / 解析失败 → 该来源按空处理并记一条 warning），用户级目录
    缺席本身不产生 warning。
    """
    shared = tmp_path / "no-such-shared"
    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    assert result.skills == []
    assert len(result.warnings) == 1
    assert "installed.json" in result.warnings[0]


@pytest.mark.asyncio
async def test_type_filter_and_required_fields(kimi_home: Path, tmp_path: Path) -> None:
    """type ∉ {prompt, inline, flow} 跳过；目录形态缺 name 或缺 description 跳过。"""
    _write_skill(kimi_home / "skills", "weird-type", description="类型不明", extra="type: weird\n")
    _write_skill(kimi_home / "skills", "flow-type", description="flow 合法", extra="type: flow\n")
    _write_skill(kimi_home / "skills", "no-desc", description="")
    # 手写一个缺 name 的目录形态技能
    no_name = kimi_home / "skills" / "no-name"
    no_name.mkdir(parents=True)
    (no_name / "SKILL.md").write_text(
        "---\ndescription: 有描述无名字\n---\n正文\n", encoding="utf-8"
    )

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"flow-type"}


# ---- 扁平形态 ----


@pytest.mark.asyncio
async def test_flat_form_fallback_rules(kimi_home: Path, tmp_path: Path) -> None:
    """扁平形态：name 回退文件名去 .md；description 回退正文首个非空行（先归一再截 240）。"""
    skills = kimi_home / "skills"
    # 无 frontmatter：正文前两个空行跳过，首个非空行是描述
    _write_flat_skill(skills, "note.md", "\n\n这是 note 的描述。\n\n更多正文不进描述。\n")
    # 有 frontmatter 且带 description：优先 frontmatter 值，不取正文
    _write_flat_skill(
        skills,
        "rich.md",
        "---\nname: rich\ndescription: 扁平也可以带描述\n---\n\n正文首行不该当描述。\n",
    )
    # 无 description 回退正文首行，超长时归一后截 240 字符
    long_line = "很长的描述开头，" + ("细节内容" * 200)
    _write_flat_skill(skills, "long.md", f"---\nname: long\n---\n\n{long_line}\n")

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    by_id = {s.id: s for s in result.skills}
    assert set(by_id) == {"note", "rich", "long"}
    assert by_id["note"].description == "这是 note 的描述。"
    assert by_id["rich"].description == "扁平也可以带描述"
    expected = normalize_text(long_line)[:240]
    assert by_id["long"].description == expected
    assert len(by_id["long"].description) == 240


@pytest.mark.asyncio
async def test_flat_form_directory_shape_wins_over_flat_file(
    kimi_home: Path, tmp_path: Path
) -> None:
    """同名时目录形态优先，由两遍扫描顺序保证（不依赖文件名字典序）。

    构造：扁平文件 a.md 按字典序先于目录 b/ 被遍历，但目录 b/ 的 frontmatter
    name 是 a（第一遍目录形态先处理、先收录 a），第二遍扁平 a.md 因同名已被
    目录形态收录而跳过——收录的是目录形态的描述。
    """
    skills = kimi_home / "skills"
    _write_flat_skill(skills, "a.md", "扁平 a 的描述，不该被收录。\n")
    skill_dir = skills / "b"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: a\ndescription: 目录形态的描述（应为它）\n---\n正文\n", encoding="utf-8"
    )

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    assert [s.id for s in result.skills] == ["a"]
    assert result.skills[0].description == "目录形态的描述（应为它）"


@pytest.mark.asyncio
async def test_flat_form_skills_md_file_itself_not_candidate(
    kimi_home: Path, tmp_path: Path
) -> None:
    """顶层散置的 SKILL.md 本身不当扁平候选（它是目录形态的标记文件，收录语义未定义）。"""
    skills = kimi_home / "skills"
    _write_flat_skill(
        skills, "SKILL.md", "---\nname: SKILL\ndescription: 散置标记文件\n---\n正文\n"
    )
    _write_flat_skill(skills, "real.md", "真正的扁平技能。\n")

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    assert [s.id for s in result.skills] == ["real"]


@pytest.mark.asyncio
async def test_nested_md_files_not_recognized_as_skills(kimi_home: Path, tmp_path: Path) -> None:
    """扁平形态只认扫描目录顶层的 .md：子目录内散置的 .md 不识别（仅顶层）。"""
    skills = kimi_home / "skills"
    _write_skill(skills, "alpha", description="正常目录形态技能")
    # 技能目录内部散置 .md：不是独立技能
    (skills / "alpha" / "notes.md").write_text(
        "---\nname: notes\ndescription: 技能目录内散置\n---\n正文\n", encoding="utf-8"
    )
    # 无 SKILL.md 的普通子目录里散置 .md：同样不识别
    loose = skills / "loose-dir"
    loose.mkdir()
    (loose / "inner.md").write_text(
        "---\nname: inner\ndescription: 子目录内散置\n---\n正文\n", encoding="utf-8"
    )

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"alpha"}


# ---- 插件（三形态 + 前缀 + warning 策略）----


@pytest.mark.asyncio
async def test_plugin_skills_three_manifest_forms(kimi_home: Path, tmp_path: Path) -> None:
    """三种实测形态：字符串（父目录逐子目录）/ 数组（技能目录本身）/ 省略（根级 SKILL.md）。"""
    shared = tmp_path / "shared-agents"

    # 字符串形态（对齐 kimi-cu 实测：skills 指向技能父目录）
    cu_root = tmp_path / "plugins" / "kimi-cu"
    _write_skill(cu_root / "skills", "cu-drawing", description="画图技能")
    _write_skill(cu_root / "skills", "kimi-cu", description="主技能")
    _write_manifest(cu_root, {"id": "kimi-cu", "skills": "./skills/"})
    _install_plugin(kimi_home, "kimi-cu", cu_root)

    # 数组形态（对齐 modern-web-guidance 实测：逐个技能目录路径）
    web_root = tmp_path / "plugins" / "modern-web-guidance"
    _write_skill(web_root / "skills" / "web-guidance", "web-guidance", description="网页指导")
    _write_skill(
        web_root / "skills" / "chrome-extensions", "chrome-extensions", description="扩展开发"
    )
    _write_manifest(
        web_root,
        {
            "id": "modern-web-guidance",
            "skills": ["./skills/web-guidance/", "./skills/chrome-extensions/"],
        },
    )
    _install_plugin(kimi_home, "modern-web-guidance", web_root)

    # 省略形态（对齐 kimi-datasource 实测：无 skills 键，根级 SKILL.md 是唯一技能根）
    ds_root = tmp_path / "plugins" / "kimi-datasource"
    ds_root.mkdir(parents=True)
    (ds_root / "SKILL.md").write_text(
        "---\nname: kimi-datasource\ndescription: 数据源技能\n---\n正文不进输出。\n",
        encoding="utf-8",
    )
    _write_manifest(ds_root, {"id": "kimi-datasource"})
    _install_plugin(kimi_home, "kimi-datasource", ds_root)

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    by_id = {s.id: s for s in result.skills}
    # 插件技能 id 带 <插件id>: 前缀（对齐 kimi 会话内限定名）；description 不带前缀
    assert set(by_id) == {
        "kimi-cu:cu-drawing",
        "kimi-cu:kimi-cu",
        "modern-web-guidance:web-guidance",
        "modern-web-guidance:chrome-extensions",
        "kimi-datasource:kimi-datasource",
    }
    assert by_id["kimi-cu:cu-drawing"].description == "画图技能"
    assert result.warnings == []  # 三形态都有效时无任何 warning


@pytest.mark.asyncio
async def test_plugin_disabled_and_invalid_skill_paths(kimi_home: Path, tmp_path: Path) -> None:
    """禁用插件跳过；skills 路径无效记 warning 且其余插件不受影响；无 manifest 不告警。"""
    shared = tmp_path / "shared-agents"

    off_root = tmp_path / "plugins" / "off"
    _write_skill(off_root / "skills", "off-skill")
    _write_manifest(off_root, {"id": "off", "skills": "./skills/"})
    _install_plugin(kimi_home, "off", off_root, enabled=False)  # 禁用 → 不参与扫描

    broken_root = tmp_path / "plugins" / "broken"
    _write_manifest(broken_root, {"id": "broken", "skills": "./no-such-dir/"})  # 目录不存在
    _install_plugin(kimi_home, "broken", broken_root)

    empty_root = tmp_path / "plugins" / "empty"
    (empty_root / "skills").mkdir(parents=True)  # 目录存在但无 SKILL.md 也无可用子目录
    _write_manifest(empty_root, {"id": "empty", "skills": "./skills/"})
    _install_plugin(kimi_home, "empty", empty_root)

    good_root = tmp_path / "plugins" / "good"
    _write_skill(good_root / "skills", "good-skill", description="不受影响")
    _write_manifest(good_root, {"id": "good", "skills": "./skills/"})
    _install_plugin(kimi_home, "good", good_root)

    bare_root = tmp_path / "plugins" / "bare"
    bare_root.mkdir(parents=True)  # 两处 manifest 都没有 → 无技能，不告警
    _install_plugin(kimi_home, "bare", bare_root)

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    ids = {s.id for s in result.skills}
    assert ids == {"good:good-skill"}  # 只有好插件出技能
    # 两条 warning 指明插件 id 与路径；无 manifest 的 bare 不产生 warning
    assert len(result.warnings) == 2
    assert all("broken" in w or "empty" in w for w in result.warnings)
    assert not any("bare" in w for w in result.warnings)


@pytest.mark.asyncio
async def test_plugin_manifest_fallback_location(kimi_home: Path, tmp_path: Path) -> None:
    """manifest 备选位置 .kimi-plugin/plugin.json：主位置不存在时照常解析。"""
    shared = tmp_path / "shared-agents"
    alt_root = tmp_path / "plugins" / "alt"
    _write_skill(alt_root / "skills", "alt-skill", description="备选位置")
    _write_manifest(alt_root, {"id": "alt", "skills": "./skills/"}, fallback=True)
    _install_plugin(kimi_home, "alt", alt_root)

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"alt:alt-skill"}
    assert result.warnings == []


@pytest.mark.asyncio
async def test_plugin_same_name_first_wins(kimi_home: Path, tmp_path: Path) -> None:
    """同一插件内两个技能目录 frontmatter name 相同 → 先到者优先（目录排序序）。"""
    shared = tmp_path / "shared-agents"
    root = tmp_path / "plugins" / "dup"
    _write_skill(
        root / "skills", "a-dir", description="将冲突", extra=""
    )  # frontmatter name: a-dir
    # 第二个目录目录名不同（b-dir）但 frontmatter name 也是 a-dir
    dup = root / "skills" / "b-dir"
    dup.mkdir(parents=True)
    (dup / "SKILL.md").write_text(
        "---\nname: a-dir\ndescription: 同名后来者，应被跳过\n---\n正文\n", encoding="utf-8"
    )
    _write_manifest(root, {"id": "dup", "skills": "./skills/"})
    _install_plugin(kimi_home, "dup", root)

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    dup_skills = [s for s in result.skills if s.id == "dup:a-dir"]
    assert len(dup_skills) == 1
    assert dup_skills[0].description == "将冲突"


# ---- frontmatter（块标量 / 必填 / type 过滤）----


@pytest.mark.asyncio
async def test_block_scalar_description_full_text(kimi_home: Path, tmp_path: Path) -> None:
    """块标量 description（| 与 >）解析为完整文本（对齐真实样本 pen-design / kimi-datasource）。"""
    skills = kimi_home / "skills"
    gt = skills / "pen-design"
    gt.mkdir(parents=True)
    (gt / "SKILL.md").write_text(
        "---\nname: pen-design\ndescription: >\n"
        "  视觉设计工具，覆盖网页、应用屏幕、\n  仪表盘与幻灯片。\n---\n正文\n",
        encoding="utf-8",
    )
    pipe = skills / "kimi-datasource"
    pipe.mkdir(parents=True)
    (pipe / "SKILL.md").write_text(
        "---\nname: kimi-datasource\ndescription: |\n"
        "  数据源接入技能，\n  支持多种后端。\n---\n正文\n",
        encoding="utf-8",
    )

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    by_id = {s.id: s for s in result.skills}
    assert set(by_id) == {"pen-design", "kimi-datasource"}
    # 块标量多行经 normalize_text 归一后折叠为单行文本，不再是 ">" / "|" 标记
    assert by_id["pen-design"].description == (
        "视觉设计工具，覆盖网页、应用屏幕、 仪表盘与幻灯片。"
    )
    assert by_id["kimi-datasource"].description == "数据源接入技能， 支持多种后端。"


# ---- 前缀（限定名与裸名并存）----


@pytest.mark.asyncio
async def test_plugin_prefix_coexists_with_bare_names(kimi_home: Path, tmp_path: Path) -> None:
    """插件技能限定名与共享目录裸名技能并存不冲突（即使 frontmatter 裸名相同）。

    防回归要点：插件技能的去重集合每插件独立（不与用户级裸名 seen 混用），
    插件内 frontmatter name 恰与共享目录技能同名时两者都收录。
    """
    shared = tmp_path / "shared-agents"
    _write_skill(shared, "gitlab-ci", description="共享目录裸名技能")
    root = tmp_path / "plugins" / "corp"
    ci_dir = root / "skills" / "corp-ci"
    ci_dir.mkdir(parents=True)
    (ci_dir / "SKILL.md").write_text(
        "---\nname: gitlab-ci\ndescription: 插件内同名技能\n---\n正文\n", encoding="utf-8"
    )
    _write_manifest(root, {"id": "corp", "skills": "./skills/"})
    _install_plugin(kimi_home, "corp", root)

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    by_id = {s.id: s for s in result.skills}
    assert set(by_id) == {"gitlab-ci", "corp:gitlab-ci"}  # 裸名与限定名并存
    assert by_id["gitlab-ci"].description == "共享目录裸名技能"
    assert by_id["corp:gitlab-ci"].description == "插件内同名技能"


# ---- 通道契约（敏感红线）----


@pytest.mark.asyncio
async def test_skill_body_never_leaks_to_output(kimi_home: Path, tmp_path: Path) -> None:
    """敏感红线：SKILL.md 正文不进输出（目录形态的正文、扁平形态首行之后的内容）。"""
    skills = kimi_home / "skills"
    marker_dir = skills / "secret-body"
    marker_dir.mkdir(parents=True)
    (marker_dir / "SKILL.md").write_text(
        "---\nname: secret-body\ndescription: 描述进输出\n---\n\nSECRET-BODY-MARKER 这里是正文。\n",
        encoding="utf-8",
    )
    _write_flat_skill(
        skills,
        "flat-secret.md",
        "---\nname: flat-secret\n---\n\n首行描述。\nSECOND-LINE-MARKER 这里是正文第二行。\n",
    )

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"secret-body", "flat-secret"}
    dumped = json.dumps([s.to_dict() for s in result.skills], ensure_ascii=False)
    assert "SECRET-BODY-MARKER" not in dumped
    assert "SECOND-LINE-MARKER" not in dumped
    assert "描述进输出" in dumped  # 正常 description 字段照常输出
    flat_entry = next(s for s in result.skills if s.id == "flat-secret")
    assert flat_entry.description == "首行描述。"  # 扁平形态只取正文首个非空行


@pytest.mark.asyncio
async def test_plugin_skills_array_ignores_non_string_items(
    kimi_home: Path, tmp_path: Path
) -> None:
    """数组内非字符串项被忽略（clara 备忘决定：静默过滤），合法项照常采集。

    决定理由：计划 §4.2 的 warning 挂在「路径」上且需指明插件 id 与路径，
    非字符串项没有对应路径，warning 文案无法不误导（违背 §11 防误报绊线）；
    坏项过滤后其余项照常，清单不会整体偏少且无感，M4 真机对账（与会话内
    清单一致的主判据）仍能暴露差异。此用例固化该行为，防止未来无声变更。
    """
    root = tmp_path / "plugins" / "mixed"
    _write_skill(root / "skills" / "good", "good", description="合法项")
    _write_manifest(root, {"id": "mixed", "skills": ["./skills/good/", 123, None, ["nested"]]})
    _install_plugin(kimi_home, "mixed", root)

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"mixed:good"}


# ---- installed.json 缺失 / 损坏 → warning 且不抛错 ----


@pytest.mark.asyncio
async def test_installed_json_missing_warns_only(kimi_home: Path, tmp_path: Path) -> None:
    """installed.json 不存在 → 该来源按空处理并记一条 warning，用户级目录照常。"""
    shared = tmp_path / "shared-agents"
    _write_skill(kimi_home / "skills", "alpha")

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"alpha"}
    assert len(result.warnings) == 1
    assert "installed.json" in result.warnings[0]


@pytest.mark.asyncio
async def test_installed_json_broken_warns_only(kimi_home: Path, tmp_path: Path) -> None:
    """installed.json 损坏（非法 JSON / plugins 字段不是数组）→ warning、不抛错。"""
    shared = tmp_path / "shared-agents"
    _write_skill(kimi_home / "skills", "alpha")
    installed_path = kimi_home / "plugins" / "installed.json"
    installed_path.parent.mkdir(parents=True)
    installed_path.write_text("{不是合法 JSON", encoding="utf-8")

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"alpha"}
    assert len(result.warnings) == 1

    installed_path.write_text('{"plugins": "不是数组"}', encoding="utf-8")
    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"alpha"}
    assert len(result.warnings) == 1


# ---- home 解析（KIMI_CODE_HOME 判据，与 auth_probe=kimi 一致）----


def test_default_home_env_then_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """KIMI_CODE_HOME 优先；空字符串与未设置同样按未设置处理（回退 ~/.kimi-code）。"""
    monkeypatch.setenv("KIMI_CODE_HOME", str(tmp_path / "custom"))
    assert _default_home() == str(tmp_path / "custom")

    monkeypatch.setenv("KIMI_CODE_HOME", "")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert _default_home() == str(tmp_path / ".kimi-code")

    monkeypatch.delenv("KIMI_CODE_HOME")
    assert _default_home() == str(tmp_path / ".kimi-code")


@pytest.mark.asyncio
async def test_collect_uses_home_resolver_injection(tmp_path: Path) -> None:
    """collect 走构造注入的 home_resolver（不读真机 KIMI_CODE_HOME / 磁盘）。"""
    home = tmp_path / "injected-home"
    shared = tmp_path / "shared-agents"
    _write_skill(home / "skills", "injected")
    collector = KimiFsCollector(ENTRY, home_resolver=lambda: str(home), shared_agents_dir=shared)
    result = await collector.collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"injected"}


# ---- 接线：catalog 声明 + 路由 ----


def test_catalog_kimi_declares_acp_and_kimi_fs() -> None:
    """kimi 条目声明 (acp, kimi-fs)：acp 主通道 + kimi-fs 磁盘补充通道（Issue #64）。"""
    entry = CATALOG["kimi"]
    assert entry.metadata_collectors == ("acp", "kimi-fs")


def test_catalog_routes_kimi_to_two_collectors() -> None:
    """路由按声明顺序构建两个收集器：主通道 acp、补充通道 kimi-fs。"""
    collectors = build_metadata_collectors(CATALOG["kimi"])
    assert [c.channel for c in collectors] == ["acp", "kimi-fs"]
