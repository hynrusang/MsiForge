from __future__ import annotations

from pathlib import Path

from .errors import BuildFailure
from .package import PackagePlan
from .project import TARGET_DIR


def install_relative(plan: PackagePlan, source_relative: Path) -> Path:
    if plan.mode != "suite" or plan.install_layout == "subfolders" or not source_relative.parts:
        return source_relative

    first = source_relative.parts[0]
    if any(app.key.casefold() == first.casefold() for app in plan.apps):
        return Path(*source_relative.parts[1:])
    return source_relative


def install_file_mappings(
    plan: PackagePlan,
    excluded_source_files: tuple[Path, ...],
) -> list[tuple[Path, Path, Path]]:
    mappings: list[tuple[Path, Path, Path]] = []
    destinations: dict[str, Path] = {}
    excluded = {path.as_posix().casefold() for path in excluded_source_files}

    for file_path in sorted(
        (path for path in TARGET_DIR.rglob("*") if path.is_file()),
        key=lambda path: path.relative_to(TARGET_DIR).as_posix().casefold(),
    ):
        source_relative = file_path.relative_to(TARGET_DIR)
        if source_relative.as_posix().casefold() in excluded:
            continue

        destination_relative = install_relative(plan, source_relative)
        if not destination_relative.parts:
            raise BuildFailure(f"설치 대상 경로를 만들 수 없습니다: {source_relative}")

        key = destination_relative.as_posix().casefold()
        previous = destinations.get(key)
        if previous is not None:
            raise BuildFailure(
                "flat 설치 구조에서 파일 경로가 충돌합니다.\n\n"
                f"설치 경로: {destination_relative}\n"
                f"첫 번째 파일: target\\{previous}\n"
                f"두 번째 파일: target\\{source_relative}\n\n"
                "설치 배치 방식에서 '프로그램별 하위 폴더 유지'를 선택하거나 "
                "원본 파일 이름을 구분해 주세요."
            )

        destinations[key] = source_relative
        mappings.append((file_path, source_relative, destination_relative))

    return mappings


def install_directory_mappings(plan: PackagePlan) -> list[tuple[Path, Path]]:
    mappings: list[tuple[Path, Path]] = []
    for directory in sorted(
        (path for path in TARGET_DIR.rglob("*") if path.is_dir()),
        key=lambda path: path.relative_to(TARGET_DIR).as_posix().casefold(),
    ):
        source_relative = directory.relative_to(TARGET_DIR)
        mappings.append((source_relative, install_relative(plan, source_relative)))
    return mappings


def validate_install_mapping(plan: PackagePlan, excluded_source_files: tuple[Path, ...]) -> None:
    install_file_mappings(plan, excluded_source_files)
