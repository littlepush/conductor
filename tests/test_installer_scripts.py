"""Static checks for the installer scripts.

Project rule: installer scripts must be written in English only (no
non-ASCII characters at all), and every shell variable expansion must use
${NAME} braces. History: a full-width parenthesis placed right after $VAR
was swallowed into the variable name under UTF-8 locales, which crashed the
installer with "unbound variable". These tests keep both failure modes from
coming back.
"""

import re
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
INSTALLER_DIR = REPO_ROOT / "installer"

SHELL_SCRIPTS = sorted(INSTALLER_DIR.glob("*.sh"))
POWERSHELL_SCRIPTS = sorted(INSTALLER_DIR.glob("*.ps1"))

# A $VARIABLE immediately followed by a non-ASCII byte; under UTF-8 locales
# bash may swallow the multibyte character's first byte into the variable
# name, turning a valid-looking line into an "unbound variable" crash.
DOLLAR_VAR_BEFORE_NON_ASCII = re.compile(rb"\$[A-Za-z_][A-Za-z0-9_]*[\x80-\xff]")


def test_shell_scripts_exist() -> None:
    """The installer must ship the macOS / Linux shell scripts."""
    names = {p.name for p in SHELL_SCRIPTS}
    assert {"install.sh", "uninstall.sh", "make-release.sh"} <= names


def test_installer_scripts_are_pure_ascii() -> None:
    """No non-ASCII bytes anywhere in installer scripts (English-only rule).

    Full-width punctuation and Chinese text both start with bytes >= 0x80,
    so a pure-ASCII check rules out the whole failure class.
    """
    scripts = SHELL_SCRIPTS + POWERSHELL_SCRIPTS
    assert scripts, "no installer scripts found"
    offenders = []
    for script in scripts:
        content = script.read_bytes()
        for lineno, line in enumerate(content.split(b"\n"), start=1):
            if any(byte >= 0x80 for byte in line):
                offenders.append(f"{script.name}:{lineno}")
    assert not offenders, "non-ASCII bytes found in: " + ", ".join(offenders)


def test_no_dollar_variable_touching_non_ascii() -> None:
    """No $VARIABLE may be immediately followed by a non-ASCII byte.

    Comment lines are excluded (they never execute), but anything else must
    keep ${NAME} brace discipline so a pasted non-ASCII character can never
    extend the variable name.
    """
    offenders = []
    for script in SHELL_SCRIPTS:
        content = script.read_bytes()
        for lineno, line in enumerate(content.split(b"\n"), start=1):
            stripped = line.lstrip()
            if stripped.startswith(b"#"):
                continue
            if DOLLAR_VAR_BEFORE_NON_ASCII.search(line):
                offenders.append(f"{script.name}:{lineno}")
    assert not offenders, "$VAR touching a non-ASCII byte in: " + ", ".join(offenders)


def test_shell_scripts_pass_bash_syntax_check() -> None:
    """Every installer shell script must parse (bash -n)."""
    bash = shutil.which("bash")
    if bash is None:
        return  # no bash on this machine; nothing to verify with
    for script in SHELL_SCRIPTS:
        result = subprocess.run(
            [bash, "-n", str(script)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"bash -n failed for {script.name}: {result.stderr}"
