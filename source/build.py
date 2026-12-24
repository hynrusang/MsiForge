from __future__ import annotations

import shutil
from pathlib import Path
from typing import Callable

from .config import install_path_text
from .dependency import DependencyPlan
from .errors import BuildFailure
from .metadata import PackagingMetadata
from .package import PackagePlan, guid_text
from .project import BUILD_DIR, LOCALE_DIR, TOOLS_DIR
from .runtime import RuntimePayloadPlan, resolve_runtime_payloads
from .toolchain import (
    SUPPORTED_WIX_VERSION,
    WIX_UI_EXTENSION,
    WIX_UTIL_EXTENSION,
    Toolchain,
)
from .wix import generate_wix_source


EventEmitter = Callable[[str, str], None]


def _package_icon_text(plan: PackagePlan, package_icon_path: Path | None) -> str:
    if plan.mode == "single":
        return f"main executable ({plan.apps[0].executable_relative})"
    return str(package_icon_path) if package_icon_path is not None else "none"


def _package_report(
    plan: PackagePlan,
    dependencies: DependencyPlan,
    metadata: PackagingMetadata,
    package_icon_path: Path | None,
) -> str:
    dependency_text = (
        ", ".join(requirement.display_name for requirement in dependencies.requirements)
        if dependencies.requirements
        else "none"
    )
    metadata_files = (
        ", ".join(document.source_relative.name for document in metadata.documents)
        if metadata.documents
        else "none"
    )
    uninstall_paths = (
        ", ".join(metadata.remove_on_uninstall)
        if metadata.remove_on_uninstall
        else "none"
    )
    return (
        "\n" + "=" * 72 + "\n"
        f"Requested mode : {plan.requested_mode.capitalize()}\n"
        f"Resolved mode  : {plan.mode.capitalize()}\n"
        f"Package name   : {plan.name}\n"
        f"Version        : {plan.version}\n"
        f"Architecture   : {plan.architecture}\n"
        f"Culture        : {plan.culture}\n"
        f"Publisher      : {plan.publisher}\n"
        f"UpgradeCode    : {guid_text(plan.upgrade_code)}\n"
        f"ProductCode    : {guid_text(plan.product_code)}\n"
        f"Install path   : Program Files\\{install_path_text(plan.install_path)}\n"
        f"Package icon   : {_package_icon_text(plan, package_icon_path)}\n"
        f"MSI output     : {plan.output_dir / plan.output_filename}\n"
        f"Metadata       : {metadata_files}\n"
        f"Remove on uninstall : {uninstall_paths}\n"
        f"Dependencies   : {dependency_text}\n"
        f"Runtime deploy : application-local in MSI\n"
        f"Applications   : {', '.join(app.title for app in plan.apps)}\n"
    )


def _localization_files(culture: str) -> tuple[Path, ...]:
    neutral = LOCALE_DIR / "default.wxl"
    if not neutral.is_file():
        raise BuildFailure(f"Default WiX localization file was not found: {neutral}")

    localized = LOCALE_DIR / f"{culture}.wxl"
    if localized.is_file():
        return neutral, localized
    return (neutral,)


def _prepare_build_workspace() -> None:
    try:
        if BUILD_DIR.exists():
            shutil.rmtree(BUILD_DIR)
        BUILD_DIR.mkdir(parents=True)
    except OSError as error:
        raise BuildFailure(f"임시 빌드 폴더를 준비하지 못했습니다: {BUILD_DIR}") from error


def _cleanup_build_workspace(emit: EventEmitter) -> None:
    try:
        shutil.rmtree(BUILD_DIR)
    except FileNotFoundError:
        pass
    except OSError as error:
        emit("log", f"\n[WARNING]\n임시 빌드 폴더를 정리하지 못했습니다: {BUILD_DIR}\n{error}\n")


