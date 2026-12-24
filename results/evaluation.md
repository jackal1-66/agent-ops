# Evaluation

> **Preliminary.** Nobody has reviewed the test questions, their expected answers and the lists of correct passages yet. Do not quote these numbers as the quality of the system.

Written by `agent-ops evaluate report`. Square brackets: 95 % interval from 10 000 bootstrap resamples of the questions. \* Wilson interval, because resampling says nothing if all values are equal.

## Finding the right passage

80 answerable questions. hit@k: a correct passage is among the first k. The language model sees the first 6. Embeddings: BAAI/bge-m3, re-ranker: BAAI/bge-reranker-v2-m3.

| mode | hit@1 | hit@6 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| keyword | 45% [34%, 56%] | 76% [66%, 85%] | 82% [74%, 90%] | 59% [51%, 68%] |
| vector | 68% [57%, 78%] | 95% [90%, 99%] | 99% [96%, 100%] | 79% [72%, 86%] |
| vector_rerank | 84% [75%, 91%] | 96% [91%, 100%] | 99% [96%, 100%] | 89% [83%, 94%] |
| hybrid | 59% [48%, 70%] | 91% [85%, 96%] | 92% [86%, 98%] | 73% [65%, 80%] |
| hybrid_rerank | 84% [75%, 91%] | 96% [91%, 100%] | 99% [96%, 100%] | 89% [83%, 94%] |

What each step adds, in percentage points, on the same questions:

| step | hit@1 | hit@6 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| vector search added to keyword search | +14 [+2, +25] | +15 [+8, +22] | +10 [+4, +18] | +13 [+7, +20] |
| keyword search added to vector search | -9 [-20, +2] | -4 [-10, +2] | -6 [-12, -1] | -6 [-14, +2] |
| re-ranking added to vector search | +16 [+6, +26] | +1 [-2, +5] | +0 (no question changed) | +11 [+4, +17] |
| re-ranking added to both | +25 [+15, +36] | +5 [+0, +11] | +6 [+1, +12] | +17 [+9, +24] |
| keyword search added to vector search with re-ranking | +0 (no question changed) | +0 (no question changed) | +0 (no question changed) | +0 [+0, +0] |
| everything compared with vector search | +16 [+6, +26] | +1 [-2, +5] | +0 (no question changed) | +11 [+4, +17] |

hit@6 by the language of the question:

| mode | de (n=40) | en (n=14) | fr (n=26) |
| --- | --- | --- | --- |
| keyword | 75% [60%, 88%] | 57% [29%, 79%] | 88% [77%, 100%] |
| vector | 98% [92%, 100%] | 100% [78%, 100%]\* | 88% [77%, 100%] |
| vector_rerank | 98% [92%, 100%] | 93% [79%, 100%] | 96% [88%, 100%] |
| hybrid | 88% [78%, 98%] | 93% [79%, 100%] | 96% [88%, 100%] |
| hybrid_rerank | 98% [92%, 100%] | 93% [79%, 100%] | 96% [88%, 100%] |

## Answering or refusing

Language model: Qwen3-14B-Q4_K_M. 100 questions. These numbers need no judge.

|  | share | count |
| --- | --- | --- |
| wrong refusals: answerable, but refused | 6% [1%, 12%] | 5 of 80 |
| … although the right passage was there | 3% [0%, 6%] | 2 of 77 |
| … when the right passage was missing | 100% [44%, 100%]\* | 3 of 3 |
| unanswerable, but answered | 0% [0%, 16%]\* | 0 of 20 |
| … question near the topic | 0% [0%, 24%]\* | 0 of 12 |
| … question on another topic | 0% [0%, 32%]\* | 0 of 8 |
| statements removed because no quote was verbatim | 5% [1%, 11%] | 7 of 134 |

Median time per question: 1.85 s for search, 7.8 s for the language model; slowest 3.55 s and 18.6 s. One question at a time. The times depend on the machine that ran 'evaluate answers'.

## Quality of the answers

Judged by another language model, Mistral-Small-3.2-24B-Instruct-2506-Q4_K_M, not by a person. Correctness only covers answerable questions that were answered. The planted errors are the same statements with one number changed; they show how far the judge can be trusted with numbers, not with subtler mistakes.

|  | share | count |
| --- | --- | --- |
| statements fully supported by their quotes | 83% [77%, 90%] | 106 of 127 |
| statements partly supported | 12% [7%, 17%] | 15 of 127 |
| statements not supported | 5% [2%, 9%] | 6 of 127 |
| answers correct | 56% [44%, 67%] | 42 of 75 |
| answers incomplete | 33% [23%, 44%] | 25 of 75 |
| answers wrong | 11% [4%, 19%] | 8 of 75 |
| planted errors noticed by the judge | 100% [88%, 100%]\* | 27 of 27 |
