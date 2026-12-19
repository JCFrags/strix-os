# Project Brief: Ultra-Lean LLM Inference Appliance OS (`strix-os`)

Created Dec 19, 2026 from Connor's handoff in `crucible-pd`.

## Connor's Vision
- **Why:** Headless CachyOS on `nimo-1`/`nimo-2` is lean (~200 MiB userspace, ~300 MiB unreclaimable kernel), but it is built with gaming in mind and has annoying rolling updates.
- **What:** Our own ultra-lean custom Linux ISO/appliance built specifically for pure local LLM inference — **designed with a public release in mind**, like `satisfanly/OKO` but better.
- **Customizations to carry natively:**
  - The **40 Gbps USB4 fix** (and related dual-box USB4 networking/transport support).
  - Strix Halo memory/TTM/VRAM tuning (`gfx1151`, ROCm/HIP, minimal overhead).
  - Clean, stable, non-rolling (or atomic/pinned) updates.
- **Two targets:**
  1. **Strix Halo** (single and dual-box setups).
  2. **Duo** (confirm exact hardware details with Connor).

## Useful Prior Context to Investigate
- Internal Strix Halo wiki: `~/Projects/strix-halo/ledger/stack.md` and `~/Projects/strix-halo/research/2026-11-27-first-round/E/round2.md` (notes on `satisfanly/OKO`).
- Recent community repos Connor spotted:
  - `https://github.com/LucRoot/Strix-Halo-Linux-Memory-Survival-Kit`
  - `https://github.com/hyukudan/strix-halo-usb4-driver`
  - `https://github.com/satisfanly/OKO`
- Our own USB4 lab notes in `~/Projects/crucible-pd/docs/usb4-lab.md` and `~/Projects/crucible-pd/docs/pr145-usb4.md`.

## Current Phase
- **Investigation & thinking only.** Do NOT start building ISOs or running heavy jobs yet (other agents are currently doing storage cleaning and organizing across all local computers).
- Research the prior art, form a clear recommendation (base approach: Buildroot vs. Yocto vs. immutable Arch/Debian/Fedora image, update model, kernel/USB4 patch strategy, what makes it genuinely better than OKO), and wait to discuss with Connor.
