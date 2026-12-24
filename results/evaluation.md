# Evaluation

> **Checked by language models only.** Several models have checked the test questions, their expected answers and the lists of correct passages. No person has. Models overlook errors, so these numbers are estimates.

Written by `agent-ops evaluate report`. Square brackets: 95 % interval from 10 000 bootstrap resamples of the questions. \* Wilson interval, because resampling says nothing if all values are equal.

## Finding the right passage

86 answerable questions. hit@k: a correct passage is among the first k. The language model sees the first 6. Embeddings: BAAI/bge-m3, re-ranker: BAAI/bge-reranker-v2-m3.

| mode | hit@1 | hit@6 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| keyword | 12% [6%, 19%] | 33% [23%, 43%] | 43% [33%, 53%] | 20% [13%, 27%] |
| vector | 67% [57%, 77%] | 92% [86%, 98%] | 97% [92%, 100%] | 76% [69%, 84%] |
| vector_rerank | 74% [65%, 84%] | 94% [88%, 99%] | 98% [94%, 100%] | 83% [76%, 89%] |
| hybrid | 35% [24%, 45%] | 67% [58%, 77%] | 85% [77%, 92%] | 48% [39%, 56%] |
| hybrid_rerank | 72% [63%, 81%] | 94% [88%, 99%] | 98% [94%, 100%] | 82% [75%, 88%] |

What each step adds, in percentage points, on the same questions:

| step | hit@1 | hit@6 | hit@10 | MRR@10 |
| --- | --- | --- | --- | --- |
| vector search added to keyword search | +23 [+14, +33] | +35 [+23, +45] | +42 [+30, +53] | +28 [+22, +34] |
| keyword search added to vector search | -33 [-44, -21] | -24 [-35, -15] | -12 [-20, -5] | -29 [-37, -20] |
| re-ranking added to vector search | +7 [-1, +15] | +2 [-3, +8] | +1 [+0, +3] | +7 [+1, +13] |
| re-ranking added to both | +37 [+26, +49] | +27 [+16, +37] | +13 [+6, +21] | +34 [+26, +43] |
| keyword search added to vector search with re-ranking | -2 [-6, +0] | +0 (no question changed) | +0 [-3, +3] | -1 [-3, +0] |
| everything compared with vector search | +5 [-3, +13] | +2 [-3, +8] | +1 [-2, +5] | +6 [+0, +12] |

hit@6 by the language of the question:

| mode | en (n=86) |
| --- | --- |
| keyword | 33% [23%, 43%] |
| vector | 92% [86%, 98%] |
| vector_rerank | 94% [88%, 99%] |
| hybrid | 67% [58%, 77%] |
| hybrid_rerank | 94% [88%, 99%] |

## Answering or refusing

Language model: Qwen3-14B-Q4_K_M. 106 questions. These numbers need no judge.

|  | share | count |
| --- | --- | --- |
| wrong refusals: answerable, but refused | 9% [3%, 16%] | 8 of 86 |
| … although the right passage was there | 4% [0%, 9%] | 3 of 81 |
| … when the right passage was missing | 100% [57%, 100%]\* | 5 of 5 |
| unanswerable, but answered | 0% [0%, 16%]\* | 0 of 20 |
| … question near the topic | 0% [0%, 22%]\* | 0 of 14 |
| … question on another topic | 0% [0%, 39%]\* | 0 of 6 |
| statements removed because no quote was verbatim | 2% [0%, 4%] | 2 of 133 |
| statements removed because the quote does not prove them | 0% [0%, 3%]\* | 0 of 131 |
| statements marked as only partly proven | 15% [9%, 22%] | 20 of 131 |

Median time per question: 1.86 s for search, 7.9 s for the language model; slowest 4.49 s and 18.0 s. One question at a time. The times depend on the machine that ran 'evaluate answers'.

## Quality of the answers

Judged by another language model, Mistral-Small-3.2-24B-Instruct-2506-Q4_K_M, not by a person. Correctness only covers answerable questions that were answered. The planted errors are the same statements with one number changed; they show how far the judge can be trusted with numbers, not with subtler mistakes.

|  | share | count |
| --- | --- | --- |
| statements fully supported by their quotes | 85% [80%, 91%] | 112 of 131 |
| statements partly supported | 14% [8%, 20%] | 18 of 131 |
| statements not supported | 1% [0%, 2%] | 1 of 131 |
| answers correct | 63% [53%, 73%] | 49 of 78 |
| answers incomplete | 27% [18%, 37%] | 21 of 78 |
| answers wrong | 10% [4%, 18%] | 8 of 78 |
| planted errors noticed by the judge | 84% [70%, 96%] | 26 of 31 |
