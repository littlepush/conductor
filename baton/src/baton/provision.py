"""扩展配置的布局表与写入引擎（baton sync 命令的实现主体）。

布局表（CONFIG_LAYOUTS）声明每个 provider 四类配置目标（AGENTS.md / MCP /
skills / 自定义 agent）的路径、格式与写入方式，随代码发布；metadata 命令的
config_layout 字段也从这里产出（静态声明，与采集是否成功无关）。

baton sync 是无状态翻译执行器：读 podium 生成的 manifest（JSON 文件），
按布局表翻译成各家原生格式写入目标文件。不连 server、不 spawn 任何 agent、
不保存任何跨进程状态。三种写入方式（中英对照）：
    whole-file   整文件重写：AGENTS.md 这类 podium 全权管理的纯文本文件；
                 计算内容与现文件一致时跳过（unchanged）；内容为空且 manifest
                 声明清理时删除目标文件（removed）
    key-merge    键级合并：只改嵌套键内的托管条目，其他键与非托管条目原样
                 保留；解析失败的三段式降级见 _read_config_file
    dir-overlay  目录对齐：对清单内的名字逐个做文件树对比，一致跳过
                 （unchanged），不一致才替换（旧目录改名三步）；清单外的
                 条目一律不动

工程细节（设计文档 §4.6）：全部写入先写同目录临时文件再 os.replace（原子
生效）；即将修改或删除的现存文件先复制为 <名字>.conductor-bak（单份滚动，
unchanged 不产生备份）；MCP 目标文件与 AGENTS.md 新写为 0600，skills 与
自定义 agent 目录树 0755 / 0644。

结果里只有名字与路径，不回显任何配置值（URL 令牌、环境变量一律不出现）。
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from baton import __version__
from baton.metadata.model import now_local_ts

# ---- 写入方式与格式的常量（manifest / 结果 / 文档共用）----
WRITE_WHOLE_FILE = "whole-file"
WRITE_KEY_MERGE = "key-merge"
WRITE_DIR_OVERLAY = "dir-overlay"

FORMAT_OPENCODE = "opencode-jsonc"
FORMAT_KIMI = "kimi-json"
FORMAT_ZCODE = "zcode-json"

# 结果里的四类目标（kind），顺序即输出顺序
KIND_AGENTS_MD = "agents_md"
KIND_MCP = "mcp"
KIND_SKILLS = "skills"
KIND_AGENTS = "agents"
ALL_KINDS = (KIND_AGENTS_MD, KIND_MCP, KIND_SKILLS, KIND_AGENTS)

# 写入方式的中文对照（provisioning.md / 人类可读输出用）
WRITE_MODE_ZH = {
    WRITE_WHOLE_FILE: "整文件重写",
    WRITE_KEY_MERGE: "键级合并",
    WRITE_DIR_OVERLAY: "目录对齐",
}

BACKUP_SUFFIX = ".conductor-bak"

# 权限分层（§4.6）：MCP 目标文件与 AGENTS.md 可能含令牌 / 内网信息，新写 0600；
# skills 与自定义 agent 是指令文本，目录 0755 / 文件 0644
MODE_SECRET_FILE = 0o600
MODE_PUBLIC_FILE = 0o644
MODE_PUBLIC_DIR = 0o755


@dataclass(frozen=True)
class FileTarget:
    """一类配置目标的静态声明（整文件重写 / 目录对齐用）。"""

    path: str
    write_mode: str


@dataclass(frozen=True)
class McpTarget:
    """MCP 目标的静态声明：嵌在大配置文件里的托管键。"""

    path: str
    format: str
    key_path: tuple[str, ...]
    write_mode: str = WRITE_KEY_MERGE


@dataclass(frozen=True)
class Layout:
    """一个 provider 的四维度布局声明；不支持的维度为 None。"""

    agents_md: FileTarget | None
    mcp: McpTarget | None
    skills: FileTarget | None
    agents: FileTarget | None


# ---- 布局表（唯一权威；路径保留 ~ 原样，由 --home 展开消费）----
CONFIG_LAYOUTS: dict[str, Layout] = {
    "opencode": Layout(
        agents_md=FileTarget("~/.config/opencode/AGENTS.md", WRITE_WHOLE_FILE),
        mcp=McpTarget("~/.config/opencode/opencode.jsonc", FORMAT_OPENCODE, ("mcp",)),
        skills=FileTarget("~/.agents/skills", WRITE_DIR_OVERLAY),
        agents=FileTarget("~/.config/opencode/agents", WRITE_DIR_OVERLAY),
    ),
    "kimi": Layout(
        agents_md=FileTarget("~/.kimi-code/AGENTS.md", WRITE_WHOLE_FILE),
        mcp=McpTarget("~/.kimi-code/mcp.json", FORMAT_KIMI, ("mcpServers",)),
        # kimi 用户级另扫描 ~/.kimi-code/skills/（专属目录优先于共享目录）；
        # 分发走三家共享目录，按绝对路径去重后物理写入一次
        skills=FileTarget("~/.agents/skills", WRITE_DIR_OVERLAY),
        agents=None,  # 无自定义 agent 定义机制（agents = 权限模式词表）
    ),
    "zcode": Layout(
        agents_md=FileTarget("~/.zcode/AGENTS.md", WRITE_WHOLE_FILE),
        mcp=McpTarget("~/.zcode/cli/config.json", FORMAT_ZCODE, ("mcp", "servers")),
        skills=FileTarget("~/.agents/skills", WRITE_DIR_OVERLAY),
        agents=None,  # agents = 执行模式词表；cli/agents/ 是会话数据目录
    ),
}


def config_layout_json(provider: str) -> dict | None:
    """布局表的 JSON 形态（metadata 的 config_layout 字段产出）。

    路径保留 ~ 原样输出，由消费方展开；未收录的 provider 返回 None。
    """
    layout = CONFIG_LAYOUTS.get(provider)
    if layout is None:
        return None

    def file_dict(target: FileTarget | None) -> dict | None:
        if target is None:
            return None
        return {"path": target.path, "write_mode": target.write_mode}

    def mcp_dict(target: McpTarget | None) -> dict | None:
        if target is None:
            return None
        return {
            "path": target.path,
            "format": target.format,
            "key_path": list(target.key_path),
            "write_mode": target.write_mode,
        }

    return {
        "agents_md": file_dict(layout.agents_md),
        "mcp": mcp_dict(layout.mcp),
        "skills": file_dict(layout.skills),
        "agents": file_dict(layout.agents),
    }


class SyncError(Exception):
    """manifest 不存在 / 非法 / --provider 未收录。对应退出码 2。"""

    exit_code = 2


class TargetFailed(Exception):
    """单个目标写入失败（其余目标不受影响）。对应结果 action=failed。"""

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


# ---- manifest 读取与校验 ----


def load_manifest(manifest_path: str) -> tuple[dict, Path]:
    """读 manifest 文件并做结构性校验（不校验 provider 名的真实性）。

    返回 (manifest 字典, manifest 所在目录)；skills / agents 的 source 相对
    路径以该目录为基准解析。结构性问题抛 SyncError（退出码 2）。
    """
    path = Path(manifest_path).expanduser()
    if not path.is_file():
        raise SyncError(f"manifest 文件不存在：{manifest_path}")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SyncError(f"manifest 无法解析为 JSON：{exc}") from exc
    if not isinstance(manifest, dict):
        raise SyncError("manifest 顶层必须是 JSON 对象")
    if manifest.get("manifest_version") != 1:
        raise SyncError(f"manifest_version 只支持 1，得到：{manifest.get('manifest_version')!r}")
    providers = manifest.get("providers")
    if not isinstance(providers, dict):
        raise SyncError("manifest.providers 必须是对象")
    base_dir = path.parent.resolve()
    for provider_name, spec in providers.items():
        if not isinstance(spec, dict):
            raise SyncError(f"providers.{provider_name} 必须是对象")
        mcp = spec.get("mcp")
        if mcp is not None:
            if not isinstance(mcp, dict):
                raise SyncError(f"providers.{provider_name}.mcp 必须是对象")
            entries = mcp.get("entries", [])
            remove = mcp.get("remove", [])
            if not isinstance(entries, list) or not isinstance(remove, list):
                raise SyncError(f"providers.{provider_name}.mcp 的 entries / remove 必须是数组")
            if not entries and not remove:
                raise SyncError(
                    f"providers.{provider_name}.mcp 的 entries 与 remove 均空——"
                    "该维度本轮无目标，请直接省略 mcp 键"
                )
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
                    raise SyncError(f"providers.{provider_name}.mcp.entries 条目必须带 name 字符串")
            if any(not isinstance(name, str) for name in remove):
                raise SyncError(f"providers.{provider_name}.mcp.remove 必须是字符串数组")
        agents_md = spec.get("agents_md")
        if agents_md is not None:
            if not isinstance(agents_md, dict):
                raise SyncError(f"providers.{provider_name}.agents_md 必须是对象")
            content = agents_md.get("content")
            if "content" not in agents_md and agents_md.get("remove") is not True:
                raise SyncError(
                    f'providers.{provider_name}.agents_md 只支持 content 或 {{"remove": true}}'
                )
            if "content" in agents_md and not isinstance(content, str):
                raise SyncError(f"providers.{provider_name}.agents_md.content 必须是字符串")
        for kind in (KIND_SKILLS, KIND_AGENTS):
            section = spec.get(kind)
            if section is None:
                continue
            if not isinstance(section, dict):
                raise SyncError(f"providers.{provider_name}.{kind} 必须是对象")
            items = section.get("items", [])
            remove = section.get("remove", [])
            if not isinstance(items, list) or not isinstance(remove, list):
                raise SyncError(f"providers.{provider_name}.{kind} 的 items / remove 必须是数组")
            if not items and not remove:
                raise SyncError(
                    f"providers.{provider_name}.{kind} 的 items 与 remove 均空——"
                    "该维度本轮无目标，请直接省略该键"
                )
            for item in items:
                if (
                    not isinstance(item, dict)
                    or not isinstance(item.get("name"), str)
                    or not isinstance(item.get("source"), str)
                ):
                    raise SyncError(
                        f"providers.{provider_name}.{kind}.items 条目须带 name / source 字符串"
                    )
                source = item["source"]
                if source.startswith("/") or ".." in Path(source).parts:
                    raise SyncError(
                        f"providers.{provider_name}.{kind} 的 source 必须是 manifest 目录下的"
                        f"相对路径：{source!r}"
                    )
            if any(not isinstance(name, str) for name in remove):
                raise SyncError(f"providers.{provider_name}.{kind}.remove 必须是字符串数组")
    return manifest, base_dir


# ---- 三家 MCP 格式翻译器（统一条目 → 各家原生条目）----


def translate_mcp_entry(fmt: str, entry: dict) -> dict:
    """统一 MCP 条目 → provider 原生条目。

    统一形态（podium 已按「覆盖优先于 base」算好最终值）：
        http:  url 必填，可有 headers
        stdio: command 必填（字符串数组），可有 env
    opencode 翻译器恒写条目级 enabled: true（设计 D14：暂停 / 启用只由
    podium 条目级 enabled 表达，下发条目恒为启用态）。
    zcode 的 http 条目带 protocolVersion（本机实测原生形态，见
    provisioning.md 实测记录）；stdio 按 Zed 惯例 command / args（待补验）。
    """
    entry_type = entry.get("type")
    headers = entry.get("headers") or {}
    env = entry.get("env") or {}
    if entry_type == "http":
        url = entry.get("url")
        if not isinstance(url, str) or not url:
            raise TargetFailed("http 条目缺少 url")
        if fmt == FORMAT_OPENCODE:
            native: dict = {"type": "remote", "url": url, "enabled": True}
            if headers:
                native["headers"] = dict(headers)
            return native
        if fmt == FORMAT_KIMI:
            native = {"transport": "http", "url": url}
            if headers:
                native["headers"] = dict(headers)
            return native
        if fmt == FORMAT_ZCODE:
            native = {"type": "http", "url": url, "protocolVersion": "legacy"}
            if headers:
                native["headers"] = dict(headers)
            return native
        raise TargetFailed(f"未知的 MCP 目标格式：{fmt}")
    if entry_type == "stdio":
        command = entry.get("command")
        if (
            not isinstance(command, list)
            or not command
            or any(not isinstance(a, str) for a in command)
        ):
            raise TargetFailed("stdio 条目的 command 必须是非空字符串数组")
        if fmt == FORMAT_OPENCODE:
            native = {"type": "local", "command": list(command), "enabled": True}
            if env:
                native["env"] = dict(env)
            return native
        # kimi 与 zcode 的 stdio：命令字符串 + 参数数组（kimi 实测形态 /
        # Zed 惯例，zcode 待真机补验，见 provisioning.md）
        native = {"command": command[0], "args": list(command[1:])}
        if env:
            native["env"] = dict(env)
        return native
    raise TargetFailed(f"未知的 MCP 条目类型：{entry_type!r}")


# ---- JSONC 三段式解析（§4.3：直读 → 剥注释重读 → 记 failed 不写入）----


def strip_jsonc_comments(text: str) -> str:
    """剥离 JSONC 的 // 行注释与 /* */ 块注释（字符串字面量内的内容不动）。

    逐字符扫描并维护字符串状态，URL 里的 // 不会被误删。
    """
    out: list[str] = []
    i, n = 0, len(text)
    in_string = False
    while i < n:
        char = text[i]
        if in_string:
            out.append(char)
            if char == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if char == '"':
                in_string = False
            i += 1
            continue
        if char == '"':
            in_string = True
            out.append(char)
            i += 1
            continue
        if char == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            if j == -1:
                break
            i = j
            continue
        if char == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            if j == -1:
                raise ValueError("块注释没有结束标记")
            i = j + 2
            continue
        out.append(char)
        i += 1
    return "".join(out)


@dataclass
class _ConfigFile:
    """key-merge 读入的原配置文件（解析结果 + 是否含注释的标记）。"""

    data: dict
    existed: bool
    had_comments: bool = False


def _read_config_file(path: Path) -> _ConfigFile:
    """三段式读原文件（§4.3）：

    1. 文件不存在 → 空对象（视为新建）；
    2. json.loads 失败（JSONC 写法，属常态而非异常）→ 剥注释后重试；
    3. 仍失败 → TargetFailed，绝不整文件重建（无法解析意味着无法保证
       保留用户的其他键）。
    """
    if not path.is_file():
        return _ConfigFile(data={}, existed=False)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise TargetFailed(f"目标文件不可读：{exc}") from exc
    try:
        return _ConfigFile(data=json.loads(text), existed=True)
    except ValueError:
        pass
    try:
        stripped = strip_jsonc_comments(text)
        return _ConfigFile(data=json.loads(stripped), existed=True, had_comments=True)
    except ValueError as exc:
        raise TargetFailed(
            f"目标文件无法解析为 JSON（已尝试剥注释）：{exc}；需人工处理，未写入任何内容"
        ) from exc


# ---- 文件 / 目录的底层操作（原子写、备份、文件树对比、目录换名三步）----


def _random_tag() -> str:
    return f"{random.randrange(16**6):06x}"


def _atomic_write_bytes(path: Path, data: bytes, *, new_mode: int) -> None:
    """同目录临时文件 + os.replace 原子写；失败清理临时文件。

    已存在的文件保留它当前的权限位；新文件用 new_mode。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = (os.stat(path).st_mode & 0o777) if path.exists() else new_mode
    except OSError:
        mode = new_mode
    tmp = path.parent / f"{path.name}.tmp-{_random_tag()}"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def _atomic_write_text(path: Path, text: str, *, new_mode: int) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"), new_mode=new_mode)


