"""Paths and small helpers shared by the study scripts. Run them from the project folder, in order."""

import json, os, sys

from openpyxl.formula import Tokenizer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from changetests.choose import usable

DATA, RESULTS = f"{ROOT}/data", f"{ROOT}/results"
TASKS = f"{DATA}/tasks/spreadsheetbench-v2"  # the version the recorded agents worked on
CORRECTED = f"{DATA}/corrected/spreadsheetbench-v2-verified"  # the authors' later, corrected version
RUNS = f"{DATA}/runs/trajectory_example"
CATEGORIES = ("Debugging", "Financial_Model", "Template")  # the fourth, Visualization, is about charts


def tasks(root):
    return {(c, t["id"]): t for c in CATEGORIES for t in json.load(open(f"{root}/{c}/dataset.json"))}


def task_id(category, run_id):
    """The recorded debugging runs number their tasks as fault_model, the dataset as model_fault."""
    a, b = run_id.split("_")
    return f"{b}_{a}" if category == "Debugging" else run_id


def formula_check(answer, agent):
    """A cheaper check to compare with. It only reads the cell: is there no formula, or a typed number inside it that the answer's formula
    does not have? Small whole numbers and years are let through."""
    def numbers(f):
        items = [t for t in Tokenizer(f).items if t.type != "WHITE-SPACE"]
        return {float(t.value) / (100 if n and n.value == "%" else 1) for t, n in zip(items, [*items[1:], None]) if t.subtype == "NUMBER"}

    return not str(agent).startswith("=") or any(usable(v) for v in numbers(agent) - numbers(answer))


def save(name, data):
    json.dump(data, open(f"{RESULTS}/{name}.json", "w"), indent=1, ensure_ascii=False)


def load(name):
    return json.load(open(f"{RESULTS}/{name}.json"))
