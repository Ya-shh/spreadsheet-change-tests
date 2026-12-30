# Notes on single tasks

The recorded agents worked on the first version of the benchmark. Some of its answers contain errors, and some tasks leave a convention open. This page lists the cases that touch the numbers in the [README](../README.md). Most of them are described in [Halluminate's audit of the benchmark](https://www.halluminate.ai/blog/qa-benchmark) (November 2026); the task names link to its notes. The counts on this page come from one-off checks, not from the numbered scripts.

## Workbooks that fail the value check only because of the answer or an open convention

These are 15 of the 80 workbooks that fail. There may be more.

| Task | Workbooks | Why they fail |
| --- | --- | --- |
| Template 06_01 | Claude Opus 4.6, DeepSeek V3.2, Gemini 3.1 Pro, GLM-5, GPT 5.2, MiniMax 2.5 | Six graded cells of the answer hold `#REF!`. With the authors' corrected answer these workbooks pass, and every tested cell in them holds. |
| [Financial Model 09_05](https://github.com/Halluminate/Custodes/blob/ffb7c10822fa1f20b51e373af8fae7f3e0e92b34/tasks/spreadsheetbench2/financial-model-09_05/corrected/CHANGES.md) | Claude Opus 4.6, DeepSeek V3.2, GLM-5, GPT 5.2 | The task defines neither book value per share nor the payout ratio (basic or diluted earnings per share). |
| [Template 02_02](https://github.com/Halluminate/Custodes/blob/ffb7c10822fa1f20b51e373af8fae7f3e0e92b34/tasks/spreadsheetbench2/template-02_02/corrected/CHANGES.md) | Gemini 3.1 Pro, GLM-5 | The task does not say whether repayments are entered as negative numbers, nor whether interest is paid before them. Calculated the agents' way, the whole schedule agrees. |
| [Template 02_04](https://github.com/Halluminate/Custodes/blob/ffb7c10822fa1f20b51e373af8fae7f3e0e92b34/tasks/spreadsheetbench2/template-02_04/corrected/CHANGES.md) | GLM-5 | The columns are quarters, and the task does not say whether the interest rates are yearly. This workbook divides them by four. (It holds only typed numbers, so the change tests flag it anyway.) |
| [Debugging 03_05](https://github.com/Halluminate/Custodes/blob/ffb7c10822fa1f20b51e373af8fae7f3e0e92b34/tasks/spreadsheetbench2/debugging-03_05/corrected/CHANGES.md) | Claude Opus 4.6 | It corrected the label "(S in millions)" to "($ in millions)". The audit made the same correction. |
| [Financial Model 09_04](https://github.com/Halluminate/Custodes/blob/ffb7c10822fa1f20b51e373af8fae7f3e0e92b34/tasks/spreadsheetbench2/financial-model-09_04/corrected/CHANGES.md) | Claude Opus 4.6 | It left the corner cell of the sensitivity table blank. The task does not ask for it. |

## Where an agent was right and the answer was not

- [Debugging 02_10](https://github.com/Halluminate/Custodes/blob/ffb7c10822fa1f20b51e373af8fae7f3e0e92b34/tasks/spreadsheetbench2/debugging-02_10/corrected/CHANGES.md): Claude Opus 4.6 repaired three errors that the answer had missed. The audit corrected the same three.
- [Debugging 01_07](https://github.com/Halluminate/Custodes/blob/ffb7c10822fa1f20b51e373af8fae7f3e0e92b34/tasks/spreadsheetbench2/debugging-01_07/corrected/CHANGES.md): six formulas of the downside case in the answer read the upside case's number of acquisitions. GPT 5.2 repaired exactly these six, and 20 of its cells are marked wrong for it. (The workbook would fail anyway, because it overlooked six of the seven errors that the answer corrects.)
- [Debugging 03_08](https://github.com/Halluminate/Custodes/blob/ffb7c10822fa1f20b51e373af8fae7f3e0e92b34/tasks/spreadsheetbench2/debugging-03_08/corrected/CHANGES.md): the answer flips a sign in row 67 of the sheet LBO the wrong way. Five agents left the right formula alone. The repayments in row 62 are zero in every workbook, so no check notices the difference.

## Mistakes that nobody counts

The tool does not judge a cell that the agent left as it was if the number agrees with the answer. It names such cells, but it does not count them. In three workbooks the agent overlooked a mistake this way: `DCF!N20` in Debugging 02_10 (GLM-5 and Qwen 3.5) and `F39` on the sheet "Ex 10 - Forecast Assumptions" in Debugging 03_05 (Kimi 2.5). The last one is among the 24 workbooks that pass the value check.

In Financial Model 09_02, four workbooks have a cash check that can never fail. Only the one by Qwen 3.5 is counted. The other three (DeepSeek V3.2, GLM-5 and MiniMax 2.5) show "OK" where the answer shows zero, so the value check already rejects these cells, for the word and not for the flaw.

## What-if tables

I leave out every cell that belongs to a what-if table in the answer. Three things are left over:

- In Debugging 02_10 the answer holds such a table as plain numbers, so it was compared. Its row headings depend on the very cell that the table changes. LibreOffice shows only errors there in seven of the eight workbooks, and the audit found 20 wrong numbers in the answer's copy. So no workbook passes the value check in this task.
- In Debugging 01_07, LibreOffice also spoils 65 ordinary cells of the answer while it calculates the tables. I repeated the test with the tables emptied: every verdict stayed the same.
- In Financial Models 09_02 and 09_03 the audit lists the tables themselves as a critical problem of the benchmark's own check. This does not concern my numbers.

## Where a rebuilt workbook differs from the agent's own

45 of the 12,019 cells I could compare after an agent's last command are different: one row of an input file that was corrected later, and one what-if table.
