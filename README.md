# Spreadsheet change tests

**An AI agent fills in a spreadsheet and every number is right. Does the spreadsheet still work when an input changes?**

Many benchmarks compare the numbers in an agent's workbook with an answer workbook. A number that was typed in passes that check. So does a formula that is wrong but happens to give the right number today.

This tool changes the inputs in both workbooks, recalculates them and compares what moved. Researchers call this a perturbation test. It reads the answer's formulas to see which cell feeds which, much as [Kubeflow Kale](https://github.com/kubeflow/kale), the project I worked on in [Google Summer of Code 2026](https://summerofcode.withgoogle.com/programs/2026/projects/WFcSOA1z), does with the code of a notebook. From this map it works out which inputs to change. Nobody writes the tests by hand, and no AI model judges the result.

```
$ python -m changetests.check --input example/input.xlsx --answer example/answer.xlsx \
      --submission example/agent.xlsx --graded 'Model!B9:B12'

Value check: pass
5 inputs changed one at a time, then all 5 together 3 times
     1 cells: typed number
     1 cells: holds
     1 cells: wrong formula
     1 cells: inherited
  Model!B9: typed number. Model!B4 set to 154: expected 38500.0, got 35000.0. Answer =B3*B4, agent 35000
  Model!B11: wrong formula. Model!B7 set to 44: expected 22356.0, got 22400.0. Answer =B9-B10-B7, agent =B9-B10
```

