"""Test one agent's workbook against an answer workbook by changing the inputs in both.

  python -m changetests.check --input task.xlsx --answer answer.xlsx --submission agent.xlsx --graded 'Model!B2:H40'

With --json it prints the result of grade() as JSON. The command ends with 0 if the workbook passes the value check and every
judged cell stays right after every change, with 1 if something is wrong, and with 2 if it could not be tested.

Four rules. The first three keep the test fair to the agent:
  1. Only cells the agent wrote can be blamed. If the blank template already held something else than the answer (a typed number
     or a wrong formula), the agent left it alone and both give the same number, the answer's formula is put in first,
     unless it gives another number in this workbook.
  2. A typed number in the answer is not held against an agent who used a formula there: the answer's number is put in first.
  3. A cell is blamed only if everything it reads is right. Otherwise its error is inherited from an earlier cell.
  4. If the agent wrote over an input that the tests change, the given number is put back first. So writing =250 over
     an input of 250 does not switch the test off.
"""

import argparse
import json
import math
import re
import sys
import tempfile
import zipfile
from collections import Counter

from . import driver
from .cellmap import CannotTest, Workbook, graded_cells, reach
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


def moves(task, answer, k):
    """Does any of the changes move this cell of the answer?"""
    start = value(answer, None, k)
    return any(not moved_alike(start, start, start, value(answer, i, k)) for i in range(len(task.changes)))


def stays_right(task, answer, result, k):
    """Right at the start and after every change."""
    return all(agrees(answer, result, i, k) for i in (None, *range(len(task.changes))))


def asked(task, k):
    """Did the answer put a formula into this cell, or change the one the template had?"""
    return k in task.answer.formula and not alike(task.answer.content(k), task.input.content(k))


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
        broken = [i for i in tests if not agrees(answer, result, i, k)]
        if not broken:
            out[k] = {**got, "verdict": "holds" if moves(task, answer, k) else "never moved"}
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
            hint = f" Is Docker running, and is the image built? {driver.BUILD}" if result["error"] == "no result" else ""
            raise CannotTest(f"{name}: {result['error']}.{hint}")
    return out


def verdicts(task, sub, answer, own, result, patched):
    """What happens to every graded cell that has a formula in the answer, whoever wrote it. Two runs of the agent's workbook are used:
    own (only inputs put back, rule 4) and result (all cells aligned). Returns the verdicts and the cells that are not judged (rule 1)."""
    judged, out, left = judge(task, sub, answer, result, patched), {}, []
    for k in task.graded:
        if k not in task.answer.formula:
            continue
        written, right_now, steady = k in judged, agrees(answer, own, None, k), stays_right(task, answer, own, k)
        got = {"answer": task.answer.formula[k], "agent": sub.content(k)}
        if asked(task, k) and not written and right_now and not (steady and list(k) in result["undone"]):
            left.append(k)
        # what is right in the agent's own workbook is right. A formula of the template may also need the numbers of rule 2
        elif steady or not written and not asked(task, k) and stays_right(task, answer, result, k):
            out[k] = {**got, "verdict": "holds" if moves(task, answer, k) else "never moved"}
        elif written:
            out[k] = judged[k]
        elif asked(task, k):
            out[k] = {**got, "verdict": "not done", "expected": value(answer, None, k), "got": value(own, None, k)}
        else:  # the template's own formula, so the error comes from a cell it reads
            out[k] = {**got, "verdict": "inherited" if right_now else "wrong at the start"}
    return out, left


