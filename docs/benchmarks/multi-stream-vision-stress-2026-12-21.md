# Multi-Stream Vision, Concurrency & Prefix-Cache Stress Report

- **Date:** 2026-12-21
- **Hardware:** 2-node AMD Strix Halo (`gfx1151`, 2×128 GiB unified memory, 2-rail USB4 RDMA)
- **Workload:** `mia-derisked-2.9bpw` (`--parallel 2 --context 262144 --vision-max-images 256`)
- **Result:** **PASS** (0 HTTP/vision errors, 0 RDMA/KFD/OOM dmesg faults, 93.5% aggregate prefix-cache hit rate, token-for-token post-cancel exactness verified)

## Concurrent Streams

| Stream | Workload | Turns / Images | Context Depth | Prefix Cache Hit | Errors |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Stream A** | Live browser screenshots (`web open`/`scroll`/`shot`, full history, `temp=0`, `max_tokens=64`) | 40 turns / 40 PNGs | 713 → 27,582 tok | 26,624 / 27,582 (96.5% on T40) | 0 |
| **Stream B** | Concurrent coding + tool calls + live browser screenshots (`temp=0`, `max_tokens=128`) | 10 turns / 5 PNGs + 4 tool calls | 22,314 → 25,882 tok | 24,576 / 25,882 (95.0% on T10) | 0 |
| **Stream C** | 3rd concurrent queueing + mid-decode cancel (20 chunks) + post-cancel exactness | 3 requests | Queueing verified (`requests_waiting=1`) | N/A | 0 (`exact_match=True`) |

## Cluster Telemetry (Before → After)

- **Rank 0:** `MemAvailable` 15.55 GiB → 14.42 GiB, GTT `105.80 GiB` → `106.04 GiB`, 0 new dmesg faults
- **Rank 1:** `MemAvailable` 17.23 GiB → 16.42 GiB, GTT `104.56 GiB` → `104.77 GiB`, 0 new dmesg faults
- **Aggregate Metrics Delta:**
  - Prompt tokens: `+2,099,250` (`+1,961,984` cached = **93.5%**)
  - Generated tokens: `+14,013`
  - Speculative decode acceptance: `+10,337 / +14,221` (**72.7%**)
  - Post-test state: `requests_running=0`, `requests_waiting=0`

## Upstream Fix Landed

- Fixed prefix-cached image row accounting in `StrixFold` (`encoder.zig` + `lanes.zig`) so images already covered by a resumed prefix (`0..from` / `0..start`) do not count against `TF_DS_IMAGE_TOKENS` (`imageRowsCap`), preventing `error.TooManyImageRows` on long multi-turn vision sessions.
