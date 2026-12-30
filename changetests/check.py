"""Test one agent's workbook against an answer workbook by changing the inputs in both.

  python -m changetests.check --input task.xlsx --answer answer.xlsx --submission agent.xlsx --graded 'Model!B2:H40'

Four rules. The first three keep the test fair to the agent:
  1. Only cells the agent wrote are judged. If the blank template already held something else than the answer (a typed number
     or a wrong formula), the agent left it alone and both give the same number, the answer's formula is put in first,
     unless it gives another number in this workbook.
  2. A typed number in the answer is not held against an agent who used a formula there: the answer's number is put in first.
  3. A cell is blamed only if everything it reads is right. Otherwise its error is inherited from an earlier cell.
  4. If the agent wrote over an input that the tests change, the given number is put back first. So writing =250 over
     an input of 250 does not switch the test off.
"""

import argparse
import math
import re
import tempfile
import zipfile
from collections import Counter

from . import driver
from .cellmap import Workbook, graded_cells, reach
from .choose import all_inputs, one_input, pick_by_map, usable
from .compare import moved_alike, same


def value(result, i, k):
    """Cell k at the start (i = None) or after change i."""
    base = result["base"].get(k[0], {}).get(k[1])
    return base if i is None else result["after"][i].get(k[0], {}).get(k[1], base)


def agrees(answer, result, i, k):
    """Right at the start and, if a change was made, moved by the right amount."""
    a0, b0 = value(answer, None, k), value(result, None, k)
    return same(a0, b0) and (i is None or moved_alike(a0, value(answer, i, k), b0, value(result, i, k)))


class Task:
    """The blank input and the answer: which cells are graded, which inputs exist, which changes to make."""

    def __init__(self, input_path, answer_path, graded, singles=10, together=3):
        self.input, self.answer, self.answer_path = Workbook(input_path), Workbook(answer_path), answer_path
        graded = graded_cells(graded, self.answer.sheets)
        self.graded = [k for k in graded if k not in self.answer.what_if]
        self.left_out = len(graded) - len(self.graded)
        with_formula = [
            k
            for k in self.graded
            if k in self.answer.formula and self.answer.content(k) != self.input.content(k)
        ]
        given = {
            k: v
            for k, v in self.answer.typed.items()
            if alike(self.input.typed.get(k), v) and usable(v, self.answer.format[k])
        }
        self.reaches = reach(self.answer.graph(), list(given), with_formula)
        self.values = {k: given[k] for k in self.reaches}
        self.picks = pick_by_map(self.reaches, singles)
        self.changes = [one_input(k, given) for k in self.picks] + [
            all_inputs(self.reaches, given, seed) for seed in range(1, together + 1)
        ]
        self.singles = len(self.picks)


def spelling(v):
    """Saving a file again can change how a cell is written: letter case, spaces, D8:D8 into D8, #N/A into =#N/A,
    'Inputs'!B1 into Inputs!B1, TRUE into TRUE(), .5 into 0.5, and numbers cut to 15 digits. None of that is the agent's work."""
    if isinstance(v, float):
        return float(f"{v:.15g}")
    if not isinstance(v, str):
        return v
    v = re.sub(r"(\$?[A-Z]{1,3}\$?\d+):\1(?!\d)", r"\1", re.sub(r"\s", "", v).upper())
    v = re.sub(r"\b(TRUE|FALSE)\(\)", r"\1", v)
    v = re.sub(r"'([A-Z_][A-Z0-9_]*)'!", r"\1!", v)
    v = re.sub(r"(?<![A-Z$0-9_.])(\d*\.?\d+(?:E[+-]?\d+)?)(?![\d(!:A-Z])", lambda m: f"{float(m[1]):.12g}", v)
    return re.sub(r"^=(?=#)", "", re.sub(r"^=\+", "=", v))


def alike(a, b):
    """The same content, apart from what saving a file again can change? LibreOffice and Python can differ in the 15th digit."""
    a, b = spelling(a), spelling(b)
    return a == b or (isinstance(a, float) and isinstance(b, float) and math.isclose(a, b, rel_tol=2e-14))


def untouched(task, sub, k):
    return alike(sub.content(k), task.input.content(k))


def patch(task, sub, input_base, answer_base, sub_base):
    """Rules 1, 2 and 4: the cells to align before testing."""
    edits, cells = [], set(task.answer.formula) | set(task.answer.typed)
    for k in cells:
        want, got = task.answer.content(k), sub.content(k)
        if alike(want, got):
            continue
        if k in task.values:
            edits.append([*k, want])
            continue
        if k in task.answer.array or k in sub.array:
            continue
        at = lambda b: b.get(k[0], {}).get(k[1])
        if not same(at(answer_base), at(sub_base)):
            continue
        if want is not None and not isinstance(want, (int, float, str)):
            continue  # a date, say
        if untouched(task, sub, k) or (k in task.answer.typed and k in sub.formula):
            edits.append([*k, want])
    return edits


