"""Which inputs to change, and by how much."""

import random
import re

DATE_FORMAT = re.compile(r"yy|mmm|dd|d/|/d", re.I)


def usable(value, number_format="General"):
    """Only real quantities. Left out: text, zero, dates, years, and small whole numbers, which are often switches or counters."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value == 0:
        return False
    if DATE_FORMAT.search(re.sub(r'"[^"]*"|\[[^\]]*\]', "", number_format or "")):
        return False
    return not (float(value).is_integer() and (abs(value) <= 12 or 1900 <= value <= 2100))


def change(value, factor):
    new = value * factor
    if float(value).is_integer() and abs(value) >= 20:  # whole numbers stay whole
        new = float(round(new))
        if new == value:
            new += 1 if factor > 1 else -1
    return new


def pick_by_map(reaches, k):
    """Each pick is the input that moves the most graded cells no earlier pick could move."""
    left, picks, done = dict(reaches), [], set()
    while left and len(picks) < k:
        best = max(sorted(left), key=lambda i: (len(left[i] - done), len(left[i])))
        if not left[best] - done:
            done = set()  # every cell is covered: start a second round
        picks.append(best)
        done = done | left.pop(best)
    return picks


def pick_by_chance(inputs, k, seed):
    inputs = sorted(inputs)
    return random.Random(seed).sample(inputs, min(k, len(inputs)))


def one_input(cell, values, factor=1.1):
    return [[*cell, change(values[cell], factor)]]


def all_inputs(inputs, values, seed):
    """Every input at once, each by its own random 5% to 15%, up or down."""
    r = random.Random(seed)
    return [
        [*c, change(values[c], r.choice((r.uniform(0.85, 0.95), r.uniform(1.05, 1.15))))]
        for c in sorted(inputs)
    ]