def grade(input_path, answer_path, submission_path, graded):
    """Test one workbook. Returns what the command prints, as a dict that can be written as JSON:

      passed       the workbook passes the value check and every judged cell stays right after every change
      value_check  every graded cell has the right number at the start
      score        of the graded cells with a formula in the answer, the share that is right and stays right after every change.
                   Cells that are right but that no change moves are left out, and so are those not judged. None if there are none left
      right, of    the two numbers behind the score
      changes      how many inputs were changed alone, how many together, and how many times
      cells        the verdict on each of these cells
      mistakes     the cells where an error starts, with the change that shows it
      notes        what was not judged, and what was put back first
      careful      some cells did not return to their first value after the changes, so the verdicts may be wrong

    Raises CannotTest if a file or a range cannot be used.
    """
    for path in (input_path, answer_path, submission_path):
        if not zipfile.is_zipfile(path):
            raise CannotTest(f"{path}: no such file, or not an .xlsx workbook")
    task, sub = Task(input_path, answer_path, graded), Workbook(submission_path)
    if not task.values:
        raise CannotTest("Nothing to test: no input that can be changed feeds a formula that the answer adds in the graded cells.")
    with tempfile.TemporaryDirectory() as work:
        start = run(
            {
                "input": {"file": input_path, "changes": []},
                "answer": {"file": answer_path, "changes": task.changes},
                "submission": {"file": submission_path, "changes": []},
            },
            work,
        )
        edits = patch(task, sub, *(start[n]["base"] for n in ("input", "answer", "submission")))
        job = {"file": submission_path, "changes": task.changes}
        inputs = [e for e in edits if tuple(e[:2]) in task.values]
        both = run({"submission": {**job, "patch": edits}, "own": {**job, "patch": inputs}}, work)
    answer, result = start["answer"], both["submission"]
    cells, left = verdicts(task, sub, answer, both["own"], result, {tuple(e[:2]) for e in edits})
    counted = [c["verdict"] for c in cells.values() if c["verdict"] != "never moved"]
    first = start["submission"] | {"after": []}
    right, value_check = counted.count("holds"), passes_value_check(task, answer, first)
    name = lambda k: f"{k[0]}!{k[1]}"

    mistakes = []
    for k, c in cells.items():
        if c["verdict"] in ("typed number", "wrong formula", "not done") or c.get("first"):
            ch = task.changes[c["changes"][0]] if "changes" in c else None
            shown_by = ch and (f"{name(ch[0])} set to {ch[0][2]:.12g}" if len(ch) == 1 else "all inputs changed")
            agent = c["agent"] if isinstance(c["agent"], (int, float, str, type(None))) else str(c["agent"])
            mistakes.append(
                {"cell": name(k), "verdict": c["verdict"], "change": shown_by, "expected": c["expected"], "got": c["got"]}
                | {"answer": c["answer"], "agent": agent}
            )

    notes = []
    if other := [k for k in task.graded if k not in task.answer.formula and not agrees(answer, first, None, k)]:
        want, got = value(answer, None, other[0]), value(first, None, other[0])
        notes.append(
            f"Text or typed numbers that differ from the answer: {len(other)}. The first is {name(other[0])}: "
            f"expected {'nothing' if want is None else repr(want)}, got {'nothing' if got is None else repr(got)}."
        )
    if task.left_out:
        notes.append(f"{task.left_out} cells were not judged, because they belong to a what-if table in the answer.")
    if missing := {s for s, _ in [*task.graded, *task.values]} - set(sub.sheets):
        notes.append(f"The submission has no sheet named {', '.join(sorted(missing))}.")
    for s, x, v in sorted(inputs):
        if s in sub.sheets:
            did = "deleted this input" if sub.content((s, x)) is None else f"wrote {sub.content((s, x))!r} over this input"
            notes.append(f"{s}!{x}: the agent {did}. The test put {v} back first.")
    swapped = {(s, x) for s, x, v in edits if str(v).startswith("=") and [s, x] not in result["undone"]} - set(task.values)
    for k in sorted({*left, *(k for k in swapped if k not in cells and untouched(task, sub, k))}):
        was = "it empty" if sub.content(k) is None else f"{sub.content(k)} as it was"
        notes.append(f"{name(k)}: not judged. The agent left {was}, the answer has {task.answer.formula[k]}. The numbers agree within 1%.")
    return {
        "passed": value_check and right == len(counted),
        "value_check": value_check,
        "score": right / len(counted) if counted else None,
        "right": right,
        "of": len(counted),
        "changes": {"alone": task.singles, "together": len(task.values), "times": len(task.changes) - task.singles},
        "cells": {name(k): c["verdict"] for k, c in cells.items()},
        "mistakes": mistakes,
        "notes": notes,
        "careful": any(r["drift"] or r["restless"] for r in (answer, result, both["own"])),
    }


def report(r):
    """The result of grade() as lines of text."""
    yield f"Value check: {'pass' if r['value_check'] else 'fail'}"
    yield "{alone} inputs changed one at a time, then all {together} together {times} times".format(**r["changes"])
    if r["of"]:
        yield f"Score: {r['score']:.2f} ({r['right']} of {r['of']} cells right after every change)"
    else:
        yield "Score: none, because no change moves a graded cell"
    for verdict, n in Counter(r["cells"].values()).most_common():
        yield f"  {n:4d} {'cell' if n == 1 else 'cells'}: {verdict}"
    if r["careful"]:
        yield "  Careful: some cells did not return to their first value after the changes. The verdicts may be wrong."
    yield from (f"  {note}" for note in r["notes"])
    for m in r["mistakes"]:
        if m["agent"] is None:
            continue  # an empty cell; the number of cells not done is enough
        numbers = f"xpected {m['expected']}, got {m['got']}. Answer {m['answer']}, agent {m['agent']}"
        yield f"  {m['cell']}: {m['verdict']}. " + (f"{m['change']}: e{numbers}" if m["change"] else f"E{numbers}")


def main():
    p = argparse.ArgumentParser(
        description="Change the inputs of a spreadsheet and see whether an agent's version still agrees with the answer.",
        epilog="Ends with 0 if the workbook passes the value check and every judged cell stays right after every change, "
        "1 if something is wrong, 2 if it could not be tested.",
    )
    for name, text in {
        "--input": "the blank workbook the agent was given",
        "--answer": "the answer workbook; its formulas decide which inputs are changed",
        "--submission": "the workbook the agent handed in",
        "--graded": "the cells to judge, such as 'Model!B9:B12'; put a comma between several ranges",
    }.items():
        p.add_argument(name, required=True, help=text)
    p.add_argument("--json", action="store_true", help="print the result as JSON")
    a = p.parse_args()
    try:
        result = grade(a.input, a.answer, a.submission, a.graded)
    except CannotTest as e:
        print(e, file=sys.stderr)
        return 2
    print(json.dumps(result, indent=1, ensure_ascii=False) if a.json else "\n".join(report(result)))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
