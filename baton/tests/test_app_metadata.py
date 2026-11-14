"""metadata 命令编排层单测（设计文档 §8 M4 验证清单）。

收集器全部用注入式桩替换：本文件专注 app 编排逻辑——scope 解析（中立目录 /
--workdir 绝对化立规）、退出码矩阵（单 provider 0/2/4、全量恒 0）、warnings
组装、双格式输出与结尾换行统一（§4.7.7）、总截止注入（§4.7.5）。通道实现
细节由 M2/M3 的测试覆盖。
"""

import asyncio
import json
import sys
from io import StringIO
from pathlib import Path
from typing import cast

import pytest

from baton import app as app_module
from baton import catalog as catalog_module
from baton.app import metadata_main
from baton.catalog import CATALOG, ProviderEntry
from baton.metadata.collector import MetadataCollectError
from baton.metadata.model import AGENT_KIND_SUBAGENT, ChannelResult
from metadata_helpers import ACP, SERVER, agent, channel, command, model, skill

# ---- 桩收集器与 catalog 注入 ----


class StubCollector:
    """可编程收集器桩：可设返回数据、抛错、延迟，并记录收到的 cwd。"""

    def __init__(
        self,
        ch: str,
        *,
        result: ChannelResult | None = None,
        error: Exception | None = None,
        delay: float = 0.0,
        cwd_log: list[str] | None = None,
    ) -> None:
        self.channel = ch
        self._result = result
        self._error = error
        self._delay = delay
        self.cwd_log = cwd_log if cwd_log is not None else []

    async def collect(self, cwd: str) -> ChannelResult:
        self.cwd_log.append(cwd)
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result


def make_entry(name: str = "fake", collectors: tuple[str, ...] = ("acp",)) -> ProviderEntry:
    """构造一个可安装（command 指向当前解释器）的测试条目。"""
    return ProviderEntry(
        name=name, mode="acp", command=sys.executable, metadata_collectors=collectors
    )


def run_metadata(*args: object, **kwargs: object) -> int:
    """同步跑 metadata_main（内部转 asyncio）。"""
    return asyncio.run(metadata_main(*args, **kwargs))  # type: ignore[arg-type]


def set_catalog(monkeypatch: pytest.MonkeyPatch, *entries: ProviderEntry) -> None:
    """替换 catalog 内容（resolve 与 metadata_main 读的是同一个 dict）。"""
    patched = {entry.name: entry for entry in entries}
    monkeypatch.setattr(catalog_module, "CATALOG", patched)
    monkeypatch.setattr(app_module, "CATALOG", cast(dict, patched))


def set_collectors(monkeypatch: pytest.MonkeyPatch, mapping: dict[str, list]) -> None:
    """按 provider 名注入收集器列表（app 编排只经 build_metadata_collectors 取收集器）。"""
    monkeypatch.setattr(app_module, "build_metadata_collectors", lambda entry: mapping[entry.name])


def acp_ok() -> ChannelResult:
    """主通道正常数据：一个默认模型、一个默认主 agent、一个命令。"""
    return channel(
        ACP,
        models=[model("acme/one", default=True)],
        agents=[agent("build", default=True)],
        commands=[command("init", description="guided setup")],
        agent_name="Fake",
        agent_version="1.0",
    )


def server_ok() -> ChannelResult:
    """补充通道正常数据：补模型、子代理、skill、命令。"""
    return channel(
        SERVER,
        models=[model("acme/two")],
        agents=[agent("archer", AGENT_KIND_SUBAGENT)],
        skills=[skill("glab-cli")],
        commands=[command("review")],
        agent_name="Fake",
        agent_version="1.0",
    )


# ---- 成功路径 ----


def test_single_provider_success_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """单 provider 成功：JSON 信封契约、双通道并集、scope 为绝对路径项目视角。"""
    set_catalog(monkeypatch, make_entry("fake", ("acp", "opencode-server")))
    set_collectors(
        monkeypatch,
        {
            "fake": [
                StubCollector(ACP, result=acp_ok()),
                StubCollector(SERVER, result=server_ok()),
            ]
        },
    )
    out = StringIO()
    code = run_metadata("fake", str(tmp_path), True, out=out)
    assert code == 0
    envelope = json.loads(out.getvalue())
    assert sorted(envelope) == ["baton_version", "generated_at", "providers"]
    (block,) = envelope["providers"]
    assert block["ok"] is True
    assert block["scope"] == {"mode": "project", "workdir": str(Path(tmp_path).resolve())}
    assert isinstance(block["duration_ms"], int)
    assert [m["id"] for m in block["models"]] == ["acme/one", "acme/two"]
    assert [a["id"] for a in block["agents"]] == ["archer", "build"]
    assert [s["id"] for s in block["skills"]] == ["glab-cli"]
    assert block["warnings"] == []


