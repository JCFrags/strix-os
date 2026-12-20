# `.strixpack` Binary Format Specification (v1)

`.strixpack` is a contiguous, alignment-preserving container format for pre-laid-out model weight shards. It is designed so a loader can stream shard payloads directly from NVMe into 2 MiB-aligned pinned staging buffers using `O_DIRECT` + `io_uring` with zero Linux page-cache pollution.

## Layout Overview

```text
+---------------------------------------------------------------+ offset 0
| Header (4096 bytes, little-endian, zero-padded)               |
+---------------------------------------------------------------+ offset 4096 (manifest_offset)
| UTF-8 JSON Manifest (manifest_length bytes)                   |
+---------------------------------------------------------------+
| Zero padding up to data_offset (multiple of alignment)        |
+---------------------------------------------------------------+ offset data_offset
| Shard 0 payload (size bytes) + zero padding to padded_size    |
+---------------------------------------------------------------+
| Shard 1 payload (size bytes) + zero padding to padded_size    |
+---------------------------------------------------------------+
| ...                                                           |
+---------------------------------------------------------------+ offset total_size
```

All multi-byte integer fields in the binary header are **unsigned little-endian**.

## 1. Header (4096 bytes)

| Offset | Size | Type | Field | Description |
|---:|---:|---|---|---|
| `0` | 8 | `char[8]` | `magic` | ASCII `STRIXPK1` (`53 54 52 49 58 50 4B 31`) |
| `8` | 4 | `uint32` | `version` | Format version (`1`) |
| `12` | 4 | `uint32` | `header_size` | Header size in bytes (`4096`) |
| `16` | 8 | `uint64` | `alignment` | Shard alignment in bytes; power of two, `>= 4096` (default `2097152` = 2 MiB) |
| `24` | 8 | `uint64` | `manifest_offset` | Byte offset of JSON manifest (always `4096` in v1) |
| `32` | 8 | `uint64` | `manifest_length` | Exact UTF-8 byte length of JSON manifest |
| `40` | 8 | `uint64` | `data_offset` | Byte offset of first shard payload (`align_up(manifest_offset + manifest_length, alignment)`) |
| `48` | 8 | `uint64` | `total_size` | Expected total file size in bytes (multiple of `alignment`) |
| `56` | 8 | `uint64` | `shard_count` | Number of shard entries in the manifest |
| `64` | 32 | `uint8[32]` | `manifest_sha256` | Raw SHA-256 digest of the `manifest_length` manifest bytes |
| `96` | 4000 | `uint8[4000]` | `reserved` | Zero-filled |

Because the header is 4096 bytes, a direct-I/O reader can read it with a single 4 KiB-aligned `O_DIRECT` read and immediately obtain `alignment`, `data_offset`, and `total_size`.

## 2. JSON Manifest

Located at `[manifest_offset, manifest_offset + manifest_length)`, UTF-8 encoded:

```json
{
  "format": "strixpack",
  "version": 1,
  "alignment": 2097152,
  "shards": [
    {
      "name": "model-00001-of-00002.safetensors",
      "offset": 2097152,
      "size": 104857600,
      "padded_size": 104857600,
      "sha256": "0123456789abcdef..."
    }
  ]
}
```

### Shard Entry Fields

- `name` (`string`): Relative POSIX-style shard name (unique within the pack).
- `offset` (`int`): Byte offset from start of file. Must be a multiple of `alignment` and `>= data_offset`.
- `size` (`int`): Exact unpadded payload length in bytes (`>= 0`).
- `padded_size` (`int`): `align_up(size, alignment)`. Must satisfy `padded_size >= size` and `padded_size % alignment == 0`.
- `sha256` (`string`): 64-character lowercase hex SHA-256 digest of the `size` payload bytes (excluding zero padding).

## 3. Shard Payload Regions

- Shards are stored contiguously starting at `data_offset`:
  - `shards[0].offset == data_offset`
  - `shards[i + 1].offset == shards[i].offset + shards[i].padded_size`
- Trailing bytes `[size, padded_size)` in each shard region are zero-filled.
- `total_size` equals `data_offset + sum(padded_size)` (or `data_offset` if `shard_count == 0`).

## 4. Verification Rules

A valid `.strixpack` file must satisfy:
1. File size `>= 4096` and equals `total_size`.
2. `magic == b"STRIXPK1"`, `version == 1`, `header_size == 4096`.
3. `alignment >= 4096` and `(alignment & (alignment - 1)) == 0`.
4. `manifest_offset + manifest_length <= data_offset <= total_size` and `data_offset % alignment == 0`.
5. `SHA-256(manifest_bytes) == manifest_sha256`.
6. Manifest JSON is valid, `len(shards) == shard_count`, and every shard has aligned `offset`, contiguous layout, in-bounds `[offset, offset + padded_size]`, and matching payload `sha256`.
