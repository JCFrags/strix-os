# `strix-pack`

Offline model weight packer, verifier, and `O_DIRECT` + `io_uring` read benchmark for `strix-os`.

See [FORMAT.md](FORMAT.md) for the `.strixpack` v1 binary format specification.

## CLI Usage

Zero external Python dependencies (Python 3.10+ stdlib only).

```bash
# Pack a directory or list of shard files (default 2 MiB alignment)
./strix-pack pack /path/to/model_shards -o model.strixpack

# Pack with custom alignment (power of two >= 4096) and JSON output
./strix-pack pack shard0.bin shard1.bin -o model.strixpack --align 2097152 --json

# Inspect header and shard layout
./strix-pack inspect model.strixpack
./strix-pack inspect model.strixpack --json

# Verify magic, alignment, bounds, manifest digest, and every shard SHA-256
./strix-pack verify model.strixpack
./strix-pack verify model.strixpack --json
```

## Read Benchmark (`strix-load-bench`)

Builds cleanly with `gcc` out of the box (auto-enables `io_uring` if `liburing` is installed via `pkg-config`, otherwise uses `pread`). Uses `O_DIRECT` with automatic fallback to buffered reads if the filesystem rejects `O_DIRECT`.

```bash
make -C bench
./bench/strix-load-bench model.strixpack
./bench/strix-load-bench model.strixpack --json
```

Options:
- `--chunk-bytes N`: staging buffer size per read (multiple of 4096, default `2097152`).
- `--queue-depth N`: `io_uring` queue depth when built with `liburing` (default `8`).
- `--buffered`: skip `O_DIRECT` and use buffered reads.
- `--json`: emit machine-readable JSON output.

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```