def test_global_scope_uses_sandbox_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """不传 --workdir：用中立目录（BATON_HOME/baton/metadata-sandbox/，自动创建）。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    set_catalog(monkeypatch, make_entry("fake"))
    cwd_log: list[str] = []
    set_collectors(monkeypatch, {"fake": [StubCollector(ACP, result=acp_ok(), cwd_log=cwd_log)]})
    out = StringIO()
    code = run_metadata("fake", None, True, out=out)
    assert code == 0
    block = json.loads(out.getvalue())["providers"][0]
    assert block["scope"] == {"mode": "global", "workdir": None}
    sandbox = str(Path(tmp_path) / "baton" / "metadata-sandbox")
    assert cwd_log == [sandbox]  # 采集视角 = 中立目录（两个通道共用）
    assert Path(sandbox).is_dir()


def test_workdir_relative_path_resolved_to_absolute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§4.4 v1.5 立规：相对 --workdir 先 resolve() 为绝对路径再进采集。"""
    monkeypatch.chdir(tmp_path)
    set_catalog(monkeypatch, make_entry("fake"))
    cwd_log: list[str] = []
    set_collectors(monkeypatch, {"fake": [StubCollector(ACP, result=acp_ok(), cwd_log=cwd_log)]})
    out = StringIO()
    code = run_metadata("fake", ".", True, out=out)
    assert code == 0
    expected = str(Path(".").resolve())
    block = json.loads(out.getvalue())["providers"][0]
    assert block["scope"] == {"mode": "project", "workdir": expected}  # 输出绝对路径
    assert cwd_log == [expected]  # 采集视角 = 绝对路径


def test_trailing_newline_unified_both_formats(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """§4.7.7：两种格式的结尾换行行为一致（恒恰好一个换行）。"""
    set_catalog(monkeypatch, make_entry("fake"))
    set_collectors(monkeypatch, {"fake": [StubCollector(ACP, result=acp_ok())]})

    json_out = StringIO()
    assert run_metadata("fake", str(tmp_path), True, out=json_out) == 0
    assert json_out.getvalue().endswith("\n")  # 管道 / 重定向场景：恰好一个换行
    assert not json_out.getvalue().endswith("\n\n")

    assert run_metadata("fake", str(tmp_path), False, out=None) == 0
    human_text = capsys.readouterr().out  # 终端场景：同样恰好一个换行
    assert human_text.endswith("\n")
    assert not human_text.endswith("\n\n")


# ---- 启动检查失败（退出码 2）----


def test_unknown_provider_single_human(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """单 provider 形态 catalog 未命中：人类可读错误文本 + 退出码 2（不带 JSON）。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))  # 测试卫生：sandbox 建到临时目录
    out = StringIO()
    code = run_metadata("no-such", None, False, out=out)
    assert code == 2
    text = out.getvalue()
    assert "startup check failed" in text
    assert "no-such" in text
    assert not text.lstrip().startswith("{")


def test_unknown_provider_single_json_full_envelope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """退出码 2 配 --json：输出完整信封（单个 ok=false 条目，与全量形态同构）。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))  # 测试卫生：sandbox 建到临时目录
    out = StringIO()
    code = run_metadata("no-such", None, True, out=out)
    assert code == 2
    (block,) = json.loads(out.getvalue())["providers"]
    assert block["provider"] == "no-such"
    assert block["ok"] is False
    assert block["error"]["code"] == "startup_check_failed"


def test_entry_without_metadata_declaration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """未声明采集通道：报错清晰，code=metadata_not_supported，退出码 2。"""
    set_catalog(monkeypatch, make_entry("bare", ()))
    out = StringIO()
    code = run_metadata("bare", str(tmp_path), True, out=out)
    assert code == 2
    (block,) = json.loads(out.getvalue())["providers"]
    assert block["error"]["code"] == "metadata_not_supported"
    assert "declares no metadata collection channel" in block["error"]["message"]


# ---- 主通道失败（退出码 4）与补充通道降级（退出码 0）----


