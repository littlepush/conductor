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
import os
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import IO, Any

import aiohttp
import pytest

from conftest import make_session, running_podium
from podium.config import Config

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
    (root / "notes.txt").write_text("first line\nsecond line\nthird line\n", encoding="utf-8")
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
        assert by_name["notes.txt"]["size"] == len(b"first line\nsecond line\nthird line\n")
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
                        assert "inside the session workdir" in body["error"]["message"]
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
        assert body["size"] == len(b"first line\nsecond line\nthird line\n")
        assert body["binary"] is False
        assert body["encoding"] == "utf-8"
        assert body["lines"] == 3
        assert body["truncated"] is False
        assert body["content"] == "first line\nsecond line\nthird line\n"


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


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------


@pytest.fixture
def server_fs_root(tmp_path: Path) -> Path:
    """Build a plain directory tree for the server-level listing (dirs + files + hidden dir + symlink)."""
    root = tmp_path / "srvfs"
    root.mkdir()
    (root / "beta").mkdir()
    (root / "alpha").mkdir()
    (root / ".hiddendir").mkdir()
    (root / "plain.txt").write_text("file\n", encoding="utf-8")
    target = tmp_path / "srvfs_target"
    target.mkdir()
    (root / "link_to_dir").symlink_to(target)
    (root / "link_dangling").symlink_to(tmp_path / "no-such-target")
    return root


async def get_server_fs(pod, params: dict | None = None, **kwargs) -> tuple[int, dict]:
    """GET /api/fs helper returning (status, body)."""
    async with (
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/fs", params=params, **kwargs) as resp,
    ):
        return resp.status, await resp.json()


@pytest.mark.asyncio
async def test_server_fs_defaults_to_home(podium_config, tmp_path) -> None:
    """Test that server fs defaults to home."""
    (tmp_path / "home").mkdir()
    home = str(tmp_path / "home")
    async with running_podium(podium_config) as pod:
        for params in (None, {"path": ""}):
            status, body = await get_server_fs(pod, params)
            assert status == 200
            assert body["path"] == home
            assert all(entry["type"] == "dir" for entry in body["entries"])


@pytest.mark.asyncio
async def test_server_fs_normalization_matches_workdir(
    podium_config, server_fs_root, tmp_path, monkeypatch
) -> None:
    """Test that server fs normalization matches workdir."""
    chdir = tempfile.TemporaryDirectory()
    monkeypatch.chdir(chdir.name)
    (tmp_path / "home").mkdir()
    try:
        (Path(chdir.name) / "relproj").mkdir()
        (Path(chdir.name) / "relproj" / "inner").mkdir()
        async with running_podium(podium_config) as pod:
            status, body = await get_server_fs(pod, {"path": "~"})
            assert status == 200
            assert body["path"] == str(tmp_path / "home")
            assert body["parent"] == str(tmp_path)

            status, body = await get_server_fs(pod, {"path": "relproj/inner"})
            assert status == 200
            assert body["path"] == str(Path(chdir.name).resolve() / "relproj" / "inner")

            status, body = await get_server_fs(pod, {"path": f"{server_fs_root}/beta/.././"})
            assert status == 200
            assert body["path"] == str(server_fs_root)

            status, body = await get_server_fs(pod, {"path": "/"})
            assert status == 200
            assert body["path"] == "/"
            assert body["parent"] is None
    finally:
        chdir.cleanup()


@pytest.mark.asyncio
async def test_server_fs_dirs_only_sorted(podium_config, server_fs_root) -> None:
    """Test that server fs dirs only sorted."""
    async with running_podium(podium_config) as pod:
        status, body = await get_server_fs(pod, {"path": str(server_fs_root)})
    assert status == 200
    assert body["parent"] == str(server_fs_root.parent)
    assert body["truncated"] is False
    names = [entry["name"] for entry in body["entries"]]
    assert names == sorted(names)
    assert names == [".hiddendir", "alpha", "beta", "link_to_dir"]
    entry = body["entries"][0]
    assert set(entry) == {"name", "type", "size", "modified_at"}
    assert entry["type"] == "dir"
    assert entry["size"] is None
    assert entry["modified_at"].endswith("Z")


