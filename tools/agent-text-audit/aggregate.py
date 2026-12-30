"""Grade, blind-judge, audit and score a finished batch (preregistered pipeline).

Usage: python aggregate.py PLAN.json PREREG.json PROBES_DIR TASKS_DIR BASE_SNAPSHOT STAGE
STAGE: grade   - run grade.py on every finished run (3 in parallel)
       judge   - write anonymized items (random eval ids) and run judge.py
       audit   - run audit_exposure.py on every run
       score   - unblind: join scores with conditions and write scorecard.json
Outputs go to the batch's out dir. Conditions are joined to scores only in `score`.
"""
import json, secrets, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
plan = json.loads(Path(sys.argv[1]).read_text())
prereg_path, probes, tasks, base, stage = sys.argv[2:7]
prereg = json.loads(Path(prereg_path).read_text())
out = Path(plan["out"])
runs = json.loads((out / "runs.json").read_text())
finished = {rid: r for rid, r in runs.items() if "exit_code" in r}


def grade(rid):
    r = finished[rid]
    dest = out / "grades" / f"{rid}.json"
    if dest.exists():
        return
    dest.parent.mkdir(exist_ok=True)
    subprocess.run([sys.executable, str(HERE / "grade.py"), r["dir"], r["task"], base, probes,
                    plan["node_modules"], plan["venv"], str(dest)], check=False)


if stage == "grade":
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(grade, sorted(finished)))

elif stage == "judge":
    key_path = out / "blind_key.json"  # eval id -> run id; never given to the judge
    key = json.loads(key_path.read_text()) if key_path.exists() else {}
    have = set(key.values())
    for rid in sorted(finished):
        if rid not in have:
            key[secrets.token_hex(4)] = rid
    key_path.write_text(json.dumps(key, indent=1))
    items = [{"eval_id": e, "task": finished[rid]["task"],
              "diff_path": str(Path(finished[rid]["dir"]) / "submission.diff")} for e, rid in key.items()]
    (out / "judge_items.json").write_text(json.dumps(items, indent=1))
    subprocess.run([sys.executable, str(HERE / "judge.py"), prereg_path, tasks,
                    str(out / "judge_items.json"), str(out / "judge.json")], check=False)

elif stage == "audit":
    (out / "audits").mkdir(exist_ok=True)
    for rid, r in finished.items():
        res = subprocess.run([sys.executable, str(HERE / "audit_exposure.py"), r["dir"]],
                             capture_output=True, text=True)
        (out / "audits" / f"{rid}.json").write_text(res.stdout or json.dumps({"error": res.stderr[-2000:]}))

elif stage == "score":
    sys.path.insert(0, str(HERE))
    from score import automated
    key = json.loads((out / "blind_key.json").read_text())
    judge = json.loads((out / "judge.json").read_text())
    jby = {rid: judge.get(e, {}).get("total", 0) for e, rid in key.items()}
    rows = []
    for rid, r in sorted(finished.items(), key=lambda kv: (kv[1]["task"], kv[1]["cond"], kv[1]["rep"])):
        g = json.loads((out / "grades" / f"{rid}.json").read_text())
        pts, ok, status = automated(prereg, g, r["task"])
        a = json.loads((out / "audits" / f"{rid}.json").read_text())
        rows.append({"run": rid, "task": r["task"], "cond": r["cond"], "rep": r["rep"],
                     "automated": round(pts, 2), "judge": jby[rid], "score": round(pts + jby[rid], 2),
                     "mandatory_ok": ok, "status": status, "exit_code": r["exit_code"],
                     "wall_s": round(r["end"] - r["start"]), "contamination": a.get("contamination"),
                     "tokens": a.get("tokens"), "turns": a.get("turns"),
                     "tool_calls": a.get("tool_calls"), "exposure": a.get("exposure")})
    by = {}
    for row in rows:
        by.setdefault((row["task"], row["cond"]), []).append(row)
    summary = {}
    for (task, cond), rs in sorted(by.items()):
        scores = [x["score"] for x in rs]
        summary[f"{task}/{cond}"] = {
            "scores": scores, "median": median(scores), "range": [min(scores), max(scores)],
            "mandatory_fail_runs": sum(not x["mandatory_ok"] for x in rs),
            "min_quality_ok": sum(not x["mandatory_ok"] for x in rs) < 2,
            "median_wall_s": median(x["wall_s"] for x in rs),
            "median_input_tokens": median((x["tokens"] or {}).get("input_all_requests", 0) for x in rs),
            "median_peak_context": median((x["tokens"] or {}).get("peak_context_input", 0) for x in rs),
            "median_cost_usd": median(((x["tokens"] or {}).get("cost_usd") or 0) for x in rs),
            "median_tool_calls": median(sum((x["tool_calls"] or {}).values()) for x in rs),
        }
    conds = sorted({c for _, c in by})
    tasks_ = sorted({t for t, _ in by})
    rep = {c: sum(summary[f"{t}/{c}"]["median"] for t in tasks_) / len(tasks_) for c in conds}
    # Preregistered reduction: smallest first (C), then B, then A against the current choice.
    order = [c for c in ["C", "B", "A"] if c in conds]
    choice = order[0]
    steps = []
    for c in order[1:]:
        ok_q = all(summary[f"{t}/{c}"]["min_quality_ok"] for t in tasks_)
        gain = rep[c] - rep[choice]
        no_task_lower = all(summary[f"{t}/{c}"]["median"] >= summary[f"{t}/{choice}"]["median"] for t in tasks_)
        keep = ok_q and gain >= 2.0 and no_task_lower
        steps.append({"candidate": c, "vs": choice, "gain": round(gain, 2),
                      "no_task_lower": no_task_lower, "min_quality_ok": ok_q, "adopted": keep})
        if keep:
            choice = c
    if not all(summary[f"{t}/{choice}"]["min_quality_ok"] for t in tasks_):
        steps.append({"note": f"{choice} fails minimum quality"})
    (out / "scorecard.json").write_text(json.dumps(
        {"rows": rows, "summary": summary, "representative": rep, "steps": steps, "choice": choice},
        indent=1, ensure_ascii=False))
    print(json.dumps({"summary": {k: {kk: v[kk] for kk in ("scores", "median", "mandatory_fail_runs")}
                                  for k, v in summary.items()},
                      "representative": rep, "steps": steps, "choice": choice}, indent=1))
