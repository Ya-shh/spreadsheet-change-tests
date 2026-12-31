"""The map of a workbook: which cell feeds which, read from the formulas alone.

`Workbook.reads` and its three patterns are adapted from _references in evaluation/root_failures.py of SpreadsheetBench 2's grader,
https://github.com/RUCKBReasoning/SpreadsheetBench-2 (MIT licence, according to the paper, arXiv 2606.29955).
"""

import re
from collections import defaultdict

import networkx as nx
import openpyxl
from openpyxl.formula import Tokenizer
from openpyxl.utils import column_index_from_string as col_number
from openpyxl.utils import get_column_letter as col_letters
from openpyxl.utils import range_boundaries

BOX = re.compile(r"^\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?$")
COLUMNS = re.compile(r"^\$?([A-Z]{1,3}):\$?([A-Z]{1,3})$")
ROWS = re.compile(r"^\$?(\d+):\$?(\d+)$")
MOVING = re.compile(
    r"\b(OFFSET|INDIRECT)\(", re.I
)  # these pick their target while calculating, so the map cannot see it
WHAT_IF = re.compile(r"^=\s*(TABLE|MULTIPLE\.OPERATIONS)\(", re.I)
LARGEST = 20_000_000  # cells in the used part of one sheet; a single note in the last cell of a sheet makes 17 billion


class CannotTest(Exception):
    """A file or a range of cells cannot be used. The message says why."""


def cells_in(ref):
    c1, r1, c2, r2 = range_boundaries(ref)
    (c1, c2), (r1, r2) = sorted((c1, c2)), sorted((r1, r2))
    return [f"{col_letters(c)}{r}" for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]


def graded_cells(ranges, sheets):
    """[(sheet, "B4"), ...] for a text such as 'Sheet 1'!B2:F9,'Other'!C3."""
    parts, cur, quoted = [], "", False
    for ch in ranges + ",":
        quoted ^= ch == "'"
        if ch == "," and not quoted:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        raise CannotTest(f"{ranges}: a quotation mark is missing")
    known, found = {s.strip().lower(): s for s in sheets}, []
    for part in filter(None, parts):
        sheet, _, ref = part.rpartition("!")
        sheet = known.get(sheet.strip().strip("'").replace("''", "'").strip().lower()) if sheet else sheets[0]
        if not sheet:
            raise CannotTest(f"{part}: the answer workbook has no such sheet, only {', '.join(sheets)}")
        try:
            found += [(sheet, a) for a in cells_in(ref.replace("$", "").strip())]
        except (TypeError, ValueError):
            raise CannotTest(f"{part}: write the cells as in 'Model!B9:B12'")
    return found


