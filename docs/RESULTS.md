# Measured results

Generated from `artifacts/benchmark.json` (2026-11-16T09:02 UTC). Every number is copied from that file.

Benchmark: 200 synthetic dossiers (seed 2026); 40 development, 160 held-out test. All tables use the held-out test split unless stated.

## Overall

| Model | Method | Dossiers | Failed | Precision | Recall | F1 | F1 95% interval | Fully right | Clean dossiers with a false alarm | Quotes found | Calls | Tokens |
|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|
| no-model | Rules only (regex, no model) | 160 | 0 | 0.981 | 0.549 | 0.704 | 0.62 to 0.78 | 66.2% | 2.1% | 100.0% | 0.0 | 0 |
| no-model | Perfect extraction + code checks (label check) | 160 | 0 | 1.000 | 1.000 | 1.000 | 1.00 to 1.00 | 100.0% | 0.0% | 100.0% | 0.0 | 0 |
| openai_gpt-oss-120b | Hybrid | 22 | 0 | 0.950 | 1.000 | 0.974 | 0.93 to 1.00 | 95.5% | 0.0% | 100.0% | 2.18 | 8609 |
| openai_gpt-oss-120b | Single-pass RAG | 34 | 0 | 0.719 | 0.719 | 0.719 | 0.60 to 0.84 | 61.8% | 15.4% | 100.0% | 1.0 | 3493 |

The "label check" row feeds the generator's own facts to the code checks. It is not a method; it verifies that the answer key and the checks agree.

## Familiar wording against unseen wording (F1)

| Model | Method | Wording also in dev | Wording only in test |
|---|---|---:|---:|
| no-model | Rules only (regex, no model) | 0.976 (n=86) | 0.000 (n=74) |
| openai_gpt-oss-120b | Hybrid | 0.947 (n=9) | 1.000 (n=13) |
| openai_gpt-oss-120b | Single-pass RAG | 0.706 (n=15) | 0.733 (n=19) |

## Recall by kind of problem

| Model | Method | contradiction | arithmetic | duplicate | missing_information | timeline |
|---|---|---:|---:|---:|---:|---:|
| no-model | Rules only (regex, no model) | 0.44 (n=32) | 0.54 (n=46) | 0.58 (n=48) | 0.62 (n=26) | 0.56 (n=32) |
| openai_gpt-oss-120b | Hybrid | 1.00 (n=3) | 1.00 (n=5) | 1.00 (n=2) | 1.00 (n=3) | 1.00 (n=6) |
| openai_gpt-oss-120b | Single-pass RAG | 1.00 (n=4) | 0.58 (n=12) | 0.75 (n=4) | 0.25 (n=4) | 1.00 (n=8) |

## False positives per dossier, by harmless look-alike present

| Model | Method | invoice_discount | labelled_copy | name_abbreviation | no_trap | vat_rounding |
|---|---|---:|---:|---:|---:|---:|
| no-model | Rules only (regex, no model) | 0.031 | 0.0 | 0.0 | 0.019 | 0.0 |
| openai_gpt-oss-120b | Hybrid | 0.0 | 0.0 | 0.0 | 0.0 | 0.25 |
| openai_gpt-oss-120b | Single-pass RAG | 0.25 | 0.182 | 0.5 | 0.167 | 0.5 |

## Retrieval (document-level, test split)

| Ranker | Queries | Recall@1 | Recall@3 | MRR |
|---|---:|---:|---:|---:|
| fusion | 614 | 0.513 | 0.967 | 0.736 |
| bm25 | 614 | 0.627 | 0.989 | 0.802 |
| lexical | 614 | 0.459 | 0.925 | 0.694 |

## Protocol

- **objective**: Check the dossier for contradictions between documents, arithmetic errors, duplicate invoices, announced attachments that are missing and impossible chronologies. Cite exact source passages.
- **matching**: A finding matches a labelled anomaly when kind is equal and it cites one of the documents involved (kind only for missing_information). One-to-one matching; unmatched findings are false positives.
- **splits**: dev = dossiers D000-D039 (prompts and rules were written against these). test = D040-D199, held out. Half of test uses wording family B, which never appears in dev.
- **confidence**: 95% bootstrap interval over dossiers (1000 resamples) on micro-F1.

## Figures

![f1_by_method.png](f1_by_method.png)
![cost_quality.png](cost_quality.png)
