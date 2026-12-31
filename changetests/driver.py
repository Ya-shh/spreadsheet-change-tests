"""Hands jobs to the engine, several containers at a time. The containers have no network and can write only their results."""

import json, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

IMAGE = os.environ.get("CHANGE_TESTS_IMAGE", "spreadsheet-change-tests")
BUILD = "To build it: docker build -t spreadsheet-change-tests https://github.com/Ya-shh/spreadsheet-change-tests.git"
HERE = os.path.dirname(os.path.abspath(__file__))
LOCKED = [
    "--network",
    "none",
    "--cap-drop",
    "ALL",
    "--security-opt",
    "no-new-privileges",
    "--pids-limit",
    "300",
    "--read-only",
    "--user",
    "1000:1000",
    "--tmpfs",
    "/tmp:exec,size=700m,mode=1777",
    "-e",
    "HOME=/tmp/home",
]


def run(jobs, work, workers=7, timeout=900, quiet=False):
    """jobs: {name: job}, where job["file"] is a path on this computer. Returns {name: result}."""
    for d in ("jobs", "results"):
        os.makedirs(f"{work}/{d}", exist_ok=True)
    os.chmod(f"{work}/results", 0o777)
    weight, folders = {}, {}
    for n, j in jobs.items():
        folder, file = os.path.split(os.path.realpath(j["file"]))
        folders.setdefault(folder, f"/in/{len(folders)}")
        weight[n] = os.path.getsize(j["file"]) * (3 + len(j["changes"]) * (1 + len(j.get("faults", []))))
        json.dump({**j, "file": f"{folders[folder]}/{file}"}, open(f"{work}/jobs/{n}.json", "w"))
        if os.path.exists(f"{work}/results/{n}.json"):
            os.remove(f"{work}/results/{n}.json")
    bins = [[0, []] for _ in range(min(workers, len(jobs)))]
    for n in sorted(jobs, key=lambda n: -weight[n]):
        b = min(bins, key=lambda b: b[0])
        b[0] += weight[n]
        b[1].append(n)

    def go(i):
        used = {os.path.split(os.path.realpath(jobs[n]["file"])) for n in bins[i][1]}
        mounts = sum([["-v", f"{d}/{f}:{folders[d]}/{f}:ro"] for d, f in sorted(used)], [])  # only the files, not their folders
        cmd = [
            "docker",
            "run",
            "--rm",
            *LOCKED,
            "--memory",
            "2200m",
            "-v",
            f"{HERE}:/kit:ro",
            "-v",
            f"{work}/jobs:/jobs:ro",
            "-v",
            f"{work}/results:/results",
            *mounts,
            IMAGE,
            *("timeout", "-k", "5", str(timeout)),  # ends the container, not only the docker command
            "python3",
            "/kit/engine.py",
            str(i),
            *bins[i][1],
        ]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 60)
            return {124: "timeout", 137: "stopped: out of time or memory"}.get(r.returncode, r.stderr[-300:])
        except subprocess.TimeoutExpired:
            return "timeout"
        except FileNotFoundError:
            return "docker was not found"

    start = time.time()
    with ThreadPoolExecutor(len(bins)) as ex:
        notes = [n for n in ex.map(go, range(len(bins))) if n]
    out = {
        n: json.load(open(p)) if os.path.exists(p := f"{work}/results/{n}.json") else {"error": "no result"}
        for n in jobs
    }
    if notes or not quiet:
        print(f"{len(jobs)} workbooks in {time.time() - start:.0f}s", *notes[:2], file=sys.stderr, flush=True)
    return out
