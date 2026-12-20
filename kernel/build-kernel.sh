#!/usr/bin/env bash
# Reproducible minimal Linux 7.3/7.4 kernel build script for strix-os (AMD Strix Halo gfx1151).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

KERNEL_VERSION="${KERNEL_VERSION:-7.3.10}"
KERNEL_SERIES="${KERNEL_SERIES:-v7.x}"
KERNEL_TARBALL_URL="${KERNEL_TARBALL_URL:-https://cdn.kernel.org/pub/linux/kernel/${KERNEL_SERIES}/linux-${KERNEL_VERSION}.tar.xz}"
KERNEL_SHA256="${KERNEL_SHA256:-}"
CONFIG_FRAGMENT="${CONFIG_FRAGMENT:-${SCRIPT_DIR}/configs/strix-halo.fragment}"
BUILD_DIR="${BUILD_DIR:-${SCRIPT_DIR}/build}"
STAGING_DIR="${STAGING_DIR:-${SCRIPT_DIR}/staging}"
JOBS="${JOBS:-$(nproc)}"

# Reproducible build metadata
export KBUILD_BUILD_TIMESTAMP="${KBUILD_BUILD_TIMESTAMP:-1970-01-01 00:00:00 UTC}"
export KBUILD_BUILD_USER="${KBUILD_BUILD_USER:-strix}"
export KBUILD_BUILD_HOST="${KBUILD_BUILD_HOST:-strix-os}"
export ARCH="x86_64"

DRY_RUN=0

usage() {
    cat <<EOF
Usage: $(basename "$0") [--dry-run | --check] [--help]

Build a minimal pinned Linux 7.3/7.4 kernel for AMD Strix Halo (gfx1151) and
stage vmlinuz, modules, and out-of-tree build headers into STAGING_DIR.

Options:
  --dry-run, --check   Validate config fragment and print build plan without
                       downloading or compiling.
  -h, --help           Show this help message.

Environment variables:
  KERNEL_VERSION       Kernel version to build (default: ${KERNEL_VERSION})
  KERNEL_SERIES        kernel.org series path (default: ${KERNEL_SERIES})
  KERNEL_TARBALL_URL   Override source tarball URL
  KERNEL_SHA256        Optional expected SHA-256 checksum of the tarball
  CONFIG_FRAGMENT      Path to Kconfig fragment (default: ${CONFIG_FRAGMENT})
  BUILD_DIR            Working build directory (default: ${BUILD_DIR})
  STAGING_DIR          Output staging directory (default: ${STAGING_DIR})
  JOBS                 Parallel make jobs (default: nproc = ${JOBS})
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run|--check)
            DRY_RUN=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Error: unknown argument: $1" >&2
            usage >&2
            exit 1
            ;;
    esac
done

validate_fragment() {
    if [[ ! -f "${CONFIG_FRAGMENT}" ]]; then
        echo "Error: Kconfig fragment not found: ${CONFIG_FRAGMENT}" >&2
        exit 1
    fi

    local required_symbols=(
        "CONFIG_DRM_AMDGPU="
        "CONFIG_HSA_AMD=y"
        "CONFIG_DRM_AMDGPU_USERPTR=y"
        "CONFIG_AMD_PMC=y"
        "CONFIG_X86_AMD_PSTATE=y"
        "CONFIG_USB4=y"
        "CONFIG_USB4_NET=m"
        "CONFIG_IO_URING=y"
        "CONFIG_EROFS_FS=y"
        "CONFIG_EROFS_FS_ZIP=y"
        "CONFIG_CGROUPS=y"
        "CONFIG_MEMCG=y"
        "CONFIG_TRANSPARENT_HUGEPAGE=y"
        "CONFIG_TRANSPARENT_HUGEPAGE_ALWAYS=y"
        "CONFIG_MPTCP=y"
        "CONFIG_NVME_CORE=y"
        "CONFIG_BLK_DEV_NVME=y"
        "CONFIG_EFI_STUB=y"
    )

    local sym
    for sym in "${required_symbols[@]}"; do
        if ! grep -q "^${sym}" "${CONFIG_FRAGMENT}"; then
            echo "Error: required symbol '${sym}' missing from ${CONFIG_FRAGMENT}" >&2
            exit 1
        fi
    done
}

