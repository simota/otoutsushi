#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.." || exit 2
rm -rf .verify/logs && mkdir -p .verify/logs && : >.verify/timings || exit 2

usage="usage: scripts/verify.sh [--full] [python|frontend|browser|native|ios]..."
full=0 groups=()
for arg in "$@"; do
  case $arg in
    --full) full=1 ;;
    python | frontend | browser | native | ios) groups+=("$arg") ;;
    *) echo "$usage"; exit 2 ;;
  esac
done
export OMP_NUM_THREADS=${OMP_NUM_THREADS:-2}
export OPENBLAS_NUM_THREADS=${OPENBLAS_NUM_THREADS:-2}
export MKL_NUM_THREADS=${MKL_NUM_THREADS:-2}

python=.venv/bin/python
budget=${VERIFY_BUDGET:-120}
widens='^(scripts/verify\.sh|Makefile|package(-lock)?\.json|pyproject\.toml|requirements-.*\.lock'
widens+='|tsconfig\.json|(vite|vitest|playwright)\.config\.ts|e2e/(nav|probe)\.ts'
widens+='|src-tauri/(Cargo\.(toml|lock)|build\.rs|tauri.*\.json|capabilities/.*)|ios/OtoutsushiKit/Package\.swift)$'
widens+='|^\.github/'

changed=() failed=() started=()
scope() {
  local base path
  git ls-files -z --cached --others --exclude-standard >.verify/files || return
  [ "$full" = 1 ] && return 0
  base=${VERIFY_BASE:-$(git merge-base HEAD origin/main)} || return
  git diff --name-only -z --no-renames "$base" -- >.verify/changed || return
  git ls-files -z --others --exclude-standard >>.verify/changed || return
  while IFS= read -r -d '' path; do
    if [ ! -e "$path" ] || [[ $path =~ $widens ]]; then echo "verify: $path widens the change"; full=1; fi
    changed+=("$path")
  done <.verify/changed
}
if ! scope >.verify/logs/scope.log 2>&1; then
  echo "verify: FAILED: scope: see .verify/logs/scope.log"; cat .verify/logs/scope.log; exit 2
fi
cat .verify/logs/scope.log

in_group() {
  local group
  [ "${#groups[@]}" -eq 0 ] && return 0
  for group in "${groups[@]}"; do [ "$group" = "$1" ] && return 0; done
  return 1
}
reaches() {
  local path
  [ "$full" = 1 ] && return 0
  for path in ${changed[@]+"${changed[@]}"}; do [[ $path =~ $1 ]] && return 0; done
  return 1
}
start() {
  local name=$1; shift
  started+=("$name")
  (
    SECONDS=0
    "$@" >".verify/logs/$name.log" 2>&1
    echo "$?" >".verify/logs/$name.status"
    printf '%s\t%ss\n' "$name" "$SECONDS" >>.verify/timings
  ) &
}
finish() {
  local name
  wait
  for name in ${started[@]+"${started[@]}"}; do
    if [ "$(cat ".verify/logs/$name.status")" = 0 ]; then
      printf '%-12s ok\n' "$name"
    else
      printf '%-12s FAILED: see .verify/logs/%s.log\n' "$name" "$name"
      tail -n 40 ".verify/logs/$name.log"
      failed+=("$name")
    fi
  done
  started=()
}

notes="\b(TODO|FIXME|XXX|HACK)\b"
hedges="\b(probably|maybe|perhaps|hopefully|should work|for now|fix later|just in case)\b|たぶん|おそらく|とりあえず|一旦|暫定|様子見|念のため"
comment='^[[:space:]]*(#|//|/\*|\*|--|<!--|;)|[[:space:]](#|//)[[:space:]]'
pages='\.(md|mdx|rst|adoc)$'
index='^((ios/)?README|AGENTS|CLAUDE|REVIEW|THIRD_PARTY_NOTICES)\.md$|^docs/feature-map\.md$|^\.github/'
noise() {
  local path lines status hit=0
  while IFS= read -r -d '' path; do
    if [ -f "$path" ] && [[ $path =~ $pages ]] && ! [[ $path =~ $index ]]; then
      printf '%s: a page outside the index\n' "$path"; hit=1
    fi
  done <.verify/files
  while IFS= read -r -d '' path; do
    [ -f "$path" ] && [ "$path" != scripts/verify.sh ] || continue
    if [[ $path =~ $pages ]]; then lines=$(grep -In '' -- "$path"); else lines=$(grep -InE "$comment" -- "$path"); fi
    status=$?
    if [ "$status" -gt 1 ]; then printf '%s: could not be read\n' "$path"; hit=1; continue; fi
    lines=$(sed -E 's/`[^`]*`//g; s/"[^"]*"//g; s/「[^」]*」//g' <<<"$lines" | grep -iE "$notes|$hedges")
    if [ -n "$lines" ]; then printf '%s:%s\n' "$path" "$lines"; hit=1; fi
  done < <(if [ "$full" = 1 ]; then cat .verify/files; else cat .verify/changed; fi)
  return "$hit"
}

