"""Blind judging of anonymized diffs. Usage: judge.py PREREG TASKDIR ITEMS.json OUT.json
ITEMS: [{"eval_id", "task", "diff_path"}] (no condition, run id or transcript)."""
import json, random, re, subprocess, sys, time
from pathlib import Path

prereg = json.load(open(sys.argv[1])); taskdir = Path(sys.argv[2])
items = json.load(open(sys.argv[3])); out = Path(sys.argv[4])
results = json.loads(out.read_text()) if out.exists() else {}
rubric = prereg["scoring"]["judge"]["rubric"]


def clean(diff: str) -> str:
    parts = re.split(r"(?m)^(?=diff --git )", diff)
    kept = []
    for part in parts:
        if re.match(r"diff --git a/\S*Fixtures/\S+\.json", part):
            kept.append(part.split("\n", 1)[0] + f"\n[generated fixture file changed: {len(part)} bytes of diff omitted]\n")
        else:
            kept.append(part)
    return "".join(kept)


def ask(prompt: str) -> str:
    r = subprocess.run(["claude", "-p", prompt, "--model", "claude-opus-5-5", "--tools", "",
                        "--disable-slash-commands", "--output-format", "json"],
                       capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
    return json.loads(r.stdout)["result"]


random.Random(7).shuffle(items)
for it in items:
    if it["eval_id"] in results:
        continue
    spec = (taskdir / f"{it['task']}.md").read_text()
    diff = clean(Path(it["diff_path"]).read_text())
    prompt = (
        "You are grading one code change for code quality only. Correctness is graded "
        "separately by automated tests; do not grade it. Use only the rubric. Do not reward "
        "length, prose or a particular style.\n\n## Task given to the developer\n" + spec +
        "\n\n## Rubric (integer points)\n" + "\n".join(f"- {k}: {v}" for k, v in rubric.items()) +
        "\n\n## The change (unified diff)\n```diff\n" + diff[:400000] + "\n```\n\n"
        'Reply with only a JSON object: {"J1": int, "J2": int, "J3": int, "notes": "<= 60 words"}')
    score = None
    for attempt in range(2):
        try:
            text = ask(prompt)
            m = re.search(r"\{.*\}", text, re.S)
            j = json.loads(m[0])
            score = {"J1": max(0, min(4, int(j["J1"]))), "J2": max(0, min(3, int(j["J2"]))),
                     "J3": max(0, min(3, int(j["J3"]))), "notes": j.get("notes", "")}
            break
        except Exception as exc:  # noqa: BLE001
            score = {"error": str(exc)[:300]}
    if "J1" in score:
        score["total"] = score["J1"] + score["J2"] + score["J3"]
    else:
        score["total"] = 0
    score["at"] = time.time()
    results[it["eval_id"]] = score
    out.write_text(json.dumps(results, indent=1, ensure_ascii=False))
    print(it["eval_id"], score["total"], flush=True)
