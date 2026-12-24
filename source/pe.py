from __future__ import annotations

import ctypes
import struct
from dataclasses import dataclass
from pathlib import Path

from .errors import BuildFailure


_MACHINE_ARCHITECTURES = {
    0x014C: "x86",
    0x8664: "x64",
    0xAA64: "arm64",
}


@dataclass(frozen=True)
class PeImports:
    architecture: str
    imports: tuple[str, ...]


class _VSFixedFileInfo(ctypes.Structure):
    _fields_ = [
        ("signature", ctypes.c_uint32),
        ("structure_version", ctypes.c_uint32),
        ("file_version_ms", ctypes.c_uint32),
        ("file_version_ls", ctypes.c_uint32),
        ("product_version_ms", ctypes.c_uint32),
        ("product_version_ls", ctypes.c_uint32),
        ("file_flags_mask", ctypes.c_uint32),
        ("file_flags", ctypes.c_uint32),
        ("file_os", ctypes.c_uint32),
        ("file_type", ctypes.c_uint32),
        ("file_subtype", ctypes.c_uint32),
        ("file_date_ms", ctypes.c_uint32),
        ("file_date_ls", ctypes.c_uint32),
    ]


def _architecture_from_machine(machine: int) -> str:
    architecture = _MACHINE_ARCHITECTURES.get(machine)
    if architecture is None:
        raise BuildFailure(f"지원하지 않는 실행 파일 아키텍처입니다: 0x{machine:04X}")
    return architecture


def pe_architecture(path: Path) -> str:
    try:
        with path.open("rb") as file:
            if file.read(2) != b"MZ":
                raise BuildFailure(f"Windows 실행 파일이 아닙니다: {path.name}")
            file.seek(0x3C)
            pe_offset_data = file.read(4)
            if len(pe_offset_data) != 4:
                raise BuildFailure(f"PE 헤더가 올바르지 않습니다: {path.name}")
            file.seek(struct.unpack("<I", pe_offset_data)[0])
            if file.read(4) != b"PE\0\0":
                raise BuildFailure(f"PE 헤더가 올바르지 않습니다: {path.name}")
            machine_data = file.read(2)
            if len(machine_data) != 2:
                raise BuildFailure(f"PE 헤더가 올바르지 않습니다: {path.name}")
    except OSError as error:
        raise BuildFailure(f"실행 파일을 읽을 수 없습니다: {path}") from error

    return _architecture_from_machine(struct.unpack("<H", machine_data)[0])


def _version_resource(path: Path) -> tuple[ctypes.Array[ctypes.c_char], object] | None:
    version_dll = ctypes.WinDLL("version", use_last_error=True)
    get_size = version_dll.GetFileVersionInfoSizeW
    get_size.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
    get_size.restype = ctypes.c_uint32
    get_info = version_dll.GetFileVersionInfoW
    get_info.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    get_info.restype = ctypes.c_int
    query_value = version_dll.VerQueryValueW
    query_value.argtypes = [
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_uint32),
    ]
    query_value.restype = ctypes.c_int

    ignored = ctypes.c_uint32(0)
    size = get_size(str(path), ctypes.byref(ignored))
    if not size:
        return None
    buffer = ctypes.create_string_buffer(size)
    if not get_info(str(path), 0, size, buffer):
        return None
    return buffer, query_value


def read_executable_version(path: Path) -> str | None:
    resource = _version_resource(path)
    if resource is None:
        return None
    buffer, query_value = resource

    value_pointer = ctypes.c_void_p()
    value_size = ctypes.c_uint32(0)
    if not query_value(buffer, "\\", ctypes.byref(value_pointer), ctypes.byref(value_size)):
        return None
    if value_size.value < ctypes.sizeof(_VSFixedFileInfo):
        return None

    info = ctypes.cast(value_pointer, ctypes.POINTER(_VSFixedFileInfo)).contents
    if info.signature != 0xFEEF04BD:
        return None
    parts = (
        info.file_version_ms >> 16,
        info.file_version_ms & 0xFFFF,
        info.file_version_ls >> 16,
        info.file_version_ls & 0xFFFF,
    )
    if not any(parts):
        parts = (
            info.product_version_ms >> 16,
            info.product_version_ms & 0xFFFF,
            info.product_version_ls >> 16,
            info.product_version_ls & 0xFFFF,
        )
    if not any(parts):
        return None
    return ".".join(str(part) for part in parts)


