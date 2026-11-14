"""扩展配置的文件存储（skills 包 + 每轮同步的暂存目录）。

目录布局（$PODIUM_HOME/extensions/）：
    skills/<skill_id>/   技能包的权威文件存储（SQLite 存元数据，文件存这里）
    staging/<run_id>/    每轮同步的临时材料（manifest.json + skills/），
                         同步完成即删除；崩溃 / 被杀留下的孤儿目录在 podium
                         启动时清理（manifest 含令牌明文，不能长期滞留磁盘）

zip 解包校验（POST / PUT /api/skills 的边界）：
- zip 根级必须存在 SKILL.md；
- SKILL.md frontmatter 的 name 必须等于请求的 name（分发名 = 注册名）；
- 路径安全：拒绝绝对路径、`..`、Windows 盘符、符号链接条目（zip 内记录的
  权限位一律忽略，解包统一 0644 / 0755）；
- 单文件 ≤ 5 MiB、包内条目 ≤ 200、解压总大小 ≤ 20 MiB。
"""

from __future__ import annotations

import io
import shutil
import zipfile
from pathlib import Path

from podium.ids import now_ts

SKILL_MD = "SKILL.md"
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ENTRIES = 200
MAX_TOTAL_BYTES = 20 * 1024 * 1024
MODE_FILE = 0o644
MODE_DIR = 0o755


