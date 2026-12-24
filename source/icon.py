from __future__ import annotations

import base64
from pathlib import Path

from .errors import BuildFailure
from .project import TARGET_DIR


def _read_ico_bytes(path: Path) -> bytes:
    if not path.is_file():
        raise BuildFailure(f"아이콘 파일을 찾을 수 없습니다: {path}")
    if path.suffix.casefold() != ".ico":
        raise BuildFailure("패키지 아이콘은 .ico 파일만 사용할 수 있습니다.")

    try:
        data = path.read_bytes()
    except OSError as error:
        raise BuildFailure(f"아이콘 파일을 읽을 수 없습니다: {path}") from error

    if len(data) < 22:
        raise BuildFailure("올바른 ICO 파일이 아닙니다.")

    reserved = int.from_bytes(data[0:2], "little")
    icon_type = int.from_bytes(data[2:4], "little")
    count = int.from_bytes(data[4:6], "little")
    directory_end = 6 + count * 16
    if reserved != 0 or icon_type != 1 or count < 1 or directory_end > len(data):
        raise BuildFailure("올바른 ICO 파일이 아닙니다.")

    for index in range(count):
        entry = 6 + index * 16
        image_size = int.from_bytes(data[entry + 8 : entry + 12], "little")
        image_offset = int.from_bytes(data[entry + 12 : entry + 16], "little")
        if image_size < 1 or image_offset < directory_end or image_offset + image_size > len(data):
            raise BuildFailure("손상되었거나 지원할 수 없는 ICO 파일입니다.")

    return data


def load_package_icon(path: Path) -> tuple[Path, bytes]:
    resolved = path.expanduser().resolve()
    try:
        resolved.relative_to(TARGET_DIR.resolve())
    except ValueError:
        pass
    else:
        raise BuildFailure(
            "패키지 아이콘은 target 폴더 밖에서 선택해 주세요. "
            "target은 실제 설치 payload만 보관합니다."
        )

    return resolved, _read_ico_bytes(resolved)


def preview_data_url(data: bytes) -> str:
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:image/x-icon;base64,{encoded}"
