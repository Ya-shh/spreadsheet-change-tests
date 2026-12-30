"""Small made-up workbooks where the right verdict is known in advance. Needs Docker."""

import pathlib, re, shlex, subprocess, sys
import openpyxl, pytest
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.formula import ArrayFormula
from changetests import driver
from changetests.cellmap import Workbook, reach
from changetests.check import Task, judge, passes_value_check, patch, spelling
from changetests.choose import change, usable
from changetests.compare import moved_alike, same

TEMPLATE = {
    "A1": "Price",
    "B1": 250,
    "A2": "Units",
    "B2": 140,
    "A3": "Cost each",
    "B3": 90,
    "A4": "Tax",
    "B4": 0.25,
    "A5": "Fee",
    "B5": 40,
}
ANSWER = {"B6": "=B1*B2", "B7": "=B3*B2", "B8": "=B6-B7-B5", "B9": "=B8*(1-B4)", "B10": "=SUM(B6:B8)"}
CASES = {  # what the agent wrote -> cells to blame, and why
    "same": (ANSWER, {}),
    "other_words": ({**ANSWER, "B8": "=B2*(B1-B3)-B5", "B9": "=B8-B8*B4", "B10": "=B6+B7+B8"}, {}),
    "rounded": ({**ANSWER, "B9": "=ROUND(B8*(1-B4),0)", "B7": "=ROUND(B3*B2,-1)"}, {}),
    "all_typed": (
        {"B6": 35000, "B7": 12600, "B8": 22360, "B9": 16770, "B10": 69960},
        dict.fromkeys(["B6", "B7", "B8", "B9", "B10"], "typed number"),
    ),
    "one_typed": ({**ANSWER, "B6": 35000}, {"B6": "typed number"}),
    "part_typed": ({**ANSWER, "B9": "=B8*(1-0.25)"}, {"B9": "wrong formula"}),
    "lost_fee": (
        {**ANSWER, "B8": "=B6-B7"},
        {"B8": "wrong formula"},
    ),  # 40 of 22,400 is inside the 1% tolerance
}


def save(path, cells):
    book = openpyxl.Workbook()
    ws = book.active
    ws.title = "Model"
    for a, v in cells.items():
        ws[a] = v
    book.save(path)
    return str(path)


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    d = tmp_path_factory.mktemp("books")
    d.chmod(0o755)
    blank, answer = save(d / "input.xlsx", TEMPLATE), save(d / "answer.xlsx", {**TEMPLATE, **ANSWER})
    task = Task(blank, answer, "'Model'!A1:B10")
    files = {n: save(d / f"{n}.xlsx", {**TEMPLATE, **c}) for n, (c, _) in CASES.items()}
    jobs = {
        "input": {"file": blank, "changes": []},
        "answer": {"file": answer, "changes": task.changes},
        **{n: {"file": f, "changes": task.changes} for n, f in files.items()},
    }
    return task, files, driver.run(jobs, str(d / "work"), workers=3)


def test_the_map_finds_every_link(results):
    task, *_ = results
    k = lambda a: ("Model", a)
    assert task.reaches[k("B4")] == {k("B9")} and task.reaches[k("B2")] == {k(a) for a in ANSWER}
    assert task.answer.fed_by(k("B10")) == {k("B6"), k("B7"), k("B8")}


@pytest.mark.parametrize("name", CASES)
def test_verdicts(results, name):
    task, files, res = results
    sub = Workbook(files[name])
    assert "error" not in res[name] and res[name]["drift"] == 0
    assert patch(task, sub, *(res[n]["base"] for n in ("input", "answer", name))) == []
    cells = judge(task, sub, res["answer"], res[name], set())
    assert passes_value_check(
        task, res["answer"], res[name]
    )  # the value check gives every one of these full marks
    assert {
        k[1]: c["verdict"] for k, c in cells.items() if c["verdict"] in ("typed number", "wrong formula")
    } == CASES[name][1]


def test_compare_and_choose():
    assert (
        same(100, 100.9) and not same(100, 102) and same(None, 0) and same("N/A", "#ERR") and not same("a", 1)
    )
    assert (
        not usable(2024)
        and not usable(3)
        and not usable(0)
        and not usable(45000, "dd/mm/yyyy")
        and usable(0.25)
        and usable(140)
    )
    assert (
        moved_alike(22360, 22356, 22400, 22396)
        and not moved_alike(22360, 22356, 22400, 22400)
        and moved_alike(405.0646, 408.2, 405.06, 408.2)
    )
    assert change(250, 1.1) == 275 and change(21, 1.001) == 22


