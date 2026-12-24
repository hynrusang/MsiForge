from __future__ import annotations

import json
import locale
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import BuildFailure
from .project import CONFIG_FILE, ROOT_DIR, TARGET_DIR


_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}
_ROOT_KEYS = {"app", "package", "paths", "shortcuts", "installer", "ui"}
_APP_KEYS = {"name"}
_PACKAGE_KEYS = {"name", "version", "publisher"}
_PATH_KEYS = {"install_path", "output"}
_SHORTCUT_KEYS = {"desktop", "start_menu"}
_INSTALLER_KEYS = {"culture"}
_UI_KEYS = {"window"}
_WINDOW_KEYS = {"width", "height", "min_width", "min_height", "background_color"}


def _windows_culture_ids() -> dict[str, tuple[str, str]]:
    cultures: dict[str, tuple[str, str]] = {}
    for language_id, value in sorted(locale.windows_locale.items()):
        culture = value.replace("_", "-")
        cultures.setdefault(culture.casefold(), (culture, str(language_id)))
    return cultures


_WINDOWS_CULTURE_IDS = _windows_culture_ids()


@dataclass(frozen=True)
class BuildConfig:
    name: str
    version: str
    publisher: str
    install_path: tuple[str, ...]
    output_dir: Path
    desktop_shortcut: bool
    start_menu_shortcut: bool
    culture: str


@dataclass(frozen=True)
class WindowConfig:
    width: int
    height: int
    min_width: int
    min_height: int
    background_color: str


@dataclass(frozen=True)
class AppConfig:
    name: str
    build: BuildConfig
    window: WindowConfig


def normalize_version(value: str) -> str:
    parts = value.strip().split(".")
    if not 1 <= len(parts) <= 4 or not all(part.isdigit() for part in parts):
        raise BuildFailure("package.version must use a numeric form such as 1.0.0 or 1.0.0.0.")

    numbers = [int(part) for part in parts]
    if len(numbers) == 4:
        if numbers[3] != 0:
            raise BuildFailure(
                "Windows Installer does not use the fourth version field for upgrade comparison. "
                "Use 0 for the fourth field and increase major.minor.build for a release update."
            )
        numbers = numbers[:3]

    numbers.extend([0] * (3 - len(numbers)))
    major, minor, build = numbers
    if major > 255 or minor > 255 or build > 65535:
        raise BuildFailure("MSI version range is major/minor 0-255 and build 0-65535.")
    return f"{major}.{minor}.{build}"


def safe_segment(value: str, field_name: str) -> str:
    value = value.strip()
    reserved_name = value.split(".", 1)[0].upper()
    if (
        not value
        or value in (".", "..")
        or re.search(r'[<>:"/\\|?*]', value)
        or value.endswith((".", " "))
        or reserved_name in _WINDOWS_RESERVED_NAMES
    ):
        raise BuildFailure(f"{field_name} contains a name that Windows cannot use: {value!r}")
    return value


def normalize_package_name(value: str) -> str:
    return safe_segment(value, "package.name")


def normalize_install_path(value: str) -> tuple[str, ...]:
    normalized = value.strip().replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise BuildFailure("paths.install_path must be relative to Program Files.")

    raw_parts = normalized.split("/")
    if not raw_parts or any(not part.strip() for part in raw_parts):
        raise BuildFailure("paths.install_path cannot contain an empty directory segment.")

    return tuple(
        safe_segment(part, f"paths.install_path[{index}]")
        for index, part in enumerate(raw_parts)
    )


def install_path_text(parts: tuple[str, ...]) -> str:
    return "\\".join(parts)


def normalize_culture(value: str) -> str:
    normalized = value.strip().replace("_", "-")
    result = _WINDOWS_CULTURE_IDS.get(normalized.casefold())
    if result is None:
        raise BuildFailure(
            f"installer.culture is not a recognized Windows culture: {value!r}. "
            "Use a culture such as en-US, ko-KR, fr-FR, ja-JP, or de-DE."
        )
    return result[0]


def msi_language_id(culture: str) -> str:
    result = _WINDOWS_CULTURE_IDS.get(culture.casefold())
    if result is None:
        raise BuildFailure(f"Windows language ID is not known for culture: {culture}")
    return result[1]


def _read_raw_config() -> dict[str, Any]:
    try:
        raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise BuildFailure(f"Configuration file was not found: {CONFIG_FILE}") from error
    except json.JSONDecodeError as error:
        raise BuildFailure(
            f"config.json syntax error at line {error.lineno}, column {error.colno}."
        ) from error
    except OSError as error:
        raise BuildFailure(f"Configuration file could not be read: {CONFIG_FILE}") from error
    if not isinstance(raw, dict):
        raise BuildFailure("The root value of config.json must be an object.")
    _reject_unknown_keys(raw, _ROOT_KEYS, "config.json")
    return raw


