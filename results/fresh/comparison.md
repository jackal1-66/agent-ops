# Comparison of two versions

> **Checked by language models only.** Several models have checked the test questions, their expected answers and the lists of correct passages. No person has. Models overlook errors, so these numbers are estimates.

Written by `agent-ops evaluate compare`. Judged by Mistral-Small-3.2-24B-Instruct-2506-Q4_K_M. Square brackets: 95 % interval from 10 000 bootstrap resamples of the questions (\* Wilson interval). The last column is the change in percentage points on the same questions.

|  | before | after | change |
| --- | --- | --- | --- |
| **answerable, answered correctly** | 59 of 88, 67% [57%, 76%] | 62 of 88, 70% [61%, 80%] | +3 [-6, +12] |
| answerable, incomplete | 14 of 88, 16% [9%, 24%] | 11 of 88, 12% [6%, 19%] | -3 [-11, +5] |
| answerable, wrong | 7 of 88, 8% [3%, 14%] | 7 of 88, 8% [2%, 14%] | +0 [-7, +6] |
| answerable, refused | 8 of 88, 9% [3%, 16%] | 8 of 88, 9% [3%, 16%] | +0 [-5, +5] |
| right passage among the first 6 | 76 of 88, 86% [78%, 93%] | 79 of 88, 90% [83%, 95%] | +3 [-1, +9] |
| unanswerable, but answered | 0 of 20, 0% [0%, 16%]\* | 0 of 20, 0% [0%, 16%]\* | +0 (no question changed) |

Only the version after is correct: 10 questions. Only the version before: 7. Two-sided sign test: p = 0.63.

Both versions gave 27 answerable questions exactly the same answer. The judge contradicted itself on 1 of them.