class Workbook:
    """Formulas, typed numbers and links of one workbook. Cells are named (sheet, "B4")."""

    def __init__(self, path):
        try:
            book = openpyxl.load_workbook(path)
        except Exception as e:
            raise CannotTest(f"{path}: cannot be read as an .xlsx workbook ({e})")
        self.sheets = book.sheetnames
        self.formula, self.typed, self.format, self.array, self.what_if, self.moving = (
            {},
            {},
            {},
            set(),
            set(),
            set(),
        )
        self._sheet = {s.lower(): s for s in book.sheetnames}
        self._names = {n.lower(): d.attr_text for n, d in book.defined_names.items()}
        self._size = {ws.title: (ws.max_column, ws.max_row) for ws in book.worksheets}
        self._boxes = {}
        for sheet, (columns, rows) in self._size.items():
            if columns * rows > LARGEST:
                raise CannotTest(f"{path}: sheet {sheet} reaches down to row {rows} and across to column {columns}, too large to test")
        for ws in book.worksheets:
            for row in ws.iter_rows():
                for c in row:
                    if c.value is not None:
                        self._add(ws.title, c)
        for k in self.array:
            self.typed.pop(k, None)  # the file stores results inside an array formula as if they were typed
        for k in self.what_if:
            self.formula.pop(k, None)
            self.typed.pop(k, None)

    def _add(self, sheet, c):
        v, k = c.value, (sheet, c.coordinate)
        if type(v).__name__ == "DataTableFormula":
            self.what_if |= {(sheet, a) for a in cells_in(v.ref)}
        elif hasattr(v, "ref") or c.data_type == "f":
            text = str(getattr(v, "text", v))
            text = text if text.startswith("=") else "=" + text
            if WHAT_IF.match(text):
                self.what_if.add(k)
                return
            for a in cells_in(v.ref) if hasattr(v, "ref") else [c.coordinate]:
                self.formula.setdefault((sheet, a), text)
                if hasattr(v, "ref"):
                    self.array.add((sheet, a))
            if MOVING.search(text):
                self.moving.add(k)
        else:
            self.typed[k] = v
            self.format[k] = c.number_format

    def content(self, k):
        """What was typed into the cell: a formula, a value, or None."""
        return self.formula.get(k, self.typed.get(k))

    def reads(self, k, text=None, seen=()):
        """Every range (sheet, first column, first row, last column, last row) the formula in cell k reads."""
        try:
            tokens = Tokenizer(text or self.formula[k]).items
        except Exception:
            return
        for t in tokens:
            if t.type != "OPERAND" or t.subtype != "RANGE":
                continue
            sheet, ref = k[0], t.value
            if "!" in ref:
                name, ref = ref.rsplit("!", 1)
                sheet = self._sheet.get(name.strip("'").replace("''", "'").lower())
                if sheet is None:
                    continue
            ref, (last_col, last_row) = ref.upper(), self._size[sheet]
            if m := BOX.match(ref):
                c1, r1 = col_number(m[1]), int(m[2])
                c2, r2 = (col_number(m[3]), int(m[4])) if m[3] else (c1, r1)
                yield sheet, min(c1, c2), min(r1, r2), max(c1, c2), min(max(r1, r2), max(last_row, r1, 1))
            elif m := COLUMNS.match(ref):
                yield sheet, col_number(m[1]), 1, min(col_number(m[2]), last_col), last_row
            elif m := ROWS.match(ref):
                yield sheet, 1, int(m[1]), last_col, min(int(m[2]), last_row)
            elif ref.lower() in self._names and ref.lower() not in seen:
                yield from self.reads(k, "=" + self._names[ref.lower()], seen + (ref.lower(),))

    def filled(self, box):
        if box not in self._boxes:
            s, c1, r1, c2, r2 = box
            self._boxes[box] = tuple(
                k
                for r in range(r1, r2 + 1)
                for c in range(c1, c2 + 1)
                if (k := (s, f"{col_letters(c)}{r}")) in self.formula or k in self.typed
            )
        return self._boxes[box]

    def fed_by(self, k):
        """The filled cells that the formula in k reads directly."""
        return {p for box in set(self.reads(k)) for p in self.filled(box)} if k in self.formula else set()

    def graph(self):
        g = nx.DiGraph()
        g.add_nodes_from(self.formula)
        for k in self.formula:
            g.add_edges_from((p, k) for p in self.fed_by(k))
        return g


def reach(graph, inputs, targets):
    """{input: the targets it can move}. Cells that feed each other in a loop are treated as one block."""
    bit = {k: 1 << i for i, k in enumerate(inputs)}
    blocks, got = nx.condensation(graph), {}
    for b in nx.topological_sort(blocks):
        got[b] = 0
        for p in blocks.predecessors(b):
            got[b] |= got[p]
        for k in blocks.nodes[b]["members"]:
            got[b] |= bit.get(k, 0)
    block_of, out = blocks.graph["mapping"], defaultdict(set)
    for t in targets:
        bits = got[block_of[t]] if t in block_of else 0
        while bits:
            low = bits & -bits
            out[inputs[low.bit_length() - 1]].add(t)
            bits ^= low
    return dict(out)