def _reject_unknown_keys(value: dict[str, Any], allowed: set[str], context: str) -> None:
    unknown = sorted(set(value) - allowed)
    if unknown:
        names = ", ".join(unknown)
        raise BuildFailure(f"{context} contains unsupported key(s): {names}")


def _require_section(
    raw: dict[str, Any],
    section: str,
    allowed_keys: set[str],
) -> dict[str, Any]:
    value = raw.get(section)
    if not isinstance(value, dict):
        raise BuildFailure(f"config.json requires the '{section}' object.")
    _reject_unknown_keys(value, allowed_keys, f"config.json.{section}")
    missing = sorted(allowed_keys - set(value))
    if missing:
        names = ", ".join(f"{section}.{key}" for key in missing)
        raise BuildFailure(f"config.json requires: {names}")
    return value


def _validate_output_dir(output_dir: Path) -> None:
    target = TARGET_DIR.resolve()
    output = output_dir.resolve()
    if output == target or target in output.parents:
        raise BuildFailure(
            "paths.output cannot be target or a directory below target. "
            "Use a separate directory such as installer_output."
        )


def _parse_window_config(raw: dict[str, Any]) -> WindowConfig:
    ui = raw.get("ui", {})
    if not isinstance(ui, dict):
        raise BuildFailure("config.json.ui must be an object when provided.")
    _reject_unknown_keys(ui, _UI_KEYS, "config.json.ui")

    window = ui.get("window", {})
    if not isinstance(window, dict):
        raise BuildFailure("config.json.ui.window must be an object when provided.")
    _reject_unknown_keys(window, _WINDOW_KEYS, "config.json.ui.window")

    values: dict[str, Any] = {
        "width": 1120,
        "height": 840,
        "min_width": 900,
        "min_height": 700,
        "background_color": "#0f172a",
        **window,
    }
    for key in ("width", "height", "min_width", "min_height"):
        if not isinstance(values[key], int) or values[key] < 400:
            raise BuildFailure(f"ui.window.{key} must be an integer of at least 400.")
    if not isinstance(values["background_color"], str) or not re.fullmatch(
        r"#[0-9A-Fa-f]{6}", values["background_color"]
    ):
        raise BuildFailure("ui.window.background_color must use #RRGGBB format.")
    return WindowConfig(**values)


def load_config() -> AppConfig:
    raw = _read_raw_config()
    app = _require_section(raw, "app", _APP_KEYS)
    package = _require_section(raw, "package", _PACKAGE_KEYS)
    paths = _require_section(raw, "paths", _PATH_KEYS)
    shortcuts = _require_section(raw, "shortcuts", _SHORTCUT_KEYS)
    installer = _require_section(raw, "installer", _INSTALLER_KEYS)

    app_name = app["name"]
    package_name = package["name"]
    version = package["version"]
    publisher = package["publisher"]
    install_path = paths["install_path"]
    output = paths["output"]
    culture = installer["culture"]

    if not isinstance(app_name, str) or not app_name.strip():
        raise BuildFailure("app.name must be a non-empty string.")
    if not isinstance(package_name, str) or not package_name.strip():
        raise BuildFailure("package.name must be a non-empty string.")
    if not isinstance(version, str) or not version.strip():
        raise BuildFailure("package.version must be a non-empty string.")
    if not isinstance(publisher, str) or not publisher.strip():
        raise BuildFailure("package.publisher must be a non-empty string.")
    if not isinstance(install_path, str) or not install_path.strip():
        raise BuildFailure("paths.install_path must be a non-empty relative path.")
    if not isinstance(output, str) or not output.strip():
        raise BuildFailure("paths.output must be a non-empty path.")
    if not isinstance(culture, str) or not culture.strip():
        raise BuildFailure("installer.culture must be a non-empty culture string.")

    for key in _SHORTCUT_KEYS:
        if not isinstance(shortcuts[key], bool):
            raise BuildFailure(f"shortcuts.{key} must be true or false.")

    output_path = Path(output.strip())
    output_dir = output_path if output_path.is_absolute() else ROOT_DIR / output_path
    _validate_output_dir(output_dir)

    return AppConfig(
        name=app_name.strip(),
        build=BuildConfig(
            name=normalize_package_name(package_name),
            version=normalize_version(version),
            publisher=publisher.strip(),
            install_path=normalize_install_path(install_path),
            output_dir=output_dir,
            desktop_shortcut=shortcuts["desktop"],
            start_menu_shortcut=shortcuts["start_menu"],
            culture=normalize_culture(culture),
        ),
        window=_parse_window_config(raw),
    )