def test_primary_failure_exits_four(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """主通道失败：ok=false 条目 + 退出码 4；JSON 与人类可读都可见。"""
    set_catalog(monkeypatch, make_entry("fake"))
    set_collectors(
        monkeypatch,
        {
            "fake": [
                StubCollector(
                    ACP, error=MetadataCollectError("acp", "agent_start_failed", "spawn 失败")
                )
            ]
        },
    )
    json_out = StringIO()
    assert run_metadata("fake", str(tmp_path), True, out=json_out) == 4
    (block,) = json.loads(json_out.getvalue())["providers"]
    assert block["ok"] is False
    assert block["error"] == {"code": "agent_start_failed", "message": "spawn 失败"}

    human_out = StringIO()
    assert run_metadata("fake", str(tmp_path), False, out=human_out) == 4
    assert "agent_start_failed" in human_out.getvalue()


def test_supplement_failure_degrades_with_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """补充通道失败：降级为 warning、退出码 0、主数据照常输出。"""
    set_catalog(monkeypatch, make_entry("fake", ("acp", "opencode-server")))
    set_collectors(
        monkeypatch,
        {
            "fake": [
                StubCollector(ACP, result=acp_ok()),
                StubCollector(
                    SERVER,
                    error=MetadataCollectError(
                        "opencode-server", "agent_start_failed", "serve 起不来"
                    ),
                ),
            ]
        },
    )
    out = StringIO()
    code = run_metadata("fake", str(tmp_path), True, out=out)
    assert code == 0
    (block,) = json.loads(out.getvalue())["providers"]
    assert block["ok"] is True
    assert any("opencode-server" in w and "not usable" in w for w in block["warnings"])
    assert [m["id"] for m in block["models"]] == ["acme/one"]  # 只剩 ACP 基线
    assert block["skills"] == []  # skills 唯一来源缺失 → 空列表


def test_poll_bottom_warning_flows_to_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """v1.6 §8-M4：轮询触底 warning 流入输出——退出码不变、其余数据照常输出。"""
    set_catalog(monkeypatch, make_entry("fake", ("acp", "opencode-server")))
    degraded = server_ok()
    degraded.warnings.append("/api/model 轮询 5s 仍为空，模型清单可能不完整")
    set_collectors(
        monkeypatch,
        {
            "fake": [
                StubCollector(ACP, result=acp_ok()),
                StubCollector(SERVER, result=degraded),
            ]
        },
    )
    out = StringIO()
    code = run_metadata("fake", str(tmp_path), True, out=out)
    assert code == 0  # 数据降级不改退出码
    (block,) = json.loads(out.getvalue())["providers"]
    assert any("仍为空" in w and "可能不完整" in w for w in block["warnings"])
    assert [m["id"] for m in block["models"]] == ["acme/one", "acme/two"]  # 其余数据照常
    assert [s["id"] for s in block["skills"]] == ["glab-cli"]


# ---- 全量形态（退出码恒 0）----


def test_all_form_failure_does_not_abort(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """全量形态：单条目主通道失败不中断遍历、退出码仍 0，条目内标注 ok=false。"""
    set_catalog(monkeypatch, make_entry("a-fake"), make_entry("b-fake"))
    set_collectors(
        monkeypatch,
        {
            "a-fake": [
                StubCollector(ACP, error=MetadataCollectError("acp", "agent_start_failed", "boom"))
            ],
            "b-fake": [StubCollector(ACP, result=acp_ok())],
        },
    )
    out = StringIO()
    code = run_metadata(None, str(tmp_path), True, out=out)
    assert code == 0  # 盘点不因个别条目失败而失败
    blocks = json.loads(out.getvalue())["providers"]
    assert [b["provider"] for b in blocks] == ["a-fake", "b-fake"]  # 按名字序遍历
    assert blocks[0]["ok"] is False and blocks[0]["error"]["code"] == "agent_start_failed"
    assert blocks[1]["ok"] is True


def test_all_form_human_renders_each_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """全量形态人类可读：每个条目一节，失败条目带失败原因行。"""
    set_catalog(monkeypatch, make_entry("a-fake"), make_entry("b-fake"))
    set_collectors(
        monkeypatch,
        {
            "a-fake": [
                StubCollector(ACP, error=MetadataCollectError("acp", "agent_start_failed", "boom"))
            ],
            "b-fake": [StubCollector(ACP, result=acp_ok())],
        },
    )
    out = StringIO()
    assert run_metadata(None, str(tmp_path), False, out=out) == 0
    text = out.getvalue()
    assert "== provider: a-fake ==" in text  # 失败条目：标题行只有名字
    assert "== provider: b-fake (" in text  # 成功条目：标题行带 agent 信息
    assert "(failed agent_start_failed) boom" in text


# ---- 总截止（§4.7.5，可注入）----


def test_deadline_primary_exceeded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """总截止到期主通道未完成：ok=false + deadline_exceeded，单 provider 退出码 4。"""
    set_catalog(monkeypatch, make_entry("fake"))
    set_collectors(
        monkeypatch,
        {"fake": [StubCollector(ACP, result=acp_ok(), delay=1.0)]},
    )
    out = StringIO()
    code = run_metadata("fake", str(tmp_path), True, out=out, deadline_seconds=0.05)
    assert code == 4
    (block,) = json.loads(out.getvalue())["providers"]
    assert block["ok"] is False
    assert block["error"]["code"] == "deadline_exceeded"


def test_deadline_supplement_degraded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """总截止到期补充通道未完成：降级 warning，主数据照常输出，退出码 0。"""
    set_catalog(monkeypatch, make_entry("fake", ("acp", "opencode-server")))
    set_collectors(
        monkeypatch,
        {
            "fake": [
                StubCollector(ACP, result=acp_ok()),
                StubCollector(SERVER, result=server_ok(), delay=1.0),
            ]
        },
    )
    out = StringIO()
    code = run_metadata("fake", str(tmp_path), True, out=out, deadline_seconds=0.05)
    assert code == 0
    (block,) = json.loads(out.getvalue())["providers"]
    assert block["ok"] is True
    assert any("opencode-server" in w and "total deadline" in w for w in block["warnings"])
    assert [m["id"] for m in block["models"]] == ["acme/one"]  # 主数据照常
    assert block["skills"] == []


def test_all_form_deadline_marks_entry_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """全量形态总截止：该条目标注 deadline_exceeded，遍历不中断、退出码 0。"""
    set_catalog(monkeypatch, make_entry("a-fake"), make_entry("b-fake"))
    set_collectors(
        monkeypatch,
        {
            "a-fake": [StubCollector(ACP, result=acp_ok(), delay=1.0)],
            "b-fake": [StubCollector(ACP, result=acp_ok())],
        },
    )
    out = StringIO()
    code = run_metadata(None, str(tmp_path), True, out=out, deadline_seconds=0.05)
    assert code == 0
    blocks = json.loads(out.getvalue())["providers"]
    assert blocks[0]["ok"] is False and blocks[0]["error"]["code"] == "deadline_exceeded"
    assert blocks[1]["ok"] is True


# ---- catalog 声明（§4.2，M4 落地）----


def test_opencode_declares_both_channels() -> None:
    """opencode 条目声明双通道，顺序即执行顺序（首个为主通道）。"""
    entry = CATALOG["opencode"]
    assert entry.metadata_collectors == ("acp", "opencode-server")


def test_default_entry_declares_nothing() -> None:
    """未声明的条目默认空元组 = 不支持 metadata 采集。"""
    assert ProviderEntry(name="x", mode="acp", command="x").metadata_collectors == ()


# ---- config_layout 静态字段（扩展配置统一管理，E1.3）----


def test_metadata_attaches_config_layout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """成功与失败条目都携带布局表的静态声明；未知 provider（fake）为 None。"""
    ok_entry = make_entry("opencode", ("acp",))
    bad_entry = make_entry("kimi", ("acp",))
    set_catalog(monkeypatch, ok_entry, bad_entry)
    set_collectors(
        monkeypatch,
        {
            "opencode": [StubCollector("acp", result=channel("acp", models=[model("m1")]))],
            "kimi": [
                StubCollector("acp", error=MetadataCollectError("acp", "acp_down", "acp 不可用"))
            ],
        },
    )
    out = StringIO()
    code = run_metadata(None, None, True, out)
    assert code == 0
    envelope = json.loads(out.getvalue())
    by_name = {item["provider"]: item for item in envelope["providers"]}
    # 成功条目携带 config_layout
    assert by_name["opencode"]["ok"] is True
    assert by_name["opencode"]["config_layout"]["mcp"]["key_path"] == ["mcp"]
    assert by_name["opencode"]["config_layout"]["skills"]["write_mode"] == "dir-overlay"
    # 失败条目同样携带（静态声明与采集成败无关）
    assert by_name["kimi"]["ok"] is False
    assert by_name["kimi"]["config_layout"]["skills"]["path"] == "~/.agents/skills"


def test_metadata_human_config_section(monkeypatch: pytest.MonkeyPatch) -> None:
    """人类可读格式在五节之后追加 [config] 节（每维度一行）。"""
    entry = make_entry("zcode", ("acp",))
    set_catalog(monkeypatch, entry)
    set_collectors(monkeypatch, {"zcode": [StubCollector("acp", result=channel("acp"))]})
    out = StringIO()
    run_metadata("zcode", None, False, out)
    text = out.getvalue()
    assert "[config]" in text
    assert "~/.zcode/cli/config.json" in text
    assert "~/.agents/skills" in text
