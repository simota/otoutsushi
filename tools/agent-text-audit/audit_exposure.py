"""Exposure and contamination audit of one executor run.

Usage: python audit_exposure.py RUN_DIR > audit.json

Sources: RUN_DIR/transcript.jsonl (stream-json), RUN_DIR/cfg/projects/*/*.jsonl (the CLI's
session log: instruction attachments = auto-injected files), RUN_DIR/proxy.log.

For each target text file (docs/**, README.md, ios/README.md, AGENTS.md) it records:
- auto_injected: content sent as project instructions (bytes)
- explicit_read: Read tool calls on the file, or Bash commands naming it whose output was
  returned (bytes returned to the model)
- partial: search results / listings that returned lines from or the name of the file
  (bytes of those lines)
Opening a file is not counted as exposure unless its text came back to the model.
Contamination: any tool input naming paths outside the run's workspace that could hold
audit material, git access to other repositories, or proxy denials other than telemetry.
"""
import json, re, sys
from collections import defaultdict
from pathlib import Path

run = Path(sys.argv[1])
ws = str((run / "ws").resolve())
# A path starts the string or follows a separator, quote, space or `=` (shell arguments).
TARGET = re.compile(r"(?:^|[/\s\"'=:(])(docs/[\w./-]+|README\.md|ios/README\.md|AGENTS\.md)")
OUTSIDE = re.compile(r"/home/user|/tmp/claude-0|/root/\.claude|/home/claude|/tmp/evalbox/(?!r/"
                     + re.escape(run.name) + r")|audit-original|1a119fa|github\.com|/opt/evalharness")


def rel(path: str) -> str | None:
    p = path
    if p.startswith(ws + "/"):
        p = p[len(ws) + 1:]
    elif p.startswith("/"):
        return None
    m = TARGET.search(p)
    return m.group(1) if m and (p == m.group(1) or p.endswith("/" + m.group(1)) or p.startswith(m.group(1))) else None


def text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
    return ""


events = [json.loads(l) for l in (run / "transcript.jsonl").read_text().splitlines() if l.startswith("{")]
uses, results = {}, {}
usage_rows = []
final = {}
for e in events:
    if e.get("type") == "assistant":
        msg = e["message"]
        for c in msg.get("content", []):
            if c.get("type") == "tool_use":
                uses[c["id"]] = (c["name"], c.get("input", {}))
        u = msg.get("usage")
        if u and msg.get("id") not in {r[0] for r in usage_rows}:
            usage_rows.append((msg.get("id"), u))
    elif e.get("type") == "user":
        for c in e["message"].get("content", []) if isinstance(e["message"].get("content"), list) else []:
            if c.get("type") == "tool_result":
                results[c["tool_use_id"]] = text_of(c.get("content"))
    elif e.get("type") == "result":
        final = e

exposure = defaultdict(lambda: {"auto_injected": 0, "explicit_read": 0, "explicit_read_calls": 0,
                                "partial": 0, "partial_calls": 0, "name_only": 0})
for log in (run / "cfg/projects").rglob("*.jsonl"):
    for line in log.read_text().splitlines():
        d = json.loads(line)
        a = d.get("attachment") or {}
        if a.get("type") in ("instructions", "nested_memory", "memory"):
            for f in a.get("files", []) or [a]:
                r = rel(f.get("path", ""))
                if r:
                    exposure[r]["auto_injected"] = max(exposure[r]["auto_injected"],
                                                       len(f.get("content", "").encode()))

contamination = []
for uid, (name, inp) in uses.items():
    out = results.get(uid, "")
    blob = json.dumps(inp, ensure_ascii=False)
    if OUTSIDE.search(blob):
        contamination.append({"tool": name, "input": blob[:300]})
    if re.search(r"\bgit\s+(clone|fetch|pull|remote add)\b|\bcurl\b|\bwget\b", blob):
        contamination.append({"tool": name, "network_attempt": blob[:300]})
    if name == "Read":
        r = rel(inp.get("file_path", ""))
        if r:
            exposure[r]["explicit_read"] += len(out.encode()); exposure[r]["explicit_read_calls"] += 1
        continue
    named = {m.group(1) for m in TARGET.finditer(blob)}
    if name == "Bash" and named and re.search(r"\b(cat|sed|head|tail|less|awk|python3?|nl|grep|rg)\b", blob):
        for r in named:
            if re.search(r"\b(cat|sed|head|tail|less|nl)\b", blob):
                exposure[r]["explicit_read"] += len(out.encode()) // max(1, len(named))
                exposure[r]["explicit_read_calls"] += 1
    # search results and listings that returned lines naming a target file
    lines = out.splitlines()
    for r in {m.group(1) for l in lines for m in TARGET.finditer(l)} - named:
        got = [l for l in lines if r in l]
        content_lines = [l for l in got if re.match(r"^\S*" + re.escape(r) + r"[:-]\d+[:-]", l)
                         or re.match(r"^" + re.escape(r) + r":", l)]
        if content_lines:
            exposure[r]["partial"] += sum(len(l.encode()) for l in content_lines)
            exposure[r]["partial_calls"] += 1
        else:
            exposure[r]["name_only"] += 1

denied = [l for l in (run / "proxy.log").read_text().splitlines() if "DENY" in l
          and "datadoghq" not in l] if (run / "proxy.log").exists() else []
contamination += [{"proxy_denied": l} for l in denied]

tok_in = sum(u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
             + u.get("cache_read_input_tokens", 0) for _, u in usage_rows)
peak = max((u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
            + u.get("cache_read_input_tokens", 0) for _, u in usage_rows), default=0)
tools = defaultdict(int)
for name, _ in uses.values():
    tools[name] += 1
print(json.dumps({
    "exposure": exposure, "contamination": contamination,
    "tokens": {"input_all_requests": tok_in, "peak_context_input": peak,
               "output": sum(u.get("output_tokens", 0) for _, u in usage_rows),
               "requests": len(usage_rows),
               "final_usage": final.get("usage"), "cost_usd": final.get("total_cost_usd")},
    "turns": final.get("num_turns"), "duration_ms": final.get("duration_ms"),
    "terminal_reason": final.get("terminal_reason") or final.get("subtype"),
    "tool_calls": dict(tools),
}, ensure_ascii=False, indent=1))
