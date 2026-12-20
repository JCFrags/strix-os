# `crucible-gfx1151` `systemd-sysext` Image

Self-contained, read-only EROFS `systemd-sysext` image packaging AOT-compiled (`--offload-arch=gfx1151`) Crucible inference binaries, a private ROCm 7.2.4 runtime, and hardened systemd units for AMD Strix Halo.

## Image Layout

When merged over `/usr` by `systemd-sysext`:

```text
/usr/
├── bin/
│   └── crucible-server                  # AOT gfx1151 binary (+ .hsaco objects)
└── lib/
    ├── extension-release.d/
    │   └── extension-release.crucible-gfx1151
    ├── strix/
    │   └── rocm-7.2.4/                  # Private ROCm 7.2.4 runtime
    └── systemd/system/
        ├── strix-engine.slice           # Dedicated cgroup v2 slice
        └── strix-crucible.service       # Hardened inference service
```

## Validate & Dry-Run (No Local Dependencies)

Both `--check` and `--dry-run` work without `mkfs.erofs`, ROCm, or Crucible binaries installed:

```bash
./sysext/crucible-gfx1151/build-sysext.sh --check
./sysext/crucible-gfx1151/build-sysext.sh --dry-run
```

## Build `crucible-gfx1151.raw`

Requires `mkfs.erofs` (`erofs-utils`), AOT `gfx1151` Crucible binaries, and a ROCm 7.2.4 runtime tree:

```bash
./sysext/crucible-gfx1151/build-sysext.sh \
  --crucible-dir /path/to/crucible-gfx1151-bin \
  --rocm-dir /path/to/rocm-7.2.4 \
  --output ./crucible-gfx1151.raw
```

Set `SOURCE_DATE_EPOCH` to pin EROFS timestamps for bit-reproducible builds.

## Deploy on `strix-os`

```bash
install -m 0644 crucible-gfx1151.raw /var/lib/extensions/crucible-gfx1151.raw
systemd-sysext refresh
systemctl daemon-reload
systemctl enable --now strix-crucible.service
```

Optional runtime overrides (model path, port, flags) can be placed in `/etc/strix/crucible.env`.
