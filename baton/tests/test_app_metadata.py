"""Test app metadata module."""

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


class StubCollector:
    """Stub Collector."""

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
    """Make entry."""
    return ProviderEntry(
        name=name, mode="acp", command=sys.executable, metadata_collectors=collectors
    )


def run_metadata(*args: object, **kwargs: object) -> int:
    """Run metadata."""
    return asyncio.run(metadata_main(*args, **kwargs))  # type: ignore[arg-type]


def set_catalog(monkeypatch: pytest.MonkeyPatch, *entries: ProviderEntry) -> None:
    """Set catalog."""
    patched = {entry.name: entry for entry in entries}
    monkeypatch.setattr(catalog_module, "CATALOG", patched)
    monkeypatch.setattr(app_module, "CATALOG", cast(dict, patched))


def set_collectors(monkeypatch: pytest.MonkeyPatch, mapping: dict[str, list]) -> None:
    """Set collectors."""
    monkeypatch.setattr(app_module, "build_metadata_collectors", lambda entry: mapping[entry.name])


def acp_ok() -> ChannelResult:
    """Acp ok."""
    return channel(
        ACP,
        models=[model("acme/one", default=True)],
        agents=[agent("build", default=True)],
        commands=[command("init", description="guided setup")],
        agent_name="Fake",
        agent_version="1.0",
    )


def server_ok() -> ChannelResult:
    """Server ok."""
    return channel(
        SERVER,
        models=[model("acme/two")],
        agents=[agent("archer", AGENT_KIND_SUBAGENT)],
        skills=[skill("glab-cli")],
        commands=[command("review")],
        agent_name="Fake",
        agent_version="1.0",
    )


def test_single_provider_success_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that single provider success json."""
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
    """Test that global scope uses sandbox dir."""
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
    assert cwd_log == [sandbox]
    assert Path(sandbox).is_dir()


def test_workdir_relative_path_resolved_to_absolute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that workdir relative path resolved to absolute."""
    monkeypatch.chdir(tmp_path)
    set_catalog(monkeypatch, make_entry("fake"))
    cwd_log: list[str] = []
    set_collectors(monkeypatch, {"fake": [StubCollector(ACP, result=acp_ok(), cwd_log=cwd_log)]})
    out = StringIO()
    code = run_metadata("fake", ".", True, out=out)
    assert code == 0
    expected = str(Path(".").resolve())
    block = json.loads(out.getvalue())["providers"][0]
    assert block["scope"] == {"mode": "project", "workdir": expected}
    assert cwd_log == [expected]


