from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from pathlib import Path

from .config import BuildConfig
from .errors import BuildFailure
from .pe import pe_architecture, read_executable_version
from .project import TARGET_DIR


UPGRADE_NAMESPACE = uuid.UUID("DEDE12A2-20DC-4BD3-B333-8E3F8793114F")
PRODUCT_NAMESPACE = uuid.UUID("93B13E8E-8F24-4D0E-9802-6D7D38E77122")
_PACKAGE_MODES = {"auto", "single", "suite"}


def guid_text(value: uuid.UUID) -> str:
    return "{" + str(value).upper() + "}"


def resolve_upgrade_code(
    package_name: str,
    automatic: bool,
    manual_value: str,
) -> uuid.UUID:
    if automatic:
        return uuid.uuid5(UPGRADE_NAMESPACE, package_name.casefold())

    value = manual_value.strip().strip("{}")
    if not value:
        raise BuildFailure("수동 UpgradeCode를 입력해 주세요.")
    try:
        return uuid.UUID(value)
    except ValueError as error:
        raise BuildFailure("수동 UpgradeCode가 올바른 UUID가 아닙니다.") from error


@dataclass(frozen=True)
class AppPayload:
    title: str
    executable_relative: Path
    file_version: str | None = None

    @property
    def root_relative(self) -> Path:
        return self.executable_relative.parent

    @property
    def key(self) -> str:
        root = self.root_relative
        return "main" if root == Path(".") else root.as_posix()


@dataclass(frozen=True)
class PackagePlan:
    requested_mode: str
    mode: str
    name: str
    publisher: str
    version: str
    architecture: str
    upgrade_code: uuid.UUID
    apps: tuple[AppPayload, ...]
    install_path: tuple[str, ...]
    install_layout: str
    output_dir: Path
    desktop_shortcut: bool
    start_menu_shortcut: bool
    culture: str

    @property
    def output_filename(self) -> str:
        return f"{self.name}_Setup.msi"

    @property
    def product_code(self) -> uuid.UUID:
        install_key = "/".join(segment.casefold() for segment in self.install_path)
        return uuid.uuid5(
            PRODUCT_NAMESPACE,
            "|".join(
                (
                    str(self.upgrade_code),
                    self.version,
                    self.architecture,
                    self.culture.casefold(),
                    self.name.casefold(),
                    install_key,
                    self.mode,
                    self.install_layout,
                )
            ),
        )

    def with_install_layout(self, install_layout: str) -> PackagePlan:
        if self.mode != "suite":
            raise BuildFailure("설치 배치 방식은 Suite 모드에서만 변경할 수 있습니다.")
        if install_layout not in {"subfolders", "flat"}:
            raise BuildFailure(f"지원하지 않는 Suite 설치 배치 방식입니다: {install_layout}")
        return replace(self, install_layout=install_layout)


def _direct_executables(directory: Path) -> list[Path]:
    try:
        entries = directory.iterdir()
    except OSError as error:
        raise BuildFailure(f"폴더를 읽을 수 없습니다: {directory}") from error

    return sorted(
        (path for path in entries if path.is_file() and path.suffix.casefold() == ".exe"),
        key=lambda path: path.name.casefold(),
    )


def single_executable_names() -> tuple[str, ...]:
    if not TARGET_DIR.is_dir():
        return ()
    return tuple(path.name for path in _direct_executables(TARGET_DIR))


def _select_executable(
    directory: Path,
    preferred_name: str,
    context: str,
    explicit_name: str | None = None,
) -> Path:
    executables = _direct_executables(directory)
    if not executables:
        raise BuildFailure(f"{context}에 실행 파일이 없습니다: {directory}")

    if explicit_name:
        expected = explicit_name.casefold()
        for path in executables:
            if path.name.casefold() == expected:
                return path
        names = ", ".join(path.name for path in executables)
        raise BuildFailure(
            f"{context}에서 선택한 주 실행 파일을 찾을 수 없습니다: {explicit_name}\n"
            f"발견된 EXE: {names}"
        )

    if len(executables) == 1:
        return executables[0]

    expected = f"{preferred_name}.exe".casefold()
    for path in executables:
        if path.name.casefold() == expected:
            return path

    names = ", ".join(path.name for path in executables)
    raise BuildFailure(
        f"{context}의 주 실행 파일을 자동 선택할 수 없습니다.\n\n"
        f"우선 선택 이름: {preferred_name}.exe\n"
        f"발견된 EXE: {names}\n\n"
        "단일 모드에서는 GUI의 '주 실행 EXE'에서 선택해 주세요. "
        "Suite 폴더에서는 주 EXE 이름을 폴더 이름과 같게 맞춰 주세요."
    )


