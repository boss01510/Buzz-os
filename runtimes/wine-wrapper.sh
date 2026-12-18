#!/usr/bin/env bash
set -euo pipefail
# Offline-by-default Wine/Proton prefix launcher inside bubblewrap (Rev 4 FD3, Rev 3 §4.2)

ALLOW_NET=0
USE_DXVK=0
DRY_RUN=0
DOMAIN_NAME="app-wine-offline"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --allow-net)
            ALLOW_NET=1
            shift
            ;;
        --dxvk)
            USE_DXVK=1
            shift
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --domain)
            DOMAIN_NAME="${2:?--domain requires a value}"
            shift 2
            ;;
        --)
            shift
            break
            ;;
        -*)
            echo "[ERROR] Unknown option: $1" >&2
            exit 2
            ;;
        *)
            break
            ;;
    esac
done

PREFIX_DIR="${1:?Usage: wine-wrapper.sh [--allow-net] [--dxvk] [--domain NAME] [--dry-run] <prefix_dir> <exe_path>}"
EXE_PATH="${2:?Usage: wine-wrapper.sh [--allow-net] [--dxvk] [--domain NAME] [--dry-run] <prefix_dir> <exe_path>}"

mkdir -p "${PREFIX_DIR}/.cache"

NET_FLAGS=(--unshare-net)
if (( ALLOW_NET == 1 )); then
    NET_FLAGS=(--share-net)
fi

DLL_OVERRIDES="mscoree,mshtml="
if (( USE_DXVK == 1 )); then
    DLL_OVERRIDES="dxgi,d3d9,d3d10core,d3d11=n;${DLL_OVERRIDES}"
fi

# GUI/audio sockets must be reachable inside the sandbox or Wine apps start
# headless. Bind the session runtime dir (Wayland, PipeWire, Pulse), the X11
# socket, the DRM render nodes, and sysfs for driver discovery.
RUNTIME_ARGS=()
if [[ -n "${XDG_RUNTIME_DIR:-}" && -d "${XDG_RUNTIME_DIR}" ]]; then
    RUNTIME_ARGS+=(--bind "${XDG_RUNTIME_DIR}" "${XDG_RUNTIME_DIR}")
fi
if [[ -d /tmp/.X11-unix ]]; then
    RUNTIME_ARGS+=(--bind-try /tmp/.X11-unix /tmp/.X11-unix)
fi
if [[ -d /dev/dri ]]; then
    RUNTIME_ARGS+=(--dev-bind-try /dev/dri /dev/dri)
fi
if [[ -d /sys ]]; then
    RUNTIME_ARGS+=(--ro-bind /sys /sys)
fi

ENV_ARGS=()
for _var in WAYLAND_DISPLAY DISPLAY XDG_RUNTIME_DIR PULSE_SERVER PIPEWIRE_REMOTE; do
    if [[ -n "${!_var:-}" ]]; then
        ENV_ARGS+=("${_var}=${!_var}")
    fi
done

CMD=(
    bwrap
    --ro-bind /usr /usr
    --symlink usr/bin /bin
    --symlink usr/sbin /sbin
    --symlink usr/lib /lib
    --symlink usr/lib64 /lib64
    --ro-bind-try /etc /etc
    --dev /dev
    --proc /proc
    --tmpfs /tmp
    "${RUNTIME_ARGS[@]}"
    --bind "${PREFIX_DIR}" "${PREFIX_DIR}"
    --unshare-user
    --unshare-ipc
    --unshare-pid
    --unshare-uts
    --unshare-cgroup
    "${NET_FLAGS[@]}"
    --cap-drop ALL
    --new-session
    --die-with-parent
    env
    "${ENV_ARGS[@]}"
    "HOME=${PREFIX_DIR}"
    "WINEPREFIX=${PREFIX_DIR}"
    "WINEARCH=win64"
    "WINEDEBUG=-all"
    "WINEDLLOVERRIDES=${DLL_OVERRIDES}"
    "XDG_CACHE_HOME=${PREFIX_DIR}/.cache"
    "BUZZ_DOMAIN=${DOMAIN_NAME}"
    # A freshly created prefix has no registry yet; initialize it on first use,
    # then exec the app in the same sandbox.
    sh -c 'if [ ! -f "$WINEPREFIX/system.reg" ]; then wineboot --init; else wineboot -u; fi >/dev/null 2>&1 || true; exec wine "$1"' sh "${EXE_PATH}"
)

if (( DRY_RUN == 1 )); then
    printf '%q ' "${CMD[@]}"
    printf '\n'
    exit 0
fi

exec "${CMD[@]}"