def _materialize_package_icon(plan: PackagePlan, package_icon_data: bytes | None) -> Path | None:
    if plan.mode != "suite" or package_icon_data is None:
        return None

    path = BUILD_DIR / "PackageIcon.ico"
    try:
        path.write_bytes(package_icon_data)
    except OSError as error:
        raise BuildFailure(f"패키지 아이콘 임시 파일을 만들지 못했습니다: {path}") from error
    return path


def _build_msi(
    plan: PackagePlan,
    metadata: PackagingMetadata,
    runtime_plan: RuntimePayloadPlan,
    package_icon_path: Path | None,
    wix: Path,
    toolchain: Toolchain,
    emit: EventEmitter,
) -> Path:
    source = generate_wix_source(
        plan,
        metadata,
        runtime_plan=runtime_plan,
        package_icon_path=package_icon_path,
    )
    localization_files = _localization_files(plan.culture)

    custom_locale = localization_files[-1].name if len(localization_files) > 1 else "none"
    emit(
        "log",
        f"[WiX UI]\n"
        f"  culture       : {plan.culture}\n"
        f"  default text  : {localization_files[0]}\n"
        f"  custom locale : {custom_locale}\n",
    )

    plan.output_dir.mkdir(parents=True, exist_ok=True)
    output_path = plan.output_dir / plan.output_filename
    command = [
        str(wix),
        "build",
        "-arch",
        plan.architecture,
        "-ext",
        f"{WIX_UI_EXTENSION}/{SUPPORTED_WIX_VERSION}",
    ]
    if metadata.remove_on_uninstall:
        command.extend(("-ext", f"{WIX_UTIL_EXTENSION}/{SUPPORTED_WIX_VERSION}"))
    command.extend(
        (
            "-culture",
            plan.culture,
            "-pdbtype",
            "none",
        )
    )
    for localization in localization_files:
        command.extend(("-loc", str(localization)))
    command.extend(("-out", str(output_path), str(source)))

    try:
        output_path.unlink(missing_ok=True)
    except OSError as error:
        raise BuildFailure(f"기존 MSI output을 제거하지 못했습니다: {output_path}") from error

    try:
        emit("status", "MSI 생성 중...")
        toolchain.run(command, "WiX MSI build", 1800, cwd=TOOLS_DIR)
        if not output_path.is_file():
            raise BuildFailure(f"MSI output was not created: {output_path}")

        emit("status", "MSI 검증 중...")
        toolchain.run(
            [str(wix), "msi", "validate", str(output_path)],
            "MSI validation",
            600,
            cwd=TOOLS_DIR,
        )
        return output_path
    except Exception:
        try:
            output_path.unlink(missing_ok=True)
        except OSError as error:
            emit("log", f"\n[WARNING]\n실패한 MSI output을 정리하지 못했습니다: {output_path}\n{error}\n")
        raise


def build_installer(
    plan: PackagePlan,
    dependency_plan: DependencyPlan,
    metadata: PackagingMetadata,
    package_icon_data: bytes | None,
    emit: EventEmitter,
) -> Path:
    _prepare_build_workspace()
    try:
        package_icon_path = _materialize_package_icon(plan, package_icon_data)
        emit("log", _package_report(plan, dependency_plan, metadata, package_icon_path))
        emit("status", "애플리케이션 로컬 VC Runtime 확인 중...")
        runtime_plan = resolve_runtime_payloads(plan, dependency_plan, emit)

        toolchain = Toolchain(emit)
        emit("status", "WiX Toolset 준비 중...")
        wix = toolchain.ensure_wix()
        toolchain.ensure_extension(wix, WIX_UI_EXTENSION)
        if metadata.remove_on_uninstall:
            toolchain.ensure_extension(wix, WIX_UTIL_EXTENSION)

        return _build_msi(
            plan,
            metadata,
            runtime_plan,
            package_icon_path,
            wix,
            toolchain,
            emit,
        )
    finally:
        _cleanup_build_workspace(emit)