def test_saving_a_file_again_is_not_the_agents_work():
    for before, after in (
        ("=SUM(D8:D8)/C7", "=SUM(D8)/C7"),
        ("#N/A", "=#N/A"),
        ("=(B1-B2)/#REF!", "=(b1-b2)/#ref!"),
        ("=A1 + $B$2:$B$2", "=A1+$B$2"),
        (0.07880113406237343, 0.0788011340623734),
    ):
        assert spelling(before) == spelling(after)
    for before, after in (("=B1-B2", "=B1+B2"), ("=D8:D88", "=D8"), ("=B1", 250), (None, 0)):
        assert spelling(before) != spelling(after)


def grade(folder, blank, answer, agent):
    """The whole test for one agent's workbook, as in changetests/check.py: {cell: (verdict, is it a first wrong cell)}."""
    folder.chmod(0o755)
    files = {
        n: save(folder / f"{n}.xlsx", c) for n, c in (("input", blank), ("answer", answer), ("agent", agent))
    }
    task, sub = Task(files["input"], files["answer"], "'Model'!B1:B10"), Workbook(files["agent"])
    start = driver.run({n: {"file": f, "changes": task.changes} for n, f in files.items()}, str(folder / "start"))
    edits = patch(task, sub, *(start[n]["base"] for n in ("input", "answer", "agent")))
    job = {"file": files["agent"], "changes": task.changes, "patch": edits}
    result = driver.run({"agent": job}, str(folder / "work"))["agent"]
    cells = judge(task, sub, start["answer"], result, {tuple(e[:2]) for e in edits})
    return {k[1]: (c["verdict"], c.get("first", False)) for k, c in cells.items()}


def test_the_first_wrong_cell_is_named_even_if_it_is_wrong_from_the_start(tmp_path):
    got = grade(tmp_path, TEMPLATE, {**TEMPLATE, **ANSWER}, {**TEMPLATE, **ANSWER, "B8": "=B6+B7-B5"})
    assert {a for a, (_, first) in got.items() if first} == {"B8"}
    assert {a for a, (verdict, _) in got.items() if verdict == "wrong at the start"} == {"B8", "B9", "B10"}


@pytest.mark.parametrize("results, verdict", [(CASES["all_typed"][0], "typed number"), (ANSWER, "holds")])
def test_an_agent_cannot_escape_by_writing_over_the_inputs(tmp_path, results, verdict):
    """The inputs become a formula, a formula that seems to read something, another number, a link to a copy and an array."""
    hidden = {"B1": "=250", "B2": "=140+0*B4", "B3": 95, "B4": "=D4", "D4": 0.25, "B5": ArrayFormula("B5", "=40")}
    got = grade(tmp_path, TEMPLATE, {**TEMPLATE, **ANSWER}, {**TEMPLATE, **hidden, **results})
    assert {a: v for a, (v, _) in got.items()} == dict.fromkeys(ANSWER, verdict)


def test_typed_numbers_behind_a_link_do_not_pass(tmp_path):
    typed = {"D6": 35000, "D7": 12600, "D8": 22360, "D9": 16770, "D10": 69960}
    links = {a: f"=D{a[1:]}" for a in ANSWER}  # each one is a formula without a typed number
    got = grade(tmp_path, TEMPLATE, {**TEMPLATE, **ANSWER}, {**TEMPLATE, **typed, **links})
    assert {verdict for verdict, _ in got.values()} == {"inherited"}


def test_a_mistake_repaired_in_another_cell_stays_repaired(tmp_path):
    """The template subtracts a cost that is negative already. The answer adds it, this agent makes the cost positive."""
    blank = {**TEMPLATE, "B7": "=-B3*B2", "B8": "=B6-B7-B5"}
    answer = {**ANSWER, "B7": "=-B3*B2", "B8": "=B6+B7-B5"}
    agent = {**blank, "B6": "=B1*B2", "B7": "=B3*B2", "B9": "=B8*(1-B4)"}
    got = grade(tmp_path, blank, {**blank, **answer}, agent)
    assert got == {"B6": ("holds", False), "B7": ("wrong at the start", True), "B9": ("holds", False)}