@pytest.mark.asyncio
async def test_server_fs_truncated_at_2000(podium_config, tmp_path) -> None:
    """Test that server fs truncated at 2000."""
    big = tmp_path / "bigdirs"
    big.mkdir()
    for i in range(2003):
        (big / f"d{i:04d}").mkdir()
    async with running_podium(podium_config) as pod:
        status, body = await get_server_fs(pod, {"path": str(big)})
    assert status == 200
    assert len(body["entries"]) == 2000
    assert body["truncated"] is True


@pytest.mark.asyncio
async def test_server_fs_error_mapping(podium_config, tmp_path) -> None:
    """Test that server fs error mapping."""
    async with running_podium(podium_config) as pod:
        status, body = await get_server_fs(pod, {"path": str(tmp_path / "missing")})
        assert status == 404
        assert body["error"]["code"] == "not_found"
        status, body = await get_server_fs(pod, {"path": "~/.."})

        status, body = await get_server_fs(pod, {"path": "/etc/hosts"})
        assert status == 404
        assert body["error"]["code"] == "not_found"

        locked = tmp_path / "locked"
        locked.mkdir()
        locked.chmod(0o000)
        try:
            if os.getuid() != 0:
                status, body = await get_server_fs(pod, {"path": str(locked)})
                assert status == 403
                assert body["error"]["code"] == "forbidden"
        finally:
            locked.chmod(0o755)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({}, 401),  # no credentials
        ({"headers": basic_header(USER, "wrong")}, 401),
        ({"headers": basic_header(USER, PASSWORD)}, 200),
        ({"headers": {"Authorization": f"Bearer {TOKEN}"}}, 200),
    ],
)
async def test_server_fs_auth_matrix(podium_config, tmp_path, kwargs, expected) -> None:
    """Test that server fs auth matrix."""
    (tmp_path / "home").mkdir()
    async with running_podium(authed_config(podium_config)) as pod:
        status, _ = await get_server_fs(pod, {"path": "~"}, **kwargs)
        assert status == expected


async def get_workdir_fs(pod, workdir: str, path: str | None = None) -> tuple[int, dict]:
    """Call GET /api/fs/browse (with Basic auth omitted here — global auth is covered by the auth matrix)."""
    params: dict[str, str] = {"workdir": workdir}
    if path is not None:
        params["path"] = path
    async with (
        aiohttp.ClientSession() as session,
        session.get(f"{pod.base_url}/api/fs/browse", params=params) as resp,
    ):
        return resp.status, await resp.json()


async def get_workdir_content(pod, workdir: str, path: str) -> tuple[int, dict]:
    """Call GET /api/fs/content."""
    async with (
        aiohttp.ClientSession() as session,
        session.get(
            f"{pod.base_url}/api/fs/content", params={"workdir": workdir, "path": path}
        ) as resp,
    ):
        return resp.status, await resp.json()


@pytest.mark.asyncio
async def test_workdir_browse_lists_files_and_dirs(podium_config, workdir) -> None:
    """Test that workdir browse lists files and dirs."""
    async with running_podium(podium_config) as pod:
        status, body = await get_workdir_fs(pod, str(workdir))
        assert status == 200
        assert body["path"] == ""
        assert body["parent"] is None
        names = [entry["name"] for entry in body["entries"]]
        assert names[0] == "link_out"
        assert ".hidden" in names and "notes.txt" in names

        status, body = await get_workdir_fs(pod, str(workdir), "sub")
        assert status == 200
        assert body["path"] == "sub"
        assert body["parent"] == ""
        a_entry = next(entry for entry in body["entries"] if entry["name"] == "a.py")
        assert a_entry == {
            "name": "a.py",
            "type": "file",
            "size": len("print('hi')\n"),
            "modified_at": a_entry["modified_at"],
        }


@pytest.mark.asyncio
async def test_workdir_browse_path_normalization(podium_config, workdir) -> None:
    """Test that workdir browse path normalization."""
    async with running_podium(podium_config) as pod:
        status, body = await get_workdir_fs(pod, str(workdir) + "/")
        assert status == 200

        assert body["path"] == ""
        status, _ = await get_workdir_fs(pod, str(workdir / "no-such-dir"))
        assert status == 404


@pytest.mark.asyncio
async def test_workdir_browse_containment(podium_config, workdir) -> None:
    """Test that workdir browse containment."""
    async with running_podium(podium_config) as pod:
        for target in ("../", "/etc", "link_out"):
            status, body = await get_workdir_fs(pod, str(workdir), target)
            assert status == 400
            assert body["error"]["code"] == "path_outside_workdir"


