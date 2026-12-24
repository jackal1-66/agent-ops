# Evaluation

> **Preliminary.** Nobody has reviewed the test questions, their expected answers and the lists of correct passages yet. Do not quote these numbers as the quality of the system.

Written by `agent-ops evaluate report`. Square brackets: 95 % interval from 10 000 bootstrap resamples of the questions. \* Wilson interval, because resampling says nothing if all values are equal.

## Finding the right passage

80 answerable questions. hit@k: a correct passage is among the first k. The language model sees the first 6. Embeddings: BAAI/bge-m3, re-ranker: BAAI/bge-reranker-v2-m3.

| mode | hit@1 | hit@6 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| keyword | 42% [31%, 54%] | 76% [66%, 85%] | 81% [72%, 89%] | 58% [49%, 66%] |
| vector | 66% [56%, 76%] | 94% [88%, 99%] | 96% [91%, 100%] | 77% [70%, 84%] |
| vector_rerank | 88% [80%, 94%] | 96% [91%, 100%] | 99% [96%, 100%] | 91% [86%, 96%] |
| hybrid | 57% [46%, 69%] | 86% [79%, 94%] | 91% [85%, 98%] | 71% [63%, 79%] |
| hybrid_rerank | 88% [80%, 94%] | 96% [91%, 100%] | 99% [96%, 100%] | 91% [86%, 96%] |

What each step adds, in percentage points, on the same questions:

| step | hit@1 | hit@6 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| vector search added to keyword search | +15 [+4, +26] | +10 [+2, +18] | +10 [+4, +18] | +13 [+6, +20] |
| keyword search added to vector search | -9 [-20, +2] | -8 [-15, -1] | -5 [-12, +1] | -6 [-14, +1] |
| re-ranking added to vector search | +21 [+12, +30] | +2 [-2, +8] | +2 [+0, +6] | +14 [+9, +20] |
| re-ranking added to both | +30 [+20, +40] | +10 [+2, +18] | +8 [+2, +14] | +20 [+13, +27] |
| keyword search added to vector search with re-ranking | +0 (no question changed) | +0 (no question changed) | +0 (no question changed) | +0 [+0, +0] |
| everything compared with vector search | +21 [+12, +30] | +2 [-2, +8] | +2 [+0, +6] | +14 [+8, +20] |

hit@6 by the language of the question:

| mode | de (n=40) | en (n=14) | fr (n=26) |
| --- | --- | --- | --- |
| keyword | 78% [65%, 90%] | 50% [21%, 79%] | 88% [77%, 100%] |
| vector | 98% [92%, 100%] | 93% [79%, 100%] | 88% [77%, 100%] |
| vector_rerank | 98% [92%, 100%] | 93% [79%, 100%] | 96% [88%, 100%] |
| hybrid | 85% [72%, 95%] | 79% [57%, 100%] | 92% [81%, 100%] |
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
| statements removed because no quote was verbatim | 5% [1%, 11%] | 7 of 130 |

Median time per question: 1.78 s for search, 7.6 s for the language model; slowest 3.50 s and 15.7 s. One question at a time. The times depend on the machine that ran 'evaluate answers'.

## Quality of the answers

Judged by another language model, Mistral-Small-3.2-24B-Instruct-2506-Q4_K_M, not by a person. Correctness only covers answerable questions that were answered. The planted errors are the same statements with one number changed; they show how far the judge can be trusted with numbers, not with subtler mistakes.

|  | share | count |
| --- | --- | --- |
| statements fully supported by their quotes | 81% [74%, 88%] | 100 of 123 |
| statements partly supported | 14% [8%, 20%] | 17 of 123 |
| statements not supported | 5% [2%, 9%] | 6 of 123 |
| answers correct | 56% [44%, 67%] | 42 of 75 |
| answers incomplete | 31% [20%, 41%] | 23 of 75 |
| answers wrong | 13% [7%, 21%] | 10 of 75 |
| planted errors noticed by the judge | 100% [87%, 100%]\* | 25 of 25 |
