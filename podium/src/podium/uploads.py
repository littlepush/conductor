"""附件上传的存储生命周期（W11）：暂存区、发布时归属重写、级联删除、定时清理。

存储布局（纯文件系统，不动数据库，维持零结构变更原则）：

    $PODIUM_HOME/uploads/
    ├── staging/<upload_id>/<原文件名>     # 上传暂存（发布前归属未定）
    └── sessions/<session_id>/<原文件名>   # 会话归属（与该会话的记录同生命周期）

- 上传（api/uploads.py 的 POST /api/uploads）一律写入暂存区：首次发送前会话
  尚不存在（设计约定「首次发送才 POST /api/sessions」），暂存区让草稿附件
  与已有会话附件走同一条路径；
- **发布时归属重写**（claim）：turn 发布内核（简单与编排共用，含排队出队）
  解析块列表时，凡 resource_link 的 uri 指向暂存区 → 文件移动到
  ``uploads/sessions/<sid>/`` 并把块里的 uri 重写为最终路径。turn 行
  prompt_json、messages、下发块三处一致使用重写后的 uri；重写发生在 W3
  附件拼接之前（附加段引用最终路径）。被引用的暂存文件已不存在（超时清
  理或已被其他会话取走）→ 抛 StagingFileMissing（API 层转 400，消息指名
  文件）；
- **级联删除**：DELETE /api/sessions/{sid} 一并移除该会话的上传目录；
- **暂存区清理**：启动时与每日定时删除创建超过 24 小时的暂存条目（按目录
  修改时间判定，无数据库登记）。

上传文件对 W3 拼接与 W6 文件接口天然兼容：上传文件在 podium 本机，
baton / agent 与 podium 同机运行，file:// 路径可直接读取——远程服务器
场景的附件送达问题随上传接口一并解决。
"""

from __future__ import annotations

import os
import secrets
import shutil
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

# 单文件上传上限 50 MiB（超出 400 bad_request）
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
# 暂存条目保留时长：最后写入（= 创建）超过 24 小时即清理
STAGING_MAX_AGE_SECONDS = 24 * 3600
# 定时清理的检查间隔：启动时先跑一次，之后每 24 小时一次
CLEANUP_INTERVAL_SECONDS = 24 * 3600


class StagingFileMissing(ValueError):
    """发布时引用的暂存附件已不存在（超时清理或已被其他会话取走）。

    消息指名文件名；API 层转 400 bad_request。
    """


class UploadNameConflict(RuntimeError):
    """重名去重的随机后缀连续撞名（有界重试后仍冲突）。

    6 位十六进制取值超过 1600 万，正常目录规模下不会发生；真发生时说明
    目标目录异常，报错由调用方转 500——绝不能静默覆盖既有附件（POSIX
    上 shutil.move 对已有目标是静默覆盖语义）。
    """


# 重名后缀的最大重试次数（取值空间 16,777,216，连续 8 次撞名概率可忽略）
NAME_RETRY_LIMIT = 8


def sanitize_filename(name: str) -> str:
    """文件名只保留最后一段（去路径分隔符，Windows 反斜杠也算）。

    浏览器可能把选择框里的完整路径放进 Content-Disposition 的文件名
    （历史上 IE 会传 ``C:\\fakepath\\notes.txt``），multipart 解析出来
    的 filename 只按段保护，这里统一取最后一段并去首尾空白。
    """
    for sep in ("/", "\\"):
        name = name.rsplit(sep, 1)[-1]
    return name.strip()


def unique_name(name: str, taken: set[str]) -> str:
    """重名追加短随机后缀（``主干-<6 位十六进制>.扩展名``，扩展名可见）。

    首次出现原样返回；候选生成后检查是否仍撞名，撞了重试（上限
    NAME_RETRY_LIMIT 次），仍撞抛 UploadNameConflict。taken 是目标位置
    已占用的名字集合（同一次上传的多文件之间也要去重——它们落在同一个
    upload_id 目录里；会话目录侧取自目录列举，防覆盖已归属附件）。
    """
    if name not in taken:
        return name
    stem, suffix = os.path.splitext(name)
    for _ in range(NAME_RETRY_LIMIT):
        candidate = f"{stem}-{secrets.token_hex(3)}{suffix}"
        if candidate not in taken:
            return candidate
    raise UploadNameConflict(f"为 {name!r} 生成不重名的文件名连续失败（{NAME_RETRY_LIMIT} 次）")


