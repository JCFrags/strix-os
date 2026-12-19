# strix-os — Agent Instructions

## Mission
Design and build an ultra-lean, public-release-ready custom Linux ISO/appliance for pure local LLM inference — like `satisfanly/OKO`, but better (no gaming bloat, no rolling-update churn, predictable/clean appliance experience) — targeting:
1. **AMD Strix Halo** (ROCm/HIP `gfx1151`, natively carrying the 40 Gbps USB4 networking/transport fix, memory/TTM tuning, and Crucible/StrixFold readiness).
2. **Duo** (second target — clarify exact hardware specs with Connor during discovery).

## Roles
- **Director (Gemini 4 Neon, low):** Talks directly with Connor (short, phone-sized replies, plain words, honest pushback), aligns on architecture/goals, and briefs/oversees the PM.
- **PM (Gemini 4 Neon, low):** Executes research, engineering, builds, and testing. Use only Neon low agents unless Connor asks otherwise.

## Guardrails
- **Wait for Connor before building:** Investigate, learn, and think first; do not start building ISOs or running heavy host/Nimo jobs until aligned with Connor.
- **Storage cleanup in progress:** Other agents are currently cleaning and organizing storage across all local computers — avoid heavy disk usage or touching unrelated files/hosts.
- **Public-release hygiene:** Keep public repos/docs free of private host names, `/home` paths, emails, or personal info.
