#!/bin/bash
# Proves each migrated rule check fails on a violation: copies the repo to a scratch dir,
# applies one violating edit at a time, runs the check, and expects a failure.
# Usage: tools/agent-text-audit/verify_checks.sh   (from the repo root; needs .venv and node_modules)
set -u
SRC=$(pwd); W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
mkdir "$W/repo" || exit 1
tar -C "$SRC" --exclude=./node_modules --exclude=./.venv --exclude=./.git -cf - . | tar -C "$W/repo" -xf - || exit 1
ln -s "$SRC/node_modules" "$W/repo/node_modules"; ln -s "$SRC/.venv" "$W/repo/.venv"
cd "$W/repo" || exit 1
[ "$(pwd)" != "$SRC" ] || exit 1
git init -q && git add -A && git -c user.email=a@b -c user.name=a commit -qm base
pass=0; fail=0
check() { # name, mutation (shell), test command
  git checkout -q -- . && git clean -qfd
  if ! bash -c "$2"; then echo "MUTATION-ERROR $1"; fail=$((fail+1)); return; fi
  if bash -c "$3" >/dev/null 2>&1; then echo "NOT-DETECTED  $1"; fail=$((fail+1));
  else echo "detected      $1"; pass=$((pass+1)); fi
}
V="npx vitest run src/repoRules.test.ts"
P=".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_repo_rules.py"
if bash -c "$V && $P" >/dev/null 2>&1; then echo "baseline      checks pass on the unmodified code"; else echo "BASELINE-FAILS"; exit 1; fi
check "dev server on all interfaces" "sed -i 's/--host 127.0.0.1/--host 0.0.0.0/' package.json" "$V"
check "vite server.host true" "sed -i 's/port: 1420,/port: 1420, host: true,/' vite.config.ts" "$V"
check "UI text says プロジェクト" "sed -i 's/aria-label=\"印刷プレビュー\"/aria-label=\"プロジェクトの印刷プレビュー\"/' src/App.tsx" "$V"
check "Enter without composing()" "sed -i 's/if (composing(e)) return;/void 0;/' src/PlaylistView.tsx" "$V"
check "caption smaller than 11px" "sed -i '0,/font-size: 11px/s//font-size: 10px/' src/styles.css" "$V"
check "new colour literal" "printf '.x { color: #123456; }\n' >> src/styles.css" "$V"
check "text export changed without fixtures" "sed -i 's/\"{title: \"/\"{t: \"/' otoutsushi/text.py" "$P -k fixtures"
check "iOS package dependency" "sed -i 's/    targets: \[/    dependencies: [.package(url: \"x\", from: \"1.0.0\")],\n    targets: [/' ios/OtoutsushiKit/Package.swift" "$P -k dependencies"
check "iOS URLSession" "echo 'let s = URLSession.shared' >> ios/App/Otoutsushi/OtoutsushiApp.swift" "$P -k network"
check "iOS print logging" "echo 'func f() { print(1) }' >> ios/App/Otoutsushi/OtoutsushiApp.swift" "$P -k log"
check "Numba cache kept" "sed -i 's/{\".nbc\", \".nbi\"}:/{\".nbx\"}:/' scripts/bundle_worker.py" "$P -k numba"
check "subprocess shell=True" "printf 'import subprocess\nsubprocess.run(\"ls\", shell=True)\n' >> otoutsushi/text.py" ".venv/bin/ruff check otoutsushi"
check "playlist drops unknown fields" "sed -i 's/const { practice, note, ...rest } = item;/const { practice, note, ...all } = item; const rest = { root: all.root, title: all.title };/' src/playlists.ts" "npx vitest run src/playlists.test.ts"
echo "detected=$pass problems=$fail"
