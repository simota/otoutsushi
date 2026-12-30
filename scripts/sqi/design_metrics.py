"""Counts behind the design rows (DQI) of docs/quality-sqi-2.md at commit 1a119fa.

usage: python scripts/sqi/design_metrics.py [repo]

For the React UI in src/: the size of App.tsx and how much state it holds, song
transforms written inline in components (each `structuredClone(p)` in a .tsx file is
one edit of the song built inside a view), direct uses of localStorage, and how many
non-component modules have a unit test beside them.
"""

import re
import sys
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
src = root / "src"
app = (src / "App.tsx").read_text(encoding="utf-8")
code = {
    p.name: p.read_text(encoding="utf-8")
    for p in src.glob("*.ts*")
    if ".test." not in p.name and not p.name.endswith(".d.ts")
}
components = {n: t for n, t in code.items() if n.endswith(".tsx")}
modules = [n for n in code if n.endswith(".ts")]
tested = [n for n in modules if (src / n.replace(".ts", ".test.ts")).exists()]
storage = {
    n: len(re.findall(r"localStorage\.(?:get|set)Item", t)) for n, t in code.items()
}
print(f"App.tsx lines:                     {app.count(chr(10))}")
print(f"App.tsx useState:                  {app.count('useState')}")
print(f"App.tsx useEffect:                 {app.count('useEffect(')}")
print(f"App.tsx functions in App():        {len(re.findall(r'^  (?:async )?function ', app, re.M))}")
print(
    "inline song transforms (.tsx):     "
    + str(sum(t.count("structuredClone(p)") for t in components.values()))
    + f"  (App.tsx {app.count('structuredClone(p)')})"
)
print(
    "localStorage call sites:           "
    + ", ".join(f"{n} {c}" for n, c in sorted(storage.items()) if c)
)
print(f"components (.tsx) over 1000 lines: {[n for n, t in components.items() if t.count(chr(10)) > 1000]}")
print(f".ts modules with a unit test:      {len(tested)}/{len(modules)}")
