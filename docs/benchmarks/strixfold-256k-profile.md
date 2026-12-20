# Dual-Box `strix-os` v2 — 256K Context Full-System Bottleneck Profile

## Overview

This report profiles dual-node **`strix-os` v2** (Linux `7.3.10`, `512 MiB` BIOS UMA carveout, `124 GiB` GTT/node) running **StrixFold** (`DeepSeek-V4.1-Flash` EXL3 2.9bpw, `nixlab-1214-2.9bpw`, TP=2, 2-rail USB4 RDMA `usb4_rdma0` + `usb4_rdma5`, HIP Graphs `TF_DS_GRAPHS=1`) at **`--context 262144 --parallel 1`** across a sustained 6-turn growing agentic coding workload pushing context from **33.6K to 219.2K tokens**, paired with 1-second full-system telemetry on both nodes.

---

## 1. 256K Context Bring-Up & Memory Footprint

> [!NOTE]
> The default 64K RoPE table kit (`rows: 65536`) triggers `ShortRopeTable` at `--context 262144`. Generating a 266,240-row RoPE table (`262144 + 4096` draft/window headroom; plain base `10000`, compressed YaRN base `160000`, factor `16`, `original_length=65536`) enabled clean 256K boot (`context: 262126`) in **28 s**.

| Metric | Node 0 (Rank 0) | Node 1 (Rank 1) |
|---|---|---|
| **Model Open (Ready)** | `27.99 s` (`99.2 GiB`, `3.5 GiB/s`) | `26.91 s` (`99.2 GiB`, `3.7 GiB/s`) |
| **Idle `MemAvailable` (post-load)** | **`19.0 GiB`** (`105 GiB` used) | **`19.0 GiB`** (`105 GiB` used) |
| **Post-219K `MemAvailable` (min)** | **`18.54 GiB`** (`106 GiB` used) | **`18.72 GiB`** (`106 GiB` used) |
| **GTT Used (Idle → 219K)** | `103.07 GiB` → `103.16 GiB` | `103.07 GiB` → `103.16 GiB` |
| **VRAM Used** | `153.9 MiB` | `152.1 MiB` |
| **Swap / KFD Evictions (`dmesg`)** | **`0 B` / `0` evictions** | **`0 B` / `0` evictions** |

DeepSeek MLA KV cache is extraordinarily compact: growing context to **219,183 tokens** consumed `< 0.1 GiB` of additional GTT, leaving **18.5+ GiB** of free headroom per node with zero swap and zero KFD evictions.

---

## 2. Sustained 6-Turn Growing Agentic Coding Pass (33.6K → 219.2K Tokens)

Workload: 6 sequential turns (`max_tokens=384`, `temperature=0`, `enable_thinking=false`, `drafts=on`) appending realistic non-repetitive Rust systems modules (~33–42K new tokens per turn) with full conversation history retained.

| Turn | Total Prompt | New Tokens (`Δ`) | TTFT | Delta Prefill | Gen Tokens | Decode | Wall Time |
|---|---|---|---|---|---|---|---|
| **1** | `33,609` | `+33,609` | `140.15 s` | `239.8 tok/s` | `384` | `49.29 tok/s` | `147.94 s` |
| **2** | `67,761` | `+34,152` | `146.07 s` | `233.8 tok/s` | `384` | `52.57 tok/s` | `153.37 s` |
| **3** | `101,171` | `+33,410` | `141.24 s` | `236.5 tok/s` | `384` | `47.89 tok/s` | `149.26 s` |
| **4** | `135,260` | `+34,089` | `147.22 s` | `231.5 tok/s` | `384` | `50.57 tok/s` | `154.81 s` |
| **5** | `176,901` | `+41,641` | `185.38 s` | `224.6 tok/s` | `384` | `50.60 tok/s` | `192.97 s` |
| **6** | `219,183` | `+42,282` | `182.76 s` | `231.4 tok/s` | `384` | `56.94 tok/s` | `189.50 s` |

**StrixFold `/metrics` totals across all 6 turns:**
- `prompt_tokens_total`: **`733,885`** | `prompt_tokens_cached_total`: **`509,952`** (**69.5% overall prefix cache hit**; near-100% reuse of prior turns)
- `generation_tokens_total`: **`2,304`** | `mtp_drafted_total`: **`2,406`** | `mtp_accepted_total`: **`1,543`** (**64.1% draft acceptance**)
- **Zero long-context decode cliff:** decode stayed flat at **48–57 tok/s** all the way to **219K tokens**!

---

## 3. Simultaneous 1-Second Full-System Telemetry (Idle vs. Prefill vs. Decode)

Captured at 1 Hz on both nodes across a dedicated `16,594`-token fresh prefill (`TTFT = 68.82 s`, `241.1 tok/s`) + `512`-token decode (`7.98 s`, `64.16 tok/s`) pass:

### Node 0 (Rank 0)

