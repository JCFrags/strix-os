#!/usr/bin/env bash
# strix-power-tune.sh — Safely apply performance platform profile and AMDGPU
# high DPM performance level when supported by the host sysfs interface.
set -euo pipefail

log() {
  printf '[strix-power] %s\n' "$*"
}

# 1. ACPI platform profile -> performance
platform_profile="/sys/firmware/acpi/platform_profile"
platform_choices="/sys/firmware/acpi/platform_profile_choices"
if [[ -w "${platform_profile}" ]]; then
  if [[ ! -r "${platform_choices}" ]] || grep -qw 'performance' "${platform_choices}"; then
    if printf 'performance\n' > "${platform_profile}" 2>/dev/null; then
      log "set ${platform_profile}=performance"
    else
      log "warning: failed to write ${platform_profile}"
    fi
  else
    log "warning: 'performance' not listed in ${platform_choices}"
  fi
else
  log "info: ${platform_profile} not available; skipping"
fi

# 2. CPU scaling governor -> performance (if amd_pstate active/passive exposes it)
gov_count=0
for gov_file in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
  [[ -w "${gov_file}" ]] || continue
  if printf 'performance\n' > "${gov_file}" 2>/dev/null; then
    gov_count=$(( gov_count + 1 ))
  fi
done
if [[ "${gov_count}" -gt 0 ]]; then
  log "set scaling_governor=performance on ${gov_count} CPUs"
fi

# 3. AMDGPU DPM performance level -> auto (on shared-PPT Strix Halo APUs,
# forcing 'high' wastes shared PPT headroom; 'auto' measured +2.9% faster 16K decode)
gpu_count=0
for dpm_file in /sys/class/drm/card*/device/power_dpm_force_performance_level; do
  [[ -w "${dpm_file}" ]] || continue
  if printf 'auto\n' > "${dpm_file}" 2>/dev/null; then
    log "set ${dpm_file}=auto"
    gpu_count=$(( gpu_count + 1 ))
  else
    log "warning: failed to write ${dpm_file}"
  fi
done
if [[ "${gpu_count}" -eq 0 ]]; then
  log "info: no writable AMDGPU power_dpm_force_performance_level found; skipping"
fi

# 4. Ensure BIOS UMA carveout is set to 0 (512 MiB) via AMDGPU sysfs when supported
for uma_file in /sys/class/drm/card*/device/uma/carveout; do
  [[ -w "${uma_file}" ]] || continue
  cur="$(cat "${uma_file}" 2>/dev/null || true)"
  if [[ "${cur}" != "0" ]]; then
    if printf '0\n' > "${uma_file}" 2>/dev/null; then
      log "set ${uma_file}=0 (512 MiB UMA carveout; applies on next reboot)"
    fi
  fi
done

# 5. Optional SMU PPT parity via ryzenadj (opt-in via /etc/strix-os/power.conf or env).
# Bare-metal dual-box A/B showed matching Node 0 (85 W) to Node 1 (120/140/160 W)
# improves lockstep TP=2 decode by +3.2% and prefill by +1.1% at 53-56 C.
if [[ -r /etc/strix-os/power.conf ]]; then
  # shellcheck disable=SC1091
  source /etc/strix-os/power.conf
fi
if [[ "${STRIX_RYZENADJ_ENABLE:-0}" == "1" ]]; then
  if command -v ryzenadj >/dev/null 2>&1; then
    stapm="${STRIX_PPT_STAPM_MW:-120000}"
    fast="${STRIX_PPT_FAST_MW:-160000}"
    slow="${STRIX_PPT_SLOW_MW:-140000}"
    if ryzenadj --stapm-limit="${stapm}" --fast-limit="${fast}" --slow-limit="${slow}" >/dev/null 2>&1; then
      log "applied ryzenadj PPT limits: stapm=${stapm}mW fast=${fast}mW slow=${slow}mW"
    else
      log "warning: ryzenadj failed to apply PPT limits"
    fi
  else
    log "info: STRIX_RYZENADJ_ENABLE=1 set, but ryzenadj binary not installed; skipping"
  fi
fi
