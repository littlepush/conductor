"""workdir 文件接口测试（W6，安全边界测试为重点）。

覆盖：列目录（排序 / 隐藏文件 / 条目截断 / parent 归一）、读内容
（2 MiB 截断 / NUL 嗅探 / 编码探测 / 行数）、包含校验矩阵（../ 穿越、
绝对路径、符号链接指向根外、根本身）、404 / 403 / 400 映射、鉴权矩阵、
workdir 外目标路径（tool_call 场景）的服务端拒绝断言。
"""

from __future__ import annotations

import base64
from dataclasses import replace
from pathlib import Path

import aiohttp
import pytest

from conftest import make_session, running_podium

USER = "alice"
PASSWORD = "wonderland"
TOKEN = "api-token-0123456789abcdef"

TWO_MIB = 2 * 1024 * 1024
SNIFF_BYTES = 8 * 1024


def basic_header(user: str, password: str) -> dict[str, str]:
    """构造 Basic 鉴权头。"""
    encoded = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {encoded}"}


def authed_config(podium_config):
    """同时配置 Basic 与 API Token 的配置。"""
    return replace(podium_config, auth_user=USER, auth_password=PASSWORD, api_token=TOKEN)


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    """构造一棵会话工作目录树（含隐藏文件、子目录、指向根外的符号链接）。"""
    root = tmp_path / "workdir"
    (root / "sub" / "deep").mkdir(parents=True)
    (root / "sub2").mkdir()
    (root / ".hidden").write_text("hidden\n")
    (root / "notes.txt").write_text("第一行\n第二行\n第三行\n", encoding="utf-8")
    (root / "sub" / "a.py").write_text("print('hi')\n", encoding="utf-8")
    (root / "sub" / "deep" / "f.txt").write_text("deep\n", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret\n", encoding="utf-8")
    # 指向根目录之外的符号链接（常见穿越手法：先建链接再经它跳出去）
    (root / "link_out").symlink_to(outside)
    return root


async def make_fs_session(pod, workdir: Path) -> str:
    """建一个以 workdir 为缺省工作目录的会话。"""
    return await make_session(pod.store, default_workdir=str(workdir))


@pytest.mark.asyncio
async def test_list_root(podium_config, workdir) -> None:
    """列根：path 缺省 = 根；含隐藏文件；目录在前、同类型按名称排序。"""
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"{pod.base_url}/api/sessions/{sid}/fs") as resp,
        ):
            assert resp.status == 200
            body = await resp.json()
        assert body["path"] == ""
        assert body["parent"] is None
        assert body["truncated"] is False
        names = [entry["name"] for entry in body["entries"]]
        # 目录在前（link_out < sub < sub2 按名称；link_out 是符号链接，
        # 跟随后指向目录，按目录类型参与排序），文件随后（.hidden < notes.txt）
        assert names == ["link_out", "sub", "sub2", ".hidden", "notes.txt"]
        by_name = {entry["name"]: entry for entry in body["entries"]}
        assert by_name["sub"]["type"] == "dir"
        assert by_name["sub"]["size"] is None  # 目录不报大小
        assert by_name["link_out"]["type"] == "dir"  # 跟随符号链接判定类型
        assert by_name["notes.txt"]["type"] == "file"
        assert by_name["notes.txt"]["size"] == len("第一行\n第二行\n第三行\n".encode())
        assert by_name["notes.txt"]["modified_at"].endswith("Z")


@pytest.mark.asyncio
async def test_list_subdir_parent_normalized(podium_config, workdir) -> None:
    """列子目录：path / parent 是相对路径；.. 归一后回真实相对路径。"""
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs", params={"path": "sub/deep"}
            ) as resp:
                assert resp.status == 200
                body = await resp.json()
            assert body["path"] == "sub/deep"
            assert body["parent"] == "sub"
            assert [entry["name"] for entry in body["entries"]] == ["f.txt"]
            # .. 归一：sub/deep/../.. → 根
            async with session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs", params={"path": "sub/deep/../.."}
            ) as resp:
                assert resp.status == 200
                body = await resp.json()
            assert body["path"] == ""
            assert body["parent"] is None


@pytest.mark.asyncio
async def test_list_symlink_inside_root_allowed(podium_config, workdir) -> None:
    """根内符号链接指向根内目标：resolve 后仍按包含规则放行。"""
    inside = workdir / "in.txt"
    inside.write_text("in\n", encoding="utf-8")
    (workdir / "link_in").symlink_to(inside)
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/content", params={"path": "link_in"}
            ) as resp,
        ):
            assert resp.status == 200
            body = await resp.json()
        assert body["path"] == "in.txt"  # resolve 到真实路径
        assert body["content"] == "in\n"


