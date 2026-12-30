"""Counts behind the design-system rows of docs/quality-sqi.md at commit 1a119fa.

usage: python scripts/sqi/style_metrics.py [repo]

Prints, for src/styles.css: colour tokens defined in :root, colour literals written
outside :root, distinct colours, uses of a colour token, distinct font sizes and
corner radii, rules at 10px, and class selectors that no source file names (alphaTab's
own `at-*` classes are listed but are drawn by the library, not by our code).
"""

import re
import sys
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
css = (root / "src/styles.css").read_text(encoding="utf-8")
css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
start = css.index(":root {")
end = css.index("}", start)
tokens, rest = css[start:end], css[:start] + css[end:]
hex_colour = r"#[0-9a-fA-F]{3,8}\b"
token = r"--color-[\w-]+:"
selectors = set(re.findall(r"\.([a-zA-Z][\w-]*)", re.sub(r"\{[^{}]*\}", "{}", css)))
source = "".join(
    p.read_text(encoding="utf-8")
    for p in (root / "src").glob("*.ts*")
    if not p.name.endswith(".test.ts")
)
unused = sorted(
    name
    for name in selectors
    if not re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", source)
)
print(f"colour tokens:            {len(re.findall(token, tokens))}")
print(f"colour literals off-token: {len(re.findall(hex_colour, rest))}")
print(f"distinct colours:          {len({c.lower() for c in re.findall(hex_colour, css)})}")
print(f"colour token uses:         {css.count('var(--color')}")
print(f"distinct font sizes:       {len(set(re.findall(r'font-size: ([^;]+);', css)))}")
print(f"distinct corner radii:     {len(set(re.findall(r'border-radius: ([^;]+);', css)))}")
print(f"rules at 10px:             {css.count('font-size: 10px')}")
print(f"unused class selectors:    {unused}")
