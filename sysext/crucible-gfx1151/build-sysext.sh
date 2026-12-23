#!/usr/bin/env bash
# Reproducible builder for the crucible-gfx1151 systemd-sysext EROFS image.
# Packages AOT --offload-arch=gfx1151 Crucible binaries, a private ROCm 7.2.4
# runtime (/usr/lib/strix/rocm-7.2.4), and hardened systemd units.

set -euo pipefail
umask 0022

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNITS_DIR="${SCRIPT_DIR}/units"

EXT_NAME="crucible-gfx1151"
ROCM_VERSION="7.2.4"
OFFLOAD_ARCH="gfx1151"
ROCM_REL_DEST="usr/lib/strix/rocm-${ROCM_VERSION}"
EXT_RELEASE_REL="usr/lib/extension-release.d/extension-release.${EXT_NAME}"

MODE="build"
CRUCIBLE_DIR=""
ROCM_DIR=""
OUTPUT_PATH="${SCRIPT_DIR}/${EXT_NAME}.raw"
EXT_VERSION="0.1.0"
SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-1735689600}"

STAGE_DIR=""

cleanup() {
    if [[ -n "${STAGE_DIR}" && -d "${STAGE_DIR}" ]]; then
        rm -rf "${STAGE_DIR}"
    fi
}
trap cleanup EXIT

usage() {
    cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Build or validate the ${EXT_NAME} systemd-sysext read-only EROFS image.

Modes:
  --check                 Validate unit files and layout without building
  --dry-run               Validate, stage metadata/units, and print mkfs.erofs command

Build options:
  --crucible-dir DIR      Directory containing AOT (${OFFLOAD_ARCH}) Crucible binaries
  --rocm-dir DIR          Directory containing private ROCm ${ROCM_VERSION} runtime
  --output PATH           Output EROFS image path (default: ./${EXT_NAME}.raw)
  --version VER           Extension version string (default: ${EXT_VERSION})
  -h, --help              Show this help message
EOF
}

die() {
    printf 'error: %s\n' "$*" >&2
    exit 1
}

log() {
    printf '[%s] %s\n' "${EXT_NAME}" "$*"
}

require_line() {
    local file="$1"
    local pattern="$2"
    local desc="$3"
    if ! grep -Fq -- "${pattern}" "${file}"; then
        die "missing ${desc} ('${pattern}') in ${file}"
    fi
}

validate_units() {
    local slice_file="${UNITS_DIR}/strix-engine.slice"
    local service_file="${UNITS_DIR}/strix-crucible.service"

    [[ -f "${slice_file}" ]] || die "missing required unit: ${slice_file}"
    [[ -f "${service_file}" ]] || die "missing required unit: ${service_file}"

    require_line "${slice_file}" "[Slice]" "Slice section"
    require_line "${slice_file}" "MemoryMax=infinity" "unbounded memory limit"
    require_line "${slice_file}" "CPUWeight=" "CPU weight"
    require_line "${slice_file}" "IOWeight=" "IO weight"

    require_line "${service_file}" "Slice=strix-engine.slice" "engine slice assignment"
    require_line "${service_file}" "LimitMEMLOCK=infinity" "MEMLOCK limit"
    require_line "${service_file}" "OOMScoreAdjust=-500" "OOM score protection"
    require_line "${service_file}" "After=strix-power.service strix-usb4-irq.service network-online.target" "service ordering"
    require_line "${service_file}" "ROCM_PATH=/usr/lib/strix/rocm-${ROCM_VERSION}" "ROCM_PATH"
    require_line "${service_file}" "LD_LIBRARY_PATH=/usr/lib/strix/rocm-${ROCM_VERSION}/lib" "LD_LIBRARY_PATH"
    require_line "${service_file}" "HSA_OVERRIDE_GFX_VERSION=11.5.1" "HSA_OVERRIDE_GFX_VERSION"
    require_line "${service_file}" "GPU_MAX_HEAP_SIZE=100" "GPU_MAX_HEAP_SIZE"
    require_line "${service_file}" "/var/lib/strix/kv-cache" "KV cache directory"
    require_line "${service_file}" "ExecStart=/usr/bin/crucible-server" "ExecStart binary"

    log "validated systemd units: strix-engine.slice, strix-crucible.service"
}

write_extension_release() {
    local target="$1"
    mkdir -p "$(dirname "${target}")"
    cat > "${target}" <<EOF
ID=_any
ARCHITECTURE=x86-64
SYSEXT_LEVEL=${EXT_VERSION}
EXTENSION_RELOAD_MANAGER=1
STRIX_ENGINE=crucible
STRIX_OFFLOAD_ARCH=${OFFLOAD_ARCH}
STRIX_ROCM_VERSION=${ROCM_VERSION}
EOF
}

