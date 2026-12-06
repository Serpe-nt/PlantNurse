SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
UV ?= uv
# Parallel test workers for the full check (pytest-xdist); PYTEST_WORKERS=0 runs in one process.
PYTEST_WORKERS ?= 16

.PHONY: check check-scope check-web test lint run migrate

# Wall-clock budget tests (marker timing) run alone after the parallel pass, so other workers' load cannot fail them.
check: lint
	$(UV) run pytest -n $(PYTEST_WORKERS) --dist worksteal -m 'not live and not timing'
	$(UV) run pytest -m 'timing and not live'
	$(MAKE) check-web

# Scoped gate for one package: ruff, mypy (errors reported only for the given paths) and its tests.
check-scope:
	@if [ -z "$(PKG)" ]; then echo "usage: make check-scope PKG=<package>   (a folder under src/plantnurse or tests)"; exit 2; fi
	@if ! [[ "$(PKG)" =~ ^[a-z0-9_]+$$ ]]; then echo "usage: make check-scope PKG=<package>   (lower-case name, got '$(PKG)')"; exit 2; fi
	@paths=""; tests=""; \
	if [ "$(PKG)" = deploy ]; then \
	  for p in scripts/backup.py scripts/restore.py scripts/doctor.py tests/deploy; do [ -e "$$p" ] && paths="$$paths $$p"; done; \
	else \
	  [ -d "src/plantnurse/$(PKG)" ] && paths="$$paths src/plantnurse/$(PKG)"; \
	  [ -d "tests/$(PKG)" ] && paths="$$paths tests/$(PKG)"; \
	fi; \
	[ -d "tests/$(PKG)" ] && tests="tests/$(PKG)"; \
	if [ -z "$$paths" ]; then echo "usage: make check-scope PKG=<package>   (no src/plantnurse/$(PKG) and no tests/$(PKG))"; exit 2; fi; \
	echo "== ruff $$paths"; $(UV) run ruff check $$paths; $(UV) run ruff format --check $$paths; \
	echo "== mypy $$paths"; $(UV) run mypy $$paths; \
	if [ -n "$$tests" ]; then echo "== pytest $$tests"; $(UV) run pytest $$tests; fi

check-web:
	@if [ ! -d webapp ]; then echo "no webapp yet"; exit 0; fi; \
	cd webapp && { [ -d node_modules ] || npm ci; } && npm run check

test:
	$(UV) run pytest $(if $(PKG),tests/$(PKG),)

lint:
	$(UV) run ruff check src tests
	$(UV) run ruff format --check src tests
	$(UV) run mypy src tests

run:
	$(UV) run python -m plantnurse --dev-only

migrate:
	$(UV) run python -m plantnurse.db.migrate