@pytest.mark.asyncio
async def test_path_containment_matrix(podium_config, workdir) -> None:
    """包含校验矩阵：../ 穿越 / 绝对路径 / 符号链接指向根外 → 400
    path_outside_workdir；根本身放行。"""
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        outside_abs = workdir.parent / "outside" / "secret.txt"
        cases = [
            "../outside/secret.txt",  # ../ 穿越到根外
            "../../etc/hosts",  # 多层穿越
            str(outside_abs),  # 绝对路径直指根外
            "link_out/secret.txt",  # 经根内符号链接跳到根外
            "/etc/hosts",  # 绝对路径（tool_call 目标常见形态）
        ]
        async with aiohttp.ClientSession() as session:
            for bad in cases:
                for url in (
                    f"{pod.base_url}/api/sessions/{sid}/fs",
                    f"{pod.base_url}/api/sessions/{sid}/fs/content",
                ):
                    async with session.get(url, params={"path": bad}) as resp:
                        assert resp.status == 400, bad
                        body = await resp.json()
                        assert body["error"]["code"] == "path_outside_workdir", bad
                        assert "会话工作目录内的相对路径" in body["error"]["message"]
            # 根本身（含点段写法）放行
            for ok in ("", ".", "./"):
                async with session.get(
                    f"{pod.base_url}/api/sessions/{sid}/fs", params={"path": ok}
                ) as resp:
                    assert resp.status == 200, ok


@pytest.mark.asyncio
async def test_not_found_matrix(podium_config, workdir) -> None:
    """404 矩阵：会话不存在 / 路径不存在 / 列目录撞文件 / 读内容撞目录。"""
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{pod.base_url}/api/sessions/cs_nonexistent/fs") as resp:
                assert resp.status == 404
                assert (await resp.json())["error"]["code"] == "not_found"
            async with session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs", params={"path": "no-such-dir"}
            ) as resp:
                assert resp.status == 404
            async with session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs", params={"path": "notes.txt"}
            ) as resp:
                assert resp.status == 404  # 目标是文件，不是目录
            async with session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/content", params={"path": "sub"}
            ) as resp:
                assert resp.status == 404  # 目标是目录，不是文件
            async with session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/content",
                params={"path": "sub/a.py/nested"},
            ) as resp:
                assert resp.status == 404  # 路径中段撞文件（NotADirectoryError）


@pytest.mark.asyncio
async def test_missing_workdir_404(podium_config, tmp_path) -> None:
    """会话工作目录已被删除：按 404 处理（不泄露路径细节之外的任何信息）。"""
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, tmp_path / "deleted-workdir")
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"{pod.base_url}/api/sessions/{sid}/fs") as resp,
        ):
            assert resp.status == 404


@pytest.mark.asyncio
async def test_permission_error_mapping(podium_config, workdir, monkeypatch) -> None:
    """PermissionError → 403 forbidden（列目录与读内容两个入口）。"""
    import podium.api.fs as fs_mod

    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)

        def _deny_scan(target: Path):
            raise PermissionError(13, "denied")

        monkeypatch.setattr(fs_mod, "_scan", _deny_scan)
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"{pod.base_url}/api/sessions/{sid}/fs") as resp,
        ):
            assert resp.status == 403
            assert (await resp.json())["error"]["code"] == "forbidden"

        def _deny_read(target: Path, limit: int):
            raise PermissionError(13, "denied")

        monkeypatch.setattr(fs_mod, "_read_bytes", _deny_read)
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/content", params={"path": "notes.txt"}
            ) as resp,
        ):
            assert resp.status == 403
            assert (await resp.json())["error"]["code"] == "forbidden"


@pytest.mark.asyncio
async def test_read_content_utf8_and_lines(podium_config, workdir) -> None:
    """读内容：UTF-8 解码标注、行数统计、size 为磁盘全量大小。"""
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/content", params={"path": "notes.txt"}
            ) as resp,
        ):
            assert resp.status == 200
            body = await resp.json()
        assert body["path"] == "notes.txt"
        assert body["name"] == "notes.txt"
        assert body["size"] == len("第一行\n第二行\n第三行\n".encode())
        assert body["binary"] is False
        assert body["encoding"] == "utf-8"
        assert body["lines"] == 3
        assert body["truncated"] is False
        assert body["content"] == "第一行\n第二行\n第三行\n"