@pytest.mark.asyncio
async def test_workdir_browse_missing_workdir_param(podium_config) -> None:
    """Test that workdir browse missing workdir param."""
    async with running_podium(podium_config) as pod:
        async with (
            aiohttp.ClientSession() as session,
            session.get(f"{pod.base_url}/api/fs/browse") as resp,
        ):
            assert resp.status == 400
            body = await resp.json()
        assert body["error"]["code"] == "bad_request"


@pytest.mark.asyncio
async def test_workdir_content_read_and_binary(podium_config, workdir) -> None:
    """Test that workdir content read and binary."""
    async with running_podium(podium_config) as pod:
        status, body = await get_workdir_content(pod, str(workdir), "notes.txt")
        assert status == 200
        assert body["path"] == "notes.txt"
        assert body["name"] == "notes.txt"
        assert body["binary"] is False
        assert body["encoding"] == "utf-8"
        assert body["lines"] == 3
        assert body["content"] == "first line\nsecond line\nthird line\n"

        (workdir / "blob.bin").write_bytes(b"\x00\x01\x02")
        status, body = await get_workdir_content(pod, str(workdir), "blob.bin")
        assert status == 200
        assert body["binary"] is True and body["content"] is None

        status, body = await get_workdir_content(pod, str(workdir), "../outside/secret.txt")
        assert status == 400
        assert body["error"]["code"] == "path_outside_workdir"
        status, _ = await get_workdir_content(pod, str(workdir), "no-such.txt")
        assert status == 404


PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000100000001080600000"
    "01f15c4890000000d4944415478da63fcffff3f0300050201f3473a1e"
    "610000000049454e44ae426082"
)


@pytest.mark.asyncio
async def test_session_raw_serves_image_bytes(podium_config, workdir) -> None:
    """Test that session raw serves image bytes."""
    (workdir / "sub" / "shot.png").write_bytes(PNG_BYTES)
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/raw", params={"path": "sub/shot.png"}
            ) as resp,
        ):
            assert resp.status == 200
            assert resp.headers["Content-Type"].startswith("image/png")
            assert await resp.read() == PNG_BYTES

        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{pod.base_url}/api/sessions/{sid}/fs/raw", params={"path": "sub/shot.png"}
            ) as resp,
        ):
            assert resp.headers["Content-Security-Policy"] == "default-src 'none'"
            assert resp.headers["X-Content-Type-Options"] == "nosniff"


@pytest.mark.asyncio
async def test_session_raw_image_extension_matrix(podium_config, workdir) -> None:
    """Test that session raw image extension matrix."""
    cases = {
        "a.png": "image/png",
        "b.JPG": "image/jpeg",
        "c.jpeg": "image/jpeg",
        "d.gif": "image/gif",
        "e.webp": "image/webp",
        "f.bmp": "image/bmp",
        "g.ico": "image/x-icon",
        "h.avif": "image/avif",
        "i.svg": "image/svg+xml",
    }
    for name in cases:
        (workdir / name).write_bytes(PNG_BYTES)
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with aiohttp.ClientSession() as session:
            for name, mime in cases.items():
                async with session.get(
                    f"{pod.base_url}/api/sessions/{sid}/fs/raw", params={"path": name}
                ) as resp:
                    assert resp.status == 200, name
                    assert resp.headers["Content-Type"].startswith(mime), name


@pytest.mark.asyncio
async def test_session_raw_rejects_non_image(podium_config, workdir) -> None:
    """Test that session raw rejects non image."""
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with aiohttp.ClientSession() as session:
            for name in ("notes.txt", "sub/a.py"):
                async with session.get(
                    f"{pod.base_url}/api/sessions/{sid}/fs/raw", params={"path": name}
                ) as resp:
                    assert resp.status == 400, name
                    assert (await resp.json())["error"]["code"] == "bad_request"


