from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .dependency import DependencyPlan, DependencyRequirement
from .errors import BuildFailure
from .package import AppPayload, PackagePlan


EventEmitter = Callable[[str, str], None]

_COMPONENT_SUFFIX = {
    "crt": "CRT",
    "mfc": "MFC",
    "openmp": "OPENMP",
    "atl": "ATL",
}
_FAMILY_TOOLSET = {
    "vc10": "100",
    "vc11": "110",
    "vc12": "120",
}
_LEGACY_VS_VERSION = {
    "vc10": "10.0",
    "vc11": "11.0",
    "vc12": "12.0",
}


@dataclass(frozen=True)
class ResolvedRuntime:
    redist_root: Path
    components: tuple[str, ...]
    files: tuple[Path, ...]


@dataclass(frozen=True)
class RuntimePayload:
    source_path: Path
    destination_relative: Path
    app_key: str | None


@dataclass(frozen=True)
class RuntimePayloadPlan:
    payloads: tuple[RuntimePayload, ...]


EMPTY_RUNTIME_PAYLOAD_PLAN = RuntimePayloadPlan(())


def runtime_component(dll_name: str) -> str:
    name = dll_name.casefold()
    if name.startswith("mfc"):
        return "mfc"
    if name.startswith("vcomp"):
        return "openmp"
    if name.startswith("atl"):
        return "atl"
    return "crt"


def required_components(requirement: DependencyRequirement) -> tuple[str, ...]:
    # MFC/OpenMP/ATL binaries themselves depend on the matching CRT. Keeping CRT
    # mandatory for every supported VC family also makes indirect runtime imports
    # deterministic instead of relying on whichever global redist happens to exist.
    components = {"crt"}
    components.update(runtime_component(name) for name in requirement.imports)
    order = {"crt": 0, "mfc": 1, "openmp": 2, "atl": 3}
    return tuple(sorted(components, key=order.__getitem__))


def _normalize_root(path: Path) -> Path | None:
    try:
        resolved = path.expanduser().resolve()
    except OSError:
        resolved = path.expanduser()
    return resolved if resolved.is_dir() else None


def _add_root(values: list[Path], seen: set[str], path: Path) -> None:
    root = _normalize_root(path)
    if root is None:
        return
    key = str(root).casefold()
    if key in seen:
        return
    seen.add(key)
    values.append(root)


def _add_modern_roots(values: list[Path], seen: set[str], vc_dir: Path) -> None:
    for relative in (Path("Redist/MSVC"), Path("redist/MSVC")):
        base = vc_dir / relative
        if not base.is_dir():
            continue
        for candidate in base.iterdir():
            if candidate.is_dir():
                _add_root(values, seen, candidate)


def _program_files_roots() -> tuple[Path, ...]:
    raw = (
        os.environ.get("ProgramW6432"),
        os.environ.get("ProgramFiles"),
        os.environ.get("ProgramFiles(x86)"),
    )
    values: list[Path] = []
    seen: set[str] = set()
    for value in raw:
        if not value:
            continue
        path = Path(value)
        key = str(path).casefold()
        if key not in seen:
            seen.add(key)
            values.append(path)
    return tuple(values)


def _vswhere_path() -> Path | None:
    program_files_x86 = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))
    candidate = program_files_x86 / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    return candidate if candidate.is_file() else None


