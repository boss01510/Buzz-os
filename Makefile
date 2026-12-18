SHELL := /usr/bin/env bash
.PHONY: help check-host contrast themes lint check-policy test container iso qemu drill compat fuzz release-gate reproducible clean

help:
	@echo "Buzz OS Fortress Edition — Linux Developer Entry Points"
	@echo "  make check-host   Verify Linux host tooling (podman, qemu, ovmf, kvm, disk)"
	@echo "  make contrast     Verify WCAG 2.2 AA contrast ratios from branding/tokens.json"
	@echo "  make themes       Generate Plasma/KWin Aura/GRUB/SDDM/Plymouth/Calamares themes"
	@echo "  make lint         Run shellcheck on scripts/ and runtimes/"
	@echo "  make compat       Generate Application Worlds compatibility matrix"
	@echo "  make fuzz         Run deterministic D-Bus & catalog parser fuzzing harness"
	@echo "  make release-gate Run all static, unit, fuzz, compat, and chaos drill release checks"
	@echo "  make check-policy Validate domain units and nftables policy (nft -c when available)"
	@echo "  make test         Run Phase F0/F6 unit, contrast, and fault-injection tests"
	@echo "  make drill        Run Fortress F-CONTAIN / F-ESCAPE / F-TX-FAULT / F-RAM drill"
	@echo "  make reproducible Verify verity + compare manifest/ISO hash to baseline"
	@echo "  make container    Build rootless buzz-os-builder container image"
	@echo "  make iso          Run 01-bootstrap -> 02-customize -> 03-build-iso"
	@echo "  make qemu         Boot built ISO in QEMU/KVM (2048 MB Feather floor mode)"
	@echo "  make clean        Remove build artifacts"

check-host:
	@./scripts/check-host.sh

contrast:
	@python3 branding/verify_contrast.py

themes: contrast
	@python3 branding/generate_themes.py

lint:
	@shellcheck -x -S warning scripts/*.sh runtimes/*.sh

compat:
	@python3 buzz-pkg/buzz compat

fuzz:
	@python3 tests/fuzz_harness.py

release-gate: lint test fuzz drill compat

check-policy:
	@python3 -m unittest discover -s tests -p 'test_fortress_phase0.py' -v

test: contrast
	@python3 -m unittest discover -s tests -v

drill:
	@python3 tests/drill_sim.py

container:
	@if command -v podman >/dev/null 2>&1; then \
		podman build -t buzz-os-builder -f Containerfile .; \
	else \
		docker build -t buzz-os-builder -f Containerfile .; \
	fi

iso:
	@./scripts/01-bootstrap.sh
	@./scripts/02-customize.sh
	@./scripts/03-build-iso.sh

qemu:
	@./scripts/run-qemu.sh

reproducible:
	@./scripts/verify-reproducible.sh

clean:
	@rm -rf build/ branding/generated/
