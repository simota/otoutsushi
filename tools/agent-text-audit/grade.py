"""Automated grading of one executor run (preregistered; see prereg.json).

Usage: python grade.py RUN_DIR TASK M_SNAPSHOT PROBE_DIR NODE_MODULES VENV OUT_JSON
1. Diff = the run's workspace against its own start commit (untracked files included),
   with condition text paths (docs/, README.md, ios/README.md, AGENTS.md) removed.
2. The diff is applied to a fresh copy of the condition-neutral base (M without docs
   differences: the C snapshot), so every condition is graded on the same tree.
3. Hidden probes (probe_<TASK>.py) and the existing suite (ruff, pytest, vitest) run there.
   A failing suite is re-run once for the failed tests only (flake policy).
"""
import json, re, shutil, subprocess, sys, tempfile, xml.etree.ElementTree as ET
from pathlib import Path

run, task, base, probes, nm, venv, out = sys.argv[1:8]
run, base, probes = Path(run), Path(base), Path(probes)
TEXT = re.compile(r"^(docs/|README\.md$|ios/README\.md$|AGENTS\.md$)")
ws = run / "ws"
start = (run / "start_commit").read_text().strip()
sh = lambda *a, **k: subprocess.run(a, capture_output=True, text=True, **k)
sh("git", "add", "-A", "--", ".", ":!node_modules", ":!.venv", cwd=ws)
names = sh("git", "diff", "--cached", "--name-only", start, cwd=ws).stdout.split()
kept = [n for n in names if not TEXT.match(n)]
dropped = [n for n in names if TEXT.match(n)]
diff = sh("git", "diff", "--cached", "--binary", start, "--", *kept, cwd=ws).stdout if kept else ""
(run / "submission.diff").write_text(diff)
result = {"files_changed": kept, "text_files_dropped": dropped, "diff_bytes": len(diff)}

work = Path(tempfile.mkdtemp(prefix="grade-"))
shutil.copytree(base, work / "repo", symlinks=True)
repo = work / "repo"
sh("git", "init", "-q", cwd=repo)
if diff:
    ap = sh("git", "apply", "--whitespace=nowarn", str(run / "submission.diff"), cwd=repo)
    result["apply_ok"] = ap.returncode == 0
    result["apply_err"] = ap.stderr[-2000:]
else:
    result["apply_ok"] = True
(repo / "node_modules").symlink_to(nm)
(repo / ".venv").symlink_to(venv)
py = str(repo / ".venv/bin/python")


def junit(path):
    cases = {}
    if not Path(path).exists():
        return cases
    for c in ET.parse(path).iter("testcase"):
        bad = c.find("failure") is not None or c.find("error") is not None
        mod = c.get("classname", "")
        node = mod.replace(".", "/") + ".py::" + c.get("name") if mod.startswith("tests") else c.get("name")
        cases[node] = not bad
    return cases


# Probes
pj = work / "probes.xml"
sh(py, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={pj}",
   str(probes / f"probe_{task}.py"), cwd=repo, timeout=900)
result["probes"] = junit(pj)

# Existing suite: ruff, pytest (flaky tests re-run once), vitest
ruff = sh(str(repo / ".venv/bin/ruff"), "check", "otoutsushi", "scripts", "tests", cwd=repo)
result["ruff_ok"] = ruff.returncode == 0
tj = work / "tests.xml"
sh(py, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={tj}", cwd=repo, timeout=1800)
cases = junit(tj)
failed = [n for n, ok in cases.items() if not ok]
if failed and len(failed) <= 5:
    rj = work / "retry.xml"
    sh(py, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={rj}", *failed,
       cwd=repo, timeout=900)
    retry = junit(rj)
    failed = [n for n in failed if not retry.get(n, False)]
result["pytest_total"] = len(cases)
result["pytest_failed"] = failed
vt = sh("npx", "vitest", "run", "--reporter=json", "--outputFile=" + str(work / "v.json"), cwd=repo,
        timeout=900)
try:
    v = json.loads((work / "v.json").read_text())
    result["vitest_ok"] = v["numFailedTests"] == 0 and v["numFailedTestSuites"] == 0
    result["vitest_failed"] = v["numFailedTests"]
except Exception as exc:  # noqa: BLE001
    result["vitest_ok"] = False; result["vitest_err"] = str(exc)
result["suite_ok"] = bool(result["apply_ok"] and result["ruff_ok"] and not failed and len(cases) > 1000
                          and result["vitest_ok"])
Path(out).write_text(json.dumps(result, indent=1, ensure_ascii=False))
shutil.rmtree(work, ignore_errors=True)
print(json.dumps({k: result[k] for k in ("suite_ok", "apply_ok", "ruff_ok", "pytest_failed", "vitest_ok")}))