class SkillPackageError(Exception):
    """技能包校验失败（API 层转为 400 skill_invalid）。"""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class SkillFileError(Exception):
    """包内文件读取失败（API 层转为 400；文本文件以外的字节不外发）。"""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """解析 markdown 的 YAML frontmatter（name / description 等 key: value 行）。

    只取简单的 `key: value` 标量行（够 SKILL.md 的 name / description
    提取用；复杂 YAML 交给「原样透传」——podium 不解析也不改写其余键）。
    返回 (frontmatter 字典, 去掉 frontmatter 后的正文)。
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    meta: dict[str, str] = {}
    end = -1
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end = index
            break
        line = lines[index]
        if ":" in line and not line.startswith((" ", "\t")):
            key, _, value = line.partition(":")
            key = key.strip()
            value = value.strip().strip("'\"")
            if key:
                meta.setdefault(key, value)
    if end == -1:
        return {}, text
    body = "\n".join(lines[end + 1 :])
    return meta, body


def extract_name(meta: dict[str, str]) -> str | None:
    """frontmatter 的 name 值（缺失或空返回 None）。"""
    value = (meta.get("name") or "").strip()
    return value or None


def extract_description(meta: dict[str, str]) -> str:
    """frontmatter 的 description 值（缺省空串）。"""
    return (meta.get("description") or "").strip()


class ExtensionStore:
    """extensions 目录的生命周期：技能包解包 / 替换 / 读取 / 删除 + staging 管理。"""

    def __init__(self, home: Path) -> None:
        self._root = home / "extensions"

    @property
    def skills_root(self) -> Path:
        return self._root / "skills"

    @property
    def staging_root(self) -> Path:
        return self._root / "staging"

    def skill_dir(self, skill_id: str) -> Path:
        return self.skills_root / skill_id

    def ensure_dirs(self) -> None:
        """建目录（幂等；存储目录 0700，与 podium.db 同级安全）。"""
        self._root.mkdir(parents=True, exist_ok=True)
        self.skills_root.mkdir(parents=True, exist_ok=True)
        self.staging_root.mkdir(parents=True, exist_ok=True)
        self._root.chmod(0o700)

    # ---- 技能包 ----

    def unpack_skill_zip(self, skill_id: str, data: bytes, expected_name: str) -> str:
        """解包 zip 到 skills/<skill_id>/（全量替换语义：先解到临时目录再换名）。

        校验失败抛 SkillPackageError（目标目录不受影响）。返回包内 SKILL.md
        frontmatter 的 description（提取存列，单一来源，不允许手工改写）。
        """
        self._validate_zip(data, expected_name)
        staging = self.skills_root / f"{skill_id}.unpacking-{now_ts().replace(':', '')}"
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for member in archive.infolist():
                    self._check_entry(member)
                archive.extractall(staging)
            skill_md = staging / SKILL_MD
            meta, _ = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
            description = extract_description(meta)
            # 统一权限：忽略 zip 内记录的权限位
            for item in sorted(staging.rglob("*")):
                if item.is_dir():
                    item.chmod(MODE_DIR)
                else:
                    item.chmod(MODE_FILE)
            staging.chmod(MODE_DIR)
            target = self.skill_dir(skill_id)
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                shutil.rmtree(target)
            staging.rename(target)
            return description
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)

    def _validate_zip(self, data: bytes, expected_name: str) -> None:
        """zip 的全部边界校验（解包前的快失败，不动目标目录）。"""
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise SkillPackageError(f"uploaded content is not a valid zip: {exc}") from exc
        with archive:
            names = archive.namelist()
            if len(names) > MAX_ENTRIES:
                raise SkillPackageError(f"too many entries in the package (> {MAX_ENTRIES})")
            total = 0
            for info in archive.infolist():
                if info.is_dir():
                    continue
                total += info.file_size
                if info.file_size > MAX_FILE_BYTES:
                    raise SkillPackageError(
                        f"single file in the package exceeds the limit (> {MAX_FILE_BYTES // (1024 * 1024)} MiB): {info.filename}"
                    )
            if total > MAX_TOTAL_BYTES:
                raise SkillPackageError(
                    f"total unpacked size exceeds the limit (> {MAX_TOTAL_BYTES // (1024 * 1024)} MiB)"
                )
            roots = {name.split("/", 1)[0] for name in names}
            if SKILL_MD not in roots:
                raise SkillPackageError(f"zip root must contain {SKILL_MD}")
            skill_text = archive.read(SKILL_MD).decode("utf-8", errors="replace")
            meta, _ = parse_frontmatter(skill_text)
            front_name = extract_name(meta)
            if front_name != expected_name:
                raise SkillPackageError(
                    f"SKILL.md frontmatter name ({front_name!r}) must match the requested name ({expected_name!r})"
                )

    def _check_entry(self, info: zipfile.ZipInfo) -> None:
        """单条目的路径安全检查（绝对路径 / 越界 / 盘符 / 符号链接）。"""
        name = info.filename
        parts = Path(name).parts
        if not name or name.startswith("/") or "\\" in name or Path(name).is_absolute():
            raise SkillPackageError(f"illegal path in the package: {name!r}")
        if ".." in parts:
            raise SkillPackageError(f"path escapes the package root (..): {name!r}")
        if len(name) > 1 and name[1] == ":":
            raise SkillPackageError(f"drive-letter path in the package: {name!r}")
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            raise SkillPackageError(f"symlink entry in the package: {name!r}")

    def create_skill_from_md(self, skill_id: str, content: str, expected_name: str) -> str:
        """用 SKILL.md 全文直接创建单文件技能（在线创建，校验口径与 zip 解包一致）。

        校验失败抛 SkillPackageError（目标目录不受影响）。返回 frontmatter 的
        description（提取存列，与 zip 路径同一规则）。
        """
        if len(content.encode("utf-8")) > MAX_FILE_BYTES:
            raise SkillPackageError(
                f"SKILL.md exceeds the single-file limit (> {MAX_FILE_BYTES // (1024 * 1024)} MiB)"
            )
        meta, _ = parse_frontmatter(content)
        front_name = extract_name(meta)
        if front_name != expected_name:
            raise SkillPackageError(
                f"SKILL.md frontmatter name ({front_name!r}) must match the requested name ({expected_name!r})"
            )
        target = self.skill_dir(skill_id)
        target.mkdir(parents=True, exist_ok=True)
        target.chmod(MODE_DIR)
        self.write_skill_md(skill_id, content)
        return extract_description(meta)

    def list_skill_files(self, skill_id: str) -> list[dict]:
        """包内文件清单（相对路径 + 大小；目录不列）。"""
        root = self.skill_dir(skill_id)
        if not root.is_dir():
            return []
        items = []
        for path in sorted(root.rglob("*")):
            if path.is_file() and not path.is_symlink():
                items.append(
                    {
                        "path": str(path.relative_to(root)),
                        "size": path.stat().st_size,
                    }
                )
        return items

    def read_skill_file(self, skill_id: str, rel_path: str) -> str:
        """读包内文本文件（路径包含校验同 workdir 文件接口；二进制文件抛 SkillFileError）。"""
        root = self.skill_dir(skill_id).resolve()
        target = (root / rel_path).resolve()
        if not target.is_relative_to(root):
            raise SkillFileError(f"path escapes the skill package root: {rel_path!r}")
        if not target.is_file():
            raise SkillFileError(f"file not found: {rel_path}")
        try:
            return target.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise SkillFileError("binary file cannot be read online (400)") from exc

    def skill_md_text(self, skill_id: str) -> str | None:
        """读包内 SKILL.md 全文（包不存在返回 None）。"""
        path = self.skill_dir(skill_id) / SKILL_MD
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8")

    def write_skill_md(self, skill_id: str, content: str) -> None:
        """改写包内 SKILL.md（先经 API 层校验 frontmatter name 一致）。"""
        path = self.skill_dir(skill_id) / SKILL_MD
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        path.chmod(MODE_FILE)

    def delete_skill_dir(self, skill_id: str) -> None:
        """删除技能包目录（连同元数据行的删除由 API 层一起做）。"""
        target = self.skill_dir(skill_id)
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)

    # ---- staging（每轮同步的临时材料）----

    def new_staging_dir(self, run_id: str) -> Path:
        """建本轮同步的暂存目录（podium 数据目录内，与 podium.db 同级权限）。"""
        staging = self.staging_root / run_id
        staging.mkdir(parents=True, exist_ok=True)
        return staging

    def drop_staging_dir(self, run_id: str) -> None:
        """删除本轮的暂存目录（无论同步成败都调用；manifest 含令牌明文，不滞留）。"""
        staging = self.staging_root / run_id
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)

    def cleanup_staging(self) -> int:
        """启动时清理 staging 残留目录（启动时无在途同步，全量安全删除）。

        返回清理的目录数。
        """
        if not self.staging_root.is_dir():
            return 0
        removed = 0
        for child in self.staging_root.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
                removed += 1
        return removed
