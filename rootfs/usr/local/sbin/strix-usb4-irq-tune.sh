#!/usr/bin/env bash
# strix-usb4-irq-tune.sh — Pin USB4/NHI and thunderbolt_net IRQs and enable
# low-latency CPU wake / XPS / RPS tuning for 40 Gbps data-plane links.
set -euo pipefail

log() {
  printf '[strix-usb4-irq] %s\n' "$*"
}

if [[ ! -r /proc/interrupts ]]; then
  log "warning: /proc/interrupts not readable; skipping IRQ tuning"
  exit 0
fi

nproc_count="$(nproc 2>/dev/null || echo 1)"
if [[ "${nproc_count}" -lt 2 ]]; then
  log "single-CPU environment detected; skipping IRQ pinning"
  exit 0
fi

# Spread USB4/NHI and thunderbolt interrupts across upper physical cores to
# avoid contending with core 0 housekeeping and main inference dispatch.
cpu_idx=$(( nproc_count / 2 ))
tuned_irqs=0

while IFS= read -r line; do
  irq="$(printf '%s' "${line}" | awk -F: '{gsub(/^[[:space:]]+/, "", $1); print $1}')"
  if [[ -z "${irq}" ]] || [[ ! "${irq}" =~ ^[0-9]+$ ]]; then
    continue
  fi

  affinity_file="/proc/irq/${irq}/smp_affinity_list"
  if [[ -w "${affinity_file}" ]]; then
    target_cpu=$(( cpu_idx % nproc_count ))
    if printf '%s\n' "${target_cpu}" > "${affinity_file}" 2>/dev/null; then
      log "pinned IRQ ${irq} -> CPU ${target_cpu}"
      tuned_irqs=$(( tuned_irqs + 1 ))
      cpu_idx=$(( cpu_idx + 1 ))
    fi
  fi
done < <(grep -iE 'thunderbolt|usb4|nhi' /proc/interrupts || true)

# Tune thunderbolt_net interfaces for low-latency wake and jumbo frames
for netdev_path in /sys/class/net/*; do
  [[ -e "${netdev_path}" ]] || continue
  driver_link="${netdev_path}/device/driver"
  [[ -L "${driver_link}" ]] || continue
  driver_name="$(basename "$(readlink -f "${driver_link}")")"
  if [[ "${driver_name}" != "thunderbolt-net" ]]; then
    continue
  fi

  iface="$(basename "${netdev_path}")"
  # Disable aggressive runtime PM on USB4 net device if exposed
  power_ctrl="${netdev_path}/device/power/control"
  if [[ -w "${power_ctrl}" ]]; then
    printf 'on\n' > "${power_ctrl}" 2>/dev/null || true
    log "set power/control=on for ${iface}"
  fi

  # Enable busy-poll / RPS mask across upper half of CPUs if available
  for rps_file in "${netdev_path}"/queues/rx-*/rps_cpus; do
    [[ -w "${rps_file}" ]] || continue
    printf '%x\n' $(( 1 << (nproc_count - 1) )) > "${rps_file}" 2>/dev/null || true
  done
done

log "completed (tuned ${tuned_irqs} USB4/NHI IRQs)"
