"""Run the benchmark and save measured results. Nothing here invents or substitutes a result.

Examples
--------
    python scripts/evaluate.py                      # no key needed: rules-only baseline + retrieval
    python scripts/evaluate.py --live --limit 6     # small live run on the configured model
    python scripts/evaluate.py --live               # full held-out test split, all model modes
    python scripts/evaluate.py --live --modes hybrid,baseline --split dev

Runs are resumable: every finished dossier is appended to
``artifacts/runs/<model>/<mode>.jsonl`` and skipped next time; failed dossiers are retried.
Model responses are cached on disk, so re-scoring costs no tokens.
"""
import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from casetrace.bench.dataset import BENCHMARK_DIR, load_split, write_benchmark  # noqa: E402
from casetrace.bench.scoring import aggregate, score_report  # noqa: E402
from casetrace.config import settings  # noqa: E402
from casetrace.provider import ProviderError  # noqa: E402
from casetrace.retrieval import METHODS, Index  # noqa: E402
from casetrace.workflows import DEFAULT_OBJECTIVE, run_workflow  # noqa: E402

ARTIFACTS = ROOT / 'artifacts'
FREE_MODES = ('offline', 'oracle')
LIVE_MODES = ('baseline', 'hybrid', 'hybrid_no_llm_review', 'hybrid_no_rules', 'agents')
# Dossiers whose full traces are saved for the interface's replay mode (see demo_cases/).
DEMO_IDS = ('D003', 'D009', 'D012', 'D019', 'D043', 'D049', 'D052', 'D071')


class Tee:
    """Print to the console and to a log file at the same time."""

    def __init__(self, *streams):
        self.streams = streams

    def write(self, text):
        for stream in self.streams:
            stream.write(text)
            stream.flush()

    def flush(self):
        for stream in self.streams:
            stream.flush()


def tag_for(mode):
    return 'no-model' if mode in FREE_MODES else re.sub(r'[^A-Za-z0-9._-]+', '_', settings()['model'])


def sample(cases, limit):
    """Evenly spaced deterministic subset."""
    if not limit or limit >= len(cases):
        return cases
    step = len(cases) / limit
    return [cases[int(i * step)] for i in range(limit)]


def run_one(case, mode, trial):
    events = []
    row = {'case': case['id'], 'mode': mode, 'trial': trial, 'split': case['truth']['split'], 'lang': case['truth']['lang'],
           'template': case['truth']['template'], 'traps': case['truth']['traps'],
           'started_at': datetime.now(timezone.utc).isoformat()}
    start = time.perf_counter()
    try:
        outcome = run_workflow(case, DEFAULT_OBJECTIVE, mode, lambda *e: events.append(e), trial=trial)
        names = {d['id']: d['name'] for d in case['documents']}
        row.update(status='completed', score=score_report(outcome['report'], case), usage=outcome['usage'],
                   quotes_valid=sum(c['valid'] for c in outcome['citation_checks']), quotes_total=len(outcome['citation_checks']),
                   findings=[{'kind': f['kind'], 'title': f['title'],
                              'documents': sorted({names.get(c['document_id'], '?') for c in f['citations']})}
                             for f in outcome['report']['findings']])
    except Exception as exc:  # recorded as a failure, never replaced by another mode's output
        outcome = None
        row.update(status='failed', error=str(exc) if isinstance(exc, (ProviderError, ValueError)) else type(exc).__name__)
    row['elapsed_seconds'] = round(time.perf_counter() - start, 2)
    if case['id'] in DEMO_IDS and trial == 0 and mode != 'oracle':
        replay = {'case': case['id'], 'mode': mode, 'model': None if mode in FREE_MODES else settings()['model'],
                  'status': row['status'], 'error': row.get('error'), 'created_at': row['started_at'], 'result': outcome,
                  'events': [{'role': r, 'kind': k, 'message': m, 'data': d} for r, k, m, d in events]}
        path = ARTIFACTS / 'replay' / mode
        path.mkdir(parents=True, exist_ok=True)
        (path / f'{case["id"]}.json').write_text(json.dumps(replay, ensure_ascii=False), encoding='utf-8')
    return row


def run_mode(cases, mode, trials, max_failures):
    path = ARTIFACTS / 'runs' / tag_for(mode) / f'{mode}.jsonl'
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [json.loads(line) for line in path.read_text('utf-8').splitlines()] if path.exists() else []
    rows = [r for r in rows if r['status'] == 'completed']          # failed runs are retried
    done = {(r['case'], r['trial']) for r in rows}
    todo = [(c, t) for c in cases for t in range(trials) if (c['id'], t) not in done]
    print(f'[{mode}] {len(done)} already done, {len(todo)} to run', flush=True)
    failures = 0
    for number, (case, trial) in enumerate(todo, 1):
        row = run_one(case, mode, trial)
        if row['status'] == 'completed':
            failures = 0
            rows.append(row)
            path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
            s = row['score']
            print(f'[{mode}] {number}/{len(todo)} {case["id"]} tp={s["tp"]} fp={s["fp"]} fn={s["fn"]} '
                  f'tokens={row["usage"]["total_tokens"]} {row["elapsed_seconds"]}s', flush=True)
        else:
            failures += 1
            print(f'[{mode}] {number}/{len(todo)} {case["id"]} FAILED: {row["error"]}', flush=True)
            if failures >= max_failures:
                print(f'[{mode}] stopping after {failures} consecutive failures. Run the same command again later to resume.', flush=True)
                break


