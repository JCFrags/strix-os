.PHONY: help check lint test hygiene kernel-check rootfs-check

help:
	@echo "strix-os Phase 1 build & verification targets:"
	@echo "  make check         - Run all checks (hygiene, shellcheck, dry-runs, unit tests)"
	@echo "  make hygiene       - Verify public-release hygiene (no private paths/hostnames/emails)"
	@echo "  make lint          - Run shellcheck on all shell scripts"
	@echo "  make test          - Run strix-ctl unit tests"
	@echo "  make kernel-check  - Validate kernel & RDMA build scripts (--dry-run)"
	@echo "  make rootfs-check  - Validate rootfs EROFS builder (--dry-run)"

check: hygiene lint kernel-check rootfs-check test
	@echo "All strix-os Phase 1 checks passed."

hygiene:
	@./scripts/check-hygiene.sh

lint:
	@shellcheck scripts/*.sh kernel/*.sh kernel/rdma/*.sh rootfs/*.sh rootfs/usr/local/sbin/*.sh

kernel-check:
	@./kernel/build-kernel.sh --dry-run
	@./kernel/rdma/build-strix-rdma.sh --dry-run

rootfs-check:
	@./rootfs/build-rootfs.sh --dry-run

test:
	@python3 -m unittest discover -s tools/strix-ctl/tests -v