def test_a_cell_left_blank_is_not_held_against_the_formula_that_reads_it(tmp_path):
    blank = {**{k: v for k, v in TEMPLATE.items() if k != "B5"}, "C1": 40}
    answer = {**blank, "B5": "=C1", **ANSWER}
    assert grade(tmp_path, blank, answer, {**blank, **ANSWER})["B8"] == ("inherited", False)


def test_the_template_and_typed_numbers_in_the_answer_are_not_held_against_the_agent(tmp_path):
    """The template holds a typed rate (B3) and a formula (B6) that a save in LibreOffice writes differently.
    The answer holds a typed fee (B5) where this agent used a formula."""
    blank = {"B1": 1234.5, "B2": 97.28, "B3": 97.28 / 1234.5, "B4": 5000, "B6": "=SUM(B4:B4)/2"}
    profit = {"B7": "=B4*B3-B5"}
    saved = {"B3": float(f"{97.28 / 1234.5:.15g}"), "B6": "=SUM(B4)/2"}
    answer = {**blank, "B3": "=B2/B1", "B5": 40, **profit}
    assert grade(tmp_path, blank, answer, {**blank, **saved, "B5": "=B4*0.008", **profit}) == {"B7": ("holds", False)}


def test_links_through_other_sheets_names_and_whole_columns(tmp_path):
    book = openpyxl.Workbook()
    book.active.title = "S"
    data = book.create_sheet("Data 1")
    data["A1"], data["A2"] = 5, 6
    book.defined_names["Rate"] = DefinedName("Rate", attr_text="'Data 1'!$A$2")
    for a, v in {"B1": "='Data 1'!A1", "B2": "=B1*Rate", "B3": "=SUM('Data 1'!A:A)"}.items():
        book["S"][a] = v
    book.save(tmp_path / "links.xlsx")
    b = Workbook(str(tmp_path / "links.xlsx"))
    first, second = ("Data 1", "A1"), ("Data 1", "A2")
    assert [b.fed_by(("S", a)) for a in ("B1", "B2", "B3")] == [{first}, {("S", "B1"), second}, {first, second}]


def test_a_loop_is_solved_and_leaves_no_trace(tmp_path):
    """Interest on the average balance feeds the closing balance, which feeds the interest.
    At a rate of 1.8 that takes more than the 100 steps of one calculation, so the engine has to go on by itself.
    """
    tmp_path.chmod(0o755)
    book = openpyxl.Workbook()
    ws = book.active
    ws.title = "Loan"
    book.calculation.iterate = True
    for a, v in {"A1": 1000, "A2": 0.1, "A3": "=A2*(A1+A4)/2", "A4": "=A1+A3"}.items():
        ws[a] = v
    book.save(tmp_path / "loop.xlsx")
    solved = lambda rate: 1000 * (1 + rate / 2) / (1 - rate / 2)
    r = driver.run(
        {
            "loop": {
                "file": str(tmp_path / "loop.xlsx"),
                "changes": [[["Loan", "A2", 1.8]], [["Loan", "A2", 0.11]]],
            }
        },
        str(tmp_path / "work"),
    )["loop"]
    assert r["drift"] == 0 and r["base"]["Loan"]["A4"] == pytest.approx(solved(0.1), rel=1e-6)
    assert [c["Loan"]["A4"] for c in r["after"]] == pytest.approx([solved(1.8), solved(0.11)], rel=1e-6)


def test_results_inside_an_array_formula_are_not_inputs(tmp_path):
    book = openpyxl.Workbook()
    ws = book.active
    ws.title = "S"
    for a, v in {"A1": 50, "A2": 60, "B1": ArrayFormula("B1:B2", "=A1:A2*2"), "B2": 120}.items():
        ws[a] = v
    book.save(tmp_path / "array.xlsx")
    b = Workbook(str(tmp_path / "array.xlsx"))
    assert set(b.typed) == {("S", "A1"), ("S", "A2")} and ("S", "B2") in b.formula


def test_the_tool_prints_what_the_readme_shows():
    folder = pathlib.Path(__file__).parent.parent
    command, shown = re.search(r"\$ python -m (.*?)\n\n(.*?)```", (folder / "README.md").read_text(), re.S).groups()
    call = [sys.executable, "-m", *shlex.split(command.replace("\\\n", " "))]
    assert subprocess.run(call, cwd=folder, capture_output=True, text=True).stdout == shown
