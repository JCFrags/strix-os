# `strix-os` v3 vs. StrixFold December 2026 Headline Benchmark

## Overview

End-to-end root-cause diagnosis, tuning, and bare-metal verification of dual-node **`strix-os` v3** (2× AMD Ryzen AI Max+ 395 / Radeon 8060S `gfx1151`, Linux `7.3.10`, ROCm `10.1`, 2-rail USB4 RDMA `usb4_rdma0` + `usb4_rdma5`, `ryzenadj 120 / 160 / 140 W` PPT parity, `dpm=high`, `cpufreq=performance`) running **StrixFold** (`DeepSeek-V4.1-Flash` 1214 EXL3 2.9bpw, TP=2, `--context 131072 --parallel 8`, `DRAFTS=1`, `GRAPHS=1`, `temperature=0`, `enable_thinking=false`) against **StrixFold's December 2026 headline numbers** (`twotwenty`, 2× Strix Halo, 2 USB4 cables).

All tests were **100% reboot-free** on both nodes.

---

## Headline Scoreboard

| Metric | StrixFold Dec 2026 Headline (`twotwenty`) | Previous `strix-os` v3 | **New `strix-os` v3 (Tuned)** | vs. Dec 2026 Headline | vs. Previous v3 |
|---|---:|---:|---:|---:|---:|
| **One chat (writing code, drafts on)** | `77.1 tok/s` | `66.61 tok/s` | **`85.53 tok/s` median** (`85.81` peak, `82.88` mean) | **`+10.9%` (`+8.4 tok/s`)** | **`+28.4%`** |
| **Prompt reading (64K-token prompt, cold)** | `1,524 tok/s` | `254 tok/s` | **`1,627.5 tok/s`** (`64,354` tok in `39.54 s`, `cached=0`) | **`+6.8%` (`+103.5 tok/s`)** | **`+540.7%` (`6.4×`)** |
| **Eight chats at once (total, drafts on)** | `104 tok/s` | — | **`139.25 tok/s`** (`17.41 tok/s/chat`; `150.94` in Run #1) | **`+33.9%` (`+35.3 tok/s`)** | — |

---

## Root Cause Analysis

### 1. Why 64K Cold Prefill Was 6× Behind (`254` vs. `1,524 tok/s`)
- **Primary bottleneck (`tcp_host` fallback over 2.5 GbE LAN):** In `rdma_proxy` (`TF_COLL_KIND=rdma`), `TF_COLL_BULK` defaults to `legacy`, which routes any gather larger than `TF_COLL_SLOT_KIB` through `tcp_host`. Because our nodes use pure USB4 RDMA (`usb4_rdma0` + `usb4_rdma5`) with `eno1` (2.5 GbE LAN) as the control interface, **100% of 2048-row prefill gathers (`host 15544` in rank logs) bypassed USB4 RDMA and stalled on 2.5 GbE LAN**, leaving both GPUs 86% idle (`244–254 tok/s`).
- **Fix #1 (`TF_COLL_BULK=rdma_dma`):** Switching bulk collectives to `TF_COLL_BULK=rdma_dma` (`TF_COLL_BULK_CHUNK_MIB=4`, `TF_COLL_BULK_WINDOW=4`, `TF_COLL_BULK_CPU=7`) eliminated all `tcp_host` fallback and immediately jumped 64K cold prefill **4.7×** from `254` → **`1,205.2 tok/s`**. (Note: `rdma_dmabuf` fails with `VerbsFailed` on `usb4_rdma` because `ibv_reg_dmabuf_mr` is unsupported; `TF_COLL_BULK_WINDOW=8` overflows the `usb4_rdma` QP with `PostFailed`, so `WINDOW=4` is required.)
- **Fix #2 (Prefill kernel & split boosters):** Enabling StrixFold's opt-in prefill flags — **`TF_DS_PREFILL_SPLIT=256`**, **`TF_DS_PREFILL_SPLIT_LARGE=1`**, **`TF_DS_HIPBLASLT=1251`**, **`TF_DS_PREFILL_MOE_ATOMIC=1`**, and **`TF_DS_ENGRAM_AIO=1`** (at 2048-row chunks; `4096`-row chunks regressed prefill by `-8%`) — lifted 64K cold prefill from `1,205.2` → **`1,627.5 tok/s`** (`1,606.1 tok/s` at 16K cold), beating the `1,524 tok/s` Dec 2026 headline by **`+6.8%`**.

### 2. Why 1-Chat Code Decode Was 10.5 tok/s Behind (`66.61` vs. `77.1 tok/s`)
- **2-rail decode striping was disabled:** Previous runs set `TF_COLL_PROXY_STRIPE_KIB=64` (and lacked `TF_RDMA_DEVICES2`), so decode gathers (16–48 KiB) never striped across the second USB4 RDMA rail (`cable2 0`). Setting `TF_RDMA_DEVICES=usb4_rdma0,usb4_rdma0`, `TF_RDMA_DEVICES2=usb4_rdma5,usb4_rdma5`, `TF_COLL_PROXY_STRIPE_KIB=16`, `TF_DS_ROUND_MS=...`, `TF_DS_DRAFT_MS=0`, and CPU pinning (`taskset -c 0-5,8-21,24-31`, proxy on CPU 6, bulk on CPU 7) jumped 1-chat code decode to **`81.02 tok/s`** median.
- **Decode kernel boosters:** Adding **`TF_DS_HC_INLINE=1`** (`TF_DS_HC_SIDE=0`, cutting hyper-connection mixes from 4 → 2 launches/site), **`TF_DS_L2_PREFETCH=1`**, **`TF_DS_ENGRAM_AIO=1`**, and **`DEBUG_HIP_GRAPH_SEGMENT_SCHEDULING=1`** pushed 1-chat code decode to **`85.53 tok/s` median (`85.81 tok/s` peak, `82.88 tok/s` mean)** — **`+10.9%`** above `77.1 tok/s`.

### 3. Eight-Chat Concurrent Throughput (`139.25–150.94 tok/s` vs. `104 tok/s`)
- With `STREAMS=8`, `PARALLEL=8`, `POOL=131072`, `ROUND_ROWS=16`, and **`TF_DS_DRAFT_BYPASS_AT=6`**, 8 concurrent 256-token coding chats completed in `13.57–14.71 s` (`2,048` total completion tokens), delivering **`139.25 tok/s`** in the final tuned config (**`+33.9%`** above `104 tok/s`) and **`150.94 tok/s`** in Run #1.

---

## Controlled Iteration Log

| Run | Key Config Delta | 1-Chat Code (med / mean / max) | 64K Cold Prefill | 16K Cold Prefill | 8 Chats Total | Notes |
|---|---|---:|---:|---:|---:|---|
| **Prior `v3`** | `BULK=legacy`, `SLOT=16384`, `STRIPE=64` | `66.61 tok/s` | `254.0 tok/s` | `241.1 tok/s` | — | `tcp_host` LAN fallback (`host 1018`) |
| **Run #1** | `BULK=rdma_dma`, `SLOT=4352`, `STRIPE=16`, `ROUND_MS`, `taskset` | `81.02 / 79.70 / 82.38` | `1,205.2 tok/s` (`76K`) | `1,183.8 tok/s` | **`150.94 tok/s`** | 4.7× prefill jump; beats 1-chat & 8-chat |
| **Run #2** | + `CHUNK_ROWS=4096`, `HIPBLASLT=1251`, `MOE_ATOMIC=1`, `HC_INLINE=1`, `L2_PREFETCH=1` | `83.94 / 83.18 / 87.67` | `1,105.6 tok/s` (`64K`) | `1,103.2 tok/s` | `127.73 tok/s` | `4096`-row chunk regressed prefill; `HC_INLINE` + `L2_PREFETCH` boosted decode |
| **Run #3** | `BULK=legacy`, `SLOT=32768` (test if coherent slab fits 2048-row) | `84.22 / 81.91 / 85.96` | `244.7 tok/s` (`64K`) | — | — | Still fell back to `tcp_host` (`host 15544`) |
| **Run #4** | `BULK=rdma_dma`, `WINDOW=8`, `SIGNAL_EVERY=8`, `PREFILL_SPLIT=256`, `PREFILL_SPLIT_LARGE=1` | **`85.91 / 83.44 / 86.48`** | `PostFailed` | — | — | `WINDOW=8` overflowed `usb4_rdma` QP |
| **Run #5 (Winner)** | **`BULK=rdma_dma`, `WINDOW=4`, `PREFILL_SPLIT=256`, `PREFILL_SPLIT_LARGE=1`, `HIPBLASLT=1251`, `MOE_ATOMIC=1`, `ENGRAM_AIO=1`, `HC_INLINE=1`, `L2_PREFETCH=1`** | **`85.53 / 82.88 / 85.81`** | **`1,627.5 tok/s`** (`64,354` tok) | **`1,606.1 tok/s`** (`18,952` tok) | **`139.25 tok/s`** (`17.41`/chat) | **Beats all 3 Dec 2026 headlines cleanly** |

---

## Baked into `strix-os` v3

All Run #5 winning defaults have been baked into `sysext/strixfold-gfx1151/build-sysext.sh` (`/usr/lib/strix/strixfold/defaults.env`).
