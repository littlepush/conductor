"""Extensions module."""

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
    """Skill Package Error."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class SkillFileError(Exception):
    """Skill File Error."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Parse frontmatter."""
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
    """Extract name."""
    value = (meta.get("name") or "").strip()
    return value or None


def extract_description(meta: dict[str, str]) -> str:
    """Extract description."""
    return (meta.get("description") or "").strip()


class ExtensionStore:
    """Extension Store."""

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
        """Ensure dirs."""
        self._root.mkdir(parents=True, exist_ok=True)
        self.skills_root.mkdir(parents=True, exist_ok=True)
        self.staging_root.mkdir(parents=True, exist_ok=True)
        self._root.chmod(0o700)

    def unpack_skill_zip(self, skill_id: str, data: bytes, expected_name: str) -> str:
        """Unpack skill zip."""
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
        """Validate zip."""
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
        """Check entry."""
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
        """Create skill from md."""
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
        """List skill files."""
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
        """Read skill file."""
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
        """Skill md text."""
        path = self.skill_dir(skill_id) / SKILL_MD
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8")

    def write_skill_md(self, skill_id: str, content: str) -> None:
        """Write skill md."""
        path = self.skill_dir(skill_id) / SKILL_MD
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        path.chmod(MODE_FILE)

    def delete_skill_dir(self, skill_id: str) -> None:
        """Delete skill dir."""
        target = self.skill_dir(skill_id)
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)

    def new_staging_dir(self, run_id: str) -> Path:
        """New staging dir."""
        staging = self.staging_root / run_id
        staging.mkdir(parents=True, exist_ok=True)
        return staging

    def drop_staging_dir(self, run_id: str) -> None:
        """Drop staging dir."""
        staging = self.staging_root / run_id
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)

    def cleanup_staging(self) -> int:
        """Cleanup staging."""
        if not self.staging_root.is_dir():
            return 0
        removed = 0
        for child in self.staging_root.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
                removed += 1
        return removed
