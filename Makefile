.PHONY: check models bundle app

check:
	.venv/bin/ruff check otoutsushi scripts tests
	.venv/bin/python -m pytest -q
	npm test
	npm run build
	cargo test --manifest-path src-tauri/Cargo.toml

models:
	.venv/bin/python -c 'from pathlib import Path; from otoutsushi.engine import setup_models; setup_models(Path(".runtime/models"), lambda *args: print(*args))'

bundle: models
	.venv/bin/python scripts/bundle_worker.py
	# Tauri needs macOS xattr; Python's same-named utility lacks recursive flags.
	PATH="/usr/bin:/bin:/usr/sbin:/sbin:$(PATH)" npm run desktop:build

app: bundle
	codesign --verify --deep --strict src-tauri/target/release/bundle/macos/Otoutsushi.app
	@echo "Built src-tauri/target/release/bundle/macos/Otoutsushi.app"
