# Evaluation

> **Checked by language models only.** Several models have checked the test questions, their expected answers and the lists of correct passages. No person has. Models overlook errors, so these numbers are estimates.

Written by `agent-ops evaluate report`. Square brackets: 95 % interval from 10 000 bootstrap resamples of the questions. \* Wilson interval, because resampling says nothing if all values are equal.

## Finding the right passage

80 answerable questions. hit@k: a correct passage is among the first k. The language model sees the first 6. Embeddings: BAAI/bge-m3, re-ranker: BAAI/bge-reranker-v2-m3.

| mode | hit@1 | hit@6 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| keyword | 11% [5%, 19%] | 34% [24%, 45%] | 42% [31%, 54%] | 19% [13%, 27%] |
| vector | 72% [62%, 82%] | 92% [86%, 98%] | 96% [91%, 100%] | 80% [73%, 87%] |
| vector_rerank | 76% [66%, 85%] | 94% [88%, 99%] | 98% [94%, 100%] | 84% [77%, 91%] |
| hybrid | 35% [25%, 45%] | 66% [55%, 76%] | 84% [75%, 91%] | 47% [38%, 56%] |
| hybrid_rerank | 74% [64%, 84%] | 94% [88%, 99%] | 98% [94%, 100%] | 83% [76%, 89%] |

What each step adds, in percentage points, on the same questions:

| step | hit@1 | hit@6 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| vector search added to keyword search | +24 [+15, +34] | +32 [+21, +44] | +41 [+29, +54] | +28 [+21, +35] |
| keyword search added to vector search | -38 [-49, -26] | -26 [-38, -15] | -12 [-21, -5] | -33 [-41, -24] |
| re-ranking added to vector search | +4 [-4, +11] | +1 [-4, +6] | +1 [+0, +4] | +4 [-1, +10] |
| re-ranking added to both | +39 [+28, +50] | +28 [+16, +39] | +14 [+6, +22] | +36 [+27, +44] |
| keyword search added to vector search with re-ranking | -2 [-6, +0] | +0 (no question changed) | +0 [-4, +4] | -1 [-3, +0] |
| everything compared with vector search | +1 [-6, +9] | +1 [-4, +6] | +1 [-2, +5] | +3 [-2, +8] |

hit@6 by the language of the question:

| mode | en (n=80) |
| --- | --- |
| keyword | 34% [24%, 45%] |
| vector | 92% [86%, 98%] |
| vector_rerank | 94% [88%, 99%] |
| hybrid | 66% [55%, 76%] |
| hybrid_rerank | 94% [88%, 99%] |

## Answering or refusing

Language model: Qwen3-14B-Q4_K_M. 100 questions. These numbers need no judge.

|  | share | count |
| --- | --- | --- |
| wrong refusals: answerable, but refused | 10% [4%, 18%] | 8 of 80 |
| … although the right passage was there | 4% [0%, 9%] | 3 of 75 |
| … when the right passage was missing | 100% [57%, 100%]\* | 5 of 5 |
| unanswerable, but answered | 0% [0%, 16%]\* | 0 of 20 |
| … question near the topic | 0% [0%, 22%]\* | 0 of 14 |
| … question on another topic | 0% [0%, 39%]\* | 0 of 6 |
| statements removed because no quote was verbatim | 2% [0%, 4%] | 2 of 126 |

Median time per question: 1.83 s for search, 7.2 s for the language model; slowest 4.49 s and 22.4 s. One question at a time. The times depend on the machine that ran 'evaluate answers'.

## Quality of the answers

Judged by another language model, Mistral-Small-3.2-24B-Instruct-2506-Q4_K_M, not by a person. Correctness only covers answerable questions that were answered. The planted errors are the same statements with one number changed; they show how far the judge can be trusted with numbers, not with subtler mistakes.

|  | share | count |
| --- | --- | --- |
| statements fully supported by their quotes | 86% [80%, 93%] | 107 of 124 |
| statements partly supported | 14% [7%, 20%] | 17 of 124 |
| statements not supported | 0% [0%, 3%]\* | 0 of 124 |
| answers correct | 62% [51%, 74%] | 45 of 72 |
| answers incomplete | 31% [21%, 42%] | 22 of 72 |
| answers wrong | 7% [1%, 14%] | 5 of 72 |
| planted errors noticed by the judge | 90% [79%, 100%] | 28 of 31 |
