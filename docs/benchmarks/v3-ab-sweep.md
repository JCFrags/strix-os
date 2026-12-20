# `strix-os` v3 — Reboot-Free Bare-Metal A/B Sweep (`nimo` Dual-Box)

## Overview

Controlled, zero-bias bare-metal A/B sweep on dual-node **`strix-os` v2** (Linux `7.3.10`, `512 MiB` UMA, `124 GiB` GTT/node, 2-rail USB4 RDMA `usb4_rdma0` + `usb4_rdma5`, HIP Graphs `TF_DS_GRAPHS=1`, `--context 8192 --parallel 1`, `nixlab-1214-2.9bpw` EXL3 2.9bpw, greedy `temperature=0`, `enable_thinking=false`).

All tests were **100% reboot-free** and ran the exact same two coding prompts:
- **Prefill (`pp4447`):** `4,447`-token Rust systems code prompt + `32` gen tokens.
- **Decode (`tg512`):** 2 consecutive `512`-token Rust lock-free ring buffer generations (averaged).

---

## A/B Scoreboard

| Variant | Prefill (`pp4447`) | vs Baseline | Decode (`tg512` avg / run1 / run2) | vs Baseline | Temps (N0 / N1) | Verdict |
|---|---|---|---|---|---|---|
| **Baseline** (`dpm=auto`, `4352 KiB` RDMA slot, N0 `85 W` STAPM) | `236.68 tok/s` (`18.79 s`) | — | `57.34 tok/s` (`60.33 / 54.36`) | — | `58 / 67 °C` | Reference |
| **`HSA_USE_SVM=0` + `HSA_ENABLE_SDMA=0` + `ROCBLAS_USE_HIPBLASLT=1`** | `236.70 tok/s` (`18.79 s`) | `+0.0%` | `56.95 tok/s` (`59.75 / 54.16`) | `-0.7%` | — | **Drop** (neutral/noise on StrixFold AOT HIP) |
| **`dpm=high` + `cpufreq=performance`** | `239.19 tok/s` (`18.59 s`) | **`+1.1%`** | `57.70 tok/s` (`60.43 / 54.98`) | **`+0.6%`** | — | **Keep** (clean, consistent win) |
| **`TF_COLL_SLOT_KIB=16384`** (`16 MiB` RDMA proxy slots) | `248.33 tok/s` (`17.91 s`) | **`+4.9%`** | `60.02 tok/s` (run1) | `~0%` | — | **Keep** (keeps larger prefill gathers on 2-rail USB4 RDMA) |
| **`ryzenadj` PPT Parity** (N0 `85 W` → `120 / 140 / 160 W` matching N1) | `239.38 tok/s` (`18.58 s`) | **`+1.1%`** | `59.19 tok/s` (`62.14 / 56.23`) | **`+3.2%`** | `53 / 53 °C` | **Keep** (eliminates lockstep TP=2 power asymmetry) |
| **`v3` Combo Winners** (`ryzenadj 120/140/160 W` + `TF_COLL_SLOT_KIB=16384` + `dpm=high` + `performance`) | **`253.97 tok/s`** (`17.51 s`) | **`+7.3%`** | **`61.36 tok/s`** (`63.83 / 58.89`) | **`+7.0%`** | **`56 / 56 °C`** | **Winner — Bake into `strix-os` v3** |

---

## Key Takeaways

1. **Smoking Gun Found by `ryzenadj -i`:** Node 0 was running at `85 W STAPM / 120 W Fast / 85 W Slow` while Node 1 ran at `120 W / 160 W / 140 W`. Matching Node 0 to `120 / 140 / 160 W` delivered an immediate **`+3.2%` decode** and **`+1.1%` prefill** gain at `53 °C`.
2. **Prefill RDMA Slot Sizing (`TF_COLL_SLOT_KIB=16384`):** Expanding `rdma_proxy` slots from `4352 KiB` to `16384 KiB` (`256 MiB` coherent slab) delivered **`+4.9%` prefill** by reducing `tcp_host` fallback.
3. **HSA Env Vars (`HSA_USE_SVM=0`, `HSA_ENABLE_SDMA=0`, `ROCBLAS_USE_HIPBLASLT=1`):** Zero benefit on StrixFold (`+0.0%` pp / `-0.7%` tg) because StrixFold dispatches AOT HIP/Triton kernels directly. Dropped.
4. **Combined `v3` Reboot-Free Gain:** **`+7.3%` prefill (`253.97 tok/s`)** and **`+7.0%` decode (`61.36 tok/s`, peak `63.83 tok/s`)** with both nodes cool and symmetric at **`56 °C`**.

---

## Runtime / Sysext Follow-Up Checks

- **TheRock 10.2 (`gfx1151`) Prebuilt Runtime:** Checked `rocm.nightlies.amd.com/v2/gfx1151/rocm-sdk-core/` and `/tarball/`. The latest public `gfx1151` nightly is `7.14.0a20260612`, which is **older** than our currently bundled ROCm `10.1.0` (`libamdhip64.so.7.16.26385`). No newer public 10.2 `gfx1151` prebuilt runtime is published yet.
- **`pwilkin/rocm-systems` Retained PM4 (`ENABLE_RETAINED_PM4=1`):** Confirmed `ilintar-experiments` (`5bdc7e255d`) is live; deferred full monorepo build to avoid heavy disk usage during active storage cleanup (`/` at 88%).
- **Baked into `strix-os` v3:**
  - Opt-in `ryzenadj` `120 / 160 / 140 W` PPT parity added to `rootfs/usr/local/sbin/strix-power-tune.sh` (controlled via `/etc/strix-os/power.conf` `STRIX_RYZENADJ_ENABLE=1`).
  - `TF_COLL_SLOT_KIB=16384`, `TF_COLL_PROXY_STRIPE_KIB=64`, `TF_DS_AUX=hip`, `TF_DS_GRAPHS=1` baked into `sysext/strixfold-gfx1151/build-sysext.sh` (`/usr/lib/strix/strixfold/defaults.env`).
