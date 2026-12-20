"""Binary header and layout primitives for .strixpack v1."""

from __future__ import annotations

from dataclasses import dataclass
import struct

MAGIC = b"STRIXPK1"
FORMAT_VERSION = 1
HEADER_SIZE = 4096
MIN_ALIGNMENT = 4096
DEFAULT_ALIGNMENT = 2 * 1024 * 1024  # 2 MiB

# <8sIIQQQQQQ32s = 8 + 4 + 4 + 8*6 + 32 = 96 bytes
_HEADER_STRUCT = struct.Struct("<8sIIQQQQQQ32s")
HEADER_FIXED_SIZE = _HEADER_STRUCT.size


def is_valid_alignment(alignment: int) -> bool:
    """Return True if alignment is a power of two >= 4096."""
    return alignment >= MIN_ALIGNMENT and (alignment & (alignment - 1)) == 0


def align_up(value: int, alignment: int) -> int:
    """Round value up to the next multiple of alignment."""
    if value < 0:
        raise ValueError("value must be non-negative")
    if not is_valid_alignment(alignment):
        raise ValueError(f"invalid alignment: {alignment}")
    rem = value % alignment
    return value if rem == 0 else value + (alignment - rem)


@dataclass(frozen=True)
class PackHeader:
    version: int
    header_size: int
    alignment: int
    manifest_offset: int
    manifest_length: int
    data_offset: int
    total_size: int
    shard_count: int
    manifest_sha256: bytes

    def to_bytes(self) -> bytes:
        if len(self.manifest_sha256) != 32:
            raise ValueError("manifest_sha256 must be 32 bytes")
        fixed = _HEADER_STRUCT.pack(
            MAGIC,
            self.version,
            self.header_size,
            self.alignment,
            self.manifest_offset,
            self.manifest_length,
            self.data_offset,
            self.total_size,
            self.shard_count,
            self.manifest_sha256,
        )
        return fixed + b"\x00" * (HEADER_SIZE - len(fixed))

    @classmethod
    def from_bytes(cls, data: bytes) -> "PackHeader":
        if len(data) < HEADER_SIZE:
            raise ValueError(f"header too short: {len(data)} < {HEADER_SIZE}")
        (
            magic,
            version,
            header_size,
            alignment,
            manifest_offset,
            manifest_length,
            data_offset,
            total_size,
            shard_count,
            manifest_sha256,
        ) = _HEADER_STRUCT.unpack_from(data, 0)
        if magic != MAGIC:
            raise ValueError(f"invalid magic: {magic!r} (expected {MAGIC!r})")
        if version != FORMAT_VERSION:
            raise ValueError(f"unsupported format version: {version}")
        if header_size != HEADER_SIZE:
            raise ValueError(f"unexpected header_size: {header_size}")
        if not is_valid_alignment(alignment):
            raise ValueError(f"invalid alignment in header: {alignment}")
        return cls(
            version=version,
            header_size=header_size,
            alignment=alignment,
            manifest_offset=manifest_offset,
            manifest_length=manifest_length,
            data_offset=data_offset,
            total_size=total_size,
            shard_count=shard_count,
            manifest_sha256=manifest_sha256,
        )