class UploadStore:
    """上传存储（staging + sessions 两棵目录树，全部按路径推导）。"""

    def __init__(self, home: Path) -> None:
        self._home = Path(home)

    @property
    def staging_dir(self) -> Path:
        """暂存区根目录（uploads/staging/）。"""
        return self._home / "staging"

    @property
    def sessions_dir(self) -> Path:
        """会话归属根目录（uploads/sessions/）。"""
        return self._home / "sessions"

    def staging_path_from_uri(self, uri: str) -> Path | None:
        """uri 指向本暂存区内的文件 → 解析后的绝对路径；否则 None。

        只认 file://（空 host 或 localhost）且解析结果严格落在暂存区内的
        路径——构造的 uri（绝对路径、路径穿越、其他 scheme）一律当作普通
        file:// 链接透传，由 W3 拼接与 agent 读取自行处理，本模块不搬运
        暂存区之外的任何文件。
        """
        parsed = urlparse(uri)
        if parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
            return None
        try:
            root = self.staging_dir.resolve()
            target = Path(unquote(parsed.path)).resolve()
        except OSError:
            return None
        if not target.is_relative_to(root) or target == root:
            return None
        return target

    def claim(self, session_id: str, blocks: list[dict]) -> list[dict]:
        """发布时归属重写：暂存附件移入会话目录，块里的 uri 改写为最终路径。

        只处理 resource_link 且 uri 指向本暂存区的块；其余块（含其他
        scheme 与暂存区之外的 file:// 链接）原样保留。返回新列表（未改动
        时返回原列表本身，与 textutil 的等价性约定一致）；被引用的暂存文件
        已不存在时抛 StagingFileMissing，目标目录重名去重连续失败时抛
        UploadNameConflict（调用方须在任何写入之前调用本方法，保证失败不落
        turn / message / job 行）。注意本方法逐块搬运：中途抛错时前面的块
        已移入会话目录，成为无引用的残留（有界，随会话删除清理，口径见
        api.md §15）。
        """
        rewritten: list[dict] | None = None
        for index, block in enumerate(blocks):
            if not isinstance(block, dict) or block.get("type") != "resource_link":
                continue
            uri = block.get("uri")
            target = self.staging_path_from_uri(uri) if isinstance(uri, str) else None
            if target is None:
                continue
            if not target.is_file():
                raise StagingFileMissing(f"引用的暂存附件不存在：{target.name}")
            dest_dir = self.sessions_dir / session_id
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest_name = unique_name(target.name, {p.name for p in dest_dir.iterdir()})
            dest = dest_dir / dest_name
            shutil.move(str(target), str(dest))
            # 暂存条目（upload_id 目录）清空即顺手移除，保持暂存区整洁
            self._prune_empty_dir(target.parent)
            if rewritten is None:
                rewritten = list(blocks)
            rewritten[index] = {**block, "uri": dest.resolve().as_uri()}
        return rewritten if rewritten is not None else blocks

    def remove_session_uploads(self, session_id: str) -> None:
        """级联删除：移除该会话的上传目录（目录不存在是常态，静默跳过）。"""
        shutil.rmtree(self.sessions_dir / session_id, ignore_errors=True)

    def cleanup_staging(
        self, *, now: float | None = None, max_age: float = STAGING_MAX_AGE_SECONDS
    ) -> int:
        """删除最后写入超过 max_age 秒的暂存条目（按 upload_id 目录修改时间判定）。

        无数据库登记：目录修改时间 ≈ 创建时间（上传即写文件，暂存区只进不出，
        归属重写会把整目录取空后顺手移除）。返回删除的条目数。
        """
        cutoff = (time.time() if now is None else now) - max_age
        staging = self.staging_dir
        if not staging.is_dir():
            return 0
        removed = 0
        for entry in staging.iterdir():
            try:
                if not entry.is_dir() or entry.stat().st_mtime > cutoff:
                    continue
                shutil.rmtree(entry, ignore_errors=True)
                removed += 1
            except OSError:
                continue  # 单个条目读不动（竞态删除 / 权限）不阻断整体清理
        return removed

    @staticmethod
    def _prune_empty_dir(directory: Path) -> None:
        """目录已空即移除（顺手优化，失败不影响发布主流程）。"""
        try:
            if directory.is_dir() and not any(directory.iterdir()):
                directory.rmdir()
        except OSError:
            pass