| Subsystem / Metric | Idle | Prefill (`16.6K` tok) | Decode (`512` tok) |
|---|---|---|---|
| **GPU Busy % (avg / med / max)** | `0%` | **`13.7% / 14.0% / 17.0%`** | **`87.1% / 97.0% / 100.0%`** |
| **GPU SCLK / MCLK (med)** | `600 / 1000 MHz` | `1,037 / 1,000 MHz` | **`2,543 / 1,000 MHz`** (max `2,695`) |
| **APU PPT Power (avg / med / max)** | `12.8 W` | `37.8 / 38.4 / 41.0 W` | **`98.9 / 98.0 / 116.7 W`** |
| **GPU Edge Temp (avg / max)** | `38.0 °C` | `43.0 / 51.0 °C` | `58.9 / 63.0 °C` |
| **CPU Total / Max-Core % (med)** | `0.0% / 0.0%` | `3.2% / 100.0%` | `6.4% / 100.0%` |
| **USB4 `rdma0` TX / RX (avg / max)** | `0.0 MB/s` | **`0.0 / 0.0 MB/s`** | `18.3 / 18.2 MB/s` (max `65.4`) |
| **USB4 `rdma5` TX / RX (avg / max)** | `0.0 MB/s` | **`0.0 / 0.0 MB/s`** | `18.2 / 18.2 MB/s` (max `65.4`) |
| **USB4 RDMA Lost Frames** | `0` | `0` | **`0`** |
| **NVMe Engram Read (avg / max)** | `0.0 MB/s` | `1.2 / 27.9 MB/s` (`276 IOPS`) | `7.0 / 8.9 MB/s` (`1,640 IOPS`, `0.57 ms` await) |

### Node 1 (Rank 1)

| Subsystem / Metric | Idle | Prefill (`16.6K` tok) | Decode (`512` tok) |
|---|---|---|---|
| **GPU Busy % (avg / med / max)** | `0%` | **`12.7% / 13.0% / 15.0%`** | **`90.7% / 98.0% / 100.0%`** |
| **GPU SCLK / MCLK (med)** | `600 / 1000 MHz` | `1,050 / 1,000 MHz` | **`2,854 / 1,000 MHz`** (max `2,897`) |
| **APU PPT Power (avg / med / max)** | `11.9 W` | `38.5 / 39.2 / 42.0 W` | **`128.4 / 137.1 / 140.8 W`** |
| **GPU Edge Temp (avg / max)** | `38.0 °C` | `43.7 / 55.0 °C` | `66.9 / 69.0 °C` |
| **CPU Total / Max-Core % (med)** | `0.1% / 0.5%` | `3.2% / 100.0%` | `6.4% / 100.0%` |
| **USB4 `rdma0` TX / RX (avg / max)** | `0.0 MB/s` | **`0.0 / 0.0 MB/s`** | `18.4 / 18.5 MB/s` (max `70.5`) |
| **USB4 `rdma5` TX / RX (avg / max)** | `0.0 MB/s` | **`0.0 / 0.0 MB/s`** | `18.4 / 18.5 MB/s` (max `70.5`) |
| **USB4 RDMA Lost Frames** | `0` | `0` | **`0`** |
| **NVMe Engram Read (avg / max)** | `0.0 MB/s` | `1.7 / 23.6 MB/s` (`407 IOPS`) | `9.9 / 13.1 MB/s` (`2,346 IOPS`, `0.73 ms` await) |

---

## 4. Exact Bottleneck Diagnosis

1. **Prefill / TTFT Bottleneck (`~230–240 tok/s`): `tcp_host` Fallback Over LAN (GPU 86% Idle!)**
   - During 2048-row chunked prefill, **both GPUs sit at only 13–14% busy (`38 W`, `43 °C`, `1,037 MHz` SCLK)** while **USB4 RDMA traffic is `0.0 MB/s`** and a single CPU core is pinned at `100%`.
   - Root cause (confirmed in startup logs): `rdma_proxy` uses `4352 KiB` slots and routes **`larger gathers through tcp_host`** (2.5 GbE LAN). Because 2048-row prefill gathers exceed `4352 KiB`, **prefill completely bypasses both 40 Gbps USB4 RDMA rails** and stalls on `tcp_host`!
   - **Actionable fix:** Increasing `TF_COLL_SLOT_MIB` (or reducing `TF_DS_PREFILL_CHUNK_ROWS`) to keep prefill gathers on USB4 RDMA should unlock a multi-fold prefill speedup.

2. **Decode Bottleneck (`48–64 tok/s`): Node 0 PPT Power Cap Asymmetry + LPDDR5X Bandwidth**
   - During decode, both GPUs saturate at **97–100% busy**, and both USB4 RDMA rails stripe evenly (`18.3 + 18.2 MB/s` avg, `65–70 MB/s` peak, `0` lost frames — latency-bound, not bandwidth-bound).
   - **Critical hardware finding:** Node 1 boosts to **`2,854 MHz` SCLK at `137 W` (`67 °C`)**, whereas Node 0 is capped at **`2,543 MHz` SCLK at `98 W` (`58 °C`)** — a **39 W / 311 MHz asymmetry**! Because TP=2 is lockstep-synchronized at every collective, Node 0's lower PPT limit throttles both nodes. Raising Node 0's PPT ceiling via `ryzenadj` to match Node 1 (`120–140 W`) is an immediate, reboot-free win to test.

3. **Non-Bottlenecks (Ruled Out by Telemetry):**
   - **NVMe SSD (Engram):** Only `1–13 MB/s` (`275–2,620 IOPS`, `0.57–1.62 ms` await) — nowhere near NVMe saturation.
   - **Thermals:** Peak `63 °C` (Node 0) and `69 °C` (Node 1) — zero thermal throttling.
   - **Memory / KFD:** `18.5+ GiB` free, `0 B` swap, `0` KFD evictions at 219K context.
