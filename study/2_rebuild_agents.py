"""Rebuild the workbooks that eight AI models made, by replaying the commands they typed.

The benchmark's authors published 160 example runs: every command and every reply, but not the finished workbooks.
Each run is replayed in its own container with no network, no privileges and only a scratch folder to write to.
"""

import glob, json, os, re, shutil, subprocess, time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from common import CATEGORIES, DATA, RUNS, TASKS, save, task_id, tasks
from changetests.driver import IMAGE, LOCKED

OUT = f"{DATA}/rebuilt"
SCRIPT = r"""mkdir -p $HOME; cd /tmp
for f in /run/in/actions/*.sh; do
  n=$(basename "$f" .sh); cd "$(cat /tmp/.cwd 2>/dev/null || echo /tmp)" 2>/dev/null || cd /tmp
  timeout -k 5 100 bash -c 'source "$1"; pwd > /tmp/.cwd' _ "$f" > "/run/out/$n.txt" 2>&1 </dev/null
done"""


def prepare(path, dataset):
    """One folder per run: the typed commands as numbered files, without views of a file and without 'submit'."""
    category, model, run_id = path.split("/")[-4:-1]
    category = category.replace(" ", "_")
    if category not in CATEGORIES:
        return None
    steps, tid = json.load(open(path))["trajectory"], task_id(category, run_id)
    d = f"{OUT}/{category}/{model.replace(' ', '_')}/{run_id}"
    shutil.rmtree(d, ignore_errors=True)
    for sub in ("in/actions", "out", "book"):
        os.makedirs(f"{d}/{sub}")
    os.chmod(f"{d}/out", 0o777)
    os.chmod(f"{d}/book", 0o777)
    seen_as = None
    opened_answer = False
    for i, s in enumerate(steps):
        typed = str(s.get("action") or "")
        m = re.search(r"/mnt/spreadsheet_data/([^'\"\n]*?\.xlsx)", typed)
        seen_as = seen_as or (m and m[1])
        opened_answer |= bool(re.search(r"golden[^\s'\"]*\.xlsx", typed)) and "No such file" not in str(
            s.get("observation")
        )
        if typed.strip() and not typed.strip().startswith("view_xlsx") and typed.strip() != "submit":
            open(f"{d}/in/actions/{i:03d}.sh", "w").write(typed + "\n")
    book = f"{TASKS}/{category}/{dataset[(category, tid)]['spreadsheet_path']}"
    return {
        "category": category,
        "model": model,
        "run": run_id,
        "task": tid,
        "folder": d,
        "input": book,
        "seen_as": seen_as,
        "steps": len(steps),
        "opened_answer": opened_answer,
        "record": path,
    }


def replay(r):
    stage = f"{r['folder']}/data/{os.path.dirname(r['seen_as'])}"
    os.makedirs(stage, exist_ok=True)
    shutil.copyfile(r["given"], f"{r['folder']}/data/{r['seen_as']}")
    cmd = [
        "docker",
        "run",
        "--rm",
        *LOCKED,
        "--memory",
        "1800m",
        "--cpus",
        "1.5",
        "-v",
        f"{r['folder']}/in:/run/in:ro",
        "-v",
        f"{r['folder']}/out:/run/out",
        "-v",
        f"{r['folder']}/data:/mnt/spreadsheet_data:ro",
        "-v",
        f"{r['folder']}/book:/mnt/spreadsheet_output",
        IMAGE,
        *("timeout", "-k", "5", "560"),  # ends the container, not only the docker command
        "bash",
        "-c",
        SCRIPT,
    ]
    if subprocess.run(cmd, capture_output=True, timeout=620).returncode in (124, 137):
        r["timeout"] = True
    book = f"{r['folder']}/book/{r['run']}_output.xlsx"
    r["workbook"] = book if os.path.exists(book) else None
    return r


def resave(runs):
    """The recorded debugging inputs had been saved by LibreOffice first (their colours and rounding show it), so do the same."""
    folder = f"{DATA}/resaved"
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(f"{folder}/in")
    os.makedirs(f"{folder}/out")
    os.chmod(f"{folder}/out", 0o777)
    for r in runs:
        r["given"] = r["input"] if r["category"] != "Debugging" else f"{folder}/out/{r['task']}.xlsx"
    for r in {r["task"]: r for r in runs if r["category"] == "Debugging"}.values():
        shutil.copyfile(r["input"], f"{folder}/in/{r['task']}.xlsx")
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            *LOCKED,
            "-v",
            f"{folder}/in:/in:ro",
            "-v",
            f"{folder}/out:/out",
            IMAGE,
            "bash",
            "-c",
            "mkdir -p $HOME; soffice --headless --convert-to xlsx --outdir /out /in/*.xlsx",
        ],
        check=True,
        capture_output=True,
    )


if __name__ == "__main__":
    start, dataset = time.time(), tasks(TASKS)
    runs = [r for p in sorted(glob.glob(f"{RUNS}/*/*/*/*.traj")) if (r := prepare(p, dataset))]
    print(
        len(runs),
        "runs;",
        sum(r["opened_answer"] for r in runs),
        "opened the answer workbook and are left out",
    )
    fair = [r for r in runs if not r["opened_answer"]]
    resave(fair)
    with ThreadPoolExecutor(9) as ex:
        done = list(ex.map(replay, sorted(fair, key=lambda r: r["category"] != "Financial_Model")))
    save(
        "runs",
        [
            {
                **r,
                **{
                    k: r[k] and r[k].replace(DATA, "data")
                    for k in ("folder", "input", "record", "given", "workbook")
                },
            }
            for r in done
        ]
        + [
            {**r, **{k: r[k].replace(DATA, "data") for k in ("folder", "input", "record")}, "workbook": None}
            for r in runs
            if r["opened_answer"]
        ],
    )
    print(
        sum(bool(r["workbook"]) for r in done),
        "of",
        len(done),
        f"workbooks rebuilt in {time.time() - start:.0f}s",
    )