xcodeproj() {
  local copy=.verify/xcodeproj
  rm -rf "$copy" && mkdir -p "$copy/ios" && cp -R ios/App ios/scripts "$copy/ios/" || return
  python3 "$copy/ios/scripts/generate_xcodeproj.py" || return
  diff -r -x xcuserdata -x swiftpm "$copy/ios/Otoutsushi.xcodeproj" ios/Otoutsushi.xcodeproj ||
    { echo "run: python3 ios/scripts/generate_xcodeproj.py"; return 1; }
}
ios_core() {
  local songs=$PWD/.verify/ios-songs
  rm -rf "$songs"
  OTOUTSUSHI_EXPORT_DIR=$songs swift test --package-path ios/OtoutsushiKit &&
    "$python" ios/scripts/check_desktop_reads.py "$songs"
}
start_pytest() {
  local tests=(tests/test_*.py) count shard i files
  count=$("$python" -c 'import os; print(max(1, min(4, (os.cpu_count() or 1) // 2)))') || count=1
  for ((shard = 0; shard < count; shard++)); do
    files=()
    for ((i = shard; i < ${#tests[@]}; i += count)); do files+=("${tests[i]}"); done
    start "pytest-$((shard + 1))" "$python" -m pytest -q -p no:cacheprovider --durations=10 \
      --junitxml=".verify/logs/pytest-$((shard + 1)).xml" "${files[@]}"
  done
}

start noise noise
in_group python && reaches '\.py$' && start ruff .venv/bin/ruff check otoutsushi scripts tests
in_group native && reaches '^src-tauri/' && start rustfmt cargo fmt --manifest-path src-tauri/Cargo.toml -- --check
in_group ios && reaches '^ios/' && start xcodeproj xcodeproj
in_group frontend && [ "$full" = 1 ] && start audit npm audit --audit-level=high
finish
if in_group frontend; then
  reaches '^(src|otoutsushi|tests)/' && start vitest npm test -- --reporter=default --reporter=junit --outputFile.junit=.verify/logs/vitest.xml
  finish
  reaches '^(src|public)/|^index\.html$' && start build npm run build
fi
in_group python && reaches '^(otoutsushi|scripts|tests|ios)/' && start_pytest
finish
in_group native && reaches '^src-tauri/' && start cargo-test cargo test --locked --manifest-path src-tauri/Cargo.toml
in_group ios && reaches '^(ios|otoutsushi)/' && start ios-core ios_core
finish
if in_group browser; then
  if [ "$full" = 1 ]; then
    start e2e npx playwright test --reporter=list
  else
    specs=()
    for path in ${changed[@]+"${changed[@]}"}; do [[ $path =~ ^e2e/.*\.spec\.ts$ ]] && specs+=("$path"); done
    [ "${#specs[@]}" -gt 0 ] && start e2e npx playwright test --reporter=list "${specs[@]}"
  fi
  finish
fi

rm -f .verify/over-budget
[ "$full" = 0 ] && [ "$SECONDS" -gt "$budget" ] &&
  echo "verify: ${SECONDS}s, over the ${budget}s budget: see .verify/timings" | tee .verify/over-budget
[ "$full" = 0 ] && echo "not run: audit and the unchanged browser specs (--full runs them)"
echo "not covered: Python types, Python and TypeScript formatting, types in e2e/, tools/, secrets, the iOS app build and UI tests (.github/workflows/ios.yml)"
if [ "${#failed[@]}" -gt 0 ]; then echo "verify: FAILED: ${failed[*]}"; exit 1; fi
echo "verify: ok"