def judge(task, sub, answer, result, patched):
    """What happens to every graded cell the agent wrote and that has a formula in the answer."""
    out, tests = {}, range(len(task.changes))
    for k in task.graded:
        if k not in task.answer.formula or k in patched or untouched(task, sub, k):
            continue
        got = {"answer": task.answer.formula[k], "agent": sub.content(k)}
        start = value(answer, None, k)
        # what the formula reads, with the cells the agent left blank although the answer has something there
        reads = sub.fed_by(k) | {p for box in set(sub.reads(k)) for p in task.answer.filled(box)}
        if not agrees(answer, result, None, k):
            first = all(agrees(answer, result, None, p) for p in reads)
            out[k] = {**got, "verdict": "wrong at the start", "first": first, "expected": start, "got": value(result, None, k)}
            continue
        moved = any(not moved_alike(start, start, start, value(answer, i, k)) for i in tests)
        broken = [i for i in tests if not agrees(answer, result, i, k)]
        if not broken:
            out[k] = {**got, "verdict": "holds" if moved else "never moved"}
            continue
        blamed = [i for i in broken if all(agrees(answer, result, i, p) for p in reads)]
        verdict = "inherited" if not blamed else "typed number" if k not in sub.formula else "wrong formula"
        first = (blamed or broken)[0]
        out[k] = {
            **got,
            "verdict": verdict,
            "changes": blamed or broken,
            "start": start,
            "expected": value(answer, first, k),
            "got": value(result, first, k),
        }
    return out


def passes_value_check(task, answer, result):
    return all(agrees(answer, result, None, k) for k in task.graded)


def run(jobs, work):
    out = driver.run(jobs, work, quiet=True)
    for name, result in out.items():
        if "error" in result:
            hint = " Is Docker running, and is the image built (see README)?" if result["error"] == "no result" else ""
            raise SystemExit(f"{name}: {result['error']}.{hint}")
    return out


def main():
    p = argparse.ArgumentParser(
        description="Change the inputs of a spreadsheet and see whether an agent's version still agrees with the answer."
    )
    for name, text in {
        "--input": "the blank workbook the agent was given",
        "--answer": "the answer workbook; its formulas decide which inputs are changed",
        "--submission": "the workbook the agent handed in",
        "--graded": "the cells to judge, such as 'Model!B9:B12'; put a comma between several ranges",
    }.items():
        p.add_argument(name, required=True, help=text)
    a = p.parse_args()
    for path in (a.input, a.answer, a.submission):
        if not zipfile.is_zipfile(path):
            raise SystemExit(f"{path}: no such file, or not an .xlsx workbook")
    task, sub = Task(a.input, a.answer, a.graded), Workbook(a.submission)
    if not task.values:
        raise SystemExit("Nothing to test: no input that can be changed feeds a formula in the --graded cells.")
    with tempfile.TemporaryDirectory() as work:
        start = run(
            {
                "input": {"file": a.input, "changes": []},
                "answer": {"file": a.answer, "changes": task.changes},
                "submission": {"file": a.submission, "changes": []},
            },
            work,
        )
        edits = patch(task, sub, *(start[n]["base"] for n in ("input", "answer", "submission")))
        job = {"file": a.submission, "changes": task.changes}
        inputs = [e for e in edits if tuple(e[:2]) in task.values]
        both = run({"submission": {**job, "patch": edits}, "own": {**job, "patch": inputs}}, work)
    result = both["submission"]
    cells = judge(task, sub, start["answer"], result, {tuple(e[:2]) for e in edits})
    own = judge(task, sub, start["answer"], both["own"], set())  # without the answer's formulas: what is right here is right
    cells = {k: own[k] if own[k]["verdict"] == "holds" else c for k, c in cells.items()}
    print(
        "Value check:",
        "pass" if passes_value_check(task, start["answer"], start["submission"] | {"after": []}) else "fail",
    )
    print(
        f"{task.singles} inputs changed one at a time, then all {len(task.values)} together {len(task.changes) - task.singles} times"
    )
    for verdict, n in Counter(c["verdict"] for c in cells.values()).most_common():
        print(f"  {n:4d} cells: {verdict}")
    if empty := sum(k in task.answer.formula and sub.content(k) is None and k not in cells for k in task.graded):
        print(f"  {empty:4d} cells: not judged, because the agent left them empty")
    if task.left_out:
        print(f"  {task.left_out:4d} cells: not judged, because they belong to a what-if table in the answer")
    if missing := {s for s, _ in [*task.graded, *task.values]} - set(sub.sheets):
        print(f"  The submission has no sheet named {', '.join(sorted(missing))}.")
    if any(r["drift"] or r["restless"] for r in (start["answer"], result)):
        print("  Careful: some cells did not return to their first value after the changes. The verdicts may be wrong.")
    for s, x, v in sorted(edits):
        k = (s, x)
        if k in task.values and s in sub.sheets:
            did = "deleted this input" if sub.content(k) is None else f"wrote {sub.content(k)!r} over this input"
            print(f"  {s}!{x}: the agent {did}. The test put {v} back first.")
        elif str(v).startswith("=") and untouched(task, sub, k) and [s, x] not in result["undone"]:
            left = "it empty" if sub.content(k) is None else f"{sub.content(k)} as it was"
            print(f"  {s}!{x}: not judged. The agent left {left}, the answer has {v}. The numbers agree within 1%.")
    for k, c in cells.items():
        if c.get("first"):
            print(
                f"  {k[0]}!{k[1]}: wrong at the start. Expected {c['expected']}, got {c['got']}. Answer {c['answer']}, agent {c['agent']}"
            )
        if c["verdict"] in ("typed number", "wrong formula"):
            ch = task.changes[c["changes"][0]]
            what = f"{ch[0][0]}!{ch[0][1]} set to {ch[0][2]:.12g}" if len(ch) == 1 else "all inputs changed"
            print(
                f"  {k[0]}!{k[1]}: {c['verdict']}. {what}: expected {c['expected']}, got {c['got']}. Answer {c['answer']}, agent {c['agent']}"
            )


if __name__ == "__main__":
    main()
