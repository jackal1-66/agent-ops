# agent-ops

[![checks](https://github.com/jackal1-66/agent-ops/actions/workflows/ci.yml/badge.svg)](https://github.com/jackal1-66/agent-ops/actions/workflows/ci.yml)

A local assistant for the support team of a small Swiss electricity supplier. It answers questions about electricity supply law in
German, French and English. Every statement of an answer carries a quote from an official document, and a program checks that the quote
really stands there. If the documents do not answer a question, it says so.

```console
$ agent-ops ask "For how many days must a smart meter store the load profiles?"
A smart meter must store load profiles for at least 60 days. [1]

[1] StromVV, Art. 8adecies: Intelligente Messsysteme (3. Kapitel: Netznutzung > 1c. Abschnitt: Intelligente Mess-, Steuer- und Regelsysteme)
    «2. Lastgänge mit einer Periode von fünfzehn Minuten ermittelt und mindestens sechzig Tage speichert,»
    https://www.fedlex.admin.ch/eli/cc/2008/226/20270101/de#art_8_a_decies

$ agent-ops ask "What is the capital of Australia?"
The available documents do not contain an answer to this question.
```

The quote stays in the language of the source: here the ordinance says "and stores them for at least sixty days".

## How it works

```
 Fedlex, ElCom          PostgreSQL + pgvector                        language model
┌──────────────┐ parse ┌─────────────────────┐ vector              ┌──────────────┐  check   answer with
│ XML PDF HTML ├──────►│ documents, sections │ search ─► re-rank ─►│ statements + ├─ quotes ─► citations,
└──────────────┘ embed │ chunks, vectors     │                     │ quotes       │          or a refusal
                       └─────────────────────┘                     └──────────────┘
```

1. **Documents** are split where their authors split them: by article, numbered chapter or FAQ question. Only long sections are cut further.
2. **Search** compares vectors from a multilingual model, so that an English question finds a German article. A second model then reads the question
   together with each candidate and sorts them again. Of a section that was found in several languages, only the best version is kept.
3. **Answers**: the language model sees the best six passages and returns statements with literal quotes, in a fixed JSON form.
4. **Check**: a statement stays only if one of its quotes is found word for word in the passage that it names. If none stays, the assistant refuses.
   This proves that the source exists and says these words, not that the statement follows from them.
5. **Proof**: the language model then judges each statement against its quotes alone. If they do not prove it, the statement is removed; if they prove only a part,
   it is kept and marked "(only partly proven by the quote)". This catches wrong citations, but not all of them, so people should still read the quote.

Everything runs on one machine. No question leaves it.

| Task | Model | Licence |
| --- | --- | --- |
| Vectors | [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3) | MIT |
| Re-ranking | [BAAI/bge-reranker-v2-m3](https://huggingface.co/BAAI/bge-reranker-v2-m3) | Apache-2.0 |
| Answers | [Qwen3-14B](https://huggingface.co/Qwen/Qwen3-14B-GGUF), 4-bit, in [llama.cpp](https://github.com/ggml-org/llama.cpp) | Apache-2.0 |

The language model sits behind one interface, `LanguageModel` in `src/agent_ops/llm.py`. Any server that speaks the chat completions protocol
and supports JSON schemas works by changing three settings.

## Documents

`src/agent_ops/sources.yaml` lists 55 files with address, date and licence: the Electricity Supply Act (StromVG, SR 734.7) and Ordinance
(StromVV, SR 734.71) in German and French, and directives, notices, FAQs and web pages of the regulator ElCom in German, French and, in part, English.

- The act and the ordinance are not protected by copyright (Art. 5 CopA). Fedlex has no English version of either.
- ElCom's texts are under the [terms of admin.ch](https://www.admin.ch/gov/en/start/terms-and-conditions.html), which require written consent for reproduction. This repository
  therefore contains only their addresses. Ask ElCom before you make copies available to others.
- The versions are fixed in `sources.yaml`. **The act and the ordinance are the versions in force from 1 January 2027**, so answers describe the law of 2027,
  not that of 2026. ElCom's guidance can lag behind: its FAQ 6.10 states a share of two thirds that the ordinance now only requires from 2030.

## Set up

You need Linux, Python 3.12, about 25 GB of disk space and, for reasonable speed, about 20 GB of GPU memory (the models can be spread over two cards).

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install torch --index-url https://download.pytorch.org/whl/cpu   # or the index for your GPU
pip install -c constraints.txt -e ".[dev,models]"   # the exact versions that were tested
```

Large files go to `./data`, which can be a link to a bigger disk. PostgreSQL 17 with pgvector must be on the `PATH` (for example
`micromamba create -n pg -c conda-forge postgresql=17 pgvector`, then set `PG_BIN` to its `bin` folder):

```bash
mkdir -p data
./scripts/postgres.sh init      # private server on 127.0.0.1:55432, writes .env with random passwords
agent-ops migrate
agent-ops fetch                 # 11 MB of documents
agent-ops fetch-models          # 5 GB
agent-ops ingest
```

The language model needs `llama-server` and the file `Qwen3-14B-Q4_K_M.gguf` (9 GB). `./scripts/llm.sh` describes its variables. Copy the key it creates
into `.env`:

```bash
LLAMA_SERVER=/path/to/llama-server LLM_MODEL=/path/to/Qwen3-14B-Q4_K_M.gguf ./scripts/llm.sh start
echo "AGENT_OPS_LLM_API_KEY=$(cat data/run/llm-key)" >> .env
```

## Use

```bash
agent-ops ask "How much does a smart meter cost?"
agent-ops search "smart meter data protection" --mode vector
agent-ops serve                 # http://127.0.0.1:58000, documentation at /docs
curl -s 127.0.0.1:58000/ask -H 'content-type: application/json' -d '{"question": "May my consumption be estimated?"}'
```

The service has no login. By default it only listens on 127.0.0.1, and it must not be opened to a network as it is.

## Run it on Kubernetes

The same service with everything around it, on a local cluster with three nodes: PostgreSQL with a standby and tested backups, the models in servers of their
own, metrics, traces, network rules. Terraform installs all of it, and [docs/design.md](docs/design.md) says what this adds, what it costs, and what a public cloud would change.

You need Linux, Docker, about 40 GB of disk space, 32 GB of memory and as many cores as possible. Where containers do not work without root, `scripts/vm.sh`
starts a virtual machine with Docker (it needs access to `/dev/kvm`, and QEMU).

```bash
./scripts/tools.sh              # kind, kubectl, helm, terraform, k6, with checked checksums
./scripts/cluster.sh create     # three nodes, and a registry on 127.0.0.1:5001
./scripts/images.sh             # builds the images; downloads 5 GB of models the first time
./scripts/deploy.sh apply       # Terraform; creates missing passwords in .env, which git ignores
./scripts/smoke_test.sh         # does it answer, and are the doors closed?

. scripts/env.sh                # kubectl and helm for this shell
kubectl -n agent-ops get pods
curl -s -H 'Host: agent-ops.localhost' 127.0.0.1:58088/ask -H 'content-type: application/json' -d '{"question": "May my consumption be estimated?"}'

./scripts/deploy.sh destroy     # removes everything that Terraform made
./scripts/cluster.sh delete     # removes the cluster
```

Grafana is at `http://grafana.localhost:58088` (user `admin`, password in `.env`), Jaeger at `http://jaeger.localhost:58088`.

**The answers are much worse than in the evaluation below:** the right passages are found just as often, but the language model refuses many questions that it could
answer, answers some that it should refuse, and is wrong more often. There is no GPU here, so a small model, [Qwen3-4B](https://huggingface.co/Qwen/Qwen3-4B-GGUF) with 4 bits, replaces the one with 14 billion
parameters, and only 20 passages are re-ranked instead of 40. [results/kubernetes/](results/kubernetes/evaluation.md) has the same evaluation for this
deployment (`scripts/evaluate_in_cluster.sh`). Without a GPU an answer takes about a minute or more.

What happens when something goes wrong, measured under a steady load of searches ([all results](results/operations/README.md), made by `scripts/operations.py` and `scripts/restore_test.sh`):

| Event | Failed requests |
| --- | --- |
| new version, then `helm rollback` | 0 of 799 |
| new version that does not start | 0 of 599 |
| a pod of the service is killed | 1 of 359 |
| the database primary is killed; the standby takes over | 303 of 599, all in the first 37 seconds |
| a node is lost, with the database primary | 643 of 1439, all in the first 80 seconds |
| load rises from 5 to 12 requests per second | 0 of 2669, but slow until more pods run |
| load rises to 20, more than this computer can carry | 225 of 3149 |

A restored backup was ready after 51 seconds and equal to the original in all tables.

CI runs the same scripts on a new cluster for every push, with a fake model that gives fixed answers: it tests the deployment, not the model.

## Develop

```bash
./scripts/check.sh              # ruff, mypy --strict, pytest; the same as in CI
```

Tests that need PostgreSQL or the models are skipped, and listed, unless you turn them on:

```bash
set -a; . ./.env; set +a        # contains AGENT_OPS_TEST_DATABASE_URL
AGENT_OPS_TEST_MODELS=1 ./scripts/check.sh
```

`scripts/check_gpu.py` compares GPU results with the CPU. Run it on every new card or driver: a wrong build can run without an error message.

## Evaluation

`eval/questions.yaml` holds 106 questions in English, 20 of which the documents do not answer. **Several language models have checked them,
no person has**, so this page quotes no scores; the estimates are in [results/evaluation.md](results/evaluation.md).

`eval/fresh_questions.yaml` holds 108 more, checked in the same way. They were written after the design was finished, and the rules for using them
were fixed before the first run. [results/fresh/](results/fresh/) has their results and a [comparison](results/fresh/comparison.md) with the
version that still had a keyword search. Its times are long because the search ran on the CPU, with both versions at once.

```bash
agent-ops evaluate search       # is the right passage found, with and without re-ranking?
agent-ops evaluate answers      # wrong refusals, answers without a source
agent-ops evaluate judge        # a model of another family grades the answers (second server, see .env.example)
agent-ops evaluate report       # tables with bootstrap intervals, and a sheet for checking by hand
agent-ops evaluate compare --before DIR   # two versions on the same questions, with a sign test
```

Complete runs, with answers and quotes, go to `data/evaluation/` and stay out of the repository, because quotes from ElCom may not be
published without its consent. `results/` holds only numbers, verdicts and the identifiers of the cited sections. `review_sheet.csv` in
`data/evaluation/` is the sheet for checking by hand.

## Limits

- It is not legal advice, and it knows only the 55 documents: no tariffs of single suppliers, no contracts, no cantonal rules.
- Questions in German and French work too, but the evaluation only covers English ones.
- A literal quote can still be misread. The language model sometimes picks a true sentence that answers a neighbouring question, and step 5 overlooks some of these cases:
  it is the same model that wrote the answer.
- Questions are stored with their answers in the table `requests`. Delete them according to your own rules on data protection.

Parts of this project were developed with the help of LLMs, including Claude Opus 5.6 and Claude Sonnet 5.6.

## Licence

The code is under the [MIT licence](LICENSE). The documents that it downloads are not part of it, see [Documents](#documents).
