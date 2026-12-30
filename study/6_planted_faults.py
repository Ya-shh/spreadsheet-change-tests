"""Plant one known fault at a time in correct workbooks. Which checks notice it, and how many changes does that take?

Faults follow the classic idea of mutation testing for spreadsheets (Abraham and Erwig, 2009): small edits people really make.
"""

import collections, json, random, shutil
from concurrent.futures import ProcessPoolExecutor
import networkx as nx
from openpyxl.formula import Tokenizer
from common import CORRECTED, DATA, formula_check, load, save, tasks
from changetests import driver
from changetests.cellmap import BOX, Workbook, col_letters, col_number, graded_cells, reach
from changetests.choose import all_inputs, one_input, pick_by_chance, pick_by_map, usable

WORK, PER_KIND, LARGEST = f"{DATA}/work/faults", 3, 5000
KINDS = (
    "typed number",
    "number inside a formula",
    "wrong neighbour",
    "range one short",
    "plus and minus swapped",
)


def faults(book, base, k, rnd, below):
    """{kind: new content} for the formula in cell k."""
    at = lambda s, a: base.get(s, {}).get(a)
    number = lambda v: isinstance(v, (int, float))
    out = {}
    if not number(at(*k)) or at(*k) == 0:
        return out
    out[KINDS[0]] = at(*k)
    items = Tokenizer(book.formula[k]).items
    refs = [
        (i, t.value.rpartition("!"))
        for i, t in enumerate(items)
        if t.type == "OPERAND" and t.subtype == "RANGE" and BOX.match(t.value.rpartition("!")[2].upper())
    ]

    def swap(i, new):
        return "=" + "".join(new if j == i else t.value for j, t in enumerate(items))

    single = [(i, s, b, a) for i, (s, b, a) in refs if ":" not in a]
    rnd.shuffle(single)
    for i, s, b, a in single:
        m = BOX.match(a.upper())
        sheet = s.strip("'").replace("''", "'") or k[0]
        c, r = col_number(m[1]), int(m[2])
        now = at(sheet, f"{m[1]}{r}")
        if number(now) and now != 0 and len(refs) > 1:
            out.setdefault(KINDS[1], swap(i, f"({now!r})"))
        for dc, dr in rnd.sample([(1, 0), (-1, 0), (0, 1), (0, -1)], 4):
            if c + dc < 1 or r + dr < 1:
                continue
            near = (sheet, f"{col_letters(c + dc)}{r + dr}")
            if number(at(*near)) and near != k and near not in below:
                out.setdefault(
                    KINDS[2],
                    swap(
                        i,
                        f"{s}{b}{'$' if a.startswith('$') else ''}{col_letters(c + dc)}{'$' if '$' in a[1:] else ''}{r + dr}",
                    ),
                )
    for i, (s, b, a) in refs:
        if ":" in a:
            m = BOX.match(a.upper())
            c1, r1, c2, r2 = col_number(m[1]), int(m[2]), col_number(m[3]), int(m[4])
            if r2 - r1 >= 2:
                out.setdefault(KINDS[3], swap(i, f"{s}{b}{m[1]}{r1}:{m[3]}{r2 - 1}"))
            elif c2 - c1 >= 2:
                out.setdefault(KINDS[3], swap(i, f"{s}{b}{m[1]}{r1}:{col_letters(c2 - 1)}{r2}"))
    signs = [i for i, t in enumerate(items) if t.type == "OPERATOR-INFIX" and t.value in "+-"]
    if signs:
        i = rnd.choice(signs)
        out[KINDS[4]] = swap(i, "-" if items[i].value == "+" else "+")
    return out


def plan(args):
    name, path, ranges = args
    book = Workbook(path)
    g = book.graph()
    if len(book.formula) > LARGEST:
        return name, "more than 5,000 formulas"
    if book.what_if:
        return name, "has a what-if table"
    if not nx.is_directed_acyclic_graph(g):
        return name, "has formulas that feed each other"
    graded = [k for r in ranges for k in graded_cells(r, book.sheets)]
    graded = sorted({k for k in graded if k in book.formula and k not in book.array})
    everything = [k for k, v in book.typed.items() if usable(v, book.format[k])]
    reaches = reach(g, everything, graded)
    fed = set().union(*reaches.values()) if reaches else set()
    if len(fed) < 5:
        return name, "fewer than 5 graded formulas fed by an input"
    changes = {
        "map": [one_input(k, book.typed) for k in pick_by_map(reaches, 10)],
        "chance": [one_input(k, book.typed) for k in pick_by_chance(everything, 10, 1)],
        "all": [all_inputs(reaches, book.typed, seed) for seed in (1, 2, 3)],
        "extra": [all_inputs(reaches, book.typed, seed) for seed in (101, 102)],
    }
    rnd = random.Random(name)
    base = json.load(open(f"{DATA}/work/tools/results/{name}.json"))["base"]
    pool, got = sorted(fed), collections.defaultdict(list)
    rnd.shuffle(pool)
    for k in pool:
        if all(len(got[x]) >= PER_KIND for x in KINDS):
            break
        for kind, new in faults(book, base, k, rnd, nx.descendants(g, k)).items():
            if len(got[kind]) < PER_KIND:
                got[kind].append([*k, new])
    order = list(changes)
    flat = [(kind, f) for kind in KINDS for f in got[kind]]
    sizes = {o: len(changes[o]) for o in order}
    first = sizes["map"] + sizes["chance"]
    return name, {
        "job": {
            "file": path,
            "graded": graded,
            "changes": [c for o in order for c in changes[o]],
            "faults": [f for _, f in flat],
            "trace": [first, first + 1, first + 2],
        },
        "kinds": [k for k, _ in flat],
        "sizes": sizes,
        "answers": [book.formula[tuple(f[:2])] for _, f in flat],
        "reads": {k: book.fed_by(k) for k in book.formula},
    }


