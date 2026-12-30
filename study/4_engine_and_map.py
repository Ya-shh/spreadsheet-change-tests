"""Two checks on the tools themselves, on every answer workbook that has formulas.

Engine: does LibreOffice compute the numbers that Excel stored in the file?
Map:    when one input changes, did the map predict every cell that moves?
"""

import datetime, os, random
from concurrent.futures import ProcessPoolExecutor
import networkx as nx
import openpyxl
from openpyxl.utils.datetime import to_excel
from common import CORRECTED, DATA, save, tasks
from changetests import driver
from changetests.cellmap import Workbook, reach
from changetests.choose import one_input, usable

WORK = f"{DATA}/work/tools"


def answers():
    """{short name: path}, one entry per answer workbook."""
    out = {}
    for (c, i), t in tasks(CORRECTED).items():
        path = f"{CORRECTED}/{c}/{t['golden_response_path']}"
        if path not in out.values():
            out[f"{c}-{i}"] = path
    return out


def plan(item):
    name, path = item
    book = Workbook(path)
    if not book.formula:
        return name, None
    g = book.graph()
    feeds = sorted(k for k, v in book.typed.items() if k in g and usable(v, book.format[k]))
    picks = random.Random(name).sample(feeds, min(10, len(feeds)))
    hit = reach(g, picks, list(book.formula))
    saved = openpyxl.load_workbook(path, data_only=True)  # the values Excel computed and saved
    return name, {
        "changes": [one_input(k, book.typed) for k in picks],
        "predicted": [sorted(hit.get(k, ())) for k in picks],
        "links": g.number_of_edges(),
        "moving": len(book.moving),
        "what_if": sorted(book.what_if),
        "loop": sum(len(c) for c in nx.strongly_connected_components(g) if len(c) > 1),
        "saved": [(k, saved[k[0]][k[1]].value) for k in book.formula],
    }


def equal(a, b, tol):
    if isinstance(a, (datetime.datetime, datetime.date)):
        a = to_excel(a)
    if isinstance(a, datetime.time):
        a = (a.hour * 3600 + a.minute * 60 + a.second) / 86400
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= tol * max(abs(a), abs(b)) or max(abs(a), abs(b)) < 1e-6
    if b == "#ERR" or (isinstance(a, str) and a.startswith("#")):
        return b == "#ERR" and isinstance(a, str) and a.startswith("#")
    return a in (None, "") and b in (None, "", 0) or str(a).split() == str(b).split()


if __name__ == "__main__":
    paths = answers()
    largest_first = sorted(paths.items(), key=lambda x: -os.path.getsize(x[1]))
    with ProcessPoolExecutor(8) as ex:
        plans = {n: p for n, p in ex.map(plan, largest_first) if p}
    res = driver.run({n: {"file": paths[n], "changes": p["changes"]} for n, p in plans.items()}, WORK)
    bad = {n: r["error"] for n, r in res.items() if "error" in r}
    rows = []
    for n, p in sorted(plans.items()):
        if n in bad:
            continue
        r, moved, missed, unmoved, examples = res[n], 0, 0, 0, []
        same = sum(equal(v, r["base"].get(k[0], {}).get(k[1]), 1e-6) for k, v in p["saved"])
        for i, want in enumerate(p["predicted"]):
            own = tuple(p["changes"][i][0][:2])
            want = {tuple(k) for k in want}
            now = (
                {
                    (s, a)
                    for s, d in r["after"][i].items()
                    for a, v in d.items()
                    if not equal(r["base"][s].get(a), v, 1e-7)
                }
                - {own}
                - {tuple(k) for k in p["what_if"]}
            )
            moved += len(now)
            missed += len(now - want)
            unmoved += len(want - now)
            examples += sorted(now - want)[:2]
        rows.append(
            {
                "workbook": n,
                "formulas": len(p["saved"]),
                "links": p["links"],
                "excel_same": same,
                "inputs_changed": len(p["changes"]),
                "cells_moved": moved,
                "not_predicted": missed,
                "predicted_but_still": unmoved,
                "moving_references": p["moving"],
                "what_if_cells": len(p["what_if"]),
                "cells_in_loops": p["loop"],
                "drift": r["drift"],
                "restless": r["restless"],
                "missed_examples": examples[:4],
            }
        )
    save("tools", {"rows": rows, "errors": bad})
    S = lambda k: sum(r[k] for r in rows)
    print(
        f"{len(paths)} answer workbooks, {len(paths) - len(plans)} without any formula, {len(bad)} could not be opened"
    )
    print(
        f"Engine: {S('excel_same'):,} of {S('formulas'):,} formula cells agree with Excel; all of them in {sum(r['excel_same'] == r['formulas'] for r in rows)} of {len(rows)} workbooks"
    )
    calm = [r for r in rows if not r["restless"] and not r["drift"]]
    seen = [r for r in calm if not r["moving_references"] and not r["what_if_cells"]]
    T = lambda k: sum(r[k] for r in seen)
    print(
        f"Loops that never settle: {len(rows) - len(calm)} workbooks. Without those and without OFFSET, INDIRECT or what-if tables: {len(seen)} workbooks, {T('cells_moved'):,} cells moved, {T('not_predicted'):,} not predicted"
    )
    print(
        f"Map: {S('inputs_changed')} single changes moved {S('cells_moved'):,} cells, {S('not_predicted'):,} of them not predicted; nothing missed in {sum(not r['not_predicted'] for r in rows)} of {len(rows)} workbooks"
    )
    for r in rows:
        if r["not_predicted"] or r["drift"]:
            print(
                "  ",
                r["workbook"],
                r["not_predicted"],
                "missed of",
                r["cells_moved"],
                "| moving references",
                r["moving_references"],
                "| what-if cells",
                r["what_if_cells"],
                "| cells in loops",
                r["cells_in_loops"],
                "| drift",
                r["drift"],
                "| never settles" if r["restless"] else "",
                r["missed_examples"][:3],
            )
