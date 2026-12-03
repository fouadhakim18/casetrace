---
title: CaseTrace
emoji: 🗂️
colorFrom: blue
colorTo: yellow
sdk: docker
app_port: 7860
pinned: false
---

# CaseTrace

**Find the inconsistencies in a claim dossier, and show each one on the page it comes from.**

Author: **MAROC Abdelhakim Fouad** · v2, November 2026

CaseTrace reads the documents of an insurance-claim dossier (declaration, expert report, estimate, invoice…), in
French or English, and reports contradictions, arithmetic errors, duplicate invoices, missing attachments and
impossible chronologies. Every finding links to the exact passage, highlighted on the PDF page. A person makes the
final decision; CaseTrace never declares fraud or decides coverage.

The project is also an experiment: **when does an agent pay for itself?** It compares five ways of doing the same
job on a 200-dossier benchmark, with their cost.

| Method | Model calls | Idea |
|---|---:|---|
| **Hybrid** | 2 | the model *reads* (facts + exact quotes), code *computes* (dates, sums, duplicates), the model *reviews* each candidate |
| Hybrid without review | 1 | ablation |
| Hybrid without code checks | 2 | ablation: the model compares the facts itself |
| Agents | 3–6 | investigator with tools (search, read page, calculate), then a verifier, one revision |
| Single-pass RAG | 1 | top passages, one answer |
| Rules only | 0 | regex extraction + the same code checks; needs no key |

## Results

Measured numbers live in [`docs/RESULTS.md`](docs/RESULTS.md), generated from `artifacts/benchmark.json`, and in the
**Benchmark** tab of the interface. Nothing in this README is typed by hand from memory: if a method has not been
run, the results file says so.

What is already measured without any model (160 held-out dossiers):

- **Regex rules break on new wording.** The rules-only pipeline scores F1 0.98 on documents worded like the ones it
  was written for and 0.00 on documents worded differently (0.70 overall). This is the case for using a language
  model to read.
- **Fusing rankers did not help.** BM25 alone ranks the right document first for 62.7% of queries, against 51.3% for
  BM25 fused with TF-IDF vectors, so BM25 is the default.
- **Labels and checks agree.** Feeding the generator's own facts to the code checks reproduces all 184 planted
  problems of the test split with no false alarm. This validates the answer key, not a method.

## The benchmark

`python scripts/generate_benchmark.py` writes 200 fictional dossiers (about 1,000 PDFs) from a fixed seed.

- Each dossier is first consistent; 0 to 3 problems are then planted in individual documents, so the answer key is
  known by construction (5 kinds, 11 subtypes).
- Harmless look-alikes test for false alarms: a labelled invoice copy, a one-cent VAT rounding, an abbreviated
  name, a commercial discount. Documents also carry distractor dates and amounts.
- **Split.** D000–D039 are the development set: prompts and rules were written against them. D040–D199 are held
  out. Half of the held-out dossiers use a second wording family (other titles, labels and sentence structure) that
  never appears in development.
- **Scoring.** A finding matches a planted problem when the kind is equal and it cites one of the documents
  involved. Precision, recall and F1 are micro-averaged with a bootstrap interval; cost is calls and tokens per
  dossier.

Limits, stated plainly: the documents are generated from templates, not real claims; PDFs are text-based (no OCR);
one model per run; the wording families were written by the same author.

## Run it

Python 3.10+ (3.12 tested). No Node build step.

**Windows:** double-click `setup.cmd`, copy `.env.example` to `.env` and add a key, then `start.cmd`.

**Linux / macOS:**

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # add a key: Groq, Mistral, Gemini, or point to a local Ollama
python scripts/generate_benchmark.py
python run.py                 # http://127.0.0.1:8768
```

In the interface: **Load sample dossiers**, pick one, choose a method, **Investigate**. Click a quoted passage to
see it highlighted on the page. Without a key, "Rules only" still works.

### Evaluate

```bash
python scripts/test.py                               # unit and API tests (no model call)
python scripts/evaluate.py                           # no-model baselines + retrieval, free
python scripts/evaluate.py --live --split demo       # 8 sample dossiers, also recorded for replay
python scripts/evaluate.py --live                    # full held-out split, every method
python scripts/make_report.py                        # docs/RESULTS.md + figures
```

Runs are resumable (finished dossiers are skipped, failed ones retried) and model answers are cached on disk, so
re-scoring costs nothing. A full run is roughly 1,600 model calls: use a provider whose free tier allows it
(see `.env.example`), or `--limit N` for an evenly spaced subset.

### Provider behaviour

Any OpenAI-compatible endpoint works. On HTTP 429 or 5xx the client waits for the delay the API asks for and
retries (3 times by default); an optional second endpoint takes over if the first stays down, and the switch is
written in the run's trace. Strict JSON schema is used when the endpoint accepts it, JSON mode with local
validation otherwise. Keys never reach the browser.

### Public demo (Hugging Face Space)

The repository is a ready Docker Space. Set the variable `CASETRACE_PUBLIC_DEMO=1`: uploads and model calls are
disabled, visitors can run "Rules only" and open the recorded runs saved by `evaluate.py --split demo`.

### Déploiement AWS

The same public demo runs on Amazon ECS Express Mode (Fargate), described with AWS CDK in [`infra/`](infra/README.md).
`bash infra/deploy.sh` builds the image, deploys the stack and prints the HTTPS URL; `bash infra/destroy.sh`
removes everything that costs money. Prerequisites, created resources and costs are in
[`infra/README.md`](infra/README.md).

## Code map

```text
casetrace/
  workflows/     hybrid.py · agents.py · baseline.py (LangGraph graphs) · common.py (prompts)
  rules.py       deterministic checks on extracted facts; date and amount parsing (FR/EN)
  heuristics.py  regex fact extraction (the no-model baseline)
  provider.py    retries, fallback, cache, structured output
  retrieval.py   BM25, TF-IDF vectors in FAISS, rank fusion
  documents.py   PDF parsing, exact-quote validation, page rendering, quote location
  bench/         generator.py · dataset.py · scoring.py
  app.py         FastAPI API        store.py  SQLite persistence
static/          interface (plain JS, no dependency)
scripts/         generate_benchmark.py · evaluate.py · make_report.py · test.py
demo_cases/      8 sample dossiers with their answer keys
docs/            TECHNICAL_REPORT.md · RESULTS.md · DEMARRAGE_FR.md
```

More detail on design choices and limitations: [`docs/TECHNICAL_REPORT.md`](docs/TECHNICAL_REPORT.md).
License: MIT.