validate_extension_release() {
    local target="$1"
    [[ -f "${target}" ]] || die "missing extension-release file: ${target}"
    require_line "${target}" "ID=_any" "ID=_any"
    require_line "${target}" "ARCHITECTURE=x86-64" "ARCHITECTURE=x86-64"
}

stage_common_layout() {
    local root="$1"
    mkdir -p \
        "${root}/usr/bin" \
        "${root}/${ROCM_REL_DEST}" \
        "${root}/usr/lib/systemd/system" \
        "${root}/usr/lib/extension-release.d"

    install -m 0644 "${UNITS_DIR}/strix-engine.slice" "${root}/usr/lib/systemd/system/strix-engine.slice"
    install -m 0644 "${UNITS_DIR}/strix-crucible.service" "${root}/usr/lib/systemd/system/strix-crucible.service"

    write_extension_release "${root}/${EXT_RELEASE_REL}"
    validate_extension_release "${root}/${EXT_RELEASE_REL}"
}

parse_args() {
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --check)
                MODE="check"
                shift
                ;;
            --dry-run)
                MODE="dry-run"
                shift
                ;;
            --crucible-dir)
                [[ $# -ge 2 ]] || die "--crucible-dir requires a directory path"
                CRUCIBLE_DIR="$2"
                shift 2
                ;;
            --rocm-dir)
                [[ $# -ge 2 ]] || die "--rocm-dir requires a directory path"
                ROCM_DIR="$2"
                shift 2
                ;;
            --output)
                [[ $# -ge 2 ]] || die "--output requires a file path"
                OUTPUT_PATH="$2"
                shift 2
                ;;
            --version)
                [[ $# -ge 2 ]] || die "--version requires a value"
                EXT_VERSION="$2"
                shift 2
                ;;
            -h|--help)
                usage
                exit 0
                ;;
            *)
                die "unknown option: $1 (use --help for usage)"
                ;;
        esac
    done
}

main() {
    parse_args "$@"

    validate_units

    if [[ "${MODE}" == "check" ]]; then
        STAGE_DIR="$(mktemp -d)"
        stage_common_layout "${STAGE_DIR}"
        log "check passed: layout, units, and extension-release metadata are valid"
        exit 0
    fi

    STAGE_DIR="$(mktemp -d)"
    stage_common_layout "${STAGE_DIR}"

    if [[ "${MODE}" == "dry-run" ]]; then
        log "dry-run staged layout:"
        log "  /${EXT_RELEASE_REL} (ID=_any, ARCHITECTURE=x86-64)"
        log "  /usr/lib/systemd/system/strix-engine.slice"
        log "  /usr/lib/systemd/system/strix-crucible.service"
        log "  /usr/bin/ (AOT --offload-arch=${OFFLOAD_ARCH} Crucible binaries from ${CRUCIBLE_DIR:-<--crucible-dir>})"
        log "  /${ROCM_REL_DEST}/ (private ROCm ${ROCM_VERSION} runtime from ${ROCM_DIR:-<--rocm-dir>})"
        log "dry-run command:"
        printf '  mkfs.erofs -zlz4hc,9 -T %s --all-root %q %q\n' \
            "${SOURCE_DATE_EPOCH}" "${OUTPUT_PATH}" "${STAGE_DIR}"
        exit 0
    fi

    # Full build mode
    command -v mkfs.erofs >/dev/null 2>&1 || die "mkfs.erofs is required for full build (install erofs-utils)"
    [[ -n "${CRUCIBLE_DIR}" && -d "${CRUCIBLE_DIR}" ]] || die "--crucible-dir must point to an existing directory"
    [[ -f "${CRUCIBLE_DIR}/crucible-server" ]] || die "missing crucible-server binary in ${CRUCIBLE_DIR}"
    [[ -n "${ROCM_DIR}" && -d "${ROCM_DIR}" ]] || die "--rocm-dir must point to an existing ROCm ${ROCM_VERSION} directory"

    log "staging AOT ${OFFLOAD_ARCH} Crucible binaries from ${CRUCIBLE_DIR}"
    cp -a "${CRUCIBLE_DIR}/." "${STAGE_DIR}/usr/bin/"
    chmod 0755 "${STAGE_DIR}/usr/bin/crucible-server"

    log "staging private ROCm ${ROCM_VERSION} runtime from ${ROCM_DIR}"
    cp -a "${ROCM_DIR}/." "${STAGE_DIR}/${ROCM_REL_DEST}/"

    mkdir -p "$(dirname "${OUTPUT_PATH}")"
    rm -f "${OUTPUT_PATH}"

    log "building reproducible EROFS image: ${OUTPUT_PATH}"
    mkfs.erofs \
        -zlz4hc,9 \
        -T "${SOURCE_DATE_EPOCH}" \
        --all-root \
        "${OUTPUT_PATH}" \
        "${STAGE_DIR}"

    log "built ${OUTPUT_PATH} successfully"
}

main "$@"