def _u16(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 2 > len(data):
        raise ValueError("PE 구조 범위를 벗어났습니다.")
    return struct.unpack_from("<H", data, offset)[0]


def _u32(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 4 > len(data):
        raise ValueError("PE 구조 범위를 벗어났습니다.")
    return struct.unpack_from("<I", data, offset)[0]


def _u64(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 8 > len(data):
        raise ValueError("PE 구조 범위를 벗어났습니다.")
    return struct.unpack_from("<Q", data, offset)[0]


def _read_ascii_z(data: bytes, offset: int) -> str:
    if offset < 0 or offset >= len(data):
        raise ValueError("문자열 RVA가 PE 범위를 벗어났습니다.")
    end = data.find(b"\0", offset, min(len(data), offset + 1024))
    if end < 0:
        raise ValueError("PE import 문자열이 종료되지 않았습니다.")
    return data[offset:end].decode("ascii", errors="replace")


def _rva_to_offset(
    rva: int,
    sections: tuple[tuple[int, int, int, int], ...],
    data_len: int,
    size_of_headers: int,
) -> int:
    if rva == 0:
        raise ValueError("RVA가 0입니다.")

    if rva < size_of_headers:
        if rva < data_len:
            return rva
        raise ValueError(f"RVA 0x{rva:X}가 잘린 PE header를 가리킵니다.")

    for virtual_address, virtual_size, raw_pointer, raw_size in sections:
        span = max(virtual_size, raw_size)
        if not (virtual_address <= rva < virtual_address + span):
            continue

        delta = rva - virtual_address
        if delta >= raw_size:
            raise ValueError(f"RVA 0x{rva:X}가 파일에 저장되지 않은 section 영역을 가리킵니다.")

        offset = raw_pointer + delta
        if 0 <= offset < data_len:
            return offset
        raise ValueError(f"RVA 0x{rva:X}가 잘린 section data를 가리킵니다.")

    raise ValueError(f"RVA 0x{rva:X}를 파일 오프셋으로 변환할 수 없습니다.")


def _read_import_directory(
    data: bytes,
    directory_rva: int,
    sections: tuple[tuple[int, int, int, int], ...],
    size_of_headers: int,
) -> set[str]:
    if not directory_rva:
        return set()
    offset = _rva_to_offset(directory_rva, sections, len(data), size_of_headers)
    names: set[str] = set()
    for _ in range(4096):
        if offset + 20 > len(data):
            raise ValueError("PE import descriptor가 잘렸습니다.")
        descriptor = data[offset : offset + 20]
        if not any(descriptor):
            return names
        name_rva = _u32(data, offset + 12)
        if name_rva:
            name_offset = _rva_to_offset(name_rva, sections, len(data), size_of_headers)
            names.add(_read_ascii_z(data, name_offset).casefold())
        offset += 20
    raise ValueError("PE import descriptor terminator를 찾지 못했습니다.")


def _read_delay_import_directory(
    data: bytes,
    directory_rva: int,
    sections: tuple[tuple[int, int, int, int], ...],
    image_base: int,
    size_of_headers: int,
) -> set[str]:
    if not directory_rva:
        return set()
    offset = _rva_to_offset(directory_rva, sections, len(data), size_of_headers)
    names: set[str] = set()
    for _ in range(4096):
        if offset + 32 > len(data):
            raise ValueError("PE delay import descriptor가 잘렸습니다.")
        descriptor = data[offset : offset + 32]
        if not any(descriptor):
            return names
        attributes = _u32(data, offset)
        name_value = _u32(data, offset + 4)
        if name_value:
            if attributes & 1:
                name_rva = name_value
            else:
                if name_value < image_base:
                    raise ValueError("Delay import VA가 ImageBase보다 작습니다.")
                name_rva = name_value - image_base
            name_offset = _rva_to_offset(name_rva, sections, len(data), size_of_headers)
            names.add(_read_ascii_z(data, name_offset).casefold())
        offset += 32
    raise ValueError("PE delay import descriptor terminator를 찾지 못했습니다.")


def read_pe_imports(path: Path) -> PeImports:
    try:
        data = path.read_bytes()
    except OSError as error:
        raise BuildFailure(f"PE 파일을 읽을 수 없습니다: {path}") from error

    try:
        if len(data) < 0x40 or data[:2] != b"MZ":
            raise ValueError("MZ 헤더가 없습니다.")
        pe_offset = _u32(data, 0x3C)
        if pe_offset + 24 > len(data) or data[pe_offset : pe_offset + 4] != b"PE\0\0":
            raise ValueError("PE 시그니처가 없습니다.")

        coff = pe_offset + 4
        architecture = _architecture_from_machine(_u16(data, coff))
        section_count = _u16(data, coff + 2)
        optional_size = _u16(data, coff + 16)
        optional = coff + 20
        if optional + optional_size > len(data):
            raise ValueError("Optional header가 잘렸습니다.")

        magic = _u16(data, optional)
        if magic == 0x10B:
            image_base = _u32(data, optional + 28)
            number_of_rva_and_sizes = _u32(data, optional + 92)
            directory_base = optional + 96
        elif magic == 0x20B:
            image_base = _u64(data, optional + 24)
            number_of_rva_and_sizes = _u32(data, optional + 108)
            directory_base = optional + 112
        else:
            raise ValueError(f"지원하지 않는 PE OptionalHeader magic: 0x{magic:04X}")

        size_of_headers = _u32(data, optional + 60)
        section_table = optional + optional_size
        sections: list[tuple[int, int, int, int]] = []
        for index in range(section_count):
            section = section_table + index * 40
            if section + 40 > len(data):
                raise ValueError("Section header가 잘렸습니다.")
            virtual_size = _u32(data, section + 8)
            virtual_address = _u32(data, section + 12)
            raw_size = _u32(data, section + 16)
            raw_pointer = _u32(data, section + 20)
            sections.append((virtual_address, virtual_size, raw_pointer, raw_size))
        section_tuple = tuple(sections)

        def directory_rva(index: int) -> int:
            if number_of_rva_and_sizes <= index:
                return 0
            entry = directory_base + index * 8
            if entry + 8 > optional + optional_size:
                return 0
            return _u32(data, entry)

        imports = _read_import_directory(
            data, directory_rva(1), section_tuple, size_of_headers
        )
        imports.update(
            _read_delay_import_directory(
                data, directory_rva(13), section_tuple, image_base, size_of_headers
            )
        )
    except (ValueError, struct.error) as error:
        raise BuildFailure(f"PE import table을 분석하지 못했습니다: {path}\n{error}") from error

    return PeImports(architecture=architecture, imports=tuple(sorted(imports)))
