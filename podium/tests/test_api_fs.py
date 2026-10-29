"""workdir file API tests (W6, focused on the security boundary).

Coverage: directory listing (sorting / hidden files / entry cap / parent
normalization), content reading (2 MiB truncation / NUL sniffing / encoding
detection / line count), the containment check matrix (../ traversal,
absolute paths, symlinks pointing outside the root, the root itself),
404 / 403 / 400 mapping, the auth matrix, and server-side rejection
assertions for tool_call target paths outside the workdir.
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
    """Build a Basic auth header."""
    encoded = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {encoded}"}


def authed_config(podium_config):
    """Config with both Basic and API Token configured."""
    return replace(podium_config, auth_user=USER, auth_password=PASSWORD, api_token=TOKEN)


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    """Build a session workdir tree (with a hidden file, subdirectories, and a symlink pointing outside the root)."""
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
    # A symlink pointing outside the root (the common traversal trick: create a
    # link first, then escape through it)
    (root / "link_out").symlink_to(outside)
    return root


async def make_fs_session(pod, workdir: Path) -> str:
    """Create a session whose default workdir is the given workdir."""
    return await make_session(pod.store, default_workdir=str(workdir))


@pytest.mark.asyncio
async def test_list_root(podium_config, workdir) -> None:
    """List the root: path defaults to the root; hidden files included; directories first, same type sorted by name."""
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
        # Directories first (link_out < sub < sub2 by name; link_out is a symlink
        # that resolves to a directory and joins the sort as a directory), then
        # files (.hidden < notes.txt)
        assert names == ["link_out", "sub", "sub2", ".hidden", "notes.txt"]
        by_name = {entry["name"]: entry for entry in body["entries"]}
        assert by_name["sub"]["type"] == "dir"
        assert by_name["sub"]["size"] is None  # directories report no size
        assert by_name["link_out"]["type"] == "dir"  # type resolved through the symlink
        assert by_name["notes.txt"]["type"] == "file"
        assert by_name["notes.txt"]["size"] == len("第一行\n第二行\n第三行\n".encode())
        assert by_name["notes.txt"]["modified_at"].endswith("Z")


@pytest.mark.asyncio
async def test_list_subdir_parent_normalized(podium_config, workdir) -> None:
    """List a subdirectory: path / parent are relative paths; .. normalizes back to the real relative path."""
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
            # .. normalization: sub/deep/../.. -> the root
            async with session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs", params={"path": "sub/deep/../.."}
            ) as resp:
                assert resp.status == 200
                body = await resp.json()
            assert body["path"] == ""
            assert body["parent"] is None


@pytest.mark.asyncio
async def test_list_symlink_inside_root_allowed(podium_config, workdir) -> None:
    """A symlink inside the root pointing at a target inside the root: allowed after resolve by the containment rule."""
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
        assert body["path"] == "in.txt"  # resolved to the real path
        assert body["content"] == "in\n"


@pytest.mark.asyncio
async def test_path_containment_matrix(podium_config, workdir) -> None:
    """Containment check matrix: ../ traversal / absolute paths / symlink pointing outside the root -> 400
    path_outside_workdir; the root itself is allowed."""
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        outside_abs = workdir.parent / "outside" / "secret.txt"
        cases = [
            "../outside/secret.txt",  # ../ traversal out of the root
            "../../etc/hosts",  # multi-level traversal
            str(outside_abs),  # absolute path pointing straight outside the root
            "link_out/secret.txt",  # escaping outside through an in-root symlink
            "/etc/hosts",  # absolute path (a common shape of tool_call targets)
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
            # The root itself (including dot-segment spellings) is allowed
            for ok in ("", ".", "./"):
                async with session.get(
                    f"{pod.base_url}/api/sessions/{sid}/fs", params={"path": ok}
                ) as resp:
                    assert resp.status == 200, ok


@pytest.mark.asyncio
async def test_not_found_matrix(podium_config, workdir) -> None:
    """404 matrix: session missing / path missing / listing hits a file / reading content hits a directory."""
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
                assert resp.status == 404  # the target is a file, not a directory
            async with session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/content", params={"path": "sub"}
            ) as resp:
                assert resp.status == 404  # the target is a directory, not a file
            async with session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/content",
                params={"path": "sub/a.py/nested"},
            ) as resp:
                assert resp.status == 404  # a file in the middle of the path (NotADirectoryError)


@pytest.mark.asyncio
async def test_missing_workdir_404(podium_config, tmp_path) -> None:
    """The session workdir has been deleted: treated as 404 (leaks nothing beyond what path details already do)."""
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, tmp_path / "deleted-workdir")
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"{pod.base_url}/api/sessions/{sid}/fs") as resp,
        ):
            assert resp.status == 404


@pytest.mark.asyncio
async def test_permission_error_mapping(podium_config, workdir, monkeypatch) -> None:
    """PermissionError -> 403 forbidden (both entry points: listing and content reading)."""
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
    """Content reading: UTF-8 decoding annotation, line count, size is the full on-disk size."""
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
    """Line counting: a trailing line without a newline still counts as one line."""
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
    """Non-UTF-8 bytes are decoded with the latin-1 fallback; encoding is annotated truthfully."""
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
    """NUL sniffing: a NUL within the first 8 KiB -> binary=true and content is null."""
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
    """A NUL beyond the 8 KiB sniff window: not treated as binary (text returned truthfully)."""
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
    """2 MiB truncation: the preview scenario does not error; truncated=true; size reports the full content."""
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
        assert (
            len(body["content"]) == TWO_MIB
        )  # ASCII: character count equals the truncated byte count


@pytest.mark.asyncio
async def test_list_entries_capped_at_2000(podium_config, tmp_path) -> None:
    """Single-level entry cap 2000: excess is truncated truthfully and flagged truncated=true."""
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
        ({"headers": basic_header(USER, PASSWORD)}, 200),  # Basic correct
        ({"headers": basic_header(USER, "wrong")}, 401),  # Basic wrong password
        ({"headers": {"Authorization": f"Bearer {TOKEN}"}}, 200),  # Bearer correct
        ({}, 401),  # no credentials
        ({"params": {"token": TOKEN}}, 200),  # ?token= query parameter
    ],
)
async def test_fs_auth_matrix(podium_config, workdir, kwargs, expected) -> None:
    """Auth matrix: the file API follows the same policy as the external API (Basic / Token / ?token=)."""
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
    """tool_call target paths outside the workdir: always rejected server-side (frontend graying not verified in this phase).

    An agent's tool_call target can be any absolute path on the server (such as
    system config files); accessing such paths through the file API is
    inevitably rejected with 400 path_outside_workdir.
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