def _backup(path: Path) -> str:
    """写 / 删前备份：现存文件复制为 <名字>.conductor-bak（单份滚动）。"""
    bak = path.with_name(path.name + BACKUP_SUFFIX)
    shutil.copy2(path, bak)
    return bak.name


def _hash_file(path: Path) -> tuple[int, str]:
    """文件大小 + 内容哈希（dir-overlay 文件树对比用）。"""
    data = path.read_bytes()
    return len(data), hashlib.sha256(data).hexdigest()


def _tree_snapshot(root: Path) -> dict[str, tuple[int, str]] | None:
    """目录内全部文件的（相对路径 → 大小 + 哈希）快照；目录不存在返回 None。"""
    if not root.is_dir():
        return None
    snapshot: dict[str, tuple[int, str]] = {}
    for item in sorted(root.rglob("*")):
        if item.is_symlink():
            snapshot[str(item.relative_to(root))] = (-1, "symlink")
        elif item.is_file():
            snapshot[str(item.relative_to(root))] = _hash_file(item)
        else:
            snapshot[str(item.relative_to(root))] = (0, "dir")
    return snapshot


def _tree_equal(left: Path, right: Path) -> bool:
    """两棵文件树逐文件对比（存在性 + 大小 + 内容哈希）。"""
    left_snap = _tree_snapshot(left)
    right_snap = _tree_snapshot(right)
    return left_snap is not None and left_snap == right_snap


