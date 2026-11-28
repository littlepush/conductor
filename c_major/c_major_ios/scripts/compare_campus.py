#!/usr/bin/env python3
"""Compare a simulator screenshot with a Campus design PNG."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import shutil
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops, ImageCms, ImageOps, UnidentifiedImageError

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
CAMPUS_ROOT = REPOSITORY_ROOT / "designs" / "mobile" / "screens" / "campus"
INDEX_ENTRY_PATTERN = re.compile(
    r"\]\((?P<path>[^)]+\.png)\)\s*\|\s*\d+\s*×\s*\d+\s*\|\s*`(?P<id>[^`]+)`"
)
SRGB_PROFILE = ImageCms.createProfile("sRGB")
PASS_EXIT_CODE = 0
DIFFERENCE_EXIT_CODE = 1
INPUT_ERROR_EXIT_CODE = 2


class InputError(ValueError):
    """Report invalid comparison input without treating it as a pixel difference."""


class SelfTestError(RuntimeError):
    """Report a failed assertion from the built-in comparison tests."""


@dataclass(frozen=True)
class Rect:
    """Describe a pixel rectangle with an inclusive origin and exclusive end."""

    x: int
    y: int
    width: int
    height: int

    @property
    def box(self) -> tuple[int, int, int, int]:
        """Return the rectangle in Pillow crop order."""
        return (self.x, self.y, self.x + self.width, self.y + self.height)

    def as_dict(self) -> dict[str, int]:
        """Return a JSON-compatible representation."""
        return {
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
        }


@dataclass(frozen=True)
class CompareRequest:
    """Contain all inputs needed for one screenshot comparison."""

    board: str
    raw_path: Path
    scale: int
    output_dir: Path
    threshold_percent: float = 1.0
    window_px: Rect | None = None
    reference_region: Rect | None = None
    actual_region: Rect | None = None
    mask_regions: tuple[Rect, ...] = ()
    build: str | None = None
    device: str | None = None
    runtime: str | None = None


@dataclass(frozen=True)
class CompareResult:
    """Contain strict pixel counts and the command exit code."""

    different_pixels: int
    total_pixels: int
    difference_percent: float
    passed: bool

    @property
    def exit_code(self) -> int:
        """Return zero only when the configured strict threshold passes."""
        return PASS_EXIT_CODE if self.passed else DIFFERENCE_EXIT_CODE


def _parse_rect(value: str) -> Rect:
    pieces = value.split(",")
    if len(pieces) != 4:
        raise argparse.ArgumentTypeError("expected x,y,width,height")
    try:
        x, y, width, height = (int(piece) for piece in pieces)
    except ValueError as error:
        raise argparse.ArgumentTypeError("rectangle values must be integers") from error
    if x < 0 or y < 0 or width <= 0 or height <= 0:
        raise argparse.ArgumentTypeError(
            "x and y must be non-negative; width and height must be positive"
        )
    return Rect(x=x, y=y, width=width, height=height)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=(
            "Examples:\n"
            "  compare_campus.py self-test --out /path/to/run/self-test\n"
            "  compare_campus.py compare --board iphone/03-iphone/running-session-campus.png "
            "--raw /path/to/case/raw.png --scale 3 --out /path/to/case\n"
            "  compare_campus.py compare --board ipad-settings/05-ipad-settings/about.png "
            "--raw /path/to/case/raw.png --scale 2 --out /path/to/case "
            "--mask-region 0,0,1194,24 --mask-region 0,810,1194,24"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    compare_parser = subparsers.add_parser(
        "compare", help="compare one simulator screenshot with one Campus PNG"
    )
    compare_parser.add_argument(
        "--board", required=True, help="PNG path relative to the Campus design directory"
    )
    compare_parser.add_argument("--raw", required=True, type=Path, help="raw simulator PNG")
    compare_parser.add_argument(
        "--scale", required=True, type=int, choices=(2, 3), help="simulator pixel scale"
    )
    compare_parser.add_argument("--out", required=True, type=Path, help="evidence directory")
    compare_parser.add_argument(
        "--threshold-percent",
        type=float,
        default=1.0,
        help="strict difference limit; defaults to 1.0 and passes only below the limit",
    )
    compare_parser.add_argument(
        "--window-px",
        type=_parse_rect,
        help="window rectangle in raw screenshot pixels: x,y,width,height",
    )
    compare_parser.add_argument(
        "--reference-region",
        type=_parse_rect,
        help="comparison rectangle in the 1x Campus PNG: x,y,width,height",
    )
    compare_parser.add_argument(
        "--actual-region",
        type=_parse_rect,
        help="comparison rectangle in the 1x application window: x,y,width,height",
    )
    compare_parser.add_argument(
        "--mask-region",
        action="append",
        default=[],
        type=_parse_rect,
        help=(
            "rectangle to fill with white in both 1x comparison images; "
            "repeat for each system-owned region"
        ),
    )
    compare_parser.add_argument("--build", help="application build identifier")
    compare_parser.add_argument("--device", help="simulator name and model")
    compare_parser.add_argument("--runtime", help="simulator OS version and build")

    self_test_parser = subparsers.add_parser(
        "self-test", help="run deterministic strict-pixel comparison cases"
    )
    self_test_parser.add_argument(
        "--out", required=True, type=Path, help="directory for self-test evidence"
    )
    return parser


def _resolve_board(board: str, campus_root: Path) -> tuple[Path, str]:
    relative_path = Path(board)
    if relative_path.is_absolute() or ".." in relative_path.parts:
        raise InputError("board must be a path below the Campus design directory")
    if relative_path.suffix.lower() != ".png":
        raise InputError("board must name a PNG file")

    root = campus_root.resolve()
    board_path = (root / relative_path).resolve()
    if not board_path.is_relative_to(root):
        raise InputError("board must be a path below the Campus design directory")
    if not board_path.is_file():
        raise InputError(f"Campus board does not exist: {board}")

    index_path = root / "README.md"
    if not index_path.is_file():
        raise InputError(f"Campus index does not exist: {index_path}")
    normalized_board = relative_path.as_posix()
    for match in INDEX_ENTRY_PATTERN.finditer(index_path.read_text(encoding="utf-8")):
        if match.group("path") == normalized_board:
            return board_path, match.group("id")
    raise InputError(f"Campus board is not listed in the index: {board}")


def _load_srgb_png(path: Path) -> Image.Image:
    if not path.is_file():
        raise InputError(f"PNG does not exist: {path}")
    try:
        with Image.open(path) as opened:
            opened.load()
            if opened.format != "PNG":
                raise InputError(f"file is not a PNG: {path}")
            oriented = ImageOps.exif_transpose(opened)
            alpha = oriented.convert("RGBA").getchannel("A")
            color = oriented.convert("RGB")
            embedded_profile = opened.info.get("icc_profile")
            if embedded_profile:
                try:
                    source_profile = ImageCms.ImageCmsProfile(io.BytesIO(embedded_profile))
                    color = ImageCms.profileToProfile(
                        color,
                        source_profile,
                        SRGB_PROFILE,
                        outputMode="RGB",
                    )
                except (OSError, ImageCms.PyCMSError) as error:
                    raise InputError(f"PNG has an invalid ICC profile: {path}") from error
            background = Image.new("RGB", color.size, "white")
            return Image.composite(color, background, alpha)
    except UnidentifiedImageError as error:
        raise InputError(f"file is not a readable PNG: {path}") from error
    except OSError as error:
        raise InputError(f"PNG could not be read: {path}: {error}") from error


def _png_source_metadata(path: Path) -> tuple[tuple[int, int], int]:
    """Return encoded dimensions and the standard EXIF orientation value."""
    try:
        with Image.open(path) as opened:
            return opened.size, int(opened.getexif().get(274, 1))
    except (OSError, UnidentifiedImageError) as error:
        raise InputError(f"PNG metadata could not be read: {path}: {error}") from error


def _validate_rect(rect: Rect, size: tuple[int, int], label: str) -> None:
    width, height = size
    if rect.x + rect.width > width or rect.y + rect.height > height:
        raise InputError(
            f"{label} rectangle {rect.x},{rect.y},{rect.width},{rect.height} "
            f"is outside {width}x{height}"
        )


def _crop(image: Image.Image, rect: Rect, label: str) -> Image.Image:
    _validate_rect(rect, image.size, label)
    return image.crop(rect.box)


def _apply_masks(image: Image.Image, regions: tuple[Rect, ...], label: str) -> Image.Image:
    masked = image.copy()
    for index, region in enumerate(regions):
        _validate_rect(region, image.size, f"{label} mask-region {index + 1}")
        masked.paste((255, 255, 255), region.box)
    return masked


def _eligible_pixel_count(size: tuple[int, int], regions: tuple[Rect, ...]) -> int:
    eligibility = Image.new("L", size, 255)
    for region in regions:
        eligibility.paste(0, region.box)
    count = eligibility.histogram()[255]
    if count == 0:
        raise InputError("mask regions exclude every comparison pixel")
    return count


def _prepare_actual(raw: Image.Image, scale: int, window_px: Rect | None) -> Image.Image:
    source = raw
    if window_px is not None:
        source = _crop(raw, window_px, "window-px")
    width, height = source.size
    if width % scale != 0 or height % scale != 0:
        raise InputError(f"captured size {width}x{height} is not divisible by scale {scale}")
    return source.resize(
        (width // scale, height // scale),
        resample=Image.Resampling.BOX,
    )


def _strict_difference(
    reference: Image.Image,
    actual: Image.Image,
    threshold_percent: float,
    eligible_pixels: int,
) -> tuple[CompareResult, Image.Image]:
    if reference.size != actual.size:
        raise InputError(
            "reference and actual dimensions differ: "
            f"{reference.width}x{reference.height} != {actual.width}x{actual.height}"
        )
    difference = ImageChops.difference(reference, actual)
    red, green, blue = difference.split()
    changed = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    histogram = changed.histogram()
    different_pixels = sum(histogram[1:])
    passed = 100 * different_pixels < threshold_percent * eligible_pixels
    percentage = 100.0 * different_pixels / eligible_pixels

    mask = changed.point(lambda value: 255 if value else 0)
    marked = reference.copy()
    marked.paste(Image.new("RGB", reference.size, (255, 0, 0)), mask=mask)
    result = CompareResult(
        different_pixels=different_pixels,
        total_pixels=eligible_pixels,
        difference_percent=percentage,
        passed=passed,
    )
    return result, marked


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, value: object) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _copy_raw(raw_path: Path, output_path: Path) -> None:
    if raw_path.resolve() == output_path.resolve():
        return
    shutil.copyfile(raw_path, output_path)


def _execute_compare(request: CompareRequest, campus_root: Path = CAMPUS_ROOT) -> CompareResult:
    if (request.reference_region is None) != (request.actual_region is None):
        raise InputError("reference-region and actual-region must be provided together")
    if not 0 < request.threshold_percent <= 100:
        raise InputError("threshold-percent must be greater than zero and at most 100")

    board_path, board_id = _resolve_board(request.board, campus_root)
    reference_sha256 = _sha256(board_path)
    reference = _load_srgb_png(board_path)
    encoded_raw_size, exif_orientation = _png_source_metadata(request.raw_path)
    raw = _load_srgb_png(request.raw_path)
    raw_size = raw.size
    actual = _prepare_actual(raw, request.scale, request.window_px)

    if request.reference_region is not None and request.actual_region is not None:
        reference = _crop(reference, request.reference_region, "reference-region")
        actual = _crop(actual, request.actual_region, "actual-region")
        if request.reference_region.width != request.actual_region.width or (
            request.reference_region.height != request.actual_region.height
        ):
            raise InputError("reference-region and actual-region must have equal dimensions")

    image_pixels = reference.width * reference.height
    eligible_pixels = _eligible_pixel_count(reference.size, request.mask_regions)
    reference = _apply_masks(reference, request.mask_regions, "reference")
    actual = _apply_masks(actual, request.mask_regions, "actual")

    result, difference_image = _strict_difference(
        reference,
        actual,
        request.threshold_percent,
        eligible_pixels,
    )
    request.output_dir.mkdir(parents=True, exist_ok=True)
    _copy_raw(request.raw_path, request.output_dir / "raw.png")
    reference.save(request.output_dir / "reference.png", format="PNG")
    actual.save(request.output_dir / "actual.png", format="PNG")
    difference_image.save(request.output_dir / "diff.png", format="PNG")

    result_document = {
        "actual_region": (
            request.actual_region.as_dict() if request.actual_region is not None else None
        ),
        "actual_size": {"width": actual.width, "height": actual.height},
        "board": request.board,
        "board_id": board_id,
        "build": request.build,
        "device": request.device,
        "difference_percent": result.difference_percent,
        "different_pixels": result.different_pixels,
        "encoded_raw_size_px": {
            "width": encoded_raw_size[0],
            "height": encoded_raw_size[1],
        },
        "exif_orientation": exif_orientation,
        "mask_regions": [region.as_dict() for region in request.mask_regions],
        "masked_pixels": image_pixels - eligible_pixels,
        "pixel_result": "pass" if result.passed else "fail",
        "pixel_rule": ("100 * different_pixels < threshold_percent * total_pixels"),
        "raw_size_px": {"width": raw_size[0], "height": raw_size[1]},
        "reference_region": (
            request.reference_region.as_dict() if request.reference_region is not None else None
        ),
        "reference_sha256": reference_sha256,
        "reference_size": {"width": reference.width, "height": reference.height},
        "runtime": request.runtime,
        "scale": request.scale,
        "total_pixels": result.total_pixels,
        "image_pixels": image_pixels,
        "threshold_percent": request.threshold_percent,
        "window_px": request.window_px.as_dict() if request.window_px is not None else None,
    }
    _write_json(request.output_dir / "result.json", result_document)
    return result


def _make_raw(
    reference: Image.Image, scale: int, changed_pixel: tuple[int, int] | None
) -> Image.Image:
    raw = reference.resize(
        (reference.width * scale, reference.height * scale),
        resample=Image.Resampling.NEAREST,
    )
    if changed_pixel is None:
        return raw
    pixel_x, pixel_y = changed_pixel
    for y in range(pixel_y * scale, (pixel_y + 1) * scale):
        for x in range(pixel_x * scale, (pixel_x + 1) * scale):
            red, green, blue = raw.getpixel((x, y))
            raw.putpixel((x, y), ((red + 1) % 256, green, blue))
    return raw


def _assert_equal(actual: object, expected: object, label: str) -> None:
    if actual != expected:
        raise SelfTestError(f"{label}: expected {expected!r}, got {actual!r}")


def _run_self_test(output_dir: Path) -> int:
    output_dir.mkdir(parents=True, exist_ok=True)
    campus_root = output_dir / "campus"
    campus_root.mkdir(parents=True, exist_ok=True)
    inputs_dir = output_dir / "inputs"
    inputs_dir.mkdir(parents=True, exist_ok=True)

    reference_10 = Image.new("RGB", (10, 10), (20, 40, 60))
    reference_20 = Image.new("RGB", (20, 10), (20, 40, 60))
    reference_10.save(campus_root / "ten.png", format="PNG")
    reference_20.save(campus_root / "twenty.png", format="PNG")
    (campus_root / "README.md").write_text(
        "\n".join(
            (
                "| Board | Size | ID |",
                "|---|---:|---|",
                "| [Ten](ten.png) | 10 × 10 | `self-test-ten` |",
                "| [Twenty](twenty.png) | 20 × 10 | `self-test-twenty` |",
                "",
            )
        ),
        encoding="utf-8",
    )

    exact_raw_path = inputs_dir / "exact.png"
    one_of_100_raw_path = inputs_dir / "one-of-100.png"
    one_of_200_raw_path = inputs_dir / "one-of-200.png"
    wrong_size_raw_path = inputs_dir / "wrong-size.png"
    _make_raw(reference_10, 2, None).save(exact_raw_path, format="PNG")
    _make_raw(reference_10, 2, (4, 5)).save(one_of_100_raw_path, format="PNG")
    _make_raw(reference_20, 2, (4, 5)).save(one_of_200_raw_path, format="PNG")
    Image.new("RGB", (22, 20), (20, 40, 60)).save(wrong_size_raw_path, format="PNG")

    case_results: list[dict[str, object]] = []

    def run_numeric_case(
        name: str,
        board: str,
        raw_path: Path,
        expected_different: int,
        expected_total: int,
        expected_exit_code: int,
        mask_regions: tuple[Rect, ...] = (),
        threshold_percent: float = 1.0,
    ) -> None:
        result = _execute_compare(
            CompareRequest(
                board=board,
                raw_path=raw_path,
                scale=2,
                output_dir=output_dir / "cases" / name,
                threshold_percent=threshold_percent,
                mask_regions=mask_regions,
                build="self-test",
                device="synthetic RGB image",
                runtime="Pillow",
            ),
            campus_root=campus_root,
        )
        _assert_equal(result.different_pixels, expected_different, f"{name} D")
        _assert_equal(result.total_pixels, expected_total, f"{name} N")
        _assert_equal(result.exit_code, expected_exit_code, f"{name} exit code")
        case_results.append(
            {
                "different_pixels": result.different_pixels,
                "exit_code": result.exit_code,
                "name": name,
                "status": "passed",
                "total_pixels": result.total_pixels,
            }
        )

    def run_error_case(
        name: str,
        request: CompareRequest,
        expected_message: str,
    ) -> None:
        try:
            _execute_compare(request, campus_root=campus_root)
        except InputError as error:
            exit_code = INPUT_ERROR_EXIT_CODE
            message = str(error)
        else:
            raise SelfTestError(f"{name}: expected an input error")
        _assert_equal(exit_code, INPUT_ERROR_EXIT_CODE, f"{name} exit code")
        if expected_message not in message:
            raise SelfTestError(
                f"{name}: expected error containing {expected_message!r}, got {message!r}"
            )
        case_results.append(
            {
                "error": message,
                "exit_code": exit_code,
                "name": name,
                "status": "passed",
            }
        )

    run_numeric_case("exact", "ten.png", exact_raw_path, 0, 100, PASS_EXIT_CODE)
    run_numeric_case(
        "exactly-one-percent",
        "ten.png",
        one_of_100_raw_path,
        1,
        100,
        DIFFERENCE_EXIT_CODE,
    )
    run_numeric_case(
        "below-one-percent",
        "twenty.png",
        one_of_200_raw_path,
        1,
        200,
        PASS_EXIT_CODE,
    )
    run_numeric_case(
        "below-three-percent",
        "ten.png",
        one_of_100_raw_path,
        1,
        100,
        PASS_EXIT_CODE,
        threshold_percent=3.0,
    )
    run_numeric_case(
        "difference-inside-mask",
        "ten.png",
        one_of_100_raw_path,
        0,
        99,
        PASS_EXIT_CODE,
        mask_regions=(Rect(4, 5, 1, 1),),
    )
    run_numeric_case(
        "overlapping-masks-count-once",
        "ten.png",
        exact_raw_path,
        0,
        59,
        PASS_EXIT_CODE,
        mask_regions=(Rect(0, 0, 5, 5), Rect(2, 2, 5, 5)),
    )
    run_error_case(
        "dimension-mismatch",
        CompareRequest(
            board="ten.png",
            raw_path=wrong_size_raw_path,
            scale=2,
            output_dir=output_dir / "cases" / "dimension-mismatch",
        ),
        "dimensions differ",
    )
    run_error_case(
        "rectangle-out-of-bounds",
        CompareRequest(
            board="ten.png",
            raw_path=exact_raw_path,
            scale=2,
            output_dir=output_dir / "cases" / "rectangle-out-of-bounds",
            reference_region=Rect(9, 0, 2, 1),
            actual_region=Rect(0, 0, 2, 1),
        ),
        "is outside",
    )
    run_error_case(
        "mask-out-of-bounds",
        CompareRequest(
            board="ten.png",
            raw_path=exact_raw_path,
            scale=2,
            output_dir=output_dir / "cases" / "mask-out-of-bounds",
            mask_regions=(Rect(9, 0, 2, 1),),
        ),
        "mask-region 1 rectangle",
    )

    _write_json(
        output_dir / "self-test.json",
        {
            "cases": case_results,
            "passed": len(case_results),
            "status": "passed",
            "total": len(case_results),
        },
    )
    print(f"Self-test passed: {len(case_results)} cases")
    return PASS_EXIT_CODE


def main(arguments: Sequence[str] | None = None) -> int:
    """Run the requested comparison command and return its documented exit code."""
    parser = _build_parser()
    namespace = parser.parse_args(arguments)
    try:
        if namespace.command == "self-test":
            return _run_self_test(namespace.out)
        request = CompareRequest(
            board=namespace.board,
            raw_path=namespace.raw,
            scale=namespace.scale,
            output_dir=namespace.out,
            threshold_percent=namespace.threshold_percent,
            window_px=namespace.window_px,
            reference_region=namespace.reference_region,
            actual_region=namespace.actual_region,
            mask_regions=tuple(namespace.mask_region),
            build=namespace.build,
            device=namespace.device,
            runtime=namespace.runtime,
        )
        result = _execute_compare(request)
    except InputError as error:
        print(f"Input error: {error}", file=sys.stderr)
        return INPUT_ERROR_EXIT_CODE
    except SelfTestError as error:
        print(f"Self-test failed: {error}", file=sys.stderr)
        return DIFFERENCE_EXIT_CODE

    status = "PASS" if result.passed else "FAIL"
    print(
        f"{status}: D={result.different_pixels}, N={result.total_pixels}, "
        f"difference={result.difference_percent:.6f}%"
    )
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
