"""When do two cells count as the same? The value check of SpreadsheetBench 2's grader, in a shorter form.

`same` is adapted from compare_cell_value in evaluation/evaluation.py, https://github.com/RUCKBReasoning/SpreadsheetBench-2
(MIT licence, according to the paper, arXiv 2606.29955). `moved_alike` is new.

Numbers may differ by 1%. A blank equals zero. Spacing in text is ignored. Error values and "N/A" count as equal.
"""

import re

TINY = 1e-6
NO_VALUE = {"#ERR", "#DIV/0!", "#N/A", "N/A", "NA", "N.A.", "N/M", "NM", "N.M.", "-", "--", "—", "–"}


def _number(v):
    if isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def same(a, b, tolerance=0.01):
    a, b = (None if isinstance(v, str) and not v.strip() else v for v in (a, b))
    if a is None and b is None:
        return True
    if (
        isinstance(a, str)
        and isinstance(b, str)
        and a.strip().upper() in NO_VALUE
        and b.strip().upper() in NO_VALUE
    ):
        return True
    x, y = (0.0 if v is None else _number(v) for v in (a, b))
    if x is not None and y is not None:
        if x == y or (abs(x) < TINY and abs(y) < TINY):
            return True
        if x == 0 or y == 0:
            return abs(x - y) <= TINY
        return abs(x - y) / max(abs(x), abs(y)) <= tolerance
    if isinstance(a, str) and isinstance(b, str):
        return re.sub(r"\s+", " ", a).strip() == re.sub(r"\s+", " ", b).strip()
    return False


def moved_alike(a0, a1, b0, b1, tolerance=0.05, visible=1e-4):
    """Did two cells move by the same amount, from a0 to a1 and from b0 to b1?

    Comparing the movement, not the value, matters: a forgotten fee of 40 in a profit of 22,000 stays inside a 1% tolerance for ever,
    but the profit does not move when the fee does. The movements may differ by 5%, plus 0.01% of the value so that rounding is not punished in large numbers.
    """
    values = [0.0 if v is None or v == "" else _number(v) for v in (a0, a1, b0, b1)]
    if None in values:
        return same(a1, b1)
    x0, x1, y0, y1 = values
    dx, dy = x1 - x0, y1 - y0
    return abs(dx - dy) <= tolerance * max(abs(dx), abs(dy)) + visible * max(map(abs, values)) + TINY
