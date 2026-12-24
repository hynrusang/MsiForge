from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

from .build import build_installer
from .config import BuildConfig, install_path_text, load_config
from .dependency import DependencyPlan
from .errors import BuildFailure
from .icon import load_package_icon, preview_data_url
from .metadata import PackagingMetadata
from .package import (
    PackagePlan,
    detect_package_mode,
    guid_text,
    resolve_upgrade_code,
    single_executable_names,
)
from .planning import prepare_build_inputs
from .project import WEB_INDEX
from .settings import load_upgrade_code_settings, save_upgrade_code_settings


class ForgeApi:
    """Expose package analysis, build operations and native shell dialogs to the Web UI."""

    def __init__(self, config: BuildConfig) -> None:
        self._window: Any
        self._config = config
        self._lock = threading.Lock()
        self._building = False
        self._status = "준비"
        self._logs: list[str] = []
        self._output_path: Path | None = None
        self._error: str | None = None
        self._package_icon: tuple[str, bytes] | None = None

    def _bind_window(self, window: Any) -> None:
        self._window = window

    def _is_building(self) -> bool:
        with self._lock:
            return self._building

    def get_upgrade_code_settings(self) -> dict[str, Any]:
        try:
            settings = load_upgrade_code_settings()
            return {
                "ok": True,
                "upgradeCode": {
                    "automatic": settings.automatic,
                    "manualValue": settings.manual_value,
                },
            }
        except BuildFailure as error:
            return {"ok": False, "message": str(error)}
        except Exception as error:
            return self._unexpected(error)

    def analyze(
        self,
        mode: str,
        single_executable: str | None,
        install_layout: str,
        upgrade_code_automatic: bool,
        manual_upgrade_code: str,
    ) -> dict[str, Any]:
        try:
            plan, dependencies, metadata = self._prepare_build_inputs(
                mode,
                single_executable,
                install_layout,
                upgrade_code_automatic,
                manual_upgrade_code,
            )
            return {
                "ok": True,
                "analysis": self._analysis_payload(plan, dependencies, metadata),
                "singleExecutables": list(single_executable_names()),
            }
        except BuildFailure as error:
            return {
                "ok": False,
                "message": str(error),
                "singleExecutables": list(single_executable_names()),
                "controlMode": self._control_mode(mode),
            }
        except Exception as error:
            return self._unexpected(error)

    def save_upgrade_code_settings(
        self,
        automatic: bool,
        manual_value: str,
    ) -> dict[str, Any]:
        try:
            settings = save_upgrade_code_settings(automatic, manual_value)
            return {
                "ok": True,
                "upgradeCode": {
                    "automatic": settings.automatic,
                    "manualValue": settings.manual_value,
                },
            }
        except BuildFailure as error:
            return {"ok": False, "message": str(error)}
        except Exception as error:
            return self._unexpected(error)

    def select_package_icon(self) -> dict[str, Any]:
        try:
            import webview

            selected = self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                allow_multiple=False,
                file_types=("아이콘 파일 (*.ico)",),
            )
            if not selected:
                return {"ok": True, "selected": False}

            path, icon_data = load_package_icon(Path(selected[0]))
            with self._lock:
                self._package_icon = (path.name, icon_data)
            return {
                "ok": True,
                "selected": True,
                "icon": {
                    "filename": path.name,
                    "preview": preview_data_url(icon_data),
                },
            }
        except BuildFailure as error:
            return {"ok": False, "message": str(error)}
        except Exception as error:
            return self._unexpected(error)

    def start_build(
        self,
        mode: str,
        single_executable: str | None,
        install_layout: str,
        upgrade_code_automatic: bool,
        manual_upgrade_code: str,
    ) -> dict[str, Any]:
        with self._lock:
            if self._building:
                return {"ok": False, "message": "이미 MSI 빌드가 진행 중입니다."}
            self._building = True
            package_icon = self._package_icon

        try:
            plan, dependencies, metadata = self._prepare_build_inputs(
                mode,
                single_executable,
                install_layout,
                upgrade_code_automatic,
                manual_upgrade_code,
            )
        except BuildFailure as error:
            with self._lock:
                self._building = False
            return {"ok": False, "message": str(error)}
        except Exception as error:
            with self._lock:
                self._building = False
            return self._unexpected(error)

        package_icon_data = (
            package_icon[1]
            if plan.mode == "suite" and package_icon is not None
            else None
        )
        with self._lock:
            self._status = "MSI 빌드를 시작합니다..."
            self._logs = []
            self._output_path = None
            self._error = None

        threading.Thread(
            target=self._build_worker,
            args=(plan, dependencies, metadata, package_icon_data),
            name="MsiForgeWorker",
            daemon=True,
        ).start()
        return {"ok": True}

    def get_build_state(self, log_offset: int) -> dict[str, Any]:
        with self._lock:
            return {
                "building": self._building,
                "status": self._status,
                "log": "".join(self._logs[log_offset:]),
                "nextLogOffset": len(self._logs),
                "outputPath": str(self._output_path) if self._output_path else None,
                "error": self._error,
            }

    def open_output(self) -> dict[str, Any]:
        try:
            with self._lock:
                output_path = self._output_path
            path = output_path.parent if output_path else self._config.output_dir
            path.mkdir(parents=True, exist_ok=True)
            os.startfile(path)  # type: ignore[attr-defined]
            return {"ok": True}
        except BuildFailure as error:
            return {"ok": False, "message": str(error)}
        except Exception as error:
            return self._unexpected(error)

    def close_app(self) -> dict[str, Any]:
        if self._is_building():
            return {"ok": False, "message": "MSI 빌드 중에는 창을 닫을 수 없습니다."}
        self._window.destroy()
        return {"ok": True}

    def _prepare_build_inputs(
        self,
        mode: str,
        single_executable: str | None,
        install_layout: str,
        upgrade_code_automatic: bool,
        manual_upgrade_code: str,
    ) -> tuple[PackagePlan, DependencyPlan, PackagingMetadata]:
        upgrade_code = resolve_upgrade_code(
            self._config.name,
            upgrade_code_automatic,
            manual_upgrade_code,
        )
        return prepare_build_inputs(
            self._config,
            upgrade_code,
            mode,
            single_executable,
            install_layout,
        )

    def _control_mode(self, requested_mode: str) -> str | None:
        if requested_mode != "auto":
            return requested_mode
        try:
            return detect_package_mode()
        except BuildFailure:
            return None

    def _analysis_payload(
        self,
        plan: PackagePlan,
        dependencies: DependencyPlan,
        metadata: PackagingMetadata,
    ) -> dict[str, Any]:
        return {
            "resolvedMode": plan.mode,
            "name": plan.name,
            "outputFilename": plan.output_filename,
            "version": plan.version,
            "architecture": plan.architecture,
            "culture": plan.culture,
            "upgradeCode": guid_text(plan.upgrade_code),
            "productCode": guid_text(plan.product_code),
            "installPath": f"Program Files\\{install_path_text(plan.install_path)}",
            "installLayout": plan.install_layout,
            "apps": [
                {
                    "title": app.title,
                    "executable": app.executable_relative.as_posix(),
                    "fileVersion": app.file_version,
                }
                for app in plan.apps
            ],
            "metadata": {
                "documents": [
                    {
                        "filename": document.source_relative.name,
                        "removeOnUninstall": list(document.remove_on_uninstall),
                    }
                    for document in metadata.documents
                ],
                "removeOnUninstall": list(metadata.remove_on_uninstall),
            },
            "runtime": {
                "deployment": "application-local",
                "scannedPeFiles": dependencies.scanned_pe_files,
                "requirements": [
                    {
                        "displayName": requirement.display_name,
                        "sourceFiles": [path.as_posix() for path in requirement.source_files],
                        "imports": list(requirement.imports),
                    }
                    for requirement in dependencies.requirements
                ],
                "warnings": list(dependencies.warnings),
            },
        }

    def _build_worker(
        self,
        plan: PackagePlan,
        dependencies: DependencyPlan,
        metadata: PackagingMetadata,
        package_icon_data: bytes | None,
    ) -> None:
        try:
            output_path = build_installer(
                plan,
                dependencies,
                metadata,
                package_icon_data,
                self._emit,
            )
            with self._lock:
                self._output_path = output_path
                self._status = "MSI 빌드가 완료되었습니다."
                self._building = False
        except BuildFailure as error:
            self._finish_error(str(error))
        except Exception as error:
            self._finish_error(f"내부 오류: {type(error).__name__}: {error}")

    def _finish_error(self, message: str) -> None:
        with self._lock:
            self._logs.append(f"\n[ERROR]\n{message}\n")
            self._error = message
            self._status = "MSI 빌드에 실패했습니다."
            self._building = False

    def _emit(self, event: str, value: str) -> None:
        with self._lock:
            if event == "status":
                self._status = value
            elif event == "log":
                self._logs.append(value)

    @staticmethod
    def _unexpected(error: Exception) -> dict[str, Any]:
        return {
            "ok": False,
            "message": f"내부 오류: {type(error).__name__}: {error}",
        }


class MsiForgeApp:
    """Own the immutable config, pywebview window and MSI Forge API lifetime."""

    def __init__(self) -> None:
        self._config = load_config()
        self._api = ForgeApi(self._config.build)

    def launch(self) -> None:
        if not WEB_INDEX.is_file():
            raise BuildFailure(f"Web UI entry point was not found: {WEB_INDEX}")

        import webview

        window_config = self._config.window
        window = webview.create_window(
            self._config.name,
            str(WEB_INDEX),
            js_api=self._api,
            width=window_config.width,
            height=window_config.height,
            min_size=(window_config.min_width, window_config.min_height),
            background_color=window_config.background_color,
            text_select=True,
        )
        self._api._bind_window(window)
        window.events.closing += self._on_closing
        webview.start(gui="edgechromium", http_server=True, private_mode=True)

    def _on_closing(self) -> bool | None:
        if self._api._is_building():
            return False
        return None
