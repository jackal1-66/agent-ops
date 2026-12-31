# Evaluation

> **Checked by language models only.** Several models have checked the test questions, their expected answers and the lists of correct passages. No person has. Models overlook errors, so these numbers are estimates.

Written by `agent-ops evaluate report`. Square brackets: 95 % interval from 10 000 bootstrap resamples of the questions. \* Wilson interval, because resampling says nothing if all values are equal.

## Finding the right passage

86 answerable questions. hit@k: a correct passage is among the first k. The language model sees the first 6. Embeddings: BAAI/bge-m3, re-ranker: BAAI/bge-reranker-v2-m3.

| mode | hit@1 | hit@6 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| vector | 67% [57%, 77%] | 93% [87%, 98%] | 98% [94%, 100%] | 77% [69%, 84%] |
| vector_rerank | 72% [63%, 81%] | 97% [92%, 100%] | 99% [97%, 100%] | 82% [75%, 88%] |

What each step adds, in percentage points, on the same questions:

| step | hit@1 | hit@6 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| re-ranking added to vector search | +5 [-2, +12] | +3 [-2, +9] | +1 [+0, +3] | +5 [+0, +10] |

hit@6 by the language of the question:

| mode | en (n=86) |
| --- | --- |
| vector | 93% [87%, 98%] |
| vector_rerank | 97% [92%, 100%] |

## Answering or refusing

Language model: Qwen3-4B-Q4_K_M. 106 questions. These numbers need no judge.

|  | share | count |
| --- | --- | --- |
| wrong refusals: answerable, but refused | 45% [35%, 56%] | 39 of 86 |
| … although the right passage was there | 46% [35%, 57%] | 38 of 83 |
| … when the right passage was missing | 33% [0%, 100%] | 1 of 3 |
| unanswerable, but answered | 45% [25%, 65%] | 9 of 20 |
| … question near the topic | 57% [29%, 79%] | 8 of 14 |
| … question on another topic | 17% [0%, 50%] | 1 of 6 |
| statements removed because no quote was verbatim | 8% [3%, 14%] | 13 of 154 |
| statements removed because the quote does not prove them | 3% [1%, 6%] | 4 of 141 |
| statements marked as only partly proven | 47% [38%, 57%] | 65 of 137 |

Median time per question: 22.11 s for search, 74.7 s for the language model; slowest 30.43 s and 213.2 s. One question at a time. The times depend on the machine that ran 'evaluate answers'.

## Quality of the answers

Judged by another language model, Mistral-Small-3.2-24B-Instruct-2506-Q4_K_M, not by a person. Correctness only covers answerable questions that were answered. The planted errors are the same statements with one number changed; they show how far the judge can be trusted with numbers, not with subtler mistakes.

|  | share | count |
| --- | --- | --- |
| statements fully supported by their quotes | 72% [62%, 80%] | 98 of 137 |
| statements partly supported | 17% [10%, 24%] | 23 of 137 |
| statements not supported | 12% [6%, 18%] | 16 of 137 |
| answers correct | 55% [40%, 70%] | 26 of 47 |
| answers incomplete | 17% [6%, 28%] | 8 of 47 |
| answers wrong | 28% [15%, 40%] | 13 of 47 |
| planted errors noticed by the judge | 89% [79%, 98%] | 34 of 38 |
