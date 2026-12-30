"""These tests call the command itself, with small workbooks made on the spot."""
import pathlib, subprocess, sys
import pytest
from test_small import ANSWER, TEMPLATE, save

FULL = {**TEMPLATE, **ANSWER}


def call(folder, blank=TEMPLATE, answer=FULL, agent=FULL, graded="Model!B6:B10", submission=None):
    files = [save(folder / f"{n}.xlsx", c) for n, c in (("input", blank), ("answer", answer), ("agent", agent))]
    args = ["--input", files[0], "--answer", files[1], "--submission", submission or files[2], "--graded", graded]
    return subprocess.run(
        [sys.executable, "-m", "changetests.check", *args], cwd=pathlib.Path(__file__).parent.parent, capture_output=True, text=True
    )


@pytest.mark.parametrize("graded", ["Model!B9-B12", "Modell!B6:B10", "'Model!B6:B10"])
def test_a_wrong_range_is_explained(tmp_path, graded):
    r = call(tmp_path, graded=graded)
    assert r.returncode and "Traceback" not in r.stderr and "Nothing to test" not in r.stderr


@pytest.mark.parametrize("name", ["agent.xls", "agent.txt", "none.xlsx"])
def test_a_wrong_file_is_explained(tmp_path, name):
    if name == "agent.xls":
        pathlib.Path(save(tmp_path / "good.xlsx", FULL)).rename(tmp_path / name)
    elif name == "agent.txt":
        (tmp_path / name).write_text("hello")
    r = call(tmp_path, submission=str(tmp_path / name))
    assert r.returncode and name in r.stderr and "Traceback" not in r.stderr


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
    assert "1 cells: holds" in out and "wrong" not in out
