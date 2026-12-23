#!/usr/bin/env bash
# build-rootfs.sh — Reproducible A/B EROFS rootfs image builder for strix-os.
# Stages the rootfs overlay, validates required appliance configs, computes
# ttm.pages_limit / ttm.page_pool_size for the target host memory, and builds
# a read-only EROFS image via mkfs.erofs.
set -euo pipefail
umask 0022

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOTFS_DIR="${SCRIPT_DIR}"
OUTPUT_IMG="${ROOTFS_DIR}/out/strix-os-rootfs.erofs"
MEM_GIB=128
HEADROOM_GIB=4
DRY_RUN=0
CHECK_ONLY=0
SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-1700000000}"

REQUIRED_FILES=(
  "boot/loader/loader.conf"
  "boot/loader/entries/strix-max.conf"
  "boot/loader/entries/strix-safe.conf"
  "etc/udev/rules.d/70-strix-usb4.rules"
  "etc/systemd/network/10-mgmt-eno1.network"
  "etc/systemd/network/20-usb4-ip.network"
  "etc/sysctl.d/90-strix-os.conf"
  "etc/systemd/journald.conf.d/90-strix-os.conf"
  "etc/systemd/system/strix-system.slice"
  "etc/systemd/system/strix-usb4-irq.service"
  "etc/systemd/system/strix-power.service"
  "etc/systemd/system/tmp.mount.d/size.conf"
  "usr/local/sbin/strix-usb4-irq-tune.sh"
  "usr/local/sbin/strix-power-tune.sh"
)

usage() {
  cat <<'EOF'
Usage: build-rootfs.sh [OPTIONS]

Options:
  --dry-run             Validate overlay, compute TTM pages, stage into a
                        temporary directory, and print the mkfs.erofs command
                        without building the final image.
  --check               Validate required rootfs files and TTM calculation only.
  --output <path>       Output EROFS image path (default: rootfs/out/strix-os-rootfs.erofs).
  --mem-gib <N>         Target host RAM in GiB (default: 128).
  --headroom-gib <N>    OS memory headroom in GiB (default: 4).
  -h, --help            Show this help message.
EOF
}

log() {
  printf '[build-rootfs] %s\n' "$*"
}

die() {
  printf '[build-rootfs] ERROR: %s\n' "$*" >&2
  exit 1
}

compute_ttm_pages() {
  local mem_gib="$1"
  local headroom_gib="$2"
  if [[ ! "${mem_gib}" =~ ^[0-9]+$ ]] || [[ ! "${headroom_gib}" =~ ^[0-9]+$ ]]; then
    die "mem-gib and headroom-gib must be positive integers"
  fi
  if (( mem_gib <= headroom_gib )); then
    die "mem-gib (${mem_gib}) must be greater than headroom-gib (${headroom_gib})"
  fi
  # 1 GiB = 262144 4-KiB pages
  echo $(( (mem_gib - headroom_gib) * 262144 ))
}

validate_overlay() {
  local missing=0
  local rel path
  for rel in "${REQUIRED_FILES[@]}"; do
    path="${ROOTFS_DIR}/${rel}"
    if [[ ! -f "${path}" ]]; then
      printf '[build-rootfs] MISSING: %s\n' "${rel}" >&2
      missing=$(( missing + 1 ))
    fi
  done
  if (( missing > 0 )); then
    die "validation failed: ${missing} required rootfs file(s) missing"
  fi

  local script
  for script in \
    "${ROOTFS_DIR}/usr/local/sbin/strix-usb4-irq-tune.sh" \
    "${ROOTFS_DIR}/usr/local/sbin/strix-power-tune.sh"; do
    if [[ ! -x "${script}" ]]; then
      die "helper script is not executable: ${script}"
    fi
  done

  log "validated ${#REQUIRED_FILES[@]} required rootfs overlay files"
}

stage_overlay() {
  local stage_dir="$1"
  local ttm_pages="$2"

  chmod 0755 "${stage_dir}"
  mkdir -p "${stage_dir}/boot/loader/entries" \
           "${stage_dir}/etc/udev/rules.d" \
           "${stage_dir}/etc/systemd/network" \
           "${stage_dir}/etc/sysctl.d" \
           "${stage_dir}/etc/systemd/journald.conf.d" \
           "${stage_dir}/etc/systemd/system" \
           "${stage_dir}/etc/systemd/system/tmp.mount.d" \
           "${stage_dir}/usr/local/sbin" \
           "${stage_dir}/var/lib/strix"

  local rel
  for rel in "${REQUIRED_FILES[@]}"; do
    cp -a "${ROOTFS_DIR}/${rel}" "${stage_dir}/${rel}"
  done

  # Apply computed ttm.pages_limit and ttm.page_pool_size to staged boot entries
  local entry
  for entry in \
    "${stage_dir}/boot/loader/entries/strix-max.conf" \
    "${stage_dir}/boot/loader/entries/strix-safe.conf"; do
    sed -i \
      -e "s/ttm\.pages_limit=[0-9]\+/ttm.pages_limit=${ttm_pages}/g" \
      -e "s/ttm\.page_pool_size=[0-9]\+/ttm.page_pool_size=${ttm_pages}/g" \
      "${entry}"
  done

  log "staged overlay to ${stage_dir} (ttm.pages_limit=${ttm_pages})"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --check)
      CHECK_ONLY=1
      shift
      ;;
    --output)
      [[ $# -ge 2 ]] || die "--output requires a path argument"
      OUTPUT_IMG="$2"
      shift 2
      ;;
    --mem-gib)
      [[ $# -ge 2 ]] || die "--mem-gib requires an integer argument"
      MEM_GIB="$2"
      shift 2
      ;;
    --headroom-gib)
      [[ $# -ge 2 ]] || die "--headroom-gib requires an integer argument"
      HEADROOM_GIB="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      die "unknown argument: $1"
      ;;
  esac
done

validate_overlay
TTM_PAGES="$(compute_ttm_pages "${MEM_GIB}" "${HEADROOM_GIB}")"
log "computed TTM pages for ${MEM_GIB} GiB RAM (${HEADROOM_GIB} GiB headroom): ${TTM_PAGES}"

if (( CHECK_ONLY == 1 )); then
  log "check mode passed"
  exit 0
fi

STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "${STAGE_DIR}"' EXIT

stage_overlay "${STAGE_DIR}" "${TTM_PAGES}"

MKFS_CMD=(
  mkfs.erofs
  -zlz4hc
  -T "${SOURCE_DATE_EPOCH}"
  --all-root
  "${OUTPUT_IMG}"
  "${STAGE_DIR}"
)

if (( DRY_RUN == 1 )); then
  log "dry-run: would run: ${MKFS_CMD[*]}"
  log "dry-run passed"
  exit 0
fi

if ! command -v mkfs.erofs >/dev/null 2>&1; then
  die "mkfs.erofs not found in PATH (install erofs-utils or use --dry-run)"
fi

mkdir -p "$(dirname "${OUTPUT_IMG}")"
log "building EROFS image: ${OUTPUT_IMG}"
"${MKFS_CMD[@]}"
log "built ${OUTPUT_IMG} successfully"
