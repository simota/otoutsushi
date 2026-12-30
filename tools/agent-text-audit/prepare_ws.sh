#!/bin/bash
# prepare_ws.sh SNAPSHOT_DIR RUN_DIR NODE_MODULES VENV
# A clean workspace: the condition snapshot as a one-commit git repo, with dependencies
# hard-linked in (ignored by git), so the executor starts from the same state every time.
set -eu
SNAP=$1; RUN=$2; NM=$3; VENV=$4
mkdir -p "$RUN"; cp -a "$SNAP" "$RUN/ws"
cd "$RUN/ws"
git init -q -b main && git add -A && git -c user.name=dev -c user.email=dev@localhost commit -qm start
cp -al "$NM" node_modules
cp -al "$VENV" .venv
git status --porcelain | head -1 | grep -q . && { echo "workspace not clean"; exit 1; } || true
git rev-parse HEAD > "$RUN/start_commit"
