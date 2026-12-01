SHELL := /bin/bash
.DEFAULT_GOAL := download

PYTHON ?= python3
SHA ?= $(shell git rev-parse HEAD)
VERSION := $(shell git show "$(SHA):python/pyproject.toml" | $(PYTHON) -c 'import sys, tomllib; print(tomllib.loads(sys.stdin.read())["project"]["version"])')

.PHONY: download prepare upload
download:
	@set -euo pipefail; \
	test -n "$(VERSION)"; \
	sha=$$(git rev-parse "$(SHA)^{commit}"); \
	printf 'Downloading dists for %s (%.7s)\n' "$(VERSION)" "$$sha"; \
	mkdir -p "dist/$(VERSION)"; \
	gh api --paginate 'repos/{owner}/{repo}/actions/artifacts?per_page=100' \
		--jq ".artifacts[] | select(.workflow_run.head_sha == \"$$sha\") | [.id, .name, .size_in_bytes] | @tsv" | \
	awk -F '\t' '!seen[$$2]++' | \
	while IFS=$$'\t' read -r artifact name size; do \
		case "$$name" in \
			lastpngimageplugin-$(VERSION)-*-manylinux_*.whl|lastpngimageplugin-$(VERSION)-*-musllinux_*.whl|lastpngimageplugin-$(VERSION)-*_universal2.whl|lastpngimageplugin-$(VERSION)-*-win_amd64.whl|lastpngimageplugin-$(VERSION).tar.gz|pypi-attestations) ;; \
			*) continue ;; \
		esac; \
		if [ -e "dist/$(VERSION)/$$name" ]; then \
			if [ "$$(wc -c < "dist/$(VERSION)/$$name")" -ne "$$size" ]; then \
				printf 'stopped (size mismatch): %s\n' "$$name" >&2; \
				exit 1; \
			fi; \
			printf 'skipped (already exists): %s\n' "$$name"; \
			continue; \
		fi; \
		temporary=$$(mktemp "dist/$(VERSION)/.download.XXXXXX"); \
		trap 'rm -f "$$temporary"' EXIT; \
		gh api "repos/{owner}/{repo}/actions/artifacts/$$artifact/zip" > "$$temporary"; \
		if [ "$$(wc -c < "$$temporary")" -ne "$$size" ]; then \
			printf 'stopped (downloaded file size mismatch): %s\n' "$$name" >&2; \
			exit 1; \
		fi; \
		if [ "$$name" = pypi-attestations ]; then \
			$(PYTHON) -m zipfile -e "$$temporary" "dist/$(VERSION)"; \
			rm -f "$$temporary"; \
		else \
			mv "$$temporary" "dist/$(VERSION)/$$name"; \
		fi; \
		trap - EXIT; \
		printf 'downloaded: %s\n' "$$name"; \
	done

prepare: download
	@$(PYTHON) -m twine check --strict "dist/$(VERSION)"/*.whl "dist/$(VERSION)"/*.tar.gz

upload:
	@$(PYTHON) -m twine check --strict "dist/$(VERSION)"/*.whl "dist/$(VERSION)"/*.tar.gz
	@$(PYTHON) -m twine upload --attestations "dist/$(VERSION)"/*
