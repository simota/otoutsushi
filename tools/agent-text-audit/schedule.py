"""Run the preregistered executor runs: fresh workspace per run, opaque run ids, a fixed
shuffled order, N in parallel. Usage:
  python schedule.py PLAN.json   (PLAN: {"seed", "parallel", "model", "budget", "timeout",
         "snapshots": {cond: dir}, "tasks": {task: prompt_file}, "runs": [[task, cond, rep]...],
         "out": dir, "node_modules": dir, "venv": dir})
Writes out/runs.json (run id -> task/cond/rep, start/end, exit code). Existing finished
runs are skipped, so a crashed batch resumes without repeating runs."""
import json, random, secrets, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
plan = json.loads(Path(sys.argv[1]).read_text())
out = Path(plan["out"]); out.mkdir(parents=True, exist_ok=True)
index_path = out / "runs.json"
index = json.loads(index_path.read_text()) if index_path.exists() else {}
order = [tuple(r) for r in plan["runs"]]
random.Random(plan["seed"]).shuffle(order)
done = {(v["task"], v["cond"], v["rep"]) for v in index.values() if "exit_code" in v}


LOCK = threading.Lock()


def save():
    with LOCK:
        index_path.write_text(json.dumps(dict(index), indent=1))


def run(item):
    task, cond, rep = item
    rid = secrets.token_hex(6)
    rdir = Path(plan["rundir"]) / rid
    index[rid] = {"task": task, "cond": cond, "rep": rep, "order": order.index(item)}
    save()
    subprocess.run([str(HERE / "prepare_ws.sh"), plan["snapshots"][cond], str(rdir),
                    plan["node_modules"], plan["venv"]], check=True)
    index[rid]["start"] = time.time(); save()
    subprocess.run([plan["runner"], str(rdir), plan["tasks"][task], plan["model"],
                    str(plan["budget"]), str(plan["timeout"])])
    index[rid]["end"] = time.time()
    index[rid]["exit_code"] = int((rdir / "exit_code").read_text().strip() or -1)
    index[rid]["dir"] = str(rdir)
    save()
    print(rid, task, cond, rep, index[rid]["exit_code"], round(index[rid]["end"] - index[rid]["start"]), flush=True)


todo = [o for o in order if o not in done]
with ThreadPoolExecutor(plan["parallel"]) as pool:
    list(pool.map(run, todo))
