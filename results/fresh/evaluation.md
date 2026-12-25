# Evaluation

> **Checked by language models only.** Several models have checked the test questions, their expected answers and the lists of correct passages. No person has. Models overlook errors, so these numbers are estimates.

Written by `agent-ops evaluate report`. Square brackets: 95 % interval from 10 000 bootstrap resamples of the questions. \* Wilson interval, because resampling says nothing if all values are equal.

## Finding the right passage

88 answerable questions. hit@k: a correct passage is among the first k. The language model sees the first 6. Embeddings: BAAI/bge-m3, re-ranker: BAAI/bge-reranker-v2-m3.

| mode | hit@1 | hit@6 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| vector | 55% [44%, 65%] | 85% [77%, 92%] | 89% [82%, 94%] | 65% [56%, 73%] |
| vector_rerank | 68% [58%, 77%] | 90% [83%, 95%] | 93% [88%, 98%] | 77% [69%, 84%] |

What each step adds, in percentage points, on the same questions:

| step | hit@1 | hit@6 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| re-ranking added to vector search | +14 [+2, +25] | +5 [-3, +12] | +5 [-1, +11] | +12 [+4, +20] |

hit@6 by the language of the question:

| mode | en (n=88) |
| --- | --- |
| vector | 85% [77%, 92%] |
| vector_rerank | 90% [83%, 95%] |

## Answering or refusing

Language model: Qwen3-14B-Q4_K_M. 108 questions. These numbers need no judge.

|  | share | count |
| --- | --- | --- |
| wrong refusals: answerable, but refused | 9% [3%, 16%] | 8 of 88 |
| … although the right passage was there | 8% [3%, 14%] | 6 of 79 |
| … when the right passage was missing | 22% [0%, 56%] | 2 of 9 |
| unanswerable, but answered | 0% [0%, 16%]\* | 0 of 20 |
| … question near the topic | 0% [0%, 23%]\* | 0 of 13 |
| … question on another topic | 0% [0%, 35%]\* | 0 of 7 |
| statements removed because no quote was verbatim | 6% [2%, 12%] | 10 of 166 |
| statements removed because the quote does not prove them | 1% [0%, 2%] | 1 of 156 |
| statements marked as only partly proven | 12% [7%, 17%] | 18 of 155 |

Median time per question: 20.28 s for search, 11.9 s for the language model; slowest 41.85 s and 26.7 s. One question at a time. The times depend on the machine that ran 'evaluate answers'.

## Quality of the answers

Judged by another language model, Mistral-Small-3.2-24B-Instruct-2506-Q4_K_M, not by a person. Correctness only covers answerable questions that were answered. The planted errors are the same statements with one number changed; they show how far the judge can be trusted with numbers, not with subtler mistakes.

|  | share | count |
| --- | --- | --- |
| statements fully supported by their quotes | 87% [81%, 92%] | 135 of 155 |
| statements partly supported | 10% [6%, 15%] | 16 of 155 |
| statements not supported | 3% [1%, 5%] | 4 of 155 |
| answers correct | 78% [68%, 86%] | 62 of 80 |
| answers incomplete | 14% [6%, 21%] | 11 of 80 |
| answers wrong | 9% [4%, 15%] | 7 of 80 |
| planted errors noticed by the judge | 84% [65%, 100%] | 16 of 19 |
