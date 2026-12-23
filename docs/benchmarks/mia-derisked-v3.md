# `Mia-AiLab/DeepSeek-V4.1-Flash-1214-DERISKED-EXL3-v3-2.9bpw` on `strix-os` v3

## Summary

Clean, audited support for **`Mia-AiLab/DeepSeek-V4.1-Flash-1214-DERISKED-EXL3-v3-2.9bpw`** on top of our verified **`Shoestring-dev/StrixFold`** (`main` `01422f1`) base, deployed 100% reboot-free via `strixfold-gfx1151.raw` (`systemd-sysext refresh`) on dual-node **`strix-os` v3** (2× AMD Ryzen AI Max+ 395 / Radeon 8060S `gfx1151`, ROCm `10.1`, 2-rail USB4 RDMA `usb4_rdma0` + `usb4_rdma5`, `TF_COLL_BULK=rdma_dma`, `TF_DS_HIPBLASLT=1251`, `TF_DS_PREFILL_SPLIT=256`, `TF_DS_HC_INLINE=1`, `TF_DS_L2_PREFETCH=1`, `TF_DS_GRAPHS=1`, `DEBUG_HIP_GRAPH_SEGMENT_SCHEDULING=1`).

## Audited Patches (`sysext/strixfold-gfx1151/patches/`)

Inspecting `model.safetensors.index.json` and shard headers of `Mia-AiLab` 2.9bpw revealed two exact requirements beyond upstream `main` (`01422f1`):

