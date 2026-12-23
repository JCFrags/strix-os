#!/usr/bin/env bash
# Out-of-tree build recipe for opt-in native USB4 RDMA (strix-rdma / donnerkeule, GPL-2.0).
# Installs into /lib/modules/<kver>/extra/ and does NOT auto-load by default;
# enable at runtime via `strix-ctl link usb4-rdma` on the `strix-max` profile.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

RDMA_REPO_URL="${RDMA_REPO_URL:-https://github.com/neuhaus/donnerkeule.git}"
RDMA_REF="${RDMA_REF:-main}"
RDMA_MODULE_NAME="${RDMA_MODULE_NAME:-thunderbolt_ibverbs}"
RDMA_SUBDIR="${RDMA_SUBDIR:-kernel}"
KERNEL_STAGING_DIR="${KERNEL_STAGING_DIR:-${SCRIPT_DIR}/../staging}"
KVER="${KVER:-}"
KDIR="${KDIR:-}"
INSTALL_MOD_PATH="${INSTALL_MOD_PATH:-${KERNEL_STAGING_DIR}}"
BUILD_DIR="${BUILD_DIR:-${SCRIPT_DIR}/build}"
JOBS="${JOBS:-$(nproc)}"

DRY_RUN=0

usage() {
    cat <<EOF
Usage: $(basename "$0") [--dry-run | --check] [--help]

Build the opt-in native USB4 RDMA kernel module (${RDMA_MODULE_NAME}, GPL-2.0)
against staged strix-os kernel headers and install into /lib/modules/<kver>/extra/.

Options:
  --dry-run, --check   Validate configuration and print build plan without
                       cloning or compiling.
  -h, --help           Show this help message.

Environment variables:
  RDMA_REPO_URL        Git repository URL for strix-rdma / donnerkeule
  RDMA_REF             Git branch, tag, or commit SHA (default: ${RDMA_REF})
  RDMA_MODULE_NAME     Kernel module name (default: ${RDMA_MODULE_NAME})
  KERNEL_STAGING_DIR   Path to staged kernel output (default: ${KERNEL_STAGING_DIR})
  KVER                 Target kernel release (auto-read from kernel.release if unset)
  KDIR                 Path to kernel build headers (auto-derived if unset)
  INSTALL_MOD_PATH     Root prefix for module install (default: ${INSTALL_MOD_PATH})
  BUILD_DIR            Working directory for source checkout (default: ${BUILD_DIR})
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

if [[ -z "${KVER}" && -f "${KERNEL_STAGING_DIR}/kernel.release" ]]; then
    KVER="$(tr -d '[:space:]' < "${KERNEL_STAGING_DIR}/kernel.release")"
fi

EFFECTIVE_KVER="${KVER:-<kver>}"
if [[ -n "${KDIR}" ]]; then
    EFFECTIVE_KDIR="${KDIR}"
elif [[ -n "${KVER}" && -d "${SCRIPT_DIR}/../build/linux-${KVER}" ]]; then
    EFFECTIVE_KDIR="${SCRIPT_DIR}/../build/linux-${KVER}"
else
    EFFECTIVE_KDIR="${KERNEL_STAGING_DIR}/usr/src/linux-headers-${EFFECTIVE_KVER}"
fi

if [[ "${DRY_RUN}" -eq 1 ]]; then
    cat <<EOF
[dry-run] Opt-in USB4 RDMA module build plan:
[dry-run] Repo URL       : ${RDMA_REPO_URL} (ref: ${RDMA_REF})
[dry-run] Module name    : ${RDMA_MODULE_NAME} (GPL-2.0, opt-in only)
[dry-run] Kernel release : ${EFFECTIVE_KVER}
[dry-run] Kernel headers : ${EFFECTIVE_KDIR}
[dry-run] Install target : ${INSTALL_MOD_PATH}/lib/modules/${EFFECTIVE_KVER}/extra/
[dry-run] Auto-load      : disabled (blacklisted in /etc/modprobe.d/strix-rdma-optin.conf;
                           activated via 'strix-ctl link usb4-rdma')
[dry-run] Steps that would run:
  1. Clone/checkout ${RDMA_REPO_URL} @ ${RDMA_REF} into ${BUILD_DIR}/src
  2. make -C ${EFFECTIVE_KDIR} M=${BUILD_DIR}/src/${RDMA_SUBDIR} -j${JOBS} modules
  3. make -C ${EFFECTIVE_KDIR} M=${BUILD_DIR}/src/${RDMA_SUBDIR} INSTALL_MOD_PATH=${INSTALL_MOD_PATH} INSTALL_MOD_DIR=extra modules_install
  4. Write ${INSTALL_MOD_PATH}/etc/modprobe.d/strix-rdma-optin.conf
  5. depmod -b ${INSTALL_MOD_PATH} ${EFFECTIVE_KVER}
EOF
    exit 0
fi

if [[ -z "${KVER}" ]]; then
    echo "Error: KVER is not set and ${KERNEL_STAGING_DIR}/kernel.release was not found." >&2
    echo "Run kernel/build-kernel.sh first or pass KVER and KDIR explicitly." >&2
    exit 1
fi

if [[ ! -d "${EFFECTIVE_KDIR}" ]]; then
    echo "Error: staged kernel headers not found at ${EFFECTIVE_KDIR}" >&2
    exit 1
fi

if [[ -f "${EFFECTIVE_KDIR}/.config" ]] && ! grep -q '^CONFIG_INFINIBAND_USER_MEM=y$' "${EFFECTIVE_KDIR}/.config"; then
    echo "Error: CONFIG_INFINIBAND_USER_MEM=y is required in ${EFFECTIVE_KDIR}/.config for ibv_reg_mr support" >&2
    exit 1
fi

for tool in git make; do
    if ! command -v "${tool}" >/dev/null 2>&1; then
        echo "Error: required tool not found: ${tool}" >&2
        exit 1
    fi
done

mkdir -p "${BUILD_DIR}"
SRC_DIR="${BUILD_DIR}/src"

if [[ ! -d "${SRC_DIR}/.git" ]]; then
    echo "Cloning ${RDMA_REPO_URL} (${RDMA_REF})..."
    git clone --depth 1 --branch "${RDMA_REF}" "${RDMA_REPO_URL}" "${SRC_DIR}"
else
    echo "Updating existing checkout in ${SRC_DIR}..."
    git -C "${SRC_DIR}" fetch --depth 1 origin "${RDMA_REF}"
    git -C "${SRC_DIR}" checkout FETCH_HEAD
fi

MOD_SRC_DIR="${SRC_DIR}${RDMA_SUBDIR:+/${RDMA_SUBDIR}}"

echo "Building ${RDMA_MODULE_NAME} against ${EFFECTIVE_KDIR}..."
make -C "${EFFECTIVE_KDIR}" M="${MOD_SRC_DIR}" -j"${JOBS}" modules

echo "Installing module into ${INSTALL_MOD_PATH}/lib/modules/${KVER}/extra/..."
make -C "${EFFECTIVE_KDIR}" M="${MOD_SRC_DIR}" \
    INSTALL_MOD_PATH="${INSTALL_MOD_PATH}" \
    INSTALL_MOD_DIR="extra" \
    modules_install

# Prevent auto-loading at boot so thunderbolt_net remains the default until
# explicitly switched via `strix-ctl link usb4-rdma`.
mkdir -p "${INSTALL_MOD_PATH}/etc/modprobe.d"
cat > "${INSTALL_MOD_PATH}/etc/modprobe.d/strix-rdma-optin.conf" <<EOF
# strix-os: keep native USB4 RDMA opt-in; enabled via \`strix-ctl link usb4-rdma\`
blacklist ${RDMA_MODULE_NAME}
EOF

if command -v depmod >/dev/null 2>&1; then
    depmod -b "${INSTALL_MOD_PATH}" "${KVER}"
fi

echo "Installed ${RDMA_MODULE_NAME} for ${KVER} (opt-in only)."
