"""Verify iOS resources that must remain independent of the site repository."""

from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
IOS_ROOT = REPOSITORY_ROOT / "c_major" / "c_major_ios"
FONT_ROOT = IOS_ROOT / "Resources" / "Fonts"
PROJECT_FILE = IOS_ROOT / "c_major_ios.xcodeproj" / "project.pbxproj"


def test_inter_fonts_are_owned_by_the_ios_project() -> None:
    """The Xcode project must load its Inter resources without the site checkout."""
    project = PROJECT_FILE.read_text(encoding="utf-8")
    names = (
        "inter-latin-400-normal.woff2",
        "inter-latin-600-normal.woff2",
    )

    for name in names:
        assert (FONT_ROOT / name).is_file()
        assert f'path = "Resources/Fonts/{name}"' in project

    assert "conductor/src/conductor_service/site/fonts" not in project
    assert (FONT_ROOT / "LICENSE-Inter.txt").is_file()
