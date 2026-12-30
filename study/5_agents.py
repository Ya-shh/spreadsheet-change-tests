"""The main question. Of the cells the agents got right, which stop being right when an input changes?

Every flagged cell was then reviewed. The decisions are in study/review.json; this script fails if a flagged cell has none.
"""

import collections, json, os, re
from concurrent.futures import ProcessPoolExecutor
from common import DATA, ROOT, TASKS, formula_check, load, save, tasks
from changetests import driver
from changetests.cellmap import Workbook
from changetests.check import Task, agrees, judge, patch, untouched, value
from changetests.compare import same

WORK = f"{DATA}/work/agents"


def make_task(args):
    (category, tid), t = args
    return (category, tid), Task(
        f"{TASKS}/{category}/{t['spreadsheet_path']}",
        f"{TASKS}/{category}/{t['golden_response_path']}",
        t["answer_position"],
    )


def read(path):
    return path, Workbook(path)


def plain(formula):
    return re.sub(r"[\s$]|(?<=^=)\+", "", str(formula)).upper()


def reviewed(category, task, model, cell):
    """The review decision for a flagged cell: mistake, open to debate or fair alternative."""
    found = [
        d
        for d in json.load(open(f"{os.path.dirname(os.path.abspath(__file__))}/review.json"))
        if d["task"] == f"{category} {task}" and model in d["models"] and re.fullmatch(d["cells"], cell)
    ]
    assert len(found) == 1, (category, task, model, cell, len(found))
    return found[0]["decision"]


def grade(args):
    name, run, task, sub, answer, start, tested, edits = args
    cells = judge(task, sub, answer, tested, {tuple(e[:2]) for e in edits})
    ok = [agrees(answer, start, None, k) for k in task.graded]
    swapped = [k for s, x, v in edits if (k := (s, x)) in sub.formula and untouched(task, sub, k) and [s, x] not in tested["undone"]]
    return name, {
        **{k: run[k] for k in ("category", "task", "model", "run")},
        "value_check": all(ok),
        "graded_wrong": len(ok) - sum(ok),
        "patched": tested["patched"],
        "patch_shift": tested["patch_shift"],
        "drift": tested["drift"],
        "other_words": sum(
            c["verdict"] == "holds" and plain(c["agent"]) != plain(c["answer"]) for c in cells.values()
        ),
        "verdicts": dict(collections.Counter(c["verdict"] for c in cells.values())),
        "formula_check": dict(
            collections.Counter(c["verdict"] for c in cells.values() if formula_check(c["answer"], c["agent"]))
        ),
        "zero": sum(c["verdict"] == "never moved" and same(value(answer, None, k), 0) for k, c in cells.items()),
        "left_alone": sorted(
            f"{k[0]}!{k[1]}" for k in swapped if k in task.graded and plain(sub.content(k)) != plain(task.answer.content(k))
        ),
        "blamed": {
            f"{k[0]}!{k[1]}": c for k, c in cells.items() if c["verdict"] in ("typed number", "wrong formula")
        },
    }