def _visual_studio_installations() -> tuple[Path, ...]:
    vswhere = _vswhere_path()
    if vswhere is None:
        return ()
    try:
        result = subprocess.run(
            [str(vswhere), "-products", "*", "-property", "installationPath"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return ()
    if result.returncode != 0:
        return ()

    values: list[Path] = []
    seen: set[str] = set()
    for line in result.stdout.splitlines():
        value = line.strip()
        if not value:
            continue
        path = Path(value)
        if not path.is_dir():
            continue
        key = str(path.resolve()).casefold()
        if key in seen:
            continue
        seen.add(key)
        values.append(path)
    return tuple(values)


def candidate_redist_roots(family: str) -> tuple[Path, ...]:
    values: list[Path] = []
    seen: set[str] = set()

    explicit = os.environ.get("VCToolsRedistDir")
    if explicit and family == "vc14":
        _add_root(values, seen, Path(explicit))

    vc_install = os.environ.get("VCINSTALLDIR")
    if vc_install:
        vc_dir = Path(vc_install)
        if family == "vc14":
            _add_modern_roots(values, seen, vc_dir)
        _add_root(values, seen, vc_dir / "redist")
        _add_root(values, seen, vc_dir / "Redist")

    vs_install = os.environ.get("VSINSTALLDIR")
    if vs_install:
        vc_dir = Path(vs_install) / "VC"
        if family == "vc14":
            _add_modern_roots(values, seen, vc_dir)
        _add_root(values, seen, vc_dir / "redist")
        _add_root(values, seen, vc_dir / "Redist")

    if family == "vc14":
        for installation in _visual_studio_installations():
            _add_modern_roots(values, seen, installation / "VC")

    for program_files in _program_files_roots():
        if family == "vc14":
            modern_base = program_files / "Microsoft Visual Studio"
            if modern_base.is_dir():
                for year in modern_base.iterdir():
                    if not year.is_dir():
                        continue
                    for edition in year.iterdir():
                        if edition.is_dir():
                            _add_modern_roots(values, seen, edition / "VC")
            _add_root(
                values,
                seen,
                program_files / "Microsoft Visual Studio 14.0" / "VC" / "redist",
            )
        else:
            legacy_version = _LEGACY_VS_VERSION.get(family)
            if legacy_version:
                _add_root(
                    values,
                    seen,
                    program_files
                    / f"Microsoft Visual Studio {legacy_version}"
                    / "VC"
                    / "redist",
                )

    return tuple(sorted(values, key=lambda path: (_root_score(path), str(path).casefold()), reverse=True))


def _root_score(path: Path) -> tuple[int, ...]:
    for part in reversed(path.parts):
        if re.fullmatch(r"\d+(?:\.\d+)+", part):
            return tuple(int(value) for value in part.split("."))
        match = re.search(r"Visual Studio\s+(\d+(?:\.\d+)*)", part, re.IGNORECASE)
        if match:
            return tuple(int(value) for value in match.group(1).split("."))
    return (0,)


def _redist_version_label(path: Path) -> str:
    score = _root_score(path)
    return ".".join(str(value) for value in score) if score != (0,) else "unknown"


def _toolset_matches(family: str, toolset: str) -> bool:
    if family == "vc14":
        return bool(re.fullmatch(r"14\d", toolset))
    return toolset == _FAMILY_TOOLSET.get(family)


def _component_directory(
    redist_root: Path,
    family: str,
    architecture: str,
    component: str,
) -> Path | None:
    arch_root = redist_root / architecture
    if not arch_root.is_dir():
        return None

    suffix = _COMPONENT_SUFFIX[component]
    pattern = re.compile(rf"^Microsoft\.VC(?P<toolset>\d+)\.{suffix}$", re.IGNORECASE)
    matches: list[tuple[int, Path]] = []
    for child in arch_root.iterdir():
        if not child.is_dir():
            continue
        match = pattern.match(child.name)
        if not match or not _toolset_matches(family, match.group("toolset")):
            continue
        matches.append((int(match.group("toolset")), child))
    if not matches:
        return None
    matches.sort(key=lambda item: (item[0], item[1].name.casefold()), reverse=True)
    return matches[0][1]


def _component_imports(requirement: DependencyRequirement, component: str) -> tuple[str, ...]:
    return tuple(name for name in requirement.imports if runtime_component(name) == component)


def _resolve_from_root(
    requirement: DependencyRequirement,
    redist_root: Path,
) -> ResolvedRuntime | None:
    components = required_components(requirement)
    component_files: dict[str, tuple[Path, ...]] = {}
    for component in components:
        directory = _component_directory(
            redist_root,
            requirement.family,
            requirement.architecture,
            component,
        )
        if directory is None:
            return None
        files = tuple(
            sorted(
                (path for path in directory.iterdir() if path.is_file() and path.suffix.casefold() == ".dll"),
                key=lambda path: path.name.casefold(),
            )
        )
        if not files:
            return None
        available = {path.name.casefold() for path in files}
        if any(name.casefold() not in available for name in _component_imports(requirement, component)):
            return None
        component_files[component] = files

    merged: list[Path] = []
    seen_names: set[str] = set()
    for component in components:
        for path in component_files[component]:
            key = path.name.casefold()
            if key in seen_names:
                continue
            seen_names.add(key)
            merged.append(path)
    return ResolvedRuntime(
        redist_root=redist_root,
        components=components,
        files=tuple(merged),
    )


def resolve_runtime(requirement: DependencyRequirement) -> ResolvedRuntime:
    roots = candidate_redist_roots(requirement.family)
    for root in roots:
        resolved = _resolve_from_root(requirement, root)
        if resolved is not None:
            return resolved

    components = ", ".join(required_components(requirement))
    searched = "\n".join(f"- {path}" for path in roots) if roots else "- 발견된 공식 VC Redist 경로 없음"
    raise BuildFailure(
        f"{requirement.display_name} app-local Runtime 파일을 찾지 못했습니다.\n"
        f"필요 구성: {components}\n\n"
        "Visual Studio 또는 Build Tools의 C++ 도구가 설치되어 있어야 하며, "
        "MSI Forge는 공식 VC\\Redist 디렉터리만 사용합니다.\n"
        "검색한 경로:\n"
        f"{searched}"
    )


def _source_belongs_to_app(source: Path, app: AppPayload) -> bool:
    root = app.root_relative
    if root == Path("."):
        return True
    return source == root or root in source.parents


def _runtime_destinations(
    plan: PackagePlan,
    requirement: DependencyRequirement,
) -> tuple[tuple[Path, str | None], ...]:
    if plan.mode == "single":
        return ((Path("."), plan.apps[0].key),)

    matched_keys: set[str] = set()
    has_common_source = False
    for source in requirement.source_files:
        owners = [app for app in plan.apps if _source_belongs_to_app(source, app)]
        if not owners:
            has_common_source = True
            continue
        for app in owners:
            matched_keys.add(app.key)

    apps = tuple(plan.apps) if has_common_source else tuple(
        app for app in plan.apps if app.key in matched_keys
    )
    if not apps:
        apps = tuple(plan.apps)

    return tuple((app.root_relative, app.key) for app in apps)


def resolve_runtime_payloads(
    plan: PackagePlan,
    dependency_plan: DependencyPlan,
    emit: EventEmitter,
) -> RuntimePayloadPlan:
    if not dependency_plan.requirements:
        emit("log", "[VC Runtime] app-local payload가 필요하지 않습니다.\n")
        return EMPTY_RUNTIME_PAYLOAD_PLAN

    mismatched = [
        requirement
        for requirement in dependency_plan.requirements
        if requirement.architecture != plan.architecture
    ]
    if mismatched:
        details = ", ".join(requirement.display_name for requirement in mismatched)
        raise BuildFailure(
            "app-local VC Runtime은 같은 설치 폴더에 서로 다른 아키텍처의 동일 DLL 이름을 "
            "안전하게 공존시킬 수 없습니다.\n"
            f"패키지 아키텍처: {plan.architecture}\n"
            f"다른 아키텍처 요구사항: {details}"
        )

    payloads: list[RuntimePayload] = []
    destination_sources: dict[str, Path] = {}

    for requirement in dependency_plan.requirements:
        emit("status", f"{requirement.display_name} app-local Runtime을 찾고 있습니다.")
        resolved = resolve_runtime(requirement)
        emit(
            "log",
            f"[VC Runtime] {requirement.display_name}\n"
            f"  source root : {resolved.redist_root}\n"
            f"  source ver. : {_redist_version_label(resolved.redist_root)}\n"
            f"  components  : {', '.join(resolved.components)}\n"
            f"  DLL files   : {len(resolved.files)}\n",
        )

        for destination_root, app_key in _runtime_destinations(plan, requirement):
            for source_path in resolved.files:
                destination = destination_root / source_path.name
                destination_key = destination.as_posix().casefold()
                previous = destination_sources.get(destination_key)
                if previous is not None:
                    if previous.resolve() != source_path.resolve():
                        raise BuildFailure(
                            "서로 다른 VC Runtime 파일이 같은 app-local 설치 경로를 요구합니다.\n"
                            f"설치 경로: {destination}\n"
                            f"첫 번째: {previous}\n"
                            f"두 번째: {source_path}"
                        )
                    continue
                destination_sources[destination_key] = source_path
                payloads.append(
                    RuntimePayload(
                        source_path=source_path,
                        destination_relative=destination,
                        app_key=app_key,
                    )
                )

    return RuntimePayloadPlan(payloads=tuple(payloads))
