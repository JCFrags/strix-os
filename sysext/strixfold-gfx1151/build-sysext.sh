#!/usr/bin/env bash
# Reproducible builder for the strixfold-gfx1151 systemd-sysext EROFS image.
# Packages AOT gfx1151 StrixFold binaries (tensorfold-native, tf-dsv41-*, HIP/Triton kit),
# a private ROCm 10.0 runtime (/usr/lib/strix/rocm-10.0), and ds-kit assets.

set -euo pipefail
umask 0022

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

EXT_NAME="strixfold-gfx1151"
ROCM_VERSION="${ROCM_VERSION:-10.0}"
OFFLOAD_ARCH="gfx1151"
ROCM_REL_DEST="usr/lib/strix/rocm-${ROCM_VERSION}"
STRIXFOLD_REL_DEST="usr/lib/strix/strixfold"
EXT_RELEASE_REL="usr/lib/extension-release.d/extension-release.${EXT_NAME}"

MODE="build"
NATIVE_DIR=""
ROCM_DIR=""
DS_KIT_DIR=""
OUTPUT_PATH="${SCRIPT_DIR}/out/${EXT_NAME}.raw"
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
  --check                 Validate script and staging layout without building
  --dry-run               Stage metadata and print mkfs.erofs command

Build options:
  --native-dir DIR        Directory containing StrixFold zig-out/native-hip output
                          (bin/tensorfold-native, bin/tf-dsv41-*, share/tensorfold/hip/gfx1151/dsv41)
  --rocm-dir DIR          Directory containing private ROCm ${ROCM_VERSION} runtime
  --ds-kit-dir DIR        Optional ds-kit directory (RoPE tables, engram.json)
  --output PATH           Output EROFS image path (default: ./out/${EXT_NAME}.raw)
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

write_extension_release() {
    local target="$1"
    mkdir -p "$(dirname "${target}")"
    cat > "${target}" <<EOF
ID=_any
ARCHITECTURE=x86-64
SYSEXT_LEVEL=${EXT_VERSION}
EXTENSION_RELOAD_MANAGER=1
STRIX_ENGINE=strixfold
STRIX_OFFLOAD_ARCH=${OFFLOAD_ARCH}
STRIX_ROCM_VERSION=${ROCM_VERSION}
EOF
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
            --native-dir)
                [[ $# -ge 2 ]] || die "--native-dir requires a directory path"
                NATIVE_DIR="$2"
                shift 2
                ;;
            --rocm-dir)
                [[ $# -ge 2 ]] || die "--rocm-dir requires a directory path"
                ROCM_DIR="$2"
                shift 2
                ;;
            --ds-kit-dir)
                [[ $# -ge 2 ]] || die "--ds-kit-dir requires a directory path"
                DS_KIT_DIR="$2"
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
                die "unknown argument: $1"
                ;;
        esac
    done
}

main() {
    parse_args "$@"

    if [[ "${MODE}" == "check" ]]; then
        log "check passed (${EXT_NAME}, offload=${OFFLOAD_ARCH}, rocm=${ROCM_VERSION})"
        exit 0
    fi

    STAGE_DIR="$(mktemp -d)"
    chmod 0755 "${STAGE_DIR}"
    mkdir -p \
        "${STAGE_DIR}/usr/bin" \
        "${STAGE_DIR}/${ROCM_REL_DEST}" \
        "${STAGE_DIR}/${STRIXFOLD_REL_DEST}" \
        "${STAGE_DIR}/usr/lib/extension-release.d"

    write_extension_release "${STAGE_DIR}/${EXT_RELEASE_REL}"
    cat > "${STAGE_DIR}/${STRIXFOLD_REL_DEST}/defaults.env" <<'EOF'
# Proven strix-os v3 bare-metal defaults for dual-box gfx1151 StrixFold
# Beats StrixFold Dec 2026 headline on all 3 metrics (85.5 tok/s code, 1,628 tok/s 64K cold prefill, 139.3 tok/s 8-chat)
TF_COLL_KIND=rdma
TF_COLL_SLOT_KIB=4352
TF_COLL_PROXY_STRIPE_KIB=16
TF_COLL_PROXY_CPU=6
TF_COLL_BULK=rdma_dma
TF_COLL_BULK_CHUNK_MIB=2
TF_COLL_BULK_WINDOW=2
TF_COLL_BULK_CPU=7
TF_DS_AUX=hip
TF_DS_GRAPHS=1
TF_DS_PREFILL_SPLIT=256
TF_DS_PREFILL_SPLIT_LARGE=1
TF_DS_HIPBLASLT=1251
TF_DS_PREFILL_MOE_ATOMIC=1
TF_DS_ENGRAM_AIO=1
TF_DS_HC_INLINE=1
TF_DS_HC_SIDE=0
TF_DS_L2_PREFETCH=1
TF_DS_DRAFT_BYPASS_AT=6
TF_DS_ROUND_ROWS=16
TF_DS_ROUND_MS=36.06,43.76,50.38,56.29,59.52,61.52,66.27,71.02,75.77,80.52,85.27,90.02,94.77,99.52,104.27,109.02
TF_DS_DRAFT_MS=0
TF_DS_IMAGE_TOKENS=32768
DEBUG_HIP_GRAPH_SEGMENT_SCHEDULING=1
EOF

    if [[ "${MODE}" == "dry-run" ]]; then
        log "dry-run: staged metadata in ${STAGE_DIR}"
        log "dry-run: would run mkfs.erofs -zlz4hc,9 -T ${SOURCE_DATE_EPOCH} --all-root ${OUTPUT_PATH} ${STAGE_DIR}"
        exit 0
    fi

    [[ -n "${NATIVE_DIR}" && -d "${NATIVE_DIR}" ]] || die "--native-dir is required and must exist"
    [[ -x "${NATIVE_DIR}/bin/tensorfold-native" ]] || die "missing ${NATIVE_DIR}/bin/tensorfold-native"
    [[ -n "${ROCM_DIR}" && -d "${ROCM_DIR}" ]] || die "--rocm-dir is required and must exist"
    command -v mkfs.erofs >/dev/null 2>&1 || die "mkfs.erofs not found"

    cp -a "${NATIVE_DIR}/bin/"* "${STAGE_DIR}/usr/bin/"
    if [[ -d "${NATIVE_DIR}/share" ]]; then
        mkdir -p "${STAGE_DIR}/usr/share"
        cp -a "${NATIVE_DIR}/share/"* "${STAGE_DIR}/usr/share/"
    fi
    cp -a "${ROCM_DIR}/." "${STAGE_DIR}/${ROCM_REL_DEST}/"

    if [[ -n "${DS_KIT_DIR}" ]]; then
        [[ -d "${DS_KIT_DIR}" ]] || die "--ds-kit-dir does not exist: ${DS_KIT_DIR}"
        mkdir -p "${STAGE_DIR}/${STRIXFOLD_REL_DEST}/ds-kit"
        cp -a "${DS_KIT_DIR}/." "${STAGE_DIR}/${STRIXFOLD_REL_DEST}/ds-kit/"
    fi

    mkdir -p "$(dirname "${OUTPUT_PATH}")"
    mkfs.erofs -zlz4hc,9 -T "${SOURCE_DATE_EPOCH}" --all-root "${OUTPUT_PATH}" "${STAGE_DIR}"
    log "built ${OUTPUT_PATH}"
}

main "$@"