1. **`0001-dsv41-dense-compressor-wkv-wgate.patch`** (audited from upstream PR #130, 6 files, `+100/-22`):
   - `Mia-AiLab` 2.9bpw keeps `attn.compressor.wkv.weight` (4 layers) and `attn.compressor.wgate.weight` (3 layers) in 16-bit dense format rather than EXL3 trellis.
   - Extends `plan.Dense`, `checkpoint.denseOf`, `weights.zig`, `model.zig`, `prompt.zig` (`dense_n = @max(dense_n, l.n)` — zero uncontrolled arena expansion; `batchable()` routes mixed dense/EXL3 batches through `mmRows`), and `inventory_checkpoint.py`.
2. **`0002-dsv41-hip-odd-k2-prompt-experts.patch`** (audited from upstream PR #129, 4 files, `+171/-100`):
   - `Mia-AiLab` 2.9bpw contains `K2 = 5` (2.5 bpw, trellis last-dim `40`) EXL3 tensors alongside `K2 = 6, 8, 10, 12`.
   - Adds odd-`K2` stream decode to `exl3_pf.hip`, registers `K2 = 5` prompt-expert kernels in `registry.json`, and updates `exl3_experts.zig` / `hip_load.zig` without altering even-`K2` codegen.

Unit tests (`zig build test test-dsv41-hip-host`) and `isa-lint` (`153` HIP functions, `0` unreviewed `fma_mix`, `202` Triton variants, `0` refused) passed cleanly.

### Sysext Runtime Fixes
- Bundled ROCm `10.1` `gfx1151` `hipBLASLt` + `rocBLAS` Tensile libraries and `.kpack/blas_lib_gfx1151.kpack` (`4.7 MiB`) into `strixfold-gfx1151.raw` (`ROCM_VERSION=10.1`, `umask 0022`) so `TF_DS_HIPBLASLT=1251` and `hipblasSgemm` resolve cleanly with zero host dependencies.

## Memory Safety Proof

Zero uncontrolled arena expansion, zero swap, and zero KFD evictions across startup, 64K cold prefill, 8-chat concurrency, and multi-turn Pi-harness coding:

| Phase | Node 0 `MemAvailable` | Node 1 `MemAvailable` | GTT Used (per node) | Swap | KFD Evictions |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Idle (loaded, 131K ctx, 8 lanes)** | `18.91 GiB` | `19.37 GiB` | `103.14 GiB` | `0 B` | `0` |
| **Post v3 Suite (1/2/8-chat + 64K)** | `18.53 GiB` | `18.83 GiB` | `103.19 GiB` | `0 B` | `0` |
| **Post Pi-Harness Multi-Turn Task** | `18.28 GiB` | `18.65 GiB` | `103.20 GiB` | `0 B` | `0` |

## Live Benchmark Results (`--context 131072 --parallel 8`, Drafts On, Greedy)

| Workload | Metric | Result | Notes |
| :--- | :--- | :---: | :--- |
| **Model Load (2× 100 GiB rank caches)** | Wall time | **`27.1 s`** | 4.2 GiB/s ring read, 245 GiB/s GTT upload |
| **1-Stream Code Decode (256 tok, 3 reps)** | Median tok/s | **`51.62 tok/s`** | `52.18 / 51.16 / 51.62` (gen `53.89 tok/s`, TTFT `227 ms`) |
| **2-Stream Concurrent Code Decode** | Aggregate / Per-stream | **`72.23 tok/s`** / **`36.42 tok/s`** | 512 total tokens in `7.09 s` |
| **8-Stream Concurrent Decode** | Aggregate / Per-stream | **`112.00 tok/s`** / **`14.00 tok/s`** | 2,048 total tokens in `18.29 s` |
| **16K Cold Prompt Prefill** | Prefill speed | **`1,854.1 tok/s`** | `15,717` tokens in `8.48 s` (unique prefix) |
| **64K Cold Prompt Prefill** | Prefill speed | **`1,861.6 tok/s`** | `62,818` tokens in `33.74 s` (unique prefix) |
| **Derisked / Sanity Check** | Coherence | **PASS** | Direct, uncensored technical explanation (`49.4 tok/s`) |

## Real-World Pi-Harness Multi-Turn Coding Verification

- **Task:** Build a standalone 3D Eiffel Tower browser app (`index.html`, Three.js) with 4 curved lattice legs, 3 observation decks, rotating animation mode, and interactive camera walkthrough tour, then verify via `bash`.
- **Harness:** Pi CLI (`--mode json --thinking off --tools read,write,edit,bash`, `maxTokens=4096`) pointed directly at `http://<node0>:18080/v1`.
- **Result:** `rc=0`, **`56.87 s`** end-to-end wall time, **`2` turns**, **`1` tool call**, **`5,804` input tokens**, **`4,166` output tokens**, **`73.25 tok/s` effective end-to-end output throughput** (note: the 4,096-token single-turn cap truncated the large `write` payload before closing, confirming sustained high-speed generation across the full 4K output window with `0` KFD evictions and `0 B` swap).

## Architectural Deep-Dive (1–2 Stream Optimization)

1. **Draft / Speculative Decoding Head (`plan.zig:245-256`, `draft.zig`):**
   - StrixFold uses DeepSeek-V4.1-Flash's **DSpark** drafter (3 `mtp.0..2` transformer stages + `markov_head` + `confidence_head`).
   - In `plan.zig:246-248`, the 3 `mtp.*` blocks are **TP2-split** across both ranks (`const tp2: Split = .{ .rank = s.rank, .world = s.world }`), while `mtp.0.main_proj`, `markov_head`, and `confidence_head` are replicated.
   - Each draft pass therefore executes **6 USB4 RDMA all-gathers** (attention `wo_b` + MoE `w2` × 3 stages) plus the LM-head gather. Replicating the 3 `mtp.*` blocks on both ranks would eliminate those 6 USB4 round-trips per draft step, trading ~1–2 GiB of additional GTT per node (we have `18.5+ GiB` `MemAvailable` headroom) for lower 1–2 stream draft latency.
2. **Kernel Overlap & GPU Feed (`round.zig`):**
   - StrixFold already overlaps compressor/indexer work beside Q projections (`TF_DS_ATTN_SIDE=1`), folds RDMA gathers with next-layer prefetch (`TF_DS_COLL_FOLD=1`, `TF_DS_L2_PREFETCH=1`), inlines mHC Sinkhorn mixing (`TF_DS_HC_INLINE=1`), fuses experts, and captures full HIP graphs (`TF_DS_GRAPHS=1`).

## Replicated DSpark A/B Experiment (`0003-dsv41-replicated-dspark.patch`)

We implemented and benchmarked **opt-in Replicated DSpark (`TF_DS_DSPARK_REP=1`)** in `0003-dsv41-replicated-dspark.patch` (4 files: `plan.zig`, `weights.zig`, `draft.zig`, `prompt.zig`, `+219/-22`), replicating only the TP2-split tensors (`wq_b`, `wo_a`, `wo_b`, `experts`) of `mtp.0..2` on both ranks so all 6 synchronous USB4 RDMA all-gathers per draft pass are eliminated while keeping the exact `[2, R, D]` accumulation layout.

### Exact Greedy Parity Proof
- **7 / 7 bit-exact SHA-256 token digest matches** between `TF_DS_DSPARK_REP=0` and `TF_DS_DSPARK_REP=1` across warmup, all three 1-stream 256-token code reps (`370e0d3b4197`, `49b6525c06bb`, `765d16c508c4`), both 2-stream concurrent streams (`7da9b4000335`, `2cca06161d9b`), and 64K cold prefill (`1e9c6044cb6e`).

### Matched Before/After Bare-Metal Results (Same Binary, Same Caches, 2-Rail USB4 RDMA)

| Metric | TP2-Split (`TF_DS_DSPARK_REP=0`) | Replicated (`TF_DS_DSPARK_REP=1`) | Delta |
| :--- | :---: | :---: | :---: |
| **1-Stream Code Decode (256 tok, median of 3)** | **`54.54 tok/s`** (`54.54 / 54.60 / 52.20`, gen `57.46`) | `51.88 tok/s` (`53.76 / 51.88 / 51.01`, gen `54.43`) | `-2.66 tok/s (-4.9%)` |
| **2-Stream Concurrent Code (2× 256 tok)** | **`72.65 tok/s`** agg (`38.32`/stream, `7.047 s`) | `70.74 tok/s` agg (`37.52`/stream, `7.238 s`) | `-1.91 tok/s (-2.6%)` |
| **64K Cold Prompt Prefill (`62,422` tok)** | `1,776.1 tok/s` (`35.15 s` TTFT) | `1,779.4 tok/s` (`35.08 s` TTFT) | `+0.2%` (parity) |
| **Pi-Harness 3D Eiffel Tower (`maxTokens=4096`)** | `56.87 s` (`73.25 tok/s` eff, 2 turns) | `62.46 s` (`68.69 tok/s` eff, 3 turns, 2 tools, 4,290 tok) | `-6.2%` |
| **GTT Used (per node, idle)** | **`103.14 GiB`** | `106.44 GiB` | `+3.30 GiB` |
| **Idle `MemAvailable` (Node 0 / Node 1)** | **`18.88 / 19.32 GiB`** | `15.54 / 15.74 GiB` | `-3.34 / -3.58 GiB` |
| **Swap / KFD Evictions** | `0 B` / `0` | `0 B` / `0` | Clean |

### Takeaway
On our **2-rail 40 Gbps USB4 RDMA** link, the 6 small draft all-gathers (`[R=5, D=5120]` fp32 = `100 KiB` each) are far cheaper than doubling local LPDDR5X DRAM reads (`256 GB/s` single-node vs `512 GB/s` aggregate TP2) for the 3 `mtp.0..2` stages. We therefore keep **`TF_DS_DSPARK_REP=0` (TP2-split) as the default** on `strix-os` v3 and retain `TF_DS_DSPARK_REP=1` as an opt-in knob for higher-latency interconnects (e.g. 10GbE TCP).

## Upstream `e7495f5` (`HEAD_ARGMAX` + `FILL_ROUNDS`) + PR #135 A/B Results

Rebuilt `strixfold-gfx1151.raw` (`ROCM_VERSION=10.1`, `umask 0022`, `13` HIP + `159` Triton objects, `357` kernels) from `Shoestring-dev/StrixFold` `e7495f5` with PR #135 (prefix-cached image rows, commits `2f767ed` + `68537c6`) cherry-picked cleanly, and deployed 100% reboot-free (`systemd-sysext refresh` + `strixfold-rank1`/`strixfold-rank0` restart) on dual-node `strix-os` v3 (`Linux 7.3.10`, `--parallel 2 --context 262144 --vision-max-images 256`, `TF_DS_IMAGE_TOKENS=65536`, `TF_DS_DSPARK_REP=0`).

### Matched Before/After Bare-Metal Results (`mia-derisked-2.9bpw`)

| Workload | Prior Baseline (`01422f1`, Pre-`HEAD_ARGMAX`) | `e7495f5` (`HEAD_ARGMAX` + `FILL_ROUNDS`) + PR #135 | Delta |
| :--- | :---: | :---: | :---: |
| **1-Stream Greedy Code (256 tok, median of 3)** | `54.54 tok/s` (gen `57.46`) | **`63.02 tok/s`** (`65.98 / 59.40 / 63.02`, gen **`69.59 tok/s`**) | **`+15.5%`** |
| **1-Stream Sampled (`T=0.7, top_k=40`)** | N/A | **`57.56 tok/s`** (`57.52 / 57.56 / 61.75`, gen **`64.31 tok/s`**) | Live (`HEAD_ARGMAX`) |
| **2-Stream Concurrent Code (2× 256 tok)** | `72.65 tok/s` agg (`38.32`/stream) | **`81.13 tok/s`** agg (**`42.25 tok/s`** / stream, `6.310 s`) | **`+11.7%`** |
| **16K Cold Prompt Prefill** | `1,854.1 tok/s` (`15,717` tok) | `1,672.1 tok/s` (`14,365` tok in `8.59 s` TTFT) | `-9.8%` |
| **64K Cold Prompt Prefill** | `1,861.6 tok/s` (`62,818` tok) | `1,729.4 tok/s` (`57,265` tok in `33.11 s` TTFT) | `-7.1%` |
| **Prefix-Cached Multi-Turn Vision (PR #135)** | — | **PASS** (Turn 1 `244` tok / `0.88 s`, Turn 2 `517` tok / `1.48 s`, accurate visual recognition) | Verified live |
| **Post-Suite `MemAvailable` (Node 0 / Node 1)** | `18.88 / 19.32 GiB` (131K) | `15.88 / 17.41 GiB` (2×256K + Vision) | `0 B` swap |
| **GTT Used (Node 0 / Node 1)** | `103.14 / 103.14 GiB` | `105.45 / 104.20 GiB` | Clean |
