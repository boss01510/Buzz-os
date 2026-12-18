#!/usr/bin/env bash
set -euo pipefail

# Phase F4: enroll the LUKS2 state volume in the local TPM2 (FD8) so the state
# partition auto-unlocks, with an optional PIN and a mandatory existing
# recovery key. Runs once on first boot of an installed system.
#
#   enroll-tpm2.sh [--device DEV] [--pcr 4+7+14] [--pin] [--dry-run]
#                  [--no-require-recovery]

DEVICE="/dev/disk/by-partlabel/buzz-state"
PCRS="${BUZZ_TPM2_PCRS:-4+7+14}"
DRY_RUN=0
WITH_PIN=0
REQUIRE_RECOVERY=1
UNLOCK_KEY_FILE=""
PCR_PUBLIC_KEY=""
MARKER="/var/lib/buzz/.tpm2-enrolled"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --device) DEVICE="${2:?--device requires a path}"; shift 2 ;;
        --pcr) PCRS="${2:?--pcr requires a value}"; shift 2 ;;
        --pin) WITH_PIN=1; shift ;;
        --unlock-key-file) UNLOCK_KEY_FILE="${2:?--unlock-key-file requires a path}"; shift 2 ;;
        --pcr-public-key) PCR_PUBLIC_KEY="${2:?--pcr-public-key requires a path}"; shift 2 ;;
        --no-require-recovery) REQUIRE_RECOVERY=0; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        -h|--help) sed -n '3,9p' "$0"; exit 0 ;;
        *) echo "[ERROR] Unknown option: $1" >&2; exit 2 ;;
    esac
done

# When booted from a Buzz OS signed UKI with embedded .pcrpkey/.pcrsig, bind
# static PCRs (7+9) directly and bind PCR 11 via the signed UKI policy so
# systemd-pcrphase post-boot extensions do not break early-boot unlock.
if (( DRY_RUN == 0 )) && [[ -z "${PCR_PUBLIC_KEY}" && "${PCRS}" == "7+9+11" ]] \
    && [[ -f /run/systemd/tpm2-pcr-public-key.pem ]]; then
    PCR_PUBLIC_KEY="/run/systemd/tpm2-pcr-public-key.pem"
fi

if [[ -n "${PCR_PUBLIC_KEY}" && "${PCRS}" == "7+9+11" ]]; then
    CMD=(systemd-cryptenroll --tpm2-device=auto "--tpm2-pcrs=7+9"
        "--tpm2-public-key=${PCR_PUBLIC_KEY}" "--tpm2-public-key-pcrs=11")
    if [[ -f /run/systemd/tpm2-pcr-signature.json ]]; then
        CMD+=("--tpm2-signature=/run/systemd/tpm2-pcr-signature.json")
    fi
else
    CMD=(systemd-cryptenroll --tpm2-device=auto "--tpm2-pcrs=${PCRS}")
fi
if (( WITH_PIN == 1 )); then
    CMD+=(--tpm2-with-pin=yes)
fi
if [[ -n "${UNLOCK_KEY_FILE}" ]]; then
    CMD+=("--unlock-key-file=${UNLOCK_KEY_FILE}")
fi
CMD+=("${DEVICE}")

if (( DRY_RUN == 1 )); then
    printf '%q ' "${CMD[@]}"
    printf '\n'
    exit 0
fi

if [[ "$(id -u)" -ne 0 ]]; then
    echo "[ERROR] TPM2 enrollment must run as root." >&2
    exit 1
fi
for tool in systemd-cryptenroll cryptsetup; do
    if ! command -v "${tool}" >/dev/null 2>&1; then
        echo "[ERROR] Missing ${tool}." >&2
        exit 1
    fi
done
if [[ ! -e "${DEVICE}" ]]; then
    echo "[ERROR] LUKS device not found: ${DEVICE}" >&2
    exit 1
fi
if [[ ! -e /sys/class/tpm/tpm0 ]]; then
    echo "[ERROR] No TPM2 device present." >&2
    exit 1
fi

if (( REQUIRE_RECOVERY == 1 )); then
    if ! cryptsetup luksDump "${DEVICE}" | grep -qi 'Recovery'; then
        cat >&2 <<'EOF'
[ERROR] No recovery key slot found on the state volume.
        Create one first, store it offline, then re-run:
          sudo systemd-cryptenroll --recovery-key <device>
EOF
        exit 1
    fi
fi

echo "[enroll-tpm2] Enrolling ${DEVICE} (PCRs ${PCRS})..."
"${CMD[@]}"

mkdir -p "$(dirname "${MARKER}")"
touch "${MARKER}"
echo "[enroll-tpm2] Done. The state volume now unlocks via TPM2."
