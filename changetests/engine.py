"""Runs inside the container. Opens workbooks in LibreOffice, edits cells in memory and reads the results back.

A job is a JSON file with one of two shapes:
  {"file", "patch", "changes"}                     -> the workbook's cells at the start and after each change
  {"file", "changes", "faults", "graded", "trace"} -> for each planted fault, how many graded cells it disturbs under each change,
                                                      and for the changes numbered in "trace", every disturbed cell of the workbook
A change is a list of [sheet, cell, new number]. A patch or fault is a list of [sheet, cell, number or Excel formula].
"""

import json, re, subprocess, sys, time

import uno
from com.sun.star.beans import PropertyValue

from compare import moved_alike, same

CELL = re.compile(r"^([A-Z]+)(\d+)$")
ERROR_CELLS = 4  # com.sun.star.sheet.FormulaResult.ERROR
EXCEL_SYNTAX = 3  # com.sun.star.sheet.AddressConvention.XL_OOX


def col_number(s):
    n = 0
    for ch in s:
        n = n * 26 + ord(ch) - 64
    return n


def col_letters(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


NAMES = [""] + [col_letters(i) for i in range(1, 17000)]


class Office:
    def __init__(self, tag):
        self.proc = subprocess.Popen(
            [
                "soffice",
                "--headless",
                "--invisible",
                "--norestore",
                "--nologo",
                "--nodefault",
                f"-env:UserInstallation=file:///tmp/lo{tag}",
                f"--accept=pipe,name=p{tag};urp;",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        here = uno.getComponentContext()
        resolver = here.ServiceManager.createInstanceWithContext("com.sun.star.bridge.UnoUrlResolver", here)
        for _ in range(240):
            try:
                ctx = resolver.resolve(f"uno:pipe,name=p{tag};urp;StarOffice.ComponentContext")
                break
            except Exception:
                time.sleep(0.25)
        self.desktop = ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)

    def open(self, path):
        def prop(name, value):
            p = PropertyValue()
            p.Name, p.Value = name, value
            return p

        url = uno.systemPathToFileUrl(path)
        return Sheet(
            self.desktop.loadComponentFromURL(
                url,
                "_blank",
                0,
                (prop("Hidden", True), prop("MacroExecutionMode", 0), prop("UpdateDocMode", 0)),
            )
        )

    def close(self):
        try:
            self.desktop.terminate()
        except Exception:
            pass
        try:
            self.proc.wait(20)
        except Exception:
            self.proc.kill()


class Sheet:
    """One open workbook. After every edit the whole workbook is recalculated from scratch, so no result can be out of date."""

    def __init__(self, doc):
        self.doc, self.found = doc, {}
        self.sheets = {s.Name: s for s in doc.Sheets}
        self.parser = doc.createInstance("com.sun.star.sheet.FormulaParser")
        self.parser.CompileEnglish = True
        self.parser.FormulaConvention = EXCEL_SYNTAX
        doc.enableAutomaticCalculation(False)
        self.loops, self.restless = doc.IsIterationEnabled, False
        self.recalculate()

    def recalculate(self, rounds=8):
        """Formulas that feed each other in a loop are solved step by step (up to 100 steps each time, as in Excel).
        For those, go on until nothing moves any more. Some loops never come to rest: say so and stop trying.
        """
        self.doc.calculateAll()
        if not self.loops or self.restless:
            return
        last = self.read()
        for _ in range(rounds):
            self.doc.calculateAll()
            now = self.read()
            if all(same(v, last[s].get(k), 1e-7) for s in now for k, v in now[s].items()):
                return
            last = now
        self.restless = True

    def cell(self, sheet, a):
        if (sheet, a) not in self.found:
            m = CELL.match(a)
            self.found[sheet, a] = self.sheets[sheet].getCellByPosition(col_number(m[1]) - 1, int(m[2]) - 1)
        return self.found[sheet, a]

    def write(self, c, v):
        """Write a number, a text or an Excel formula into cell c. Returns what was there."""
        was = c.getValue() if c.Type.value == "VALUE" else c.getFormula()
        if isinstance(v, str) and v.startswith("="):
            c.setTokens(self.parser.parseFormula(v[1:], c.CellAddress))
        elif isinstance(v, str):
            c.setString(v)
        else:
            c.setValue(v)
        return was

    def all_at_once(self, edit, items):
        """Call edit(*item) for every item, then recalculate. Holding back updates meanwhile makes this many times faster."""
        self.doc.lockControllers()
        self.doc.addActionLock()
        try:
            out = [edit(*i) for i in items]
        finally:
            self.doc.removeActionLock()
            self.doc.unlockControllers()
        self.recalculate()
        return out

    def put(self, edits):
        cells = [(self.cell(s, a), v) for s, a, v in edits]
        return [(c, was) for (c, _), was in zip(cells, self.all_at_once(self.write, cells))]

    def undo(self, old):
        self.all_at_once(lambda c, v: c.setValue(v) if isinstance(v, float) else c.setFormula(v), old[::-1])

    def read(self, boxes=None):
        """{sheet: {"B4": value}} for the filled cells of the given boxes, or of the whole workbook."""
        out = {}
        for name, sheet in self.sheets.items():
            if boxes is None:
                cur = sheet.createCursor()
                cur.gotoEndOfUsedArea(False)
                box = (1, 1, cur.RangeAddress.EndColumn + 1, cur.RangeAddress.EndRow + 1)
            elif name in boxes:
                box = boxes[name]
            else:
                continue
            c1, r1, c2, r2 = box
            rng = sheet.getCellRangeByPosition(c1 - 1, r1 - 1, c2 - 1, r2 - 1)
            vals = {
                f"{NAMES[c]}{r}": v
                for r, row in enumerate(rng.getDataArray(), r1)
                for c, v in enumerate(row, c1)
                if v != "" and v is not None
            }
            for b in rng.queryFormulaCells(ERROR_CELLS).RangeAddresses:
                for r in range(b.StartRow + 1, b.EndRow + 2):
                    for c in range(b.StartColumn + 1, b.EndColumn + 2):
                        vals[f"{NAMES[c]}{r}"] = "#ERR"
            out[name] = vals
        return out


def differences(base, now):
    diff = {}
    for s, vals in now.items():
        b = base.get(s, {})
        d = {k: v for k, v in vals.items() if b.get(k) != v}
        d.update({k: None for k in b if k not in vals})
        if d:
            diff[s] = d
    return diff


def run_changes(book, job):
    before, formulas, patched = book.read(), [], 0
    for sheet, a, v in job.get("patch", []):
        try:
            c = book.cell(sheet, a)
            was = book.write(c, v)
        except Exception:
            continue  # e.g. one cell of an array formula
        patched += 1
        if isinstance(v, str) and v.startswith("="):
            formulas.append((sheet, a, c, was))
    if patched:
        book.recalculate()
    base = book.read() if patched else before
    # A formula that gives another number in this workbook goes out again: the agent solved the problem in another cell.
    undone = []
    while wrong := [f for f in formulas if not same(before[f[0]].get(f[1]), base[f[0]].get(f[1]))]:
        book.undo([f[2:] for f in wrong])
        formulas, undone, base = [f for f in formulas if f not in wrong], undone + wrong, book.read()
    shift = sum(not same(v, base[s].get(k)) for s in before for k, v in before[s].items())
    after = []
    for ch in job["changes"]:
        old = book.put([e for e in ch if e[0] in book.sheets])
        after.append(differences(base, book.read()))
        book.undo(old)
    end = book.read()
    drift = sum(not same(v, end[s].get(k)) for s in base for k, v in base[s].items())
    return {
        "base": base,
        "after": after,
        "patched": patched - len(undone),
        "undone": [f[:2] for f in undone],
        "patch_shift": shift,
        "drift": drift,
        "restless": book.restless,
    }


def run_faults(book, job):
    graded, boxes = [tuple(c) for c in job["graded"]], {}
    for s, a in graded:
        m = CELL.match(a)
        c, r = col_number(m[1]), int(m[2])
        b = boxes.get(s, (c, r, c, r))
        boxes[s] = (min(b[0], c), min(b[1], r), max(b[2], c), max(b[3], r))
    changes = [[(c := book.cell(s, a), new, c.getValue()) for s, a, new in ch] for ch in job["changes"]]

    def look(ch):
        if ch:
            book.all_at_once(lambda c, new, _: c.setValue(new), ch)
        v = book.read(boxes)
        if ch:
            book.all_at_once(lambda c, _, was: c.setValue(was), ch)
        return [v[s].get(a) for s, a in graded]

    def disturbed(ch, start, want):
        """Every cell of the workbook that moves differently than it should."""
        book.all_at_once(lambda c, new, _: c.setValue(new), ch)
        now = book.read()
        book.all_at_once(lambda c, _, was: c.setValue(was), ch)
        if want is None:
            return now
        return [
            [s, a]
            for s in now
            for a in now[s].keys() | want[s].keys()
            if not same(clean[s].get(a), start[s].get(a))
            or not moved_alike(clean[s].get(a), want[s].get(a), start[s].get(a), now[s].get(a))
        ]

    right, out, clean = [look(ch) for ch in [[]] + changes], [], book.read()
    traced = {i: disturbed(changes[i], clean, None) for i in job["trace"]}
    for fault in job["faults"]:
        try:
            old = book.put([fault])
        except Exception as e:
            out.append({"error": str(e)[:80]})
            continue
        start = look([])
        wrong = [sum(not same(x, y) for x, y in zip(right[0], start))]
        for want, ch in zip(right[1:], changes):
            wrong.append(
                sum(
                    not moved_alike(a0, a1, b0, b1) for a0, a1, b0, b1 in zip(right[0], want, start, look(ch))
                )
            )
        begin = book.read()
        out.append(
            {"wrong": wrong, "disturbed": [disturbed(changes[i], begin, traced[i]) for i in job["trace"]]}
        )
        book.undo(old)
    return {"faults": out, "drift": sum(not same(x, y) for x, y in zip(right[0], look([])))}


if __name__ == "__main__":
    tag, names = sys.argv[1], sys.argv[2:]
    office = Office(tag)
    for n in names:
        job, t = json.load(open(f"/jobs/{n}.json")), time.time()
        try:
            book = office.open(job["file"])
            res = run_faults(book, job) if "faults" in job else run_changes(book, job)
            book.doc.close(True)
        except Exception as e:
            res = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
            office.close()
            office = Office(tag + "x")
        res["seconds"] = round(time.time() - t, 2)
        json.dump(res, open(f"/results/{n}.json", "w"))
    office.close()
