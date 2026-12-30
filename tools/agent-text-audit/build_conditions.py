"""Build the experiment's condition snapshots A, B, C from one commit (the shared base M).

Usage: python tools/agent-text-audit/build_conditions.py <commit> <out-dir> <B-text-file>

A: the docs and READMEs as they were when the audit started (unchanged from <commit>).
B: README end-user part + ios/README intro + AGENTS.md (the B text). No docs/.
C: README end-user part + ios/README intro. No docs/, no AGENTS.md.
The audit tooling (tools/agent-text-audit) is left out of every condition. A manifest of
sha256 per file is written for each, and the script fails if conditions differ anywhere
outside the allowed text paths.
"""
import hashlib, io, json, re, shutil, subprocess, sys, tarfile
from pathlib import Path

PERMALINK = "https://github.com/simota/otoutsushi/blob/1a119fa5f8f643abbd1a87c665d5b39ae1384dca/"
TEXT = re.compile(r"^(docs/.*|README\.md|ios/README\.md|AGENTS\.md)$")


def export(commit: str, dest: Path) -> None:
    data = subprocess.run(["git", "archive", "--format=tar", commit], capture_output=True,
                          check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(dest, filter="data")
    shutil.rmtree(dest / "tools/agent-text-audit", ignore_errors=True)
    if not any((dest / "tools").iterdir()):
        (dest / "tools").rmdir()


def user_readme(text: str) -> str:
    """The end-user part: everything before the developer section, links made permanent."""
    part = text.split("\n## 開発環境\n", 1)[0].rstrip() + "\n"
    return re.sub(r"\]\(((?:docs|ios)/[^)]+)\)", lambda m: f"]({PERMALINK}{m[1]})", part)


def ios_intro(text: str) -> str:
    lines = text.split("\n")
    return "\n".join(l for l in lines[:3]) + "\n"


def manifest(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def main() -> None:
    commit, out, btext = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    if out.exists():
        shutil.rmtree(out)
    for name in "ABC":
        export(commit, out / name)
    for name in "BC":
        root = out / name
        shutil.rmtree(root / "docs")
        (root / "README.md").write_text(user_readme((root / "README.md").read_text()))
        (root / "ios/README.md").write_text(ios_intro((root / "ios/README.md").read_text()))
    shutil.copy(btext, out / "B/AGENTS.md")
    m = {name: manifest(out / name) for name in "ABC"}
    for a in "ABC":
        for b in "ABC":
            for path in set(m[a]) | set(m[b]):
                if m[a].get(path) != m[b].get(path) and not TEXT.match(path):
                    raise SystemExit(f"{a}/{b} differ outside the text set: {path}")
    report = {name: {"files": len(m[name]),
                     "text_files": {p: (out / name / p).stat().st_size
                                    for p in m[name] if TEXT.match(p)},
                     "text_bytes": sum((out / name / p).stat().st_size
                                       for p in m[name] if TEXT.match(p))} for name in "ABC"}
    (out / "manifests.json").write_text(json.dumps({"commit": commit, "manifest": m,
                                                    "summary": report}, indent=1))
    for name in "ABC":
        print(name, report[name]["files"], "files; text bytes", report[name]["text_bytes"],
              sorted(report[name]["text_files"]))


if __name__ == "__main__":
    main()