def _create_package_plan(
    config: BuildConfig,
    upgrade_code: uuid.UUID,
    *,
    requested_mode: str,
    mode: str,
    architecture: str,
    apps: tuple[AppPayload, ...],
    install_layout: str,
) -> PackagePlan:
    return PackagePlan(
        requested_mode=requested_mode,
        mode=mode,
        name=config.name,
        publisher=config.publisher,
        version=config.version,
        architecture=architecture,
        upgrade_code=upgrade_code,
        apps=apps,
        install_path=config.install_path,
        install_layout=install_layout,
        output_dir=config.output_dir,
        desktop_shortcut=config.desktop_shortcut,
        start_menu_shortcut=config.start_menu_shortcut,
        culture=config.culture,
    )


def _analyze_single_package(
    config: BuildConfig,
    requested_mode: str,
    target_dir: Path,
    main_executable_name: str | None,
    upgrade_code: uuid.UUID,
) -> PackagePlan:
    executable = _select_executable(
        target_dir,
        config.name,
        "단일 프로그램 target 루트",
        explicit_name=main_executable_name,
    )
    app = AppPayload(
        title=config.name,
        executable_relative=executable.relative_to(target_dir),
        file_version=read_executable_version(executable),
    )
    return _create_package_plan(
        config,
        upgrade_code,
        requested_mode=requested_mode,
        mode="single",
        architecture=pe_architecture(executable),
        apps=(app,),
        install_layout="single-root",
    )


def _suite_programs(target_dir: Path) -> list[tuple[Path, Path]]:
    directories = sorted(
        (path for path in target_dir.iterdir() if path.is_dir()),
        key=lambda path: path.name.casefold(),
    )
    programs: list[tuple[Path, Path]] = []
    errors: list[str] = []
    for directory in directories:
        executables = _direct_executables(directory)
        if not executables:
            continue
        try:
            executable = _select_executable(
                directory,
                directory.name,
                f"Suite 프로그램 '{directory.name}'",
            )
            programs.append((directory, executable))
        except BuildFailure as error:
            errors.append(str(error))

    if errors:
        raise BuildFailure("Suite 구성 오류\n\n- " + "\n- ".join(errors))
    return programs


def _analyze_suite_package(
    config: BuildConfig,
    requested_mode: str,
    target_dir: Path,
    upgrade_code: uuid.UUID,
) -> PackagePlan:
    root_executables = _direct_executables(target_dir)
    if root_executables:
        names = ", ".join(path.name for path in root_executables)
        raise BuildFailure(
            "Suite 모드에서는 target 바로 아래에 EXE를 두지 않습니다.\n"
            "각 프로그램을 개별 최상위 폴더에 배치해 주세요.\n"
            f"발견된 루트 EXE: {names}"
        )

    programs = _suite_programs(target_dir)
    if len(programs) < 2:
        raise BuildFailure("Suite 모드에는 실행 가능한 프로그램 폴더가 2개 이상 필요합니다.")

    apps: list[AppPayload] = []
    architectures: dict[str, str] = {}
    for directory, executable in programs:
        architecture = pe_architecture(executable)
        architectures[directory.name] = architecture
        apps.append(
            AppPayload(
                title=directory.name,
                executable_relative=executable.relative_to(target_dir),
                file_version=read_executable_version(executable),
            )
        )

    architecture_values = set(architectures.values())
    if len(architecture_values) != 1:
        details = ", ".join(f"{name}={architecture}" for name, architecture in architectures.items())
        raise BuildFailure(f"하나의 MSI에 서로 다른 아키텍처를 섞을 수 없습니다: {details}")

    return _create_package_plan(
        config,
        upgrade_code,
        requested_mode=requested_mode,
        mode="suite",
        architecture=next(iter(architecture_values)),
        apps=tuple(apps),
        install_layout="subfolders",
    )


def detect_package_mode() -> str:
    if _direct_executables(TARGET_DIR):
        return "single"

    program_directories = [
        path
        for path in TARGET_DIR.iterdir()
        if path.is_dir() and _direct_executables(path)
    ]
    if len(program_directories) >= 2:
        return "suite"

    raise BuildFailure(
        "target 구조를 자동으로 판별할 수 없습니다.\n"
        "단일 모드는 target 루트 EXE가 필요하고, Suite 모드는 직접 EXE가 있는 최상위 프로그램 폴더가 2개 이상 필요합니다."
    )


def analyze_package(
    config: BuildConfig,
    upgrade_code: uuid.UUID,
    requested_mode: str,
    single_executable_name: str | None = None,
) -> PackagePlan:
    target_dir = TARGET_DIR
    if not target_dir.is_dir() or not any(target_dir.iterdir()):
        raise BuildFailure(f"target 폴더가 없거나 비어 있습니다: {target_dir}")

    if requested_mode not in _PACKAGE_MODES:
        raise BuildFailure("패키지 모드는 auto, single, suite 중 하나여야 합니다.")

    resolved_mode = detect_package_mode() if requested_mode == "auto" else requested_mode
    if resolved_mode == "single":
        return _analyze_single_package(
            config,
            requested_mode,
            target_dir,
            single_executable_name,
            upgrade_code,
        )
    return _analyze_suite_package(config, requested_mode, target_dir, upgrade_code)
