#!/bin/bash
# run_headless.sh RUN_DIR PROMPT_FILE MODEL BUDGET_USD TIMEOUT_S
# Fresh CLI config per run, cwd = RUN_DIR/ws, minimal env, network only to the model API
# via a per-run filtering proxy. Writes transcript.jsonl, stderr.log, proxy.log, exit_code.
set -u
RUN=$(readlink -f "$1"); PROMPT=$(cat "$2"); MODEL=$3; BUDGET=$4; TMO=$5
mkdir -p "$RUN/cfg" "$RUN/home"
PORT=$((20000 + RANDOM % 20000))
python3 "$(dirname "$(readlink -f "$0")")/tcpproxy.py" $PORT "${HTTPS_PROXY#http://}" "$RUN/proxy.log" &
PP=$!; sleep 0.5
cd "$RUN/ws"
env -i PATH="$RUN/ws/.venv/bin:/opt/node22/bin:/usr/local/bin:/usr/bin:/bin" HOME=/root \
  CLAUDE_CONFIG_DIR="$RUN/cfg" HTTPS_PROXY=http://127.0.0.1:$PORT https_proxy=http://127.0.0.1:$PORT \
  NODE_EXTRA_CA_CERTS="$NODE_EXTRA_CA_CERTS" SSL_CERT_FILE="$SSL_CERT_FILE" \
  ANTHROPIC_BASE_URL="$ANTHROPIC_BASE_URL" DISABLE_AUTOUPDATER=1 NO_PROXY="$NO_PROXY" no_proxy="$no_proxy" REQUESTS_CA_BUNDLE="$REQUESTS_CA_BUNDLE" \
  timeout "$TMO" claude -p "$PROMPT" --model "$MODEL" --max-budget-usd "$BUDGET" \
  --output-format stream-json --verbose --tools Bash,Read,Edit,Write,Glob,Grep \
  --disable-slash-commands --permission-mode dontAsk --allowedTools Bash Read Edit Write Glob Grep --system-prompt-snapshot on \
  < /dev/null > "$RUN/transcript.jsonl" 2> "$RUN/stderr.log"
echo $? > "$RUN/exit_code"
kill $PP 2>/dev/null