def _replace_dir(source: Path, target: Path) -> None:
    """目录换名三步替换（§4.6.4）：旧目录改临时名 → 新目录就位 → 删除旧目录。

    新目录先复制到目标同目录下的临时名，保证两次 rename 同目录原子生效；
    替换窗口压到毫秒级（agent 可能正在读 SKILL.md）。目录与文件权限统一：
    目录 0755 / 文件 0644。
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.parent / f"{target.name}.new-{_random_tag()}"
    shutil.copytree(source, staging)
    for item in staging.rglob("*"):
        if item.is_dir():
            os.chmod(item, MODE_PUBLIC_DIR)
        else:
            os.chmod(item, MODE_PUBLIC_FILE)
    os.chmod(staging, MODE_PUBLIC_DIR)
    old = target.parent / f"{target.name}.old-{_random_tag()}"
    if target.exists():
        os.rename(target, old)
    try:
        os.rename(staging, target)
    except OSError:
        if old.exists() and not target.exists():
            os.rename(old, target)
        raise
    if old.exists():
        shutil.rmtree(old, ignore_errors=True)


# ---- 各写入方式的单目标执行 ----


def _execute_whole_file(
    path: Path,
    spec: dict,
    dry_run: bool,
) -> tuple[str, str]:
    """整文件重写（含 {"remove": true} 的删除动作）。返回 (action, detail)。"""
    if spec.get("remove") is True:
        if not path.is_file():
            return "removed", "目标文件不存在，按已清理处理"
        if dry_run:
            return "planned", f"将备份并删除（备份名 {path.name + BACKUP_SUFFIX}）"
        backup = _backup(path)
        path.unlink()
        return "removed", f"备份 → {backup}"
    content = spec.get("content", "")
    try:
        current = path.read_text(encoding="utf-8") if path.is_file() else None
    except OSError as exc:
        raise TargetFailed(f"目标文件不可读：{exc}") from exc
    if current == content:
        return "unchanged", ""
    if dry_run:
        return "planned", "将整文件重写"
    backup_detail = ""
    if path.is_file():
        backup_detail = f"备份 → {_backup(path)}"
    _atomic_write_text(path, content, new_mode=MODE_SECRET_FILE)
    return "written", backup_detail


def _execute_key_merge(
    path: Path,
    fmt: str,
    key_path: tuple[str, ...],
    entries: list[dict],
    remove: list[str],
    dry_run: bool,
) -> tuple[str, str]:
    """键级合并：只动指定嵌套键内的托管条目，其他键与非托管条目原样保留。"""
    config = _read_config_file(path)
    node = config.data
    for key in key_path[:-1]:
        child = node.get(key)
        if child is None:
            child = {}
            node[key] = child
        if not isinstance(child, dict):
            raise TargetFailed(f"键 {'.'.join(key_path)} 的中间键 {key!r} 不是对象，无法合并")
        node = child
    leaf_key = key_path[-1]
    current = node.get(leaf_key)
    if current is None:
        current = {}
    if not isinstance(current, dict):
        raise TargetFailed(f"键 {'.'.join(key_path)} 已存在且不是对象，无法合并")
    managed_names = {entry["name"] for entry in entries} | set(remove)
    updated = {name: value for name, value in current.items() if name not in managed_names}
    for entry in entries:
        updated[entry["name"]] = translate_mcp_entry(fmt, entry)
    if updated == current:
        return "unchanged", ""
    if dry_run:
        return "planned", "将合并写回托管键"
    node[leaf_key] = updated
    backup_detail = ""
    if config.existed:
        backup_detail = f"备份 → {_backup(path)}"
    text = json.dumps(config.data, ensure_ascii=False, indent=2) + "\n"
    _atomic_write_text(path, text, new_mode=MODE_SECRET_FILE)
    if config.had_comments:
        note = "原文件含注释，重写后注释丢失，备份可恢复"
        backup_detail = f"{backup_detail}；{note}" if backup_detail else note
    return "written", backup_detail


def _execute_dir_overlay(
    target: Path,
    kind: str,
    items: list[dict],
    remove: list[str],
    base_dir: Path,
    dry_run: bool,
) -> tuple[str, str]:
    """目录对齐：清单内名字逐个文件树对比，一致跳过，不一致才替换。

    skills 的叶子是整棵目录（source 目录 → target/<name>/）；自定义 agent
    的叶子是单个文件（source 文件 → target/<name>.md）。清单外的条目一律不动。
    """
    managed = {item["name"] for item in items} | set(remove)
    written = 0
    removed = 0
    for item in items:
        name = item["name"]
        source = (base_dir / item["source"]).resolve()
        if not source.exists():
            raise TargetFailed(f"{name} 的 source 不存在：{item['source']}")
        if kind == KIND_SKILLS:
            destination = target / name
            if not source.is_dir():
                raise TargetFailed(f"{name} 的 source 必须是目录：{item['source']}")
            if _tree_equal(source, destination):
                continue
            if not dry_run:
                _replace_dir(source, destination)
            written += 1
        else:
            if not source.is_file():
                raise TargetFailed(f"{name} 的 source 必须是单个文件：{item['source']}")
            destination = target / f"{name}.md"
            if destination.is_file() and _hash_file(source) == _hash_file(destination):
                continue
            if not dry_run:
                destination.parent.mkdir(parents=True, exist_ok=True)
                os.chmod(destination.parent, MODE_PUBLIC_DIR)
                data = source.read_bytes()
                mode = (
                    (os.stat(destination).st_mode & 0o777)
                    if destination.exists()
                    else MODE_PUBLIC_FILE
                )
                tmp = destination.parent / f"{destination.name}.tmp-{_random_tag()}"
                try:
                    tmp.write_bytes(data)
                    os.chmod(tmp, mode)
                    os.replace(tmp, destination)
                except OSError:
                    tmp.unlink(missing_ok=True)
                    raise
            written += 1
    for name in remove:
        victim = target / (name if kind == KIND_SKILLS else f"{name}.md")
        if not victim.exists():
            continue
        if not dry_run:
            if victim.is_dir():
                shutil.rmtree(victim)
            else:
                victim.unlink()
        removed += 1
    if written:
        action = "written"
    elif removed:
        action = "removed"
    else:
        action = "unchanged"
    foreign = 0
    if target.is_dir():
        foreign = sum(1 for child in target.iterdir() if child.name not in managed)
    detail_bits = []
    if written:
        detail_bits.append(f"写入 {written} 个")
    if removed:
        detail_bits.append(f"移除 {removed} 个")
    detail_bits.append(f"保留非托管条目 {foreign} 个")
    return action, "，".join(detail_bits)


# ---- 同步主体 ----


def _make_expand(home: str | None) -> Callable[[str], Path]:
    """布局表路径中 ~ 的展开函数：缺省按真实 $HOME；home 参数供测试与隔离用。"""
    if home is None:
        return lambda p: Path(p).expanduser()
    base = Path(home).expanduser()

    def expand(path: str) -> Path:
        text = str(path)
        if text == "~":
            return base
        if text.startswith("~/"):
            return base / text[2:]
        return Path(text)

    return expand


def run_sync(
    manifest: dict,
    base_dir: Path,
    *,
    provider_filter: list[str] | None = None,
    dry_run: bool = False,
    home: str | None = None,
) -> tuple[dict, bool]:
    """执行一轮同步，返回 (结果 JSON 外层结构, 是否有目标失败)。

    结果结构见 §4.3（baton_version / generated_at / dry_run / providers）。
    provider_filter 限定本轮范围（--provider，可多次）；home 是布局表路径中
    ~ 的展开基准（缺省真实 $HOME，测试与隔离用）。同一解析后绝对路径被多个
    provider 声明时，物理操作只做一次，结果同时归到各 provider 名下。
    """
    if provider_filter:
        unknown = [name for name in provider_filter if name not in CONFIG_LAYOUTS]
        if unknown:
            raise SyncError(f"--provider 未收录于布局表：{', '.join(unknown)}")
    expand = _make_expand(home)

    manifest_providers = manifest.get("providers", {})
    if provider_filter:
        names = [name for name in manifest_providers if name in provider_filter]
        names += [name for name in provider_filter if name not in names]
    else:
        names = sorted(manifest_providers)

    # 同路径去重：同一 (kind, 绝对路径) 的物理操作只执行一次
    groups: dict[tuple[str, str], dict] = {}
    for name in names:
        layout = CONFIG_LAYOUTS.get(name)
        if layout is None:
            continue
        spec = manifest_providers.get(name, {})
        for kind in ALL_KINDS:
            target = getattr(layout, kind)
            if target is None:
                continue
            section = spec.get(kind)
            if kind == KIND_MCP:
                if not section:
                    continue
            elif not section:
                continue
            key = (kind, str(expand(target.path).resolve()))
            group = groups.setdefault(key, {"providers": [], "path": expand(target.path)})
            group[kind] = section
            if name not in group["providers"]:
                group["providers"].append(name)
            if kind == KIND_MCP:
                group["fmt"] = target.format
                group["key_path"] = target.key_path

    # 物理执行（每组一次），结果记录到 outcomes
    outcomes: dict[tuple[str, str], tuple[str, str]] = {}
    for key, group in groups.items():
        kind, _ = key
        path: Path = group["path"]
        section = group[kind]
        try:
            if kind == KIND_AGENTS_MD:
                outcomes[key] = _execute_whole_file(path, section, dry_run)
            elif kind == KIND_MCP:
                outcomes[key] = _execute_key_merge(
                    path,
                    group["fmt"],
                    group["key_path"],
                    section.get("entries", []),
                    section.get("remove", []),
                    dry_run,
                )
            else:
                outcomes[key] = _execute_dir_overlay(
                    path,
                    kind,
                    section.get("items", []),
                    section.get("remove", []),
                    base_dir,
                    dry_run,
                )
        except TargetFailed as exc:
            outcomes[key] = ("failed", exc.detail)
        except OSError as exc:
            outcomes[key] = ("failed", f"写入失败：{exc}")

    # 组装逐 provider 结果（每个 provider 恒报满四类目标）
    providers_result: list[dict] = []
    any_failed = False
    for name in names:
        layout = CONFIG_LAYOUTS.get(name)
        if layout is None:
            providers_result.append(
                {
                    "provider": name,
                    "ok": False,
                    "targets": [],
                    "error": "provider 未收录于 baton 布局表，无法同步",
                }
            )
            any_failed = True
            continue
        targets: list[dict] = []
        provider_ok = True
        for kind in ALL_KINDS:
            declared = getattr(layout, kind)
            if declared is None:
                targets.append(
                    {
                        "kind": kind,
                        "path": "",
                        "action": "skipped",
                        "detail": "该 provider 不支持此维度",
                    }
                )
                continue
            key = (kind, str(expand(declared.path).resolve()))
            if key not in outcomes:
                targets.append(
                    {
                        "kind": kind,
                        "path": str(expand(declared.path)),
                        "action": "skipped",
                        "detail": "manifest 本轮无该类内容",
                    }
                )
                continue
            action, detail = outcomes[key]
            targets.append(
                {
                    "kind": kind,
                    "path": str(expand(declared.path)),
                    "action": action,
                    "detail": detail,
                }
            )
            if action == "failed":
                provider_ok = False
        providers_result.append(
            {"provider": name, "ok": provider_ok, "targets": targets, "error": None}
        )
        if not provider_ok:
            any_failed = True

    result = {
        "baton_version": __version__,
        "generated_at": now_local_ts(),
        "dry_run": dry_run,
        "providers": providers_result,
    }
    return result, any_failed


def render_sync_human(result: dict) -> str:
    """sync 结果的人类可读输出：逐 provider 逐目标一行（路径 + 动作 + 说明）。"""
    lines: list[str] = []
    if result["dry_run"]:
        lines.append("（dry-run 预演，未写盘）")
    for provider in result["providers"]:
        head = f"== provider: {provider['provider']}"
        if not provider["ok"]:
            lines.append(f"{head} == （失败）{provider['error']}")
            continue
        lines.append(f"{head} ==")
        for target in provider["targets"]:
            suffix = f"（{target['detail']}）" if target["detail"] else ""
            lines.append(f"  {target['kind']:<10} {target['action']:<10} {target['path']}{suffix}")
    return "\n".join(lines)
