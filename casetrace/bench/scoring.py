"""Score a report against the injected anomalies of a benchmark dossier."""
from __future__ import annotations

import random
from collections import defaultdict

from ..models import ISSUE_KINDS


def score_report(report: dict, case: dict) -> dict:
    """Match predicted findings to labelled anomalies, one to one.

    A finding matches an anomaly when it has the same kind and cites at least one of the
    documents involved (a ``missing_information`` finding only needs the right kind, as the
    missing document cannot be cited). Findings of kind ``supported`` are not predictions.
    """
    names = {d['id']: d['name'] for d in case['documents']}
    predictions = [{'kind': f['kind'], 'docs': {names.get(c['document_id']) for c in f['citations']}, 'title': f['title']}
                   for f in report['findings'] if f['kind'] != 'supported']
    used, matched, missed = set(), [], []
    for anomaly in case['truth']['anomalies']:
        involved = set(anomaly['documents'])
        best = None
        for i, p in enumerate(predictions):
            if i in used or p['kind'] != anomaly['kind']:
                continue
            overlap = len(p['docs'] & involved)
            if (overlap or anomaly['kind'] == 'missing_information') and (best is None or overlap > best[1]):
                best = (i, overlap)
        if best:
            used.add(best[0])
            matched.append(anomaly)
        else:
            missed.append(anomaly)
    extra = [p for i, p in enumerate(predictions) if i not in used]
    # Kind-agnostic detection: was the anomaly pointed at, whatever label the model chose?
    detected = sum(any(p['docs'] & set(a['documents']) or (a['kind'] == p['kind'] == 'missing_information') for p in predictions)
                   for a in case['truth']['anomalies'])
    per_kind = {k: {'tp': sum(a['kind'] == k for a in matched), 'fn': sum(a['kind'] == k for a in missed),
                    'fp': sum(p['kind'] == k for p in extra)} for k in ISSUE_KINDS}
    return {'tp': len(matched), 'fp': len(extra), 'fn': len(missed), 'detected': detected,
            'expected': len(case['truth']['anomalies']), 'per_kind': per_kind,
            'missed': [f'{a["kind"]}/{a["subtype"]}' for a in missed], 'extra': [f'{p["kind"]}: {p["title"]}' for p in extra]}


def prf(tp, fp, fn):
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {'precision': round(precision, 4), 'recall': round(recall, 4), 'f1': round(f1, 4)}


def aggregate(rows: list[dict], bootstrap: int = 1000, seed: int = 0) -> dict:
    """Aggregate per-dossier rows (each row: ``score`` + ``truth`` + ``usage`` + ``status``)."""
    done = [r for r in rows if r['status'] == 'completed']
    if not done:
        return {'runs': len(rows), 'completed': 0, 'failed': len(rows)}

    def micro(sample):
        return prf(sum(r['score']['tp'] for r in sample), sum(r['score']['fp'] for r in sample), sum(r['score']['fn'] for r in sample))

    summary = micro(done)
    rng = random.Random(seed)
    f1s = sorted(micro([rng.choice(done) for _ in done])['f1'] for _ in range(bootstrap))
    summary['f1_ci95'] = [f1s[int(0.025 * bootstrap)], f1s[int(0.975 * bootstrap) - 1]] if bootstrap else None

    per_kind = {}
    for kind in ISSUE_KINDS:
        tp, fp, fn = (sum(r['score']['per_kind'][kind][x] for r in done) for x in ('tp', 'fp', 'fn'))
        per_kind[kind] = dict(prf(tp, fp, fn), support=tp + fn)
    clean = [r for r in done if r['score']['expected'] == 0]
    by_lang = {lang: micro([r for r in done if r['lang'] == lang]) for lang in sorted({r['lang'] for r in done})}
    trap_fp = defaultdict(lambda: [0, 0])
    for r in done:
        for trap in r['traps'] or ['no_trap']:
            trap_fp[trap][0] += r['score']['fp']
            trap_fp[trap][1] += 1
    n = len(done)
    expected = sum(r['score']['expected'] for r in done)
    return {
        'runs': len(rows), 'completed': n, 'failed': len(rows) - n, **summary, 'per_kind': per_kind, 'by_language': by_lang,
        'detection_recall': round(sum(r['score']['detected'] for r in done) / expected, 4) if expected else None,
        'exact_dossiers': round(sum(r['score']['fp'] == 0 and r['score']['fn'] == 0 for r in done) / n, 4),
        'clean_dossier_false_alarm_rate': round(sum(r['score']['fp'] > 0 for r in clean) / len(clean), 4) if clean else None,
        'false_positives_per_dossier_by_trap': {t: round(fp / count, 3) for t, (fp, count) in sorted(trap_fp.items())},
        'quote_valid_rate': round(sum(r['quotes_valid'] for r in done) / max(1, sum(r['quotes_total'] for r in done)), 4),
        'mean_calls': round(sum(r['usage']['calls'] for r in done) / n, 2),
        'mean_tokens': round(sum(r['usage']['total_tokens'] for r in done) / n),
        'mean_seconds': round(sum(r['usage'].get('latency_seconds', 0) for r in done) / n, 2),
    }