check_host_tools() {
    local tools=(tar make gcc bc bison flex perl)
    local t
    for t in "${tools[@]}"; do
        if ! command -v "${t}" >/dev/null 2>&1; then
            echo "Error: required build tool not found: ${t}" >&2
            exit 1
        fi
    done

    if ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
        echo "Error: neither curl nor wget is available for downloading kernel source" >&2
        exit 1
    fi
}

validate_fragment

if [[ "${DRY_RUN}" -eq 1 ]]; then
    cat <<EOF
[dry-run] Kconfig fragment validated: ${CONFIG_FRAGMENT}
[dry-run] Kernel version : ${KERNEL_VERSION}
[dry-run] Tarball URL    : ${KERNEL_TARBALL_URL}
[dry-run] Build dir      : ${BUILD_DIR}
[dry-run] Staging dir    : ${STAGING_DIR}
[dry-run] Parallel jobs  : ${JOBS}
[dry-run] Steps that would run:
  1. Download and extract linux-${KERNEL_VERSION}.tar.xz into ${BUILD_DIR}
  2. make defconfig
  3. scripts/kconfig/merge_config.sh -m .config ${CONFIG_FRAGMENT}
  4. make olddefconfig
  5. make -j${JOBS} bzImage modules
  6. Stage boot/vmlinuz-<krel>, lib/modules/<krel>, and usr/src/linux-headers-<krel> in ${STAGING_DIR}
EOF
    exit 0
fi

check_host_tools

mkdir -p "${BUILD_DIR}" "${STAGING_DIR}"

TARBALL="${BUILD_DIR}/linux-${KERNEL_VERSION}.tar.xz"
SRC_DIR="${BUILD_DIR}/linux-${KERNEL_VERSION}"

if [[ ! -f "${TARBALL}" ]]; then
    echo "Downloading ${KERNEL_TARBALL_URL}..."
    if command -v curl >/dev/null 2>&1; then
        curl -fL --retry 3 -o "${TARBALL}.tmp" "${KERNEL_TARBALL_URL}"
    else
        wget -O "${TARBALL}.tmp" "${KERNEL_TARBALL_URL}"
    fi
    mv "${TARBALL}.tmp" "${TARBALL}"
fi

if [[ -n "${KERNEL_SHA256}" ]]; then
    echo "${KERNEL_SHA256}  ${TARBALL}" | sha256sum -c -
fi

if [[ ! -d "${SRC_DIR}" ]]; then
    echo "Extracting ${TARBALL}..."
    tar -xf "${TARBALL}" -C "${BUILD_DIR}"
fi

pushd "${SRC_DIR}" >/dev/null

echo "Configuring kernel with ${CONFIG_FRAGMENT}..."
make defconfig
./scripts/kconfig/merge_config.sh -m .config "${CONFIG_FRAGMENT}"
make olddefconfig

echo "Building bzImage and modules (-j${JOBS})..."
make -j"${JOBS}" bzImage modules

KREL="$(make -s kernelrelease)"
echo "Staging kernel ${KREL} into ${STAGING_DIR}..."

mkdir -p "${STAGING_DIR}/boot"
cp -f arch/x86/boot/bzImage "${STAGING_DIR}/boot/vmlinuz-${KREL}"
cp -f .config "${STAGING_DIR}/boot/config-${KREL}"
printf '%s\n' "${KREL}" > "${STAGING_DIR}/kernel.release"

make INSTALL_MOD_PATH="${STAGING_DIR}" INSTALL_MOD_STRIP=1 modules_install

# Stage minimal headers/scripts required for out-of-tree module builds (e.g. strix-rdma)
HDR_DIR="${STAGING_DIR}/usr/src/linux-headers-${KREL}"
rm -rf "${HDR_DIR}"
mkdir -p "${HDR_DIR}"
cp -a Makefile Module.symvers .config "${HDR_DIR}/"
cp -a include scripts "${HDR_DIR}/"
mkdir -p "${HDR_DIR}/arch/x86"
cp -a arch/x86/Makefile arch/x86/include "${HDR_DIR}/arch/x86/"

popd >/dev/null

echo "Kernel ${KREL} staged successfully in ${STAGING_DIR}."