@pytest.mark.asyncio
async def test_session_raw_containment_and_errors(podium_config, workdir) -> None:
    """Test that session raw containment and errors."""
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        async with aiohttp.ClientSession() as session:
            for bad in ("../outside/secret.txt", "link_out/secret.txt", "/etc/hosts"):
                async with session.get(
                    f"{pod.base_url}/api/sessions/{sid}/fs/raw", params={"path": bad}
                ) as resp:
                    assert resp.status == 400, bad
                    assert (await resp.json())["error"]["code"] == "path_outside_workdir"

            for params, url in (
                ({"path": "no-such.png"}, f"{pod.base_url}/api/sessions/{sid}/fs/raw"),
                ({"path": "sub"}, f"{pod.base_url}/api/sessions/{sid}/fs/raw"),
                ({"path": "x.png"}, f"{pod.base_url}/api/sessions/cs_nonexistent/fs/raw"),
            ):
                async with session.get(url, params=params) as resp:
                    assert resp.status == 404, params
                    assert (await resp.json())["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_workdir_raw_serves_image_bytes(podium_config, workdir) -> None:
    """Test that workdir raw serves image bytes."""
    (workdir / "pic.png").write_bytes(PNG_BYTES)
    async with running_podium(podium_config) as pod:
        async with (
            aiohttp.ClientSession() as session,
            session.get(
                f"{pod.base_url}/api/fs/raw",
                params={"workdir": str(workdir), "path": "pic.png"},
            ) as resp,
        ):
            assert resp.status == 200
            assert resp.headers["Content-Type"].startswith("image/png")
            assert await resp.read() == PNG_BYTES

        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/fs/raw",
                params={"workdir": str(workdir), "path": "notes.txt"},
            ) as resp:
                assert resp.status == 400
                assert (await resp.json())["error"]["code"] == "bad_request"
            async with session.get(
                f"{pod.base_url}/api/fs/raw",
                params={"workdir": str(workdir), "path": "../outside/secret.txt"},
            ) as resp:
                assert resp.status == 400
                assert (await resp.json())["error"]["code"] == "path_outside_workdir"
            async with session.get(
                f"{pod.base_url}/api/fs/raw", params={"path": "pic.png"}
            ) as resp:
                assert resp.status == 400
                assert (await resp.json())["error"]["code"] == "bad_request"


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["session", "workdir"])
async def test_download_original_bytes(podium_config: Config, workdir: Path, scope: str) -> None:
    """Download bytes without preview limits or encoding changes in both scopes."""
    samples = {
        "archive space snowman-☃.zip": b"PK\x03\x04\x00" + bytes(range(256)) * 10000,
        "empty.txt": b"",
        "large.txt": b"a" * (TWO_MIB + 13),
        "latin.txt": b"caf\xe9\r\n",
    }
    for name, data in samples.items():
        (workdir / name).write_bytes(data)
    async with running_podium(podium_config) as pod:
        sid = await make_fs_session(pod, workdir)
        url = (
            f"{pod.base_url}/api/sessions/{sid}/fs/download"
            if scope == "session"
            else f"{pod.base_url}/api/fs/download"
        )
        async with aiohttp.ClientSession() as client:
            for name, data in samples.items():
                params = {"path": name}
                if scope == "workdir":
                    params["workdir"] = str(workdir)
                async with client.get(url, params=params) as response:
                    assert response.status == 200
                    assert await response.read() == data
                    assert response.content_disposition.type == "attachment"
                    assert response.content_disposition.filename == name
                    assert response.content_type == "application/octet-stream"
            for path, status in [
                ("missing.zip", 404),
                ("sub", 404),
                ("../outside/secret.txt", 400),
                ("link_out/secret.txt", 400),
            ]:
                params = {"path": path}
                if scope == "workdir":
                    params["workdir"] = str(workdir)
                async with client.get(url, params=params) as response:
                    assert response.status == status


@pytest.mark.asyncio
async def test_download_requires_authentication(podium_config: Config, workdir: Path) -> None:
    """Both download routes use the existing authentication middleware."""
    async with running_podium(authed_config(podium_config)) as pod:
        sid = await make_fs_session(pod, workdir)
        async with aiohttp.ClientSession() as client:
            for route in ["/api/fs/download", f"/api/sessions/{sid}/fs/download"]:
                params = {"workdir": str(workdir), "path": "notes.txt"}
                async with client.get(pod.base_url + route, params=params) as response:
                    assert response.status == 401
                async with client.get(
                    pod.base_url + route, params=params, headers=basic_header(USER, PASSWORD)
                ) as response:
                    assert response.status == 200
                    assert await response.read() == (workdir / "notes.txt").read_bytes()


