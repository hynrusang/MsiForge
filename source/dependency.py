from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .errors import BuildFailure
from .pe import read_pe_imports
from .project import TARGET_DIR


REDISTRIBUTABLE_PREFIXES = ("vcredist", "vc_redist")
ANALYZED_PE_SUFFIXES = {".exe", ".dll"}

@dataclass(frozen=True)
class DependencyRequirement:
    family: str
    architecture: str
    imports: tuple[str, ...]
    source_files: tuple[Path, ...]

    @property
    def display_name(self) -> str:
        labels = {
            "vc10": "Microsoft Visual C++ 2010",
            "vc11": "Microsoft Visual C++ 2012",
            "vc12": "Microsoft Visual C++ 2013",
            "vc14": "Microsoft Visual C++ v14 (2015+)",
        }
        return f"{labels[self.family]} {self.architecture}"


@dataclass(frozen=True)
class DependencyPlan:
    requirements: tuple[DependencyRequirement, ...]
    scanned_pe_files: int
    warnings: tuple[str, ...]


def runtime_family(dll_name: str) -> str | None:
    name = dll_name.casefold()
    exact = {
        "msvcr100.dll": "vc10",
        "msvcp100.dll": "vc10",
        "concrt100.dll": "vc10",
        "vcomp100.dll": "vc10",
        "atl100.dll": "vc10",
        "msvcr110.dll": "vc11",
        "msvcp110.dll": "vc11",
        "concrt110.dll": "vc11",
        "vcomp110.dll": "vc11",
        "atl110.dll": "vc11",
        "msvcr120.dll": "vc12",
        "msvcp120.dll": "vc12",
        "concrt120.dll": "vc12",
        "vcomp120.dll": "vc12",
        "atl120.dll": "vc12",
        "concrt140.dll": "vc14",
        "vcomp140.dll": "vc14",
    }
    if name in exact:
        return exact[name]
    if name.startswith("mfc100") and name.endswith(".dll"):
        return "vc10"
    if name.startswith("mfc110") and name.endswith(".dll"):
        return "vc11"
    if name.startswith("mfc120") and name.endswith(".dll"):
        return "vc12"
    if name.startswith("mfc140") and name.endswith(".dll"):
        return "vc14"
    if name.startswith("msvcp140") and name.endswith(".dll"):
        return "vc14"
    if name.startswith("vcruntime140") and name.endswith(".dll"):
        return "vc14"
    return None


def debug_runtime_family(dll_name: str) -> str | None:
    name = dll_name.casefold()
    if not name.endswith(".dll"):
        return None
    stem = name[:-4]
    if not stem.endswith("d"):
        return None
    return runtime_family(stem[:-1] + ".dll")


def _is_redistributable_installer(path: Path) -> bool:
    name = path.name.casefold().replace("-", "_")
    return any(name.startswith(prefix) for prefix in REDISTRIBUTABLE_PREFIXES)


def analyze_dependencies() -> DependencyPlan:
    if not TARGET_DIR.is_dir():
        raise BuildFailure(f"target 폴더가 없습니다: {TARGET_DIR}")

    candidates = sorted(
        (
            path
            for path in TARGET_DIR.rglob("*")
            if path.is_file()
            and path.suffix.casefold() in ANALYZED_PE_SUFFIXES
            and not _is_redistributable_installer(path)
        ),
        key=lambda path: path.relative_to(TARGET_DIR).as_posix().casefold(),
    )

    grouped_imports: dict[tuple[str, str], set[str]] = {}
    grouped_files: dict[tuple[str, str], set[Path]] = {}
    warnings: list[str] = []
    scanned = 0

    for path in candidates:
        relative = path.relative_to(TARGET_DIR)
        info = read_pe_imports(path)
        scanned += 1

        for imported in info.imports:
            debug_family = debug_runtime_family(imported)
            if debug_family is not None:
                raise BuildFailure(
                    f"{relative}: 재배포할 수 없는 Visual C++ Debug Runtime import "
                    f"'{imported}'를 발견했습니다. Release 구성으로 빌드한 실행 파일을 넣어 주세요."
                )
            family = runtime_family(imported)
            if family is None:
                if imported.startswith("mfc13"):
                    warnings.append(
                        f"{relative}: 알 수 없는 MFC 13x 계열 import '{imported}'를 발견했습니다. "
                        "실제 DLL 이름을 확인해 주세요."
                    )
                continue
            key = (family, info.architecture)
            grouped_imports.setdefault(key, set()).add(imported)
            grouped_files.setdefault(key, set()).add(relative)

    family_order = {"vc10": 10, "vc11": 11, "vc12": 12, "vc14": 14}
    arch_order = {"x86": 0, "x64": 1, "arm64": 2}
    requirements = tuple(
        DependencyRequirement(
            family=family,
            architecture=architecture,
            imports=tuple(sorted(grouped_imports[(family, architecture)])),
            source_files=tuple(
                sorted(grouped_files[(family, architecture)], key=lambda path: path.as_posix().casefold())
            ),
        )
        for family, architecture in sorted(
            grouped_imports,
            key=lambda key: (family_order.get(key[0], 999), arch_order.get(key[1], 999)),
        )
    )
    return DependencyPlan(
        requirements=requirements,
        scanned_pe_files=scanned,
        warnings=tuple(dict.fromkeys(warnings)),
    )
