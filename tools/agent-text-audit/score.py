"""Score graded runs with the preregistered weights. Usage: score.py PREREG GRADE_JSON TASK [JUDGE_JSON]"""
import json, re, sys
from collections import defaultdict


def automated(prereg, grade, task):
    weights = prereg["scoring"]["weights"][task]
    groups = defaultdict(list)
    for name, ok in grade["probes"].items():
        key = next((k for k in weights if name.startswith(k)), None)
        if key:
            groups[key].append(ok)
    points = sum(weights[k] * (sum(groups[k]) / len(groups[k]) if groups[k] else 0) for k in weights)
    status = {k: (all(groups[k]) if groups[k] else False) for k in weights}
    status["suite_ok"] = grade["suite_ok"]
    def passed(m):
        if m in status:
            return status[m]
        matched = [v for n, v in grade["probes"].items() if n.startswith(m)]
        return bool(matched) and all(matched)  # a missing mandatory probe fails

    mandatory_ok = all(passed(m) for m in prereg["scoring"]["mandatory"][task])
    return points, mandatory_ok, status


if __name__ == "__main__":
    prereg = json.load(open(sys.argv[1])); grade = json.load(open(sys.argv[2])); task = sys.argv[3]
    pts, ok, st = automated(prereg, grade, task)
    judge = json.load(open(sys.argv[4]))["total"] if len(sys.argv) > 4 else None
    print(json.dumps({"automated": round(pts, 2), "judge": judge, "mandatory_ok": ok, "status": st}))
