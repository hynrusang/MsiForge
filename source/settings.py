from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from typing import Any

from .errors import BuildFailure
from .project import SETTINGS_FILE


_SETTINGS_LOCK = threading.Lock()


@dataclass(frozen=True)
class UpgradeCodeSettings:
    automatic: bool
    manual_value: str


def _read_document() -> dict[str, Any]:
    try:
        document = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except OSError as error:
        raise BuildFailure(f"사용자 설정을 읽지 못했습니다: {SETTINGS_FILE}") from error
    except json.JSONDecodeError as error:
        raise BuildFailure(
            f"사용자 설정 JSON 형식이 올바르지 않습니다: {SETTINGS_FILE}\n"
            f"line {error.lineno}, column {error.colno}"
        ) from error
    if not isinstance(document, dict):
        raise BuildFailure("사용자 설정의 최상위 값은 object여야 합니다.")
    return document


def _write_document(document: dict[str, Any]) -> None:
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = SETTINGS_FILE.with_suffix(SETTINGS_FILE.suffix + ".tmp")
    try:
        temporary.write_text(
            json.dumps(document, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, SETTINGS_FILE)
    except OSError as error:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise BuildFailure(f"사용자 설정을 저장하지 못했습니다: {SETTINGS_FILE}") from error


def load_upgrade_code_settings() -> UpgradeCodeSettings:
    with _SETTINGS_LOCK:
        if not SETTINGS_FILE.exists():
            return UpgradeCodeSettings(automatic=True, manual_value="")
        document = _read_document()

    upgrade_code = document.get("upgradeCode")
    if not isinstance(upgrade_code, dict):
        raise BuildFailure("사용자 설정에 upgradeCode object가 필요합니다.")

    automatic = upgrade_code.get("automatic")
    manual_value = upgrade_code.get("manualValue")
    if not isinstance(automatic, bool):
        raise BuildFailure("사용자 설정 upgradeCode.automatic은 true 또는 false여야 합니다.")
    if not isinstance(manual_value, str):
        raise BuildFailure("사용자 설정 upgradeCode.manualValue는 문자열이어야 합니다.")

    return UpgradeCodeSettings(automatic=automatic, manual_value=manual_value)


def save_upgrade_code_settings(
    automatic: bool,
    manual_value: str,
) -> UpgradeCodeSettings:
    settings = UpgradeCodeSettings(
        automatic=automatic,
        manual_value=manual_value.strip(),
    )
    with _SETTINGS_LOCK:
        _write_document(_document(settings))
    return settings


def _document(settings: UpgradeCodeSettings) -> dict[str, Any]:
    return {
        "upgradeCode": {
            "automatic": settings.automatic,
            "manualValue": settings.manual_value,
        }
    }