if __name__ == "__main__":
    data = tasks(TASKS)
    runs = [
        r
        for r in load("runs")
        if r["workbook"] and "Color" not in data[(r["category"], r["task"])]["spreadsheet_path"]
    ]
    wanted = {(r["category"], r["task"]) for r in runs}
    path = lambda r: r["workbook"].replace("data/", DATA + "/", 1)
    with ProcessPoolExecutor(6) as ex:
        made = dict(ex.map(make_task, [(k, data[k]) for k in sorted(wanted)]))
        subs = dict(ex.map(read, map(path, runs)))
    name = lambda r: f"{r['category']}-{r['task']}-{r['model'].replace(' ', '_')}"
    jobs = {}
    for k, t in made.items():
        jobs[f"input-{k[0]}-{k[1]}"] = {
            "file": f"{TASKS}/{k[0]}/{data[k]['spreadsheet_path']}",
            "changes": [],
        }
        jobs[f"answer-{k[0]}-{k[1]}"] = {"file": t.answer_path, "changes": t.changes}
    first = driver.run({**jobs, **{name(r): {"file": path(r), "changes": []} for r in runs}}, WORK + "-start")
    edits = {
        name(r): patch(
            made[(r["category"], r["task"])],
            subs[path(r)],
            *(
                first[n]["base"]
                for n in (
                    f"input-{r['category']}-{r['task']}",
                    f"answer-{r['category']}-{r['task']}",
                    name(r),
                )
            ),
        )
        for r in runs
    }
    tested = driver.run(
        {
            name(r): {
                "file": path(r),
                "changes": made[(r["category"], r["task"])].changes,
                "patch": edits[name(r)],
            }
            for r in runs
        },
        WORK,
    )
    print("errors:", {n: x["error"] for n, x in {**first, **tested}.items() if "error" in x})
    with ProcessPoolExecutor(4) as ex:
        out = dict(
            ex.map(
                grade,
                [
                    (
                        name(r),
                        r,
                        made[(r["category"], r["task"])],
                        subs[path(r)],
                        first[f"answer-{r['category']}-{r['task']}"],
                        first[name(r)],
                        tested[name(r)],
                        edits[name(r)],
                    )
                    for r in runs
                ],
            )
        )
    V = collections.Counter()
    D = collections.Counter()
    books = collections.defaultdict(set)
    for n, r in out.items():
        V.update(r["verdicts"])
        for cell, c in r["blamed"].items():
            c["decision"] = d = reviewed(r["category"], r["task"], r["model"], cell)
            D[c["verdict"], d] += 1
            books[d].add(n)
    save("agents", out)
    full = [n for n, r in out.items() if r["value_check"]]
    right = sum(V.values()) - V["wrong at the start"]
    flagged = V["typed number"] + V["wrong formula"]
    print(
        f"{len(out)} workbooks, {sum(V.values()):,} cells written by an agent where the answer has a formula; {right:,} of them right at the start"
    )
    print(
        f"After a change: {V['holds']:,} hold, {flagged:,} are flagged, {V['inherited']} inherit an error, {V['never moved']:,} could not be tested because no change moves them"
    )
    print(
        f"Of those that hold, {sum(r['other_words'] for r in out.values()):,} use a formula written differently from the answer's: comparing the text would have failed them"
    )
    F = collections.Counter()
    for r in out.values():
        F.update(r["formula_check"])
    found = collections.Counter(
        c["decision"] for r in out.values() for c in r["blamed"].values() if formula_check(c["answer"], c["agent"])
    )
    print(f"A check that only reads the formulas would flag, by review decision, {dict(found)}, {F['holds']} of the cells that hold and {F['never moved']} of the cells that could not be tested")
    print(f"In {sum(r['zero'] for r in out.values())} of the cells that could not be tested the answer is zero and stays zero")
    left = {n: r["left_alone"] for n, r in out.items() if r["left_alone"]}
    print(
        f"Not judged: {sum(map(len, left.values()))} formulas in {len(left)} workbooks that the agent left as they were although the answer has another one, because the numbers agree within 1%"
    )
    print("Flagged cells by review decision:", {f"{v}, {d}": n for (v, d), n in D.items()})
    print(
        "Workbooks:",
        {d: len(b) for d, b in books.items()},
        "| only false alarms:",
        len(set().union(*books.values()) - books["mistake"] - books["open to debate"]),
    )
    print(
        f"Value check passed by {len(full)} workbooks; {sum(n in books['mistake'] for n in full)} of them have a real mistake that a change reveals"
    )
    for n, r in out.items():
        if r["blamed"]:
            print(
                "  ",
                n,
                "PASSES THE VALUE CHECK" if r["value_check"] else "",
                r["verdicts"],
                dict(collections.Counter(c["decision"] for c in r["blamed"].values())),
                (
                    ""
                    if not (r["patch_shift"] or r["drift"])
                    else ("shift", r["patch_shift"], "drift", r["drift"])
                ),
            )