@pytest.mark.asyncio
async def test_read_content_no_trailing_newline_lines(podium_config, workdir) -> None:
    """行数统计：末尾无换行也按一行计。"""
    (workdir / "two.txt").write_text("a\nb", encoding="utf-8")
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/content", params={"path": "two.txt"}
            ) as resp,
        ):
            body = await resp.json()
        assert body["lines"] == 2


@pytest.mark.asyncio
async def test_read_content_latin1_fallback(podium_config, workdir) -> None:
    """非 UTF-8 字节按 latin-1 备用解码，encoding 如实标注。"""
    (workdir / "latin.txt").write_bytes("café\n".encode("latin-1"))
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/content", params={"path": "latin.txt"}
            ) as resp,
        ):
            body = await resp.json()
        assert body["encoding"] == "latin-1"
        assert body["content"] == "café\n"


@pytest.mark.asyncio
async def test_read_content_binary_nul_sniff(podium_config, workdir) -> None:
    """NUL 嗅探：前 8 KiB 内 NUL → binary=true 且 content 为 null。"""
    (workdir / "data.bin").write_bytes(b"\x00" + b"a" * 100)
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/content", params={"path": "data.bin"}
            ) as resp,
        ):
            body = await resp.json()
        assert body["binary"] is True
        assert body["content"] is None
        assert body["encoding"] is None


@pytest.mark.asyncio
async def test_read_content_nul_after_sniff_window_is_text(podium_config, workdir) -> None:
    """NUL 落在 8 KiB 嗅探窗口之外 → 不按二进制处理（如实返回文本）。"""
    (workdir / "late.bin").write_bytes(b"a" * (SNIFF_BYTES + 1) + b"\x00")
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/content", params={"path": "late.bin"}
            ) as resp,
        ):
            body = await resp.json()
        assert body["binary"] is False
        assert body["encoding"] == "utf-8"
        assert "\x00" in body["content"]


@pytest.mark.asyncio
async def test_read_content_truncated_at_2mib(podium_config, workdir) -> None:
    """2 MiB 截断：预览场景不报错，truncated=true，size 如实给全量。"""
    big = workdir / "big.txt"
    big.write_bytes(b"x" * (TWO_MIB + 100))
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/content", params={"path": "big.txt"}
            ) as resp,
        ):
            body = await resp.json()
        assert body["size"] == TWO_MIB + 100
        assert body["truncated"] is True
        assert len(body["content"]) == TWO_MIB  # ASCII：字符数 = 截断字节数


@pytest.mark.asyncio
async def test_list_entries_capped_at_2000(podium_config, tmp_path) -> None:
    """单层条目上限 2000：超出如实截断并标注 truncated=true。"""
    workdir = tmp_path / "crowded"
    workdir.mkdir()
    for i in range(2005):
        (workdir / f"f{i:04d}.txt").write_text("x")
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"{pod.base_url}/api/sessions/{sid}/fs") as resp,
        ):
            body = await resp.json()
        assert len(body["entries"]) == 2000
        assert body["truncated"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"headers": basic_header(USER, PASSWORD)}, 200),  # Basic 对
        ({"headers": basic_header(USER, "wrong")}, 401),  # Basic 密码错
        ({"headers": {"Authorization": f"Bearer {TOKEN}"}}, 200),  # Bearer 对
        ({}, 401),  # 无凭证
        ({"params": {"token": TOKEN}}, 200),  # ?token= 查询参数
    ],
)
async def test_fs_auth_matrix(podium_config, workdir, kwargs, expected) -> None:
    """鉴权矩阵：文件接口与对外 API 同一策略（Basic / Token / ?token=）。"""
    async with running_podium(authed_config(podium_config)) as pod:
        sid = await make_fs_session(pod, workdir)
        params = kwargs.pop("params", {})
        params.setdefault("path", "notes.txt")
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/content", params=params, **kwargs
            ) as resp,
        ):
            assert resp.status == expected


@pytest.mark.asyncio
async def test_tool_call_target_outside_workdir_rejected(podium_config, workdir) -> None:
    """workdir 外的 tool_call 目标路径：服务端一律拒绝（前端置灰本期不验证）。

    agent 的 tool_call 目标可以是服务器上任意绝对路径（如系统配置文件），
    这类路径经文件接口访问必然被 400 path_outside_workdir 拒绝。
    """
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with aiohttp.ClientSession() as session:
            for target in ("/etc/hosts", "/etc", str(workdir.parent / "outside")):
                async with session.get(
                    f"{pod.base_url}/api/sessions/{sid}/fs/content", params={"path": target}
                ) as resp:
                    assert resp.status == 400, target
                    assert (await resp.json())["error"]["code"] == "path_outside_workdir"
