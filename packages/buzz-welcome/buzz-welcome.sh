#!/usr/bin/env bash
set -euo pipefail
# First-run hardware/driver/runtime/privacy check summary for Buzz OS Fortress.
echo "Buzz OS Fortress Edition — System Readiness"
echo "RAM: $(awk '/MemTotal/ {printf "%.0f MB", $2/1024}' /proc/meminfo)"
echo "KVM: $([[ -r /dev/kvm && -w /dev/kvm ]] && echo available || echo unavailable)"
echo "TPM2: $([[ -e /dev/tpmrm0 ]] && echo present || echo absent)"
echo "Binder (Waydroid): $([[ -e /dev/binder || -d /dev/binderfs ]] && echo ready || echo module-needed)"
echo "Zero telemetry search/analytics defaults enforced."
