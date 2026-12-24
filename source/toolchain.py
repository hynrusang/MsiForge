from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from .errors import BuildFailure
from .project import TOOLS_DIR


DOTNET_SDK_MAJOR = 8
SUPPORTED_WIX_VERSION = "5.0.2"
WIX_UI_EXTENSION = "WixToolset.UI.wixext"
WIX_UTIL_EXTENSION = "WixToolset.Util.wixext"
EventEmitter = Callable[[str, str], None]


class Toolchain:
    def __init__(self, emit: EventEmitter) -> None:
        self.emit = emit

    def _find_supported_wix(self) -> Path | None:
        wix = TOOLS_DIR / "wix.exe"
        if not wix.is_file():
            return None
        try:
            return wix if self._wix_version(wix) == SUPPORTED_WIX_VERSION else None
        except (BuildFailure, OSError, subprocess.SubprocessError):
            return None

    def ensure_wix(self) -> Path:
        wix = self._find_supported_wix()
        if wix is not None:
            return wix

        dotnet = self._require_dotnet_sdk()
        TOOLS_DIR.mkdir(parents=True, exist_ok=True)

        existing = TOOLS_DIR / "wix.exe"
        self.emit("status", f"WiX Toolset {SUPPORTED_WIX_VERSION}을 준비하고 있습니다.")
        self.run(
            [
                str(dotnet),
                "tool",
                "update" if existing.is_file() else "install",
                "wix",
                "--tool-path",
                str(TOOLS_DIR),
                "--version",
                SUPPORTED_WIX_VERSION,
            ],
            "WiX Toolset 설치",
            1200,
        )

        wix = TOOLS_DIR / "wix.exe"
        if not wix.is_file():
            raise BuildFailure("WiX Toolset 설치 후 wix.exe를 찾지 못했습니다.")
        if self._wix_version(wix) != SUPPORTED_WIX_VERSION:
            raise BuildFailure(
                f"WiX Toolset {SUPPORTED_WIX_VERSION} 설치를 확인하지 못했습니다."
            )
        return wix

    def ensure_extension(self, wix: Path, extension: str) -> None:
        TOOLS_DIR.mkdir(parents=True, exist_ok=True)
        package = f"{extension}/{SUPPORTED_WIX_VERSION}"
        self.emit("status", f"WiX 확장을 준비하고 있습니다: {extension}")
        self.run(
            [str(wix), "extension", "add", package],
            f"WiX 확장 설치 ({extension})",
            600,
            cwd=TOOLS_DIR,
        )

    def run(
        self,
        command: list[str],
        name: str,
        timeout_seconds: int,
        cwd: Path | None = None,
    ) -> None:
        self.emit("log", f"\n[{name}]\n$ {' '.join(command)}\n")
        creationflags = subprocess.CREATE_NO_WINDOW
        environment = os.environ.copy()
        environment["DOTNET_ROLL_FORWARD"] = "Major"
        try:
            process = subprocess.Popen(
                command,
                cwd=str(cwd) if cwd else None,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
                env=environment,
            )
        except OSError as error:
            raise BuildFailure(f"{name} 명령을 시작하지 못했습니다: {error}") from error

        assert process.stdout is not None
        lines: queue.Queue[str | None] = queue.Queue()

        def read_output() -> None:
            try:
                for line in process.stdout:
                    lines.put(line)
            finally:
                process.stdout.close()
                lines.put(None)

        reader = threading.Thread(target=read_output, daemon=True)
        reader.start()
        start_time = time.monotonic()
        output_finished = False
        while not output_finished or process.poll() is None:
            try:
                line = lines.get(timeout=0.05)
                if line is None:
                    output_finished = True
                else:
                    self.emit("log", line)
            except queue.Empty:
                pass

            if time.monotonic() - start_time > timeout_seconds:
                process.kill()
                process.wait()
                reader.join(timeout=1)
                raise BuildFailure(f"{name} 단계가 {timeout_seconds}초 안에 끝나지 않았습니다.")

        return_code = process.wait()
        reader.join(timeout=1)
        self.emit("log", f"[종료 코드] {return_code}\n")
        if return_code != 0:
            raise BuildFailure(f"{name}에 실패했습니다. 종료 코드: {return_code}")

    def _find_dotnet(self) -> Path | None:
        dotnet = shutil.which("dotnet")
        return Path(dotnet) if dotnet else None

    def _require_dotnet_sdk(self) -> Path:
        dotnet = self._find_dotnet()
        if dotnet is None:
            raise BuildFailure(
                f"WiX Toolset {SUPPORTED_WIX_VERSION}을 준비하려면 .NET {DOTNET_SDK_MAJOR} SDK가 필요합니다.\n"
                f".NET {DOTNET_SDK_MAJOR} SDK를 설치한 뒤 다시 실행해 주세요."
            )

        versions = self._dotnet_sdk_versions(dotnet)
        if not any(
            int(version.split(".", 1)[0]) == DOTNET_SDK_MAJOR
            for version in versions
        ):
            detected = ", ".join(versions) if versions else "없음 (Runtime만 설치되었을 수 있음)"
            raise BuildFailure(
                f"WiX Toolset {SUPPORTED_WIX_VERSION}을 준비하려면 .NET {DOTNET_SDK_MAJOR} SDK가 필요합니다.\n"
                f"감지된 SDK: {detected}\n"
                f".NET {DOTNET_SDK_MAJOR} SDK를 설치한 뒤 다시 실행해 주세요."
            )
        return dotnet

    def _dotnet_sdk_versions(self, dotnet: Path) -> tuple[str, ...]:
        try:
            result = subprocess.run(
                [str(dotnet), "--list-sdks"],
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

        versions: list[str] = []
        for line in result.stdout.splitlines():
            match = re.match(r"\s*(\d+\.\d+\.\d+)", line)
            if match:
                versions.append(match.group(1))
        return tuple(versions)

    def _wix_version(self, wix: Path) -> str:
        environment = os.environ.copy()
        environment["DOTNET_ROLL_FORWARD"] = "Major"
        result = subprocess.run(
            [str(wix), "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
            env=environment,
        )
        output = (result.stdout + "\n" + result.stderr).strip()
        match = re.search(r"\d+\.\d+\.\d+", output)
        if result.returncode != 0 or match is None:
            raise BuildFailure(f"WiX 버전을 확인하지 못했습니다.\n{output}")
        return match.group(0)
