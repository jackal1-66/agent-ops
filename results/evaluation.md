# Evaluation

> **Checked by language models only.** Several models have checked the test questions, their expected answers and the lists of correct passages. No person has. Models overlook errors, so these numbers are estimates.

Written by `agent-ops evaluate report`. Square brackets: 95 % interval from 10 000 bootstrap resamples of the questions. \* Wilson interval, because resampling says nothing if all values are equal.

## Finding the right passage

86 answerable questions. hit@k: a correct passage is among the first k. The language model sees the first 6. Embeddings: BAAI/bge-m3, re-ranker: BAAI/bge-reranker-v2-m3.

| mode | hit@1 | hit@6 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| vector | 67% [57%, 77%] | 93% [87%, 98%] | 98% [94%, 100%] | 77% [69%, 84%] |
| vector_rerank | 74% [65%, 84%] | 95% [91%, 99%] | 98% [94%, 100%] | 84% [77%, 90%] |

What each step adds, in percentage points, on the same questions:

| step | hit@1 | hit@6 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| re-ranking added to vector search | +7 [-1, +15] | +2 [-3, +8] | +0 [-3, +3] | +7 [+1, +13] |

hit@6 by the language of the question:

| mode | en (n=86) |
| --- | --- |
| vector | 93% [87%, 98%] |
| vector_rerank | 95% [91%, 99%] |

## Answering or refusing

Language model: Qwen3-14B-Q4_K_M. 106 questions. These numbers need no judge.

|  | share | count |
| --- | --- | --- |
| wrong refusals: answerable, but refused | 8% [3%, 14%] | 7 of 86 |
| … although the right passage was there | 4% [0%, 9%] | 3 of 82 |
| … when the right passage was missing | 100% [51%, 100%]\* | 4 of 4 |
| unanswerable, but answered | 0% [0%, 16%]\* | 0 of 20 |
| … question near the topic | 0% [0%, 22%]\* | 0 of 14 |
| … question on another topic | 0% [0%, 39%]\* | 0 of 6 |
| statements removed because no quote was verbatim | 3% [1%, 6%] | 4 of 145 |
| statements removed because the quote does not prove them | 0% [0%, 3%]\* | 0 of 141 |
| statements marked as only partly proven | 16% [8%, 23%] | 22 of 141 |

Median time per question: 1.71 s for search, 8.2 s for the language model; slowest 3.35 s and 20.4 s. One question at a time. The times depend on the machine that ran 'evaluate answers'.

## Quality of the answers

Judged by another language model, Mistral-Small-3.2-24B-Instruct-2506-Q4_K_M, not by a person. Correctness only covers answerable questions that were answered. The planted errors are the same statements with one number changed; they show how far the judge can be trusted with numbers, not with subtler mistakes.

|  | share | count |
| --- | --- | --- |
| statements fully supported by their quotes | 85% [79%, 91%] | 120 of 141 |
| statements partly supported | 13% [8%, 20%] | 19 of 141 |
| statements not supported | 1% [0%, 4%] | 2 of 141 |
| answers correct | 75% [65%, 84%] | 59 of 79 |
| answers incomplete | 20% [11%, 29%] | 16 of 79 |
| answers wrong | 5% [1%, 10%] | 4 of 79 |
| planted errors noticed by the judge | 94% [84%, 100%] | 31 of 33 |
