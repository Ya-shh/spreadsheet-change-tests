"""Is every rebuilt workbook the one the agent really made? Compare it with the cells the agent was shown while working.

The record holds the reply to every "view_xlsx" command. For each cell, the last view counts. If the agent typed no command after
that view, the rebuilt file must hold exactly the same content. If it did, the cell may rightly have changed since, so those are counted apart.
"""

import ast, datetime, glob, json, os, re
from concurrent.futures import ProcessPoolExecutor
import openpyxl
from openpyxl.utils import column_index_from_string, get_column_letter
from common import DATA, RUNS, load, save

ROW, AREA = re.compile(r"^Row (\d+): (\[.*\])$"), re.compile(r"^Data range: '(.*)'!([A-Z]+)\d+:([A-Z]+)\d+$")


def shown(reply):
    """(sheet, row, column, content) for every cell printed in the reply to a view command."""
    sheet = first = None
    for line in reply.split("\n"):
        if m := AREA.match(line):
            sheet, first = m[1], column_index_from_string(m[2])
        elif sheet is not None and (m := ROW.match(line)):
            text = re.sub(
                r"<openpyxl[^>]*>",
                "'OBJECT'",
                re.sub(r"datetime\.(?:datetime|date|time)\([^()]*\)", "'DATE'", m[2]),
            )
            try:
                cells = ast.literal_eval(text)
            except (SyntaxError, ValueError):
                continue
            for i, v in enumerate(cells):
                yield sheet, int(m[1]), first + i, v


def plain(v):
    if isinstance(v, (datetime.datetime, datetime.date, datetime.time)):
        return "DATE"
    return "OBJECT" if hasattr(v, "ref") or hasattr(v, "text") else v


def equal(a, b):
    return a == b or (
        isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) <= 1e-9 * max(1, abs(a))
    )


def compare(r):
    steps = json.load(open(f"{RUNS}/{os.path.relpath(r['record'].replace('data/', DATA + '/', 1), RUNS)}"))[
        "trajectory"
    ]
    typed = [int(os.path.basename(p)[:3]) for p in glob.glob(f"{DATA}/{r['folder'][5:]}/in/actions/*.sh")]
    last = max(typed, default=-1)
    seen = {}
    for i, s in enumerate(steps):
        a = str(s.get("action") or "").strip()
        if a.startswith("view_xlsx") and f"spreadsheet_output/{r['run']}_output.xlsx" in a:
            for sheet, row, col, v in shown(str(s.get("observation"))):
                seen[sheet, row, col] = (v, i > last)
    out = {k: r[k] for k in ("category", "model", "run")} | {
        "final": [0, 0],
        "earlier": [0, 0],
        "different": [],
    }
    if not r["workbook"]:
        made = any(
            f"{r['run']}_output.xlsx" in str(s.get("observation"))
            and "No such file" not in str(s.get("observation"))
            for s in steps
        )
        return out | {"workbook": False, "record_mentions_file": made, "steps": len(steps)}
    book = openpyxl.load_workbook(r["workbook"].replace("data/", DATA + "/", 1))
    for (sheet, row, col), (v, final) in seen.items():
        now = plain(book[sheet].cell(row, col).value) if sheet in book.sheetnames else "no such sheet"
        good = equal(now, v)
        n = out["final" if final else "earlier"]
        n[0] += good
        n[1] += 1
        if final and not good:
            out["different"].append([f"{sheet}!{get_column_letter(col)}{row}", str(v)[:80], str(now)[:80]])
    return out | {"workbook": True}


if __name__ == "__main__":
    with ProcessPoolExecutor(6) as ex:
        rows = list(ex.map(compare, [r for r in load("runs") if not r["opened_answer"]]))
    save("rebuilt", rows)
    made = [r for r in rows if r["workbook"]]
    S = lambda k, i: sum(r[k][i] for r in made)
    print(
        f"{len(made)} of {len(rows)} workbooks rebuilt; the agents looked at their own workbook in {sum(r['final'][1] + r['earlier'][1] > 0 for r in made)} of them"
    )
    print(
        f"Cells last seen after the final command: {S('final', 0):,} of {S('final', 1):,} are the same in the rebuilt file, in {sum(r['final'][1] > 0 for r in made)} workbooks"
    )
    print(
        f"Cells last seen before later commands:   {S('earlier', 0):,} of {S('earlier', 1):,} are the same (the rest may have been edited later)"
    )
    for r in rows:
        if r["different"] or not r["workbook"]:
            print(
                "  ",
                r["category"],
                r["model"],
                r["run"],
                (
                    r["different"][:3]
                    if r["workbook"]
                    else f"no workbook; the record mentions one: {r['record_mentions_file']}"
                ),
            )
