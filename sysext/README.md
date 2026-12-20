# `strix-os` Engine `sysext` Images

This directory holds the `systemd-sysext` (read-only EROFS) recipes for self-contained inference engines (Phase 2).

Planned images:
- `crucible-gfx1151.raw`: AOT-compiled Crucible (`--offload-arch=gfx1151`) bundled with a private ROCm 7.2.4 runtime, mounted read-only over `/usr` with zero daemon overhead.
- `strix-pack`: Offline weight packer converting EXL3 shards into a contiguous, GPU-page-aligned binary layout for `io_uring` + `O_DIRECT` loading.
