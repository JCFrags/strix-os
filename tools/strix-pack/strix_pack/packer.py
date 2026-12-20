"""Pack, inspect, and verify .strixpack files."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Iterable

from .format import (
    DEFAULT_ALIGNMENT,
    FORMAT_VERSION,
    HEADER_SIZE,
    PackHeader,
    align_up,
    is_valid_alignment,
)

IO_CHUNK_SIZE = 4 * 1024 * 1024  # 4 MiB streaming buffer
_DUMMY_SHA256 = "0" * 64


def _collect_inputs(inputs: Iterable[str | Path]) -> list[tuple[str, Path]]:
    """Resolve input files/directories into sorted (shard_name, path) pairs."""
    entries: list[tuple[str, Path]] = []
    seen: set[str] = set()

    for raw in inputs:
        p = Path(raw)
        if not p.exists():
            raise FileNotFoundError(f"input not found: {p}")
        if p.is_dir():
            files = sorted(
                (child for child in p.rglob("*") if child.is_file()),
                key=lambda c: c.relative_to(p).as_posix(),
            )
            for child in files:
                name = child.relative_to(p).as_posix()
                if name in seen:
                    raise ValueError(f"duplicate shard name: {name}")
                seen.add(name)
                entries.append((name, child))
        elif p.is_file():
            name = p.name
            if name in seen:
                raise ValueError(f"duplicate shard name: {name}")
            seen.add(name)
            entries.append((name, p))
        else:
            raise ValueError(f"unsupported input type: {p}")

    if not entries:
        raise ValueError("no input files found to pack")
    return entries


def _encode_manifest(alignment: int, shards: list[dict[str, Any]]) -> bytes:
    payload = {
        "format": "strixpack",
        "version": FORMAT_VERSION,
        "alignment": alignment,
        "shards": shards,
    }
    return (json.dumps(payload, indent=2, sort_keys=False) + "\n").encode("utf-8")


def _write_zeros(fh: Any, count: int) -> None:
    if count <= 0:
        return
    zero_block = b"\x00" * min(count, IO_CHUNK_SIZE)
    remaining = count
    while remaining > 0:
        step = min(remaining, len(zero_block))
        fh.write(zero_block[:step])
        remaining -= step


def pack_shards(
    inputs: Iterable[str | Path],
    output_path: str | Path,
    alignment: int = DEFAULT_ALIGNMENT,
) -> dict[str, Any]:
    """Pack input files/directories into a contiguous aligned .strixpack file."""
    if not is_valid_alignment(alignment):
        raise ValueError(
            f"alignment must be a power of two >= 4096, got {alignment}"
        )

    entries = _collect_inputs(inputs)
    sizes = [path.stat().st_size for _, path in entries]

    # First compute exact manifest size using placeholder 64-char hex digests
    # and placeholder offsets (offset decimal digit count can grow slightly if
    # data_offset changes, so converge in a small fixed-point loop).
    data_offset = align_up(HEADER_SIZE, alignment)
    while True:
        cur_offset = data_offset
        placeholder_shards: list[dict[str, Any]] = []
        for (name, _), size in zip(entries, sizes):
            padded = align_up(size, alignment)
            placeholder_shards.append(
                {
                    "name": name,
                    "offset": cur_offset,
                    "size": size,
                    "padded_size": padded,
                    "sha256": _DUMMY_SHA256,
                }
            )
            cur_offset += padded
        manifest_bytes = _encode_manifest(alignment, placeholder_shards)
        needed_data_offset = align_up(HEADER_SIZE + len(manifest_bytes), alignment)
        if needed_data_offset == data_offset:
            break
        data_offset = needed_data_offset

    total_size = cur_offset
    manifest_length = len(manifest_bytes)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    real_shards: list[dict[str, Any]] = []
    with out.open("wb") as fh:
        # Reserve space for header + manifest + alignment padding up to data_offset
        _write_zeros(fh, data_offset)

        # Stream each shard, computing SHA-256 on the fly
        for (name, src_path), meta in zip(entries, placeholder_shards):
            hasher = hashlib.sha256()
            written = 0
            with src_path.open("rb") as src:
                while True:
                    chunk = src.read(IO_CHUNK_SIZE)
                    if not chunk:
                        break
                    hasher.update(chunk)
                    fh.write(chunk)
                    written += len(chunk)
            if written != meta["size"]:
                raise RuntimeError(
                    f"file size changed while packing {src_path}: "
                    f"expected {meta['size']}, wrote {written}"
                )
            pad_bytes = meta["padded_size"] - written
            _write_zeros(fh, pad_bytes)
            real_shards.append(
                {
                    "name": name,
                    "offset": meta["offset"],
                    "size": written,
                    "padded_size": meta["padded_size"],
                    "sha256": hasher.hexdigest(),
                }
            )

        real_manifest = _encode_manifest(alignment, real_shards)
        if len(real_manifest) != manifest_length:
            raise RuntimeError(
                f"manifest length mismatch: {len(real_manifest)} != {manifest_length}"
            )

        header = PackHeader(
            version=FORMAT_VERSION,
            header_size=HEADER_SIZE,
            alignment=alignment,
            manifest_offset=HEADER_SIZE,
            manifest_length=manifest_length,
            data_offset=data_offset,
            total_size=total_size,
            shard_count=len(real_shards),
            manifest_sha256=hashlib.sha256(real_manifest).digest(),
        )
        fh.seek(0)
        fh.write(header.to_bytes())
        fh.write(real_manifest)
        fh.flush()
        os.fsync(fh.fileno())

    return {
        "output": str(out),
        "version": FORMAT_VERSION,
        "alignment": alignment,
        "data_offset": data_offset,
        "total_size": total_size,
        "shard_count": len(real_shards),
        "shards": real_shards,
    }


def inspect_pack(path: str | Path) -> dict[str, Any]:
    """Read header and manifest metadata from a .strixpack file."""
    p = Path(path)
    file_size = p.stat().st_size
    with p.open("rb") as fh:
        raw_header = fh.read(HEADER_SIZE)
        header = PackHeader.from_bytes(raw_header)
        if header.manifest_offset + header.manifest_length > file_size:
            raise ValueError("manifest extends beyond end of file")
        fh.seek(header.manifest_offset)
        manifest_bytes = fh.read(header.manifest_length)
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    return {
        "path": str(p),
        "file_size": file_size,
        "version": header.version,
        "header_size": header.header_size,
        "alignment": header.alignment,
        "manifest_offset": header.manifest_offset,
        "manifest_length": header.manifest_length,
        "data_offset": header.data_offset,
        "total_size": header.total_size,
        "shard_count": header.shard_count,
        "manifest_sha256": header.manifest_sha256.hex(),
        "shards": manifest.get("shards", []),
    }


def verify_pack(path: str | Path) -> dict[str, Any]:
    """Verify header, alignment, bounds, manifest digest, and all shard SHA-256s."""
    p = Path(path)
    errors: list[str] = []
    shards_verified = 0

    if not p.is_file():
        return {
            "path": str(p),
            "ok": False,
            "shards_verified": 0,
            "errors": [f"file not found: {p}"],
        }

    file_size = p.stat().st_size
    with p.open("rb") as fh:
        raw_header = fh.read(HEADER_SIZE)
        try:
            header = PackHeader.from_bytes(raw_header)
        except ValueError as exc:
            return {
                "path": str(p),
                "ok": False,
                "shards_verified": 0,
                "errors": [str(exc)],
            }

        if file_size != header.total_size:
            errors.append(
                f"file size mismatch: actual {file_size} != header total_size {header.total_size}"
            )
        if header.data_offset % header.alignment != 0:
            errors.append(
                f"data_offset {header.data_offset} is not aligned to {header.alignment}"
            )
        if header.manifest_offset + header.manifest_length > header.data_offset:
            errors.append("manifest overlaps data_offset")
        if header.manifest_offset + header.manifest_length > file_size:
            errors.append("manifest extends beyond end of file")
            return {
                "path": str(p),
                "ok": False,
                "shards_verified": 0,
                "errors": errors,
            }

        fh.seek(header.manifest_offset)
        manifest_bytes = fh.read(header.manifest_length)
        actual_manifest_sha = hashlib.sha256(manifest_bytes).digest()
        if actual_manifest_sha != header.manifest_sha256:
            errors.append("manifest SHA-256 mismatch")

        try:
            manifest = json.loads(manifest_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            errors.append(f"invalid manifest JSON: {exc}")
            return {
                "path": str(p),
                "ok": False,
                "shards_verified": 0,
                "errors": errors,
            }

        shards = manifest.get("shards")
        if not isinstance(shards, list):
            errors.append("manifest 'shards' is not a list")
            return {
                "path": str(p),
                "ok": False,
                "shards_verified": 0,
                "errors": errors,
            }

        if len(shards) != header.shard_count:
            errors.append(
                f"shard count mismatch: manifest has {len(shards)}, header has {header.shard_count}"
            )

        expected_offset = header.data_offset
        for idx, shard in enumerate(shards):
            name = shard.get("name", f"<index {idx}>")
            offset = shard.get("offset")
            size = shard.get("size")
            padded_size = shard.get("padded_size")
            expected_sha = shard.get("sha256")

            if not all(isinstance(v, int) and v >= 0 for v in (offset, size, padded_size)):
                errors.append(f"shard {name!r}: invalid offset/size/padded_size")
                continue

            if offset % header.alignment != 0:
                errors.append(
                    f"shard {name!r}: offset {offset} not aligned to {header.alignment}"
                )
            if offset != expected_offset:
                errors.append(
                    f"shard {name!r}: non-contiguous offset {offset} (expected {expected_offset})"
                )
            if padded_size != align_up(size, header.alignment):
                errors.append(
                    f"shard {name!r}: padded_size {padded_size} != align_up({size}, {header.alignment})"
                )
            if offset + padded_size > file_size:
                errors.append(
                    f"shard {name!r}: region [{offset}, {offset + padded_size}) exceeds file size {file_size}"
                )
                expected_offset = offset + padded_size
                continue

            fh.seek(offset)
            hasher = hashlib.sha256()
            remaining = size
            while remaining > 0:
                chunk = fh.read(min(remaining, IO_CHUNK_SIZE))
                if not chunk:
                    errors.append(f"shard {name!r}: unexpected EOF")
                    break
                hasher.update(chunk)
                remaining -= len(chunk)
            else:
                actual_sha = hasher.hexdigest()
                if actual_sha != expected_sha:
                    errors.append(
                        f"shard {name!r}: SHA-256 mismatch "
                        f"(expected {expected_sha}, got {actual_sha})"
                    )
                else:
                    shards_verified += 1

            expected_offset = offset + padded_size

    return {
        "path": str(p),
        "ok": len(errors) == 0,
        "alignment": header.alignment,
        "total_size": header.total_size,
        "shard_count": header.shard_count,
        "shards_verified": shards_verified,
        "errors": errors,
    }
