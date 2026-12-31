"""These tests call the command itself, with small workbooks made on the spot."""
import json, pathlib, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import pytest
from changetests.check import CannotTest, grade
from test_small import ANSWER, CASES, TEMPLATE, save

FULL = {**TEMPLATE, **ANSWER}


def call(folder, blank=TEMPLATE, answer=FULL, agent=FULL, graded="Model!B6:B10", submission=None, more=()):
    files = [save(folder / f"{n}.xlsx", c) for n, c in (("input", blank), ("answer", answer), ("agent", agent))]
    args = ["--input", files[0], "--answer", files[1], "--submission", submission or files[2], "--graded", graded, *more]
    return subprocess.run(
        [sys.executable, "-m", "changetests.check", *args], cwd=pathlib.Path(__file__).parent.parent, capture_output=True, text=True
    )


@pytest.mark.parametrize("graded", ["Model!B9-B12", "Modell!B6:B10", "'Model!B6:B10"])
def test_a_wrong_range_is_explained(tmp_path, graded):
    r = call(tmp_path, graded=graded)
    assert r.returncode == 2 and "Traceback" not in r.stderr and "Nothing to test" not in r.stderr


@pytest.mark.parametrize("name", ["agent.xls", "agent.txt", "none.xlsx"])
def test_a_wrong_file_is_explained(tmp_path, name):
    if name == "agent.xls":
        pathlib.Path(save(tmp_path / "good.xlsx", FULL)).rename(tmp_path / name)
    elif name == "agent.txt":
        (tmp_path / name).write_text("hello")
    r = call(tmp_path, submission=str(tmp_path / name))
    assert r.returncode == 2 and name in r.stderr and "Traceback" not in r.stderr


def test_the_function_does_not_end_the_program_that_calls_it():
    with pytest.raises(CannotTest):
        grade("none.xlsx", "none.xlsx", "none.xlsx", "Model!B6")


GIVEN = {**TEMPLATE, "B8": "=B6-B7-B5", "B9": "=B8*(1-B4)"}
NO_FEE = {**TEMPLATE, "B6": "=B1*B2", "B7": "=B3*B2", "B8": "=B6-B7"}
SCORES = {
    # blank, answer, what the agent added, graded cells -> value check, cells right after every change, of
    "the answer": (TEMPLATE, FULL, ANSWER, "Model!B6:B10", True, 5, 5),
    "nothing": (TEMPLATE, FULL, {}, "Model!B6:B10", False, 0, 5),
    "two of five": (TEMPLATE, FULL, {"B6": "=B1*B2", "B7": "=B3*B2"}, "Model!B6:B10", False, 2, 5),
    "all typed": (TEMPLATE, FULL, CASES["all_typed"][0], "Model!B6:B10", True, 0, 5),
    # the typed numbers are not graded, but formulas of the template that read them are
    "typed elsewhere": (GIVEN, FULL, {"B6": 35000, "B7": 12600, "B10": ANSWER["B10"]}, "Model!B8:B10", True, 0, 3),
    # the template forgets the fee and the agent does not notice: 40 of 22,400 is inside 1%
    "overlooked": (NO_FEE, FULL, {"B9": ANSWER["B9"]}, "Model!B8:B9", True, 1, 1),
    "another label": ({**TEMPLATE, "A6": "Sales"}, {**FULL, "A6": "Sales"}, {**ANSWER, "A6": "Turnover"}, "Model!A6:B10", False, 5, 5),
}


@pytest.fixture(scope="module")
def scored(tmp_path_factory):
    def go(name):
        blank, answer, added, graded, *_ = SCORES[name]
        return call(tmp_path_factory.mktemp("score"), blank, answer, {**blank, **added}, graded, more=["--json"])

    with ThreadPoolExecutor(3) as ex:
        return dict(zip(SCORES, ex.map(go, SCORES)))


@pytest.mark.parametrize("name", SCORES)
def test_the_score_and_the_exit_code(scored, name):
    *_, value_check, right, of = SCORES[name]
    r = json.loads(scored[name].stdout)
    assert (r["value_check"], r["right"], r["of"], r["score"]) == (value_check, right, of, right / of)
    assert r["passed"] == (value_check and right == of) and scored[name].returncode == (0 if r["passed"] else 1)


def test_the_result_names_what_is_wrong_and_what_was_not_judged(scored):
    first, *_ = json.loads(scored["all typed"].stdout)["mistakes"]
    assert (first["cell"], first["verdict"], first["got"], first["agent"]) == ("Model!B6", "typed number", 35000, 35000)
    assert first["change"] == "Model!B2 set to 154" and first["expected"] == 38500 and first["answer"] == "=B1*B2"
    (note,) = json.loads(scored["overlooked"].stdout)["notes"]
    assert note.startswith("Model!B8: not judged. The agent left =B6-B7 as it was, the answer has =B6-B7-B5.")
    (note,) = json.loads(scored["another label"].stdout)["notes"]
    assert note == "Text or typed numbers that differ from the answer: 1. The first is Model!A6: expected 'Sales', got 'Turnover'."


def test_the_tool_says_what_it_put_back(tmp_path):
    out = call(tmp_path, agent={**FULL, "B3": 95}).stdout
    assert "5 cells: holds" in out and "Model!B3: the agent wrote 95 over this input. The test put 90 back first." in out


BLANK = {**TEMPLATE, "B6": "=B1*B2", "B7": "=-B3*B2", "B8": "=B6-B7-B5", "B9": "=B8+B7"}
FEE = {**TEMPLATE, "B6": "=B1*B2", "B7": "=B3*B2", "B8": "=B6-B7"}
RIGHT = {
    # the agent makes the cost positive, so the answer's B8 goes out again; the answer's B9 only fits together with it
    "one swap needs another": (BLANK, {"B8": "=B6+B7-B5", "B9": "=B8-B7", "B10": "=B9*(1-B4)"}, {"B7": "=B3*B2", "B10": "=B9*(1-B4)"}),
    # the template forgets the fee (40 of 22,400 is inside 1%), and the agent subtracts it one cell later
    "repaired one cell later": (FEE, {"B8": "=B6-B7-B5", "B9": "=B8*(1-B4)"}, {"B9": "=(B8-B5)*(1-B4)"}),
}


@pytest.mark.parametrize("name", RIGHT)
def test_a_right_cell_is_not_blamed_for_a_formula_the_tool_put_in(tmp_path, name):
    blank, answer, agent = RIGHT[name]
    out = call(tmp_path, blank, {**blank, **answer}, {**blank, **agent}, graded="Model!B8:B10").stdout
    assert "Score: 1.00" in out and "wrong" not in out
