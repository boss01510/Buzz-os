#!/usr/bin/env bash
set -euo pipefail
# Phase F5 Waydroid runtime initializer & app launcher (Rev 3 §4.3, Decision D4)

DRY_RUN=0
ACTION="status"
LAUNCH_APP=""
STACK="fdroid"
NETWORK="none"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BUZZD_DIR="${BUZZ_BUZZD_DIR:-}"
if [[ -z "${BUZZD_DIR}" ]]; then
    for candidate in "${SCRIPT_DIR}/../buzz-pkg/buzzd" /usr/lib/buzz/buzzd; do
        if [[ -d "${candidate}" ]]; then
            BUZZD_DIR="${candidate}"
            break
        fi
    done
fi

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --network)
            NETWORK="${2:?--network requires none|web|updates|desktop}"
            shift 2
            ;;
        --init)
            ACTION="init"
            shift
            ;;
        --fdroid)
            STACK="fdroid"
            shift
            ;;
        --microg)
            STACK="microg"
            shift
            ;;
        --launch)
            ACTION="launch"
            LAUNCH_APP="${2:?--launch requires an Android package ID}"
            shift 2
            ;;
        *)
            echo "[ERROR] Unknown option: $1" >&2
            exit 2
            ;;
    esac
done

SESSION_TYPE="${BUZZ_WAYLAND_OVERRIDE:-${XDG_SESSION_TYPE:-}}"
if [[ "${SESSION_TYPE}" != "wayland" ]]; then
    echo "[ERROR] Waydroid requires a Wayland session (detected '${SESSION_TYPE:-unset}')." >&2
    exit 1
fi

BINDER_NODE="${BUZZ_BINDER_DEV:-}"
if [[ -n "${BINDER_NODE}" ]]; then
    if [[ ! -e "${BINDER_NODE}" ]]; then
        echo "[ERROR] Kernel binder device missing at ${BINDER_NODE}." >&2
        exit 1
    fi
elif [[ ! -e /dev/binder && ! -e /dev/binderfs/binder && ! -e /dev/binderfs/binder-control ]]; then
    # Stock Ubuntu 26.04 ships binder_linux (binderfs); load and mount binderfs if absent.
    if [[ "$(id -u)" -eq 0 ]]; then
        if command -v modprobe >/dev/null 2>&1; then
            modprobe binder_linux devices="binder,hwbinder,vndbinder" 2>/dev/null \
                || modprobe binder_linux 2>/dev/null || true
        fi
        if [[ ! -e /dev/binder && ! -e /dev/binderfs/binder-control ]] && grep -qw binder /proc/filesystems 2>/dev/null; then
            mkdir -p /dev/binderfs
            mount -t binder binder /dev/binderfs 2>/dev/null || true
        fi
    fi
    if [[ ! -e /dev/binder && ! -e /dev/binderfs/binder && ! -e /dev/binderfs/binder-control ]]; then
        echo "[ERROR] Kernel binder device missing (/dev/binder or /dev/binderfs/binder-control)." >&2
        exit 1
    fi
fi

case "${NETWORK}" in
    none|web|updates|desktop) ;;
    *)
        echo "[ERROR] Unsupported network mode: ${NETWORK}" >&2
        exit 2
        ;;
esac

if [[ "${STACK}" == "microg" ]]; then
    echo "[waydroid-setup] WARNING: MicroG opt-in requested; requires signature-spoofing policy acknowledgment (D4)." >&2
    INIT_VARIANT="GAPPS"
else
    INIT_VARIANT="VANILLA"
fi

if [[ "${ACTION}" == "launch" ]]; then
    CMD=(waydroid app launch "${LAUNCH_APP}")
elif [[ "${ACTION}" == "init" ]]; then
    CMD=(waydroid init -s "${INIT_VARIANT}")
else
    echo "[waydroid-setup] Ready (stack=${STACK}, mem_cap=600M, net=${NETWORK}, session=wayland)."
    exit 0
fi

RULES=""
if [[ -n "${BUZZD_DIR}" ]]; then
    RULES="$(PYTHONPATH="${BUZZD_DIR}" python3 -c \
        'import sys; from domain_gen import render_waydroid_network; print(render_waydroid_network(sys.argv[1]), end="")' \
        "${NETWORK}")"
fi

if (( DRY_RUN == 1 )); then
    echo "[waydroid-setup] mem_cap=600M stack=${STACK} net=${NETWORK}"
    printf '%q ' "${CMD[@]}"
    printf '\n'
    printf '%s\n' "${RULES}"
    exit 0
fi

if [[ -n "${RULES}" ]]; then
    if [[ "$(id -u)" -eq 0 ]] && command -v nft >/dev/null 2>&1; then
        printf '%s' "${RULES}" | nft -f -
    else
        echo "[WARN] Not root; Waydroid network policy not applied." >&2
    fi
fi

exec "${CMD[@]}"
