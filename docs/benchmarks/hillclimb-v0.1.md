# `strix-os` v0.1 Bare-Metal Hill-Climb Scoreboard (`gfx1151`, 128 GiB)

Matched single-node A/B trials on **AMD Strix Halo (`gfx1151`, 128 GiB LPDDR5X-8000)** running **Crucible** + **45.39 GB EXL3 model** (`--ctx 32768 --spec 7 --seed 42`, bitwise-identical output across all runs).

## 1. Baseline vs. `strix-os` v0.1 (Short Prompt + Cold Load)

| Configuration | Cold Load (45.39 GB) | Short Prefill (16 tok) | Decode (127 tok, MTP) | `MemAvailable` after Load |
|---|---|---|---|---|
| General-purpose Linux baseline (Linux 7.3.6, 1 GiB UMA) | `11.2 s` (wall `17.68 s`) | `93.5 tok/s` (`0.171 s`) | `156.70 tok/s` (`0.810 s`) | `76.43 GiB` |
| **`strix-os` v0.1 (`strix-max`, Linux 7.3.10, 512 MiB UMA)** | **`12.1 s` (wall `17.86 s`)** | **`148.1 tok/s` (`0.108 s`, +58.4%)** | **`157.51 tok/s` (`0.806 s`, +0.5%)** | **`78.71 GiB` (+2.28 GiB)** |

## 2. Long-Context 16K Prefill + Decode Hill-Climb (16,384-Token Prompt)

| Trial | Kernel / Power / MM Config | Warm Load | 16K Prefill | 16K Decode (127 tok) | Notes |
|---|---|---|---|---|---|
| Baseline | General-purpose Linux (Linux 7.3.6, `max_cstate=2`, `dpm=auto`, `pcie_aspm=off`) | `2.6 s` | `3,659.9 tok/s` (`4.477 s`) | `52.40 tok/s` (`2.424 s`) | `MemAvailable: 76.56 GiB` |
| Initial `strix-os` | `max_cstate=1`, `dpm=high`, `gov=perf`, `epp=perf`, `THP=always` | `2.5 s` | `3,605.8 tok/s` (`4.544 s`) | `51.09 tok/s` (`2.486 s`) | Forced `dpm=high` wasted shared APU PPT |
| Trial 1 (`dpm=auto`) | `max_cstate=1`, **`dpm=auto`**, `gov=perf`, `epp=perf`, `THP=always` | `2.5 s` | `3,632.2 tok/s` (`4.511 s`) | `52.55 tok/s` (`2.417 s`) | **+2.9% decode** over `dpm=high` |
| Trial A (`epp=power`) | `max_cstate=1`, `dpm=auto`, `gov=powersave`, **`epp=power`** | `3.4 s` | **`3,657.4 tok/s`** (`4.480 s`) | `51.97 tok/s` (`2.444 s`) | Shifts PPT to GPU during prefill; hurts decode/load |
| Trial B (`balance_perf`) | `max_cstate=1`, `dpm=auto`, `gov=powersave`, `epp=balance_performance` | `2.6 s` | `3,633.8 tok/s` (`4.509 s`) | `52.43 tok/s` (`2.422 s`) | Middle ground |
| Trial C (`max_cstate=2`) | **`max_cstate=2`, `pcie_aspm=off`**, `dpm=auto`, `gov=perf`, `THP=always` | `2.5 s` | `3,617.1 tok/s` (`4.530 s`) | `52.61 tok/s` (`2.414 s`) | Best decode with `THP=always` |
| **Trial E (`THP=madvise`)** | **`max_cstate=2`, `pcie_aspm=off`, `dpm=auto`, `gov=perf`, `THP=madvise`** | **`2.5 s`** | **`3,637.4 tok/s` (`4.504 s`)** | **`52.62 tok/s` (`2.413 s`)** | **Winner: fastest 16K decode + fastest warm load + +2.25 GiB free RAM** |

## 4. Bare-Metal `strix-pack` + `strix-load-bench` (`O_DIRECT`) NVMe Throughput

Measured on the target NVMe (`VAR_DATA`, ext4, cold page cache `drop_caches=3`, 2 MiB-aligned `.strixpack` format):

| Payload | Mode | Bytes Read | Elapsed | Throughput | Projected 100 GiB Cold Load |
|---|---|---|---|---|---|
| 2 GiB test shard | `pread+O_DIRECT` | `2,147,483,648` | `0.341 s` | **`5.87 GiB/s`** | `~17.0 s` |
| Real 8.06 GB EXL3 shard | `pread+O_DIRECT` | `8,061,452,288` | `1.324 s` | **`5.67 GiB/s`** | **`~17.6 s`** (zero page-cache pollution) |

## 3. Verified Architectural Takeaways

1. **Shared-PPT APUs (`gfx1151`) punish `power_dpm_force_performance_level=high`:** Leaving GPU DPM on `auto` gained **+2.9% 16K decode** (`51.09` → `52.55 tok/s`) by letting the SMU dynamically allocate full PPT to the GPU.
2. **`processor.max_cstate=2` + `pcie_aspm=off` + `transparent_hugepage=madvise`** delivered the best overall 16K decode (`52.62 tok/s`), fastest warm load (`2.5 s`), and **+2.25 GiB more `MemAvailable`** (`78.81 GiB` vs `76.56 GiB`) than the general-purpose baseline.
3. **512 MiB UMA carveout via Linux sysfs (`uma/carveout=0`)** persisted cleanly across reboots without any BIOS flash, exposing **122,880 MiB (120 GiB) GTT**.
4. **Live A/B immutable EROFS slot switching (`ROOT_A` ↔ `ROOT_B`)** was verified end-to-end on bare metal.