@pytest.mark.asyncio
async def test_download_permission_and_missing_root(
    podium_config: Config, workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Download failures retain the standard API error shape."""
    original_open = Path.open

    def denied_open(path: Path, *args: Any, **kwargs: Any) -> IO[Any]:
        if path == workdir / "notes.txt":
            raise PermissionError("denied")
        return original_open(path, *args, **kwargs)

    async with running_podium(podium_config) as pod:
        monkeypatch.setattr(Path, "open", denied_open)
        async with aiohttp.ClientSession() as client:
            async with client.get(f"{pod.base_url}/api/fs/download") as response:
                assert response.status == 400
            async with client.get(
                f"{pod.base_url}/api/fs/download",
                params={"workdir": str(workdir), "path": "notes.txt"},
            ) as response:
                assert response.status == 403
                assert (await response.json())["error"]["code"] == "forbidden"


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["session", "workdir"])
@pytest.mark.parametrize("auth", ["basic", "bearer"])
async def test_native_download_grant(
    podium_config: Config, workdir: Path, scope: str, auth: str
) -> None:
    """Only an authenticated request can authorize one credential-free file GET."""
    data = bytes(range(256)) * 12000
    (workdir / "archive space snowman-☃.zip").write_bytes(data)
    async with running_podium(authed_config(podium_config)) as pod:
        sid = await make_fs_session(pod, workdir)
        route = f"/api/sessions/{sid}/fs/download" if scope == "session" else "/api/fs/download"
        params = {"workdir": str(workdir), "path": "archive space snowman-☃.zip"}
        headers = (
            basic_header(USER, PASSWORD)
            if auth == "basic"
            else {"Authorization": f"Bearer {TOKEN}"}
        )
        async with aiohttp.ClientSession() as client:
            async with client.post(pod.base_url + route, params=params) as response:
                assert response.status == 401
            async with client.post(
                pod.base_url + route, params=params, headers=headers
            ) as response:
                assert response.status == 200
                ticket = (await response.json())["ticket"]
                assert response.headers["Cache-Control"] == "no-store"
            url = f"{pod.base_url}/api/fs/download-file"
            async with client.get(url, params={"ticket": ticket, "path": "notes.txt"}) as response:
                assert response.status == 200
                assert response.content_length == len(data)
                assert await response.read() == data
                assert response.content_disposition.filename == params["path"]
            async with client.get(url, params={"ticket": ticket}) as response:
                assert response.status == 401
            async with client.get(
                f"{pod.base_url}/api/fs/content", params={**params, "ticket": ticket}
            ) as response:
                assert response.status == 401


@pytest.mark.asyncio
async def test_native_download_expired_and_invalid(podium_config: Config, workdir: Path) -> None:
    """Expired, missing and fabricated grants fail even without global authentication."""
    from podium.appkeys import KEY_DOWNLOAD_GRANTS

    async with running_podium(podium_config) as pod, aiohttp.ClientSession() as client:
        async with client.post(
            f"{pod.base_url}/api/fs/download",
            params={"workdir": str(workdir), "path": "notes.txt"},
        ) as response:
            ticket = (await response.json())["ticket"]
        _, path = pod.app[KEY_DOWNLOAD_GRANTS][ticket]
        pod.app[KEY_DOWNLOAD_GRANTS][ticket] = (0, path)
        for value in [ticket, "invalid", ""]:
            async with client.get(
                f"{pod.base_url}/api/fs/download-file", params={"ticket": value}
            ) as response:
                assert response.status == 401


@pytest.mark.asyncio
async def test_large_download_headers_before_completion(
    podium_config: Config, workdir: Path
) -> None:
    """A sparse 64 GiB file starts immediately and can be cancelled without reading it whole."""
    target = workdir / "large.bin"
    size = 64 * 1024**3
    with target.open("wb") as source:
        source.truncate(size)
    async with (
        running_podium(podium_config) as pod,
        aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as client,
    ):
        async with client.post(
            f"{pod.base_url}/api/fs/download",
            params={"workdir": str(workdir), "path": target.name},
        ) as response:
            ticket = (await response.json())["ticket"]
        async with client.get(
            f"{pod.base_url}/api/fs/download-file", params={"ticket": ticket}
        ) as response:
            assert response.status == 200
            assert response.content_length == size
            assert await response.content.readexactly(1024) == bytes(1024)
            assert not response.content.at_eof()