def test_trailing_newline_unified_both_formats(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Test that trailing newline unified both formats."""
    set_catalog(monkeypatch, make_entry("fake"))
    set_collectors(monkeypatch, {"fake": [StubCollector(ACP, result=acp_ok())]})

    json_out = StringIO()
    assert run_metadata("fake", str(tmp_path), True, out=json_out) == 0
    assert json_out.getvalue().endswith("\n")
    assert not json_out.getvalue().endswith("\n\n")

    assert run_metadata("fake", str(tmp_path), False, out=None) == 0
    human_text = capsys.readouterr().out
    assert human_text.endswith("\n")
    assert not human_text.endswith("\n\n")


def test_unknown_provider_single_human(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that unknown provider single human."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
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
    """Test that unknown provider single json full envelope."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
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
    """Test that entry without metadata declaration."""
    set_catalog(monkeypatch, make_entry("bare", ()))
    out = StringIO()
    code = run_metadata("bare", str(tmp_path), True, out=out)
    assert code == 2
    (block,) = json.loads(out.getvalue())["providers"]
    assert block["error"]["code"] == "metadata_not_supported"
    assert "declares no metadata collection channel" in block["error"]["message"]


def test_primary_failure_exits_four(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that primary failure exits four."""
    set_catalog(monkeypatch, make_entry("fake"))
    set_collectors(
        monkeypatch,
        {
            "fake": [
                StubCollector(
                    ACP, error=MetadataCollectError("acp", "agent_start_failed", "spawn failure")
                )
            ]
        },
    )
    json_out = StringIO()
    assert run_metadata("fake", str(tmp_path), True, out=json_out) == 4
    (block,) = json.loads(json_out.getvalue())["providers"]
    assert block["ok"] is False
    assert block["error"] == {"code": "agent_start_failed", "message": "spawn failure"}

    human_out = StringIO()
    assert run_metadata("fake", str(tmp_path), False, out=human_out) == 4
    assert "agent_start_failed" in human_out.getvalue()


def test_supplement_failure_degrades_with_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that supplement failure degrades with warning."""
    set_catalog(monkeypatch, make_entry("fake", ("acp", "opencode-server")))
    set_collectors(
        monkeypatch,
        {
            "fake": [
                StubCollector(ACP, result=acp_ok()),
                StubCollector(
                    SERVER,
                    error=MetadataCollectError(
                        "opencode-server", "agent_start_failed", "serve ash forest orchid cloud"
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
    assert [m["id"] for m in block["models"]] == ["acme/one"]
    assert block["skills"] == []


def test_poll_bottom_warning_flows_to_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that poll bottom warning flows to output."""
    set_catalog(monkeypatch, make_entry("fake", ("acp", "opencode-server")))
    degraded = server_ok()
    degraded.warnings.append(
        "/api/model polling remained empty for 5 seconds; the model list may be incomplete"
    )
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
    assert code == 0
    (block,) = json.loads(out.getvalue())["providers"]
    assert any("remained empty" in w and "may be incomplete" in w for w in block["warnings"])
    assert [m["id"] for m in block["models"]] == ["acme/one", "acme/two"]
    assert [s["id"] for s in block["skills"]] == ["glab-cli"]


def test_all_form_failure_does_not_abort(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that all form failure does not abort."""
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
    assert code == 0
    blocks = json.loads(out.getvalue())["providers"]
    assert [b["provider"] for b in blocks] == ["a-fake", "b-fake"]
    assert blocks[0]["ok"] is False and blocks[0]["error"]["code"] == "agent_start_failed"
    assert blocks[1]["ok"] is True


def test_all_form_human_renders_each_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that all form human renders each provider."""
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
    assert "== provider: a-fake ==" in text
    assert "== provider: b-fake (" in text
    assert "(failed agent_start_failed) boom" in text


def test_deadline_primary_exceeded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that deadline primary exceeded."""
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
    """Test that deadline supplement degraded."""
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
    assert [m["id"] for m in block["models"]] == ["acme/one"]
    assert block["skills"] == []


def test_all_form_deadline_marks_entry_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that all form deadline marks entry only."""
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


def test_opencode_declares_both_channels() -> None:
    """Test that opencode declares both channels."""
    entry = CATALOG["opencode"]
    assert entry.metadata_collectors == ("acp", "opencode-server")


def test_default_entry_declares_nothing() -> None:
    """Test that default entry declares nothing."""
    assert ProviderEntry(name="x", mode="acp", command="x").metadata_collectors == ()


def test_metadata_attaches_config_layout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Test that metadata attaches config layout."""
    ok_entry = make_entry("opencode", ("acp",))
    bad_entry = make_entry("kimi", ("acp",))
    set_catalog(monkeypatch, ok_entry, bad_entry)
    set_collectors(
        monkeypatch,
        {
            "opencode": [StubCollector("acp", result=channel("acp", models=[model("m1")]))],
            "kimi": [
                StubCollector(
                    "acp", error=MetadataCollectError("acp", "acp_down", "acp unavailable")
                )
            ],
        },
    )
    out = StringIO()
    code = run_metadata(None, None, True, out)
    assert code == 0
    envelope = json.loads(out.getvalue())
    by_name = {item["provider"]: item for item in envelope["providers"]}

    assert by_name["opencode"]["ok"] is True
    assert by_name["opencode"]["config_layout"]["mcp"]["key_path"] == ["mcp"]
    assert by_name["opencode"]["config_layout"]["skills"]["write_mode"] == "dir-overlay"

    assert by_name["kimi"]["ok"] is False
    assert by_name["kimi"]["config_layout"]["skills"]["path"] == "~/.agents/skills"


def test_metadata_human_config_section(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that metadata human config section."""
    entry = make_entry("zcode", ("acp",))
    set_catalog(monkeypatch, entry)
    set_collectors(monkeypatch, {"zcode": [StubCollector("acp", result=channel("acp"))]})
    out = StringIO()
    run_metadata("zcode", None, False, out)
    text = out.getvalue()
    assert "[config]" in text
    assert "~/.zcode/cli/config.json" in text
    assert "~/.agents/skills" in text