This is a small pilot, not a benchmark. It asks two questions: **can such tests be written automatically, from the formulas alone, and how far can they be trusted on the real work of AI agents?** Others published the same idea before I did ([see below](#where-the-ideas-come-from)).

## What I found

Yes, they can be written automatically, and they notice things the usual check cannot. But in these workbooks a much simpler check, which only reads the formulas, finds almost all of the same mistakes, though with more false alarms. And one cell in ten that the change tests flag is not a clear mistake.

### In workbooks made by AI models

[SpreadsheetBench 2](https://arxiv.org/abs/2606.29955) is a public benchmark of finance and business tasks. Its authors published example runs of eight AI models (Claude Opus 4.6, DeepSeek V3.2, Gemini 3.1 Pro, GLM-5, GPT 5.2, Kimi 2.5, MiniMax 2.5 and Qwen 3.5), 120 of them on debugging, financial models and templates. I rebuilt and tested the workbooks of 104 of these runs, covering 14 tasks. Of the other 16, five opened the answer (see below), seven belong to a task about cell colours, and four gave no workbook when I replayed them.

| In 104 workbooks | |
| --- | ---: |
| Workbooks that pass the value check completely | 24 |
| Of those 24, workbooks with a mistake that shows up when an input changes | **3** |
| Cells the agents wrote and got right, before any change (only where the answer has a formula) | 2,824 |
| Of those 2,824, still right after every change | 1,901 |
| Of those 2,824, not testable, because no change moved the answer | 362 |
| Of those 2,824, flagged after a change | 557 |
| Of those 557, mistakes after review | 503, in 15 workbooks (12 of them fail the value check anyway) |
| Of those 557, open to debate after review, because the task gives no definition | 39, in 6 workbooks |
| Of those 557, false alarms after review | 15, in 5 workbooks |

The remaining 4 cells only inherited an earlier error. "After review" means ten decisions, one for each group of flagged cells, listed with their reasons in [`study/review.json`](study/review.json). An AI assistant proposed them. No finance expert has checked them.

The **mistakes** fall into two groups:

- **Typed numbers** (498 cells, 14 workbooks). The model did the maths elsewhere and typed in the results. The schedule looks right, but change the bond's issue price or the company's cash flow and nothing moves. Nearly all of these come from two tasks whose text never mentions formulas and whose blank templates contain none. So do all 3 workbooks that pass the value check with a hidden mistake. I count them all the same, because a schedule that ignores its own inputs is broken for the next person who uses it.
- **A check that can never fail** (5 cells, 1 workbook). A cash check should compare the cash flow statement with the balance sheet. This one takes the closing balance and subtracts the opening balance and the increase, which add up to the closing balance by definition. So it always shows zero. Zero is also the right answer, so the value check lets these cells pass.

The cells that are **open to debate** all come from one task, Financial Model 09_05. Its answer leaves the minority interest out of book value per share. All six workbooks I have for this task count it in, so 39 of their cells move by another amount. The usual definition leaves it out too, but the task gives none. Halluminate, a company that builds benchmarks for AI agents, [audited this benchmark](https://www.halluminate.ai/blog/qa-benchmark) in November 2026. It found that this answer ["relies on unstated choices"](https://github.com/Halluminate/Custodes/blob/ffb7c10822fa1f20b51e373af8fae7f3e0e92b34/tasks/spreadsheetbench2/financial-model-09_05/corrected/CHANGES.md) and that "reasonable alternatives fail". So I do not count these cells as mistakes.

In the **false alarms** the agent had chosen another way that is just as good. One example: two agents linked the middle discount rate of a what-if table to the model, where the answer types it. Two of these five workbooks pass the value check. So five workbooks pass the value check but are flagged by a change test: three rightly, two wrongly.

**What a simpler check would find.** A check that only reads the formulas finds almost all of these mistakes too. It flags a cell without a formula, and a typed number inside a formula if the answer's formula does not have it (small whole numbers and years aside). It finds 498 of the 503 mistakes, among them all those in the 3 workbooks that pass the value check. Only the cash check really needed a change test. But the simpler check raises at least 48 false alarms where the change tests raise 15. In 40 of these cells, five agents typed an amount per unit that Template 16_08 gives and multiplied it by the number of units, which is good work. (It also flags 117 other typed values that no change can test.) And it is easy to fool: results typed in a hidden place and linked to the graded cells pass it, while a change test sees that they do not move. Comparing the formulas as text would not work at all: 600 of the 1,901 cells that stayed right are written differently from the answer.

**The value check is wrong too.** At least 15 of the 80 workbooks that fail it do so only because the answer holds an error or the task leaves a convention open. [`study/notes.md`](study/notes.md) lists them, most of them thanks to Halluminate's audit. With corrected answers and clearer tasks, more than 24 would pass.

**Something else I noticed.** In five of the 120 recorded runs, the agent opened the answer workbook, which lay in the same folder as the input. I left them out. The authors [write](https://spreadsheetbench.github.io/blog/spreadsheetbench-2-verified/) that their harness keeps the answer away from the agent, and the code they published in June 2026 does hide these files, so these runs may come from an earlier set-up. I cannot tell whether any published score was affected.

### With mistakes planted on purpose

Real runs cannot show what a test misses. So I planted 1,021 known mistakes in 74 correct workbooks, one at a time. The table covers the 982 that changed a graded cell (a cell the task scores) in at least one of my tests. That flatters the tool a little: 21 of the other 39 do show when I change a zero, a small whole number or an amount that looks like a year, which the tool leaves alone on purpose. If all 39 counted as missed, the 98% would be 94.5%.

| Planted mistake | How many | Value check alone | plus 3 inputs changed, picked at random | plus 3 inputs changed, picked with the map | plus all inputs changed at once | plus a look at the formula |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A number typed over a formula | 221 | 0% | 40% | 75% | **100%** | 100% |
| A number typed inside a formula | 212 | 0% | 26% | 50% | **94%** | 99.5% |
| A formula that reads the neighbouring cell | 210 | 90% | 93% | 94% | **99%** | 90% |
| A range that ends one cell short | 128 | 96% | 98% | 99% | **99%** | 96% |
| Plus and minus swapped | 211 | 99.5% | 99.5% | 99.5% | **99.5%** | 99.5% |
| All | 982 | 53% | 69% | 82% | **98%** | 97% |

The last column changes no input. It is the simpler check from above.

- **The simplest change test finds most.** Changing every input at once, a single time, finds 98%. But it can hide a small omission. If the forgotten fee were the only mistake in the example at the top of this page, none of the three joint changes would show it, only the change of the fee itself. Picking inputs with care matters only when they are changed one by one: three inputs picked with the map find about as much as ten picked at random (82% and 83%).
- **Reading the formulas and changing the inputs miss different things.** The first misses mostly references to a wrong neighbour, the second mostly numbers inside a formula. Together they find 977 of the 982.
- **It points to the right cell.** After three changes of all inputs, the rule for blame (see below) picked the planted cell in 975 of the 982 cases, and only that cell in 877. In the five largest workbooks (600 to 3,800 formulas) it picked it in all 67 cases, but only that cell in 45. Real work is harder, because more than one cell can be wrong.

## Can the tool itself be trusted?

For these checks and for the planted mistakes I used the benchmark's corrected answers, for the agents' workbooks the first version, because the agents worked on that one.

- **Does LibreOffice (26.8.3, from Debian 13) calculate like Excel?** It gives the number Excel had saved in 708,378 of 708,833 formula cells (99.9%), and in every cell of 93 of the 100 answer workbooks that have formulas.
- **Does the map see every link?** Not always. I changed 988 inputs one at a time, in 100 workbooks. In the 79 without the blind spots listed below, 21,508 cells moved, and the map had predicted every one of them. In the other 21 it missed 12,229 of 107,234 moved cells, all in five workbooks.
- **Are the rebuilt workbooks the real ones?** The recorded runs contain every command and reply, but not the finished files. So I replayed the commands, which gave 111 workbooks. In 27 of them the agent looked at its file after its last command, and 11,974 of those 12,019 cells (99.6%) are the same in the rebuilt file. In 55 more I could only compare earlier views (99.7% the same), and in 29 there was nothing to compare.

## Limits

- **It needs an answer workbook,** and the tests are only as good as its formulas. In Template 02_02 the answer itself types 85 of the 115 cells it adds.
- **The sample is small.** 14 tasks, chosen by the benchmark's authors as examples, one run for each model. Five of the tasks are parts of one company model. Three workbooks are too few for a rate, and this is not a ranking of AI models.
- **The answers have changed since.** The authors' corrected version drops two of the 14 tasks and edits ten answers. In the tasks that remain, the answer formulas behind my flagged cells are the same.
- **What-if tables are not judged,** because neither the map nor LibreOffice handles them reliably.
- **Planted mistakes are not real ones.** I chose the mix, and typed numbers escape a value check by design. The 53% says as much about my mix as about the check. I planted mistakes only in cells that a changeable input reaches, so the 98% does not cover the other 10% of the graded formulas. 69 of the 74 workbooks are templates, most of them small. 25 of the 30 financial models and debugging workbooks are left out: too large (over 5,000 formulas), with what-if tables or circular formulas, or not calculated alike by LibreOffice and Excel.
- **Some cells cannot be tested.** No change moved the answer in 362 of the 2,824 cells. In 224 of them the answer is zero and stays zero.
- **It compares the same cell in both workbooks.** A correct workbook with its results in other cells would be blamed. If a formula reads a helper cell that the answer does not have, a mistake in it is counted as inherited and no cell is named.
- **Overlooked mistakes are named but not counted.** If the agent left a wrong formula of the template alone and the numbers agree within 1%, the cell is not judged. That happened in three workbooks, and in two of them the number is 0.7% off. The same goes for a typed number or an empty cell where the answer has a formula. If the agent put one array formula over several inputs, right cells can be reported as wrong.
- **A cell that passes is not proven right.** Inputs move by 5 to 15%, so a mistake in an `IF` branch that such a change never reaches stays hidden. So does a missing item below about 0.1% of the result. If its input is not among the ten changed alone, even a larger one can hide.
- **Correct work can be blamed.** The tool raises product numbers and occupancy rates by 10% as if they were amounts, and a formula that treats such a value in its own way is flagged. So is rounding in cells with small values. A function that LibreOffice lacks, such as `LAMBDA`, counts as an error.
- **Blind spots of the map:** `OFFSET` and `INDIRECT`, which choose their target while calculating, Excel's what-if tables, circular formulas that never settle, references to Excel tables, names that belong to one sheet only, and ranges that span several sheets or repeat the sheet name (`Data!B2:Data!B9`). No answer formula tested here uses any of the last four.
- **The tolerances are my choice:** 1% for a value, as in the benchmark, and 5% for a movement. For a date, 1% is more than a year, so a date that is a year off passes. Some cells sit close to the line: with a slightly different set of inputs, three more of the book value cells were flagged.

## How it works

1. **Map.** Read every formula in the answer workbook and note which cell feeds which.
2. **Choose.** Pick up to ten inputs. Each pick is the one that reaches the most graded cells no earlier pick could reach. Zeros, dates, years and small whole numbers are left alone, because they are often switches or counters. Each chosen input goes up by 10%. Then all inputs change at once, three times, each by its own random 5 to 15%.
3. **Run.** Open both workbooks in LibreOffice, make the same change in each and recalculate everything from scratch. This happens in a container without network access.
4. **Judge.** Compare how far each cell *moved*, not only where it ended. A forgotten fee of 40 in a profit of 22,400 stays inside a 1% tolerance for ever, but the profit does not move when the fee does.

Three rules keep it fair to the agent, and a fourth keeps the agent from switching the test off:

- Only cells the agent wrote are judged. A formula that merely looks different because the file was saved again does not count as written. If the blank template already held something else there (a typed number, nothing at all or, in a debugging task, a wrong formula), the agent left it alone and both give the same number (within 1%), the answer's formula is put in first, unless it gives another number in the agent's workbook.
- If the answer holds a typed number where the agent used a formula, that cell is not held against the agent. Cells that build on it still can be, as in the what-if table above.
- A cell is blamed only if everything it reads is right. Otherwise the error is counted as inherited.
- If the agent wrote over an input that the tests change, the given number is put back first. So an agent cannot escape by typing every result and writing `=250` over an input of 250. In one of the 104 workbooks the agent had written over such an input, for a good reason: it typed a remainder and added up the total, where the answer does it the other way round.

## Run it

You need Docker and Python 3.13.

```
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
docker build -t spreadsheet-change-tests .
python -m pytest
```

The first build downloads LibreOffice and prints nothing for several minutes. The image is about 700 MB. The tests use made-up workbooks with known verdicts.

To test a workbook of your own, use the command at the top of this page, from this folder. `--input` is the blank workbook the agent was given, `--submission` is the one it handed in, and `--graded` lists the cells to judge, with commas between several ranges.

To repeat the study, run the numbered scripts in `study/` in order. They download the benchmark (391 MB, pinned version, checked against its checksums), need about 2 GB of disk space and write to `results/`. I repeated the whole study once on the same computer, and all five result files came out identical. A few remarks under Limits, and the counts in `study/notes.md`, come from one-off checks that are not in these scripts.

| Script | What it does |
| --- | --- |
| `1_fetch.py` | Downloads the tasks and the recorded runs |
| `2_rebuild_agents.py` | Rebuilds the agents' workbooks by replaying the commands they typed |
| `3_check_rebuilt.py` | Compares the rebuilt workbooks with what the agents saw on screen |
| `4_engine_and_map.py` | Checks LibreOffice against Excel, and the map against real changes |
| `5_agents.py` | Tests the agents' workbooks |
| `6_planted_faults.py` | Plants known mistakes and counts which checks notice them |

## Where the ideas come from

- **Changing inputs to grade AI-built financial models without an AI judge** is not new. [CapTableBench](https://github.com/arthursolwayne/cap-table-bench) (April 2026) changes one input in workbooks that agents built and checks 167 values. [Tickmark](https://github.com/aai-labs/Tickmark) (September 2026) recalculates an agent's workbook in up to fifteen input scenarios. [Spreadsheet-Env](https://github.com/Mrigank22/Spreadsheet-Env), [FormulaGym](https://huggingface.co/datasets/piyushgupta53/formulagym-arena), [ledgerlab](https://github.com/cero753/ledgerlab) and [fin-model-edits](https://github.com/TanishGudise/fin-model-edits) (October 2026) turn the idea into a reward for training agents. I found them only after building this pilot. What it adds is a look at existing work: 104 recorded workbooks by eight AI models, with a reason for every flagged cell and a count of the false alarms.
- **The gap itself** is known. The benchmark's authors [wrote on 3 December 2026](https://spreadsheetbench.github.io/blog/spreadsheetbench-2-verified/) that typed numbers can pass where a task expects formulas, and that they plan stricter checks for formulas.
- **Changing inputs to test spreadsheets** is an old idea in software engineering: [Fisher, Cao, Rothermel, Cook and Burnett (2002)](https://doi.org/10.1145/581356.581359) and [AutoTest by Abraham and Erwig (2006)](https://doi.org/10.1109/VLHCC.2006.11) generated such tests for people's own spreadsheets. The kinds of planted mistakes follow [Abraham and Erwig's mutation operators (2009)](https://doi.org/10.1109/TSE.2008.73).
- **Changing inputs to grade AI agents:** [BlueFin](https://arxiv.org/abs/2605.30907) has 468 such checks, drafted with the help of an AI model, refined by experts and carried out by an AI judge. [SpreadsheetBench 1](https://arxiv.org/abs/2406.14991) runs the code a model writes on about three versions of each spreadsheet, whose data people changed by hand. SpreadsheetBench 2's own code [changes inputs automatically](https://github.com/RUCKBReasoning/SpreadsheetBench-2/tree/main/gsheets/dt_rewrite), but to check converted workbooks, not agents' answers.
- **The same idea for database queries:** [Zhong, Yu and Klein (2020)](https://arxiv.org/abs/2010.02840) run a model's query on a set of generated databases, chosen to cover the correct query. [Rai, Singh and Aggarwal (2026)](https://arxiv.org/abs/2611.34363) use hidden, changed copies of the database while training an agent.
- **Pointing to the first wrong cell** already exists in [SpreadsheetBench 2's own grader](https://github.com/RUCKBReasoning/SpreadsheetBench-2/tree/main/evaluation). Two parts of this tool are adapted from that grader: the value check in `changetests/compare.py` and the reading of cell ranges in `changetests/cellmap.py`.
- **The data** is [SpreadsheetBench 2](https://arxiv.org/abs/2606.29955) by Jian Zhu, Yuzheng Zhang and others, [published on Hugging Face](https://huggingface.co/datasets/KAKA22/SpreadsheetBench-v2) together with 160 recorded runs.

## How this was made

Two questions behind this pilot were familiar to me from earlier work:

- **Which result depends on which?** [Kubeflow Kale](https://github.com/kubeflow/kale) reads the code of a notebook and works out which results pass from one cell to the next. In [Google Summer of Code 2026](https://summerofcode.withgoogle.com/programs/2026/projects/WFcSOA1z) I extended this to several notebooks ([pull request](https://github.com/kubeflow/kale/pull/867), released in [Kale 2.3.0](https://github.com/kubeflow/kale/releases/tag/v2.3.0)).
- **Which error came first?** In my project [Ravenhold](https://github.com/Ya-shh/ravenhold), AI agents look for the one failure behind many alarms in a made-up company.

A spreadsheet raises both questions. Its formulas are the code, and one wrong cell can spoil every cell that builds on it.

I made the pilot with an AI coding assistant, Claude Opus 5.6 in Claude Code:

- **The context I gave.** My website, my résumé with the work above, and the call for proposals of the [Halluminate Research Fellowship](https://www.halluminate.ai/research/fellowship), which funds work on AI agents in knowledge work. I asked what my experience has in common with that call.
- **What Claude suggested.** It searched the web and read that agents in Halluminate's own [finance benchmark](https://www.halluminate.ai/blog/due-diligence-bench) sometimes copied a number instead of calculating it. Its suggestion began: "Check an AI agent's spreadsheet the way Kale reads notebooks." The tool would map which cell feeds which, change the inputs and point to the first wrong cell. Changing inputs is a known way to test spreadsheets.
- **Who did what.** I decided to build the pilot, directed the work and decided when to publish it. Claude wrote the code, ran the experiments, drafted this page and proposed the ten review decisions in `study/review.json`. One of the eight tested AI models is an older Claude, which could bias those decisions.

No code from Kale or Ravenhold is used here, and Halluminate was not involved.

## Licence

The code is under the MIT licence. The parts adapted from SpreadsheetBench 2's grader are under the MIT licence too, according to the benchmark's paper.

The files in `results/` and `study/review.json` quote formulas, numbers and file names from SpreadsheetBench 2. Some of the formulas were changed on purpose (the planted mistakes) or written by the AI models in the recorded runs. The benchmark's paper puts its data under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), its download page says MIT. I follow the stricter one: these files are under CC BY-SA 4.0.