def retrieval_metrics(cases):
    """Document-level Recall@1, Recall@3 and MRR of each retrieval method."""
    out = {}
    for method in METHODS:
        hits1 = hits3 = reciprocal = total = 0
        for case in cases:
            index = Index(case['documents'], method=method)
            for query in case['truth']['retrieval_queries']:
                ranked = []
                for hit in index.search(query['query'], k=len(index.chunks)):
                    if hit['name'] not in ranked:
                        ranked.append(hit['name'])
                rank = ranked.index(query['expected_file']) + 1
                hits1 += rank == 1
                hits3 += rank <= 3
                reciprocal += 1 / rank
                total += 1
        out[method] = {'queries': total, 'recall_at_1': round(hits1 / total, 4), 'recall_at_3': round(hits3 / total, 4),
                       'mrr': round(reciprocal / total, 4)}
    return out


def summarise():
    """Rebuild artifacts/benchmark.json from every saved run file."""
    cases = {c['id']: c for c in load_split('all')}
    summary = {'generated_at': datetime.now(timezone.utc).isoformat(),
               'benchmark': json.loads((BENCHMARK_DIR / 'manifest.json').read_text('utf-8')),
               'protocol': {
                   'objective': DEFAULT_OBJECTIVE,
                   'matching': 'A finding matches a labelled anomaly when kind is equal and it cites one of the documents involved '
                               '(kind only for missing_information). One-to-one matching; unmatched findings are false positives.',
                   'splits': 'dev = dossiers D000-D039 (prompts and rules were written against these). test = D040-D199, held out. '
                             'Half of test uses wording family B, which never appears in dev.',
                   'confidence': '95% bootstrap interval over dossiers (1000 resamples) on micro-F1.'},
               'models': {}, 'retrieval': retrieval_metrics([c for c in cases.values() if c['truth']['split'] == 'test'])}
    for folder in sorted((ARTIFACTS / 'runs').iterdir()) if (ARTIFACTS / 'runs').exists() else []:
        modes = {}
        for path in sorted(folder.glob('*.jsonl')):
            rows = [json.loads(line) for line in path.read_text('utf-8').splitlines()]
            rows = [r for r in rows if r['case'] in cases]
            groups = {'test': [r for r in rows if r['split'] == 'test'], 'dev': [r for r in rows if r['split'] == 'dev'],
                      'test_seen_wording': [r for r in rows if r['split'] == 'test' and r['template'] == 'seen'],
                      'test_unseen_wording': [r for r in rows if r['split'] == 'test' and r['template'] == 'unseen']}
            modes[path.stem] = {name: aggregate(group) for name, group in groups.items() if group}
        summary['models'][folder.name] = modes
    (ARTIFACTS / 'benchmark.json').write_text(json.dumps(summary, indent=1), encoding='utf-8')
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--live', action='store_true', help='make real model calls with the provider configured in .env')
    parser.add_argument('--modes', default='', help='comma-separated modes (default: all free modes, plus all model modes with --live)')
    parser.add_argument('--split', default='test', choices=['test', 'dev', 'all', 'demo'])
    parser.add_argument('--limit', type=int, default=0, help='evenly spaced subset of the split (0 = everything)')
    parser.add_argument('--trials', type=int, default=1, help='repetitions per dossier for model modes')
    parser.add_argument('--log', default='', help='also append everything printed to this file')
    parser.add_argument('--max-failures', type=int, default=4, help='stop a mode after this many consecutive failures')
    args = parser.parse_args()
    if args.log:
        sys.stdout = Tee(sys.stdout, open(args.log, 'a', encoding='utf-8'))

    if not (BENCHMARK_DIR / 'manifest.json').exists():
        print('Generating the benchmark first...', flush=True)
        write_benchmark()
    modes = [m for m in args.modes.split(',') if m] or list(FREE_MODES) + (list(LIVE_MODES) if args.live else [])
    unknown = [m for m in modes if m not in FREE_MODES + LIVE_MODES]
    if unknown:
        parser.error(f'unknown modes: {unknown}')
    if any(m in LIVE_MODES for m in modes) and not args.live:
        parser.error('model modes make real API calls: add --live')

    if args.split == 'demo':
        cases = [c for c in load_split('all') if c['id'] in DEMO_IDS]
    else:
        cases = sample(load_split(args.split), args.limit)
    print(f'{len(cases)} dossiers ({args.split}); modes: {", ".join(modes)}', flush=True)
    for mode in modes:
        run_mode(cases, mode, 1 if mode in FREE_MODES else args.trials, args.max_failures)
    summary = summarise()
    for model, by_mode in summary['models'].items():
        for mode, groups in by_mode.items():
            g = groups.get('test') or next(iter(groups.values()))
            if g.get('completed'):
                print(f'{model:28} {mode:22} n={g["completed"]:3} P={g["precision"]:.3f} R={g["recall"]:.3f} F1={g["f1"]:.3f} '
                      f'calls={g["mean_calls"]} tokens={g["mean_tokens"]}')
    print('Saved artifacts/benchmark.json. Next: python scripts/make_report.py')


if __name__ == '__main__':
    main()
