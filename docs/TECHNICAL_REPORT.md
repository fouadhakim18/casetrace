# CaseTrace v2 — technical report

Author: MAROC Abdelhakim Fouad. Results are in [`RESULTS.md`](RESULTS.md); this document explains the design.

## 1. Question

Version 1 compared a two-agent workflow with single-pass RAG on three hand-written dossiers and found that the
agents cost three times more without finding more. Three dossiers cannot support any conclusion, and the documents
were `field: value` lines that a regex solved. Version 2 asks the question properly: **on a task that mixes reading
and computing, which division of labour between a language model and ordinary code gives the best findings per
token?**

## 2. Methods compared

All methods receive the same policy prompt (definitions of the five issue kinds and of what is *not* an issue) and
return the same `Report` schema. Every citation is checked against the source text.

- **Single-pass RAG.** BM25 retrieves six passages; one call writes the report.
- **Agents.** A LangGraph loop: the investigator chooses one action per call (`search`, `read_page`, `calculate`,
  `finish`; at most three tool actions), a verifier re-reads the cited pages and assesses each finding, and one
  revision is allowed.
- **Hybrid.** A linear LangGraph: `extract` (one call: facts with value, exact quote, page) → `ground` (facts whose
  quote is not in the document are discarded) → `check` (code: date equality, policy numbers, claimed amount
  against invoice total, line sums, VAT, totals, duplicate invoice numbers, announced attachments, chronology) →
  `review` (one call: confirm or dismiss each candidate against the full text, add what the checks cannot see) →
  report assembled in code.
- **Ablations.** Hybrid without the review call; hybrid where the model compares the extracted facts instead of the
  code checks.
- **Rules only.** The same checks on facts extracted by regular expressions.

Design choices worth defending:

- *Arithmetic and date comparison are done in code.* They are exact, free and reproducible; a model is used where
  wording varies.
- *Grounding before checking.* A fact with an invented quote never reaches a check, so every candidate carries
  citations that exist.
- *Silence is not dismissal.* A candidate the reviewer does not mention stays in the report.
- *One-cent tolerance* on amounts, so rounding is not reported as an error.

## 3. Benchmark

See the README for the construction. Points that matter for validity:

- The answer key is known by construction, and a label check (generator facts → code checks) reproduces it
  exactly, so labels and checks are consistent.
- Development and test dossiers are disjoint, and prompts and rules were written looking at development dossiers
  only. The second wording family exists only in the test split and the regular expressions were not adjusted to
  it; this is why the rules-only baseline collapses there.
- Anomalies are independent by design (one per kind per dossier at most), which makes matching unambiguous but is
  simpler than real files.

## 4. Metrics

Micro precision, recall and F1 over planted problems, with a 95% bootstrap interval over dossiers; share of
dossiers answered exactly; share of clean dossiers with at least one false alarm; false positives per dossier by
look-alike present; share of findings whose quotes exist; calls, tokens and seconds per dossier; a kind-agnostic
detection recall (the problem was pointed at, whatever label was chosen).

## 5. Limitations

- Synthetic, template-based documents written by one author; results will not transfer directly to real claims.
- Text PDFs only; scanned documents need OCR, which is not implemented.
- The hybrid checks cover the five kinds of the benchmark. A real deployment would meet issues outside this list;
  only the review step can add them.
- The rules-only baseline was written by the author of the first wording family, so its score on that family is an
  upper bound for regexes rather than a typical one.
- Temperature 0 and one trial per dossier by default; `--trials` measures run-to-run variation at extra cost.
- Model responses are cached; delete `data/llm_cache.sqlite3` to force fresh calls.

## 6. Reproducing

`python scripts/generate_benchmark.py && python scripts/evaluate.py --live && python scripts/make_report.py`.
Raw per-dossier rows are in `artifacts/runs/<model>/<method>.jsonl`.