def named(disturbed, reads):
    """The cells the tool would blame: wrong themselves, while everything they read is right (the same rule as in changetests/check.py)."""
    out = set()
    for cells in disturbed:
        wrong = {tuple(c) for c in cells}
        out |= {c for c in wrong if c in reads and not reads[c] & wrong}
    return out


def noticed(wrong, sizes):
    """{check: does it notice?} for one fault. wrong[0] is the start, then the changes in the planned order."""
    start, at = {}, 1
    for o, n in sizes.items():
        start[o] = wrong[at : at + n]
        at += n
    value = bool(wrong[0])
    hit = lambda o, n: value or any(start[o][:n])
    return {
        "value check": value,
        **{f"{o} {n}": hit(o, n) for o in ("map", "chance") for n in (1, 3, 5, 10)},
        "all 1": hit("all", 1),
        "all 3": hit("all", 3),
        "visible": any(wrong),
    }


if __name__ == "__main__":
    ranges = collections.defaultdict(set)
    names = {}
    for (c, i), t in tasks(CORRECTED).items():
        p = f"{CORRECTED}/{c}/{t['golden_response_path']}"
        names.setdefault(p, f"{c}-{i}")
        ranges[p].add(t["answer_position"])
    trusted = {
        r["workbook"]
        for r in load("tools")["rows"]
        if r["excel_same"] == r["formulas"] and not r["drift"] and not r["restless"]
    }
    with ProcessPoolExecutor(6) as ex:
        plans = dict(ex.map(plan, [(n, p, sorted(ranges[p])) for p, n in names.items() if n in trusted]))
    skipped = collections.Counter(p for p in plans.values() if isinstance(p, str))
    plans = {n: p for n, p in plans.items() if not isinstance(p, str)}
    print(
        len(plans),
        "workbooks,",
        sum(len(p["kinds"]) for p in plans.values()),
        "faults; left out:",
        dict(skipped),
        "| engine differs from Excel or drifts:",
        len(load("tools")["rows"]) - len(trusted),
    )
    jobs = {
        f"{n}@{i}": {**p["job"], "faults": p["job"]["faults"][i : i + 5]}
        for n, p in plans.items()
        for i in range(0, len(p["kinds"]), 5)
    }  # small jobs share the work out evenly
    shutil.rmtree(WORK, ignore_errors=True)
    res = driver.run(jobs, WORK)
    print("errors:", {n: r["error"] for n, r in res.items() if "error" in r})
    rows = []
    for n, p in plans.items():
        for j, (kind, f, was) in enumerate(zip(p["kinds"], p["job"]["faults"], p["answers"])):
            r = res[f"{n}@{j // 5 * 5}"]["faults"][j % 5]
            if "wrong" not in r:
                continue
            blamed, k = named(r["disturbed"], p["reads"]), tuple(f[:2])
            rows.append(
                {
                    "workbook": n,
                    "kind": kind,
                    "cell": f"{f[0]}!{f[1]}",
                    "was": was,
                    "now": f[2],
                    **noticed(r["wrong"], p["sizes"]),
                    "formula check": bool(r["wrong"][0]) or formula_check(was, f[2]),
                    "named": (
                        "nothing"
                        if not blamed
                        else (
                            "exactly the planted cell"
                            if blamed == {k}
                            else "the planted cell and others" if k in blamed else "only other cells"
                        )
                    ),
                    "also_named": sorted(f"{s}!{a}" for s, a in blamed - {k})[:5],
                }
            )
    save("faults", {"rows": rows, "workbooks": len(plans), "left_out": skipped})
    seen = [r for r in rows if r["visible"]]
    print(
        len(rows), "faults planted;", len(rows) - len(seen), "never changed any graded cell and are set aside"
    )
    cols = ["value check", "formula check", *[f"{o} {n}" for o in ("map", "chance") for n in (1, 3, 5, 10)], "all 1", "all 3"]
    print("".ljust(26), "n".rjust(5), *[c.rjust(14) for c in cols])
    for kind in KINDS + ("all",):
        rs = [r for r in seen if kind in (r["kind"], "all")]
        print(
            kind.ljust(26),
            str(len(rs)).rjust(5),
            *[f"{100 * sum(r[c] for r in rs) / max(1, len(rs)):.0f}%".rjust(14) for c in cols],
        )
    print("Which cell does it name as the first wrong one, after changing all inputs three times?")
    for kind in KINDS + ("all",):
        print(
            "  ",
            kind.ljust(26),
            dict(collections.Counter(r["named"] for r in seen if kind in (r["kind"], "all"))),
        )
