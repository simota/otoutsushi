#!/bin/bash
# measure_tokens.sh ROOT OUT.json : token count of each target text file for the executor's
# model, measured as the input tokens of a request whose system prompt is the file, minus
# the same request with an empty-ish system prompt. Exact for that model's tokenizer.
ROOT=$1; OUT=$2; M=claude-sonnet-5-5
tok() { claude -p "ok" --model $M --tools "" --disable-slash-commands --setting-sources "" \
  --system-prompt-file "$1" --output-format json < /dev/null | python3 -c "
import json,sys; u=json.load(sys.stdin)['usage']; print(u['input_tokens']+u['cache_creation_input_tokens']+u['cache_read_input_tokens'])"; }
echo "." > /tmp/empty_sys.txt
BASE=$(tok /tmp/empty_sys.txt)
echo "{" > "$OUT"; echo "\"_baseline\": $BASE," >> "$OUT"
cd "$ROOT"
for f in $(find docs -type f 2>/dev/null | sort; ls README.md ios/README.md AGENTS.md 2>/dev/null); do
  n=$(tok "$f"); echo "\"$f\": $((n - BASE))," >> "$OUT"
done
echo "\"_model\": \"$M\"}" >> "$OUT"
