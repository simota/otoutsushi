"""Inventory of agent-facing text: path, hash, bytes, links and load path.

Usage: python tools/agent-text-audit/inventory.py <repo-root> [--tokens tokens.json] > inventory.json
The token file (optional) maps path -> measured token count (see measure_tokens.sh).
"""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

AUTO_INJECT = {"CLAUDE.md", "AGENTS.md", ".cursorrules", "GEMINI.md", "CLAUDE.local.md"}
LINK = re.compile(r"\]\(([^)#\s]+\.md)(?:#[^)]*)?\)|`([\w./-]+\.md)`")


def main() -> None:
    root = Path(sys.argv[1]).resolve()
    tokens = {}
    if "--tokens" in sys.argv:
        tokens = json.loads(Path(sys.argv[sys.argv.index("--tokens") + 1]).read_text())
    files = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True,
                           check=True).stdout.split()
    text_files = [f for f in files if (re.search(
        r"(\.md|\.mdc|\.cursorrules|SKILL\.md|\.txt)$", f) or f.startswith("docs/"))
        and not f.startswith("tools/agent-text-audit/")]
    rows = []
    for rel in sorted(text_files):
        data = (root / rel).read_bytes()
        refs = set()
        for m in LINK.finditer(data.decode("utf-8", "replace")):
            target = m.group(1) or m.group(2)
            if target.startswith("http"):
                continue
            resolved = (Path(rel).parent / target)
            cand = [resolved, Path(target)]
            hit = next((str(c.as_posix()) for c in cand
                        if (root / c).resolve().is_file()), None)
            refs.add(str((root / hit).resolve().relative_to(root)) if hit else f"?{target}")
        name = Path(rel).name
        if name in AUTO_INJECT:
            route = "auto-inject at session start (Claude Code / AGENTS.md plugin)"
        elif "/.cursor/rules/" in rel or "/skills/" in rel:
            route = "conditional (rule/skill metadata)"
        else:
            route = "manual read only (no loader references it)"
        rows.append({
            "path": rel, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
            "lines": data.count(b"\n"), "tokens": tokens.get(rel), "route": route,
            "refs_out": sorted(refs),
        })
    by_path = {r["path"]: r for r in rows}
    for r in rows:
        r["refs_in"] = sorted(o["path"] for o in rows if r["path"] in o["refs_out"])
    json.dump({"root_commit": subprocess.run(["git", "rev-parse", "HEAD"], cwd=root,
               capture_output=True, text=True).stdout.strip(), "files": rows}, sys.stdout,
              ensure_ascii=False, indent=1)
    del by_path


if __name__ == "__main__":
    main()
