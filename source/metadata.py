from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import safe_segment
from .errors import BuildFailure
from .project import TARGET_DIR


METADATA_SCHEMA = "urn:msiforge:msi-builder:metadata"
_METADATA_KEYS = {"$schema", "remove_on_uninstall"}
_LOCAL_APP_DATA_PREFIX = "%LOCALAPPDATA%"


@dataclass(frozen=True)
class MetadataDocument:
    source_relative: Path
    remove_on_uninstall: tuple[str, ...]


@dataclass(frozen=True)
class PackagingMetadata:
    documents: tuple[MetadataDocument, ...]

    @property
    def source_files(self) -> tuple[Path, ...]:
        return tuple(document.source_relative for document in self.documents)

    @property
    def remove_on_uninstall(self) -> tuple[str, ...]:
        paths: list[str] = []
        seen: set[str] = set()
        for document in self.documents:
            for path in document.remove_on_uninstall:
                key = path.casefold()
                if key in seen:
                    continue
                seen.add(key)
                paths.append(path)
        return tuple(paths)


def _reject_unknown_keys(raw: dict[str, Any], source_relative: Path) -> None:
    unknown = sorted(set(raw) - _METADATA_KEYS)
    if unknown:
        names = ", ".join(unknown)
        raise BuildFailure(
            f"metadata 파일에 지원하지 않는 key가 있습니다: target\\{source_relative}\n{names}"
        )


def _normalize_remove_path(value: str, source_relative: Path, index: int) -> str:
    if value != value.strip():
        raise BuildFailure(
            "remove_on_uninstall 경로의 앞뒤 공백은 허용하지 않습니다.\n"
            f"파일: target\\{source_relative}\n"
            f"항목 {index + 1}: {value!r}"
        )

    normalized = value.replace("\\", "/")
    prefix = _LOCAL_APP_DATA_PREFIX + "/"
    if not normalized.casefold().startswith(prefix.casefold()):
        raise BuildFailure(
            "remove_on_uninstall은 %LOCALAPPDATA% 아래 경로만 지원합니다.\n"
            f"파일: target\\{source_relative}\n"
            f"항목 {index + 1}: {value!r}"
        )

    relative = normalized[len(prefix) :]
    if not relative or "%" in relative:
        raise BuildFailure(
            "remove_on_uninstall에는 %LOCALAPPDATA% 아래의 명시적인 하위 경로가 필요합니다.\n"
            f"파일: target\\{source_relative}\n"
            f"항목 {index + 1}: {value!r}"
        )

    raw_parts = relative.split("/")
    if any(not part.strip() for part in raw_parts):
        raise BuildFailure(
            "remove_on_uninstall 경로에 빈 directory segment가 있습니다.\n"
            f"파일: target\\{source_relative}\n"
            f"항목 {index + 1}: {value!r}"
        )

    parts_list: list[str] = []
    for part in raw_parts:
        context = f"target\\{source_relative}: remove_on_uninstall[{index}]"
        safe = safe_segment(part, context)
        if safe != part:
            raise BuildFailure(
                "remove_on_uninstall 경로 segment의 앞뒤 공백은 허용하지 않습니다.\n"
                f"파일: target\\{source_relative}\n"
                f"항목 {index + 1}: {value!r}"
            )
        parts_list.append(safe)
    parts = tuple(parts_list)
    return _LOCAL_APP_DATA_PREFIX + "\\" + "\\".join(parts)


def _parse_metadata_document(path: Path) -> MetadataDocument | None:
    source_relative = path.relative_to(TARGET_DIR)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError as error:
        raise BuildFailure(
            f"target 루트 JSON은 UTF-8이어야 합니다: target\\{source_relative}"
        ) from error
    except json.JSONDecodeError as error:
        raise BuildFailure(
            "target 루트 JSON parsing에 실패했습니다.\n"
            f"파일: target\\{source_relative}\n"
            f"위치: line {error.lineno}, column {error.colno}"
        ) from error
    except OSError as error:
        raise BuildFailure(f"target 루트 JSON을 읽을 수 없습니다: {path}") from error

    if not isinstance(raw, dict) or raw.get("$schema") != METADATA_SCHEMA:
        return None

    _reject_unknown_keys(raw, source_relative)
    if "remove_on_uninstall" not in raw:
        raise BuildFailure(
            f"metadata 파일에 remove_on_uninstall이 없습니다: target\\{source_relative}"
        )

    remove_values = raw["remove_on_uninstall"]
    if not isinstance(remove_values, list):
        raise BuildFailure(
            f"remove_on_uninstall은 문자열 배열이어야 합니다: target\\{source_relative}"
        )

    normalized_paths: list[str] = []
    seen: set[str] = set()
    for index, value in enumerate(remove_values):
        if not isinstance(value, str) or not value.strip():
            raise BuildFailure(
                "remove_on_uninstall의 각 항목은 비어 있지 않은 문자열이어야 합니다.\n"
                f"파일: target\\{source_relative}\n"
                f"항목: {index + 1}"
            )
        normalized = _normalize_remove_path(value, source_relative, index)
        key = normalized.casefold()
        if key in seen:
            continue
        seen.add(key)
        normalized_paths.append(normalized)

    return MetadataDocument(
        source_relative=source_relative,
        remove_on_uninstall=tuple(normalized_paths),
    )


def analyze_packaging_metadata() -> PackagingMetadata:
    if not TARGET_DIR.is_dir():
        raise BuildFailure(f"target 폴더가 없습니다: {TARGET_DIR}")

    documents: list[MetadataDocument] = []
    candidates = sorted(
        (path for path in TARGET_DIR.iterdir() if path.is_file() and path.suffix.casefold() == ".json"),
        key=lambda path: path.name.casefold(),
    )
    for path in candidates:
        document = _parse_metadata_document(path)
        if document is not None:
            documents.append(document)

    return PackagingMetadata(documents=tuple(documents))
