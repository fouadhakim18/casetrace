"""Write docs/RESULTS.md (and two figures) from artifacts/benchmark.json. Numbers are copied, never typed."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LABELS = {'hybrid': 'Hybrid', 'hybrid_no_llm_review': 'Hybrid without review', 'hybrid_no_rules': 'Hybrid without code checks',
          'agents': 'Agents (investigator + verifier)', 'baseline': 'Single-pass RAG', 'offline': 'Rules only (regex, no model)',
          'oracle': 'Perfect extraction + code checks (label check)'}
KINDS = ['contradiction', 'arithmetic', 'duplicate', 'missing_information', 'timeline']


def rows(data, group='test'):
    for model, modes in data['models'].items():
        for mode in LABELS:
            g = modes.get(mode, {}).get(group)
            if g and g.get('completed'):
                yield model, mode, g


def figures(data, folder):
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
    except ImportError:
        return []
    entries = [(m, mode, g) for m, mode, g in rows(data) if mode != 'oracle']
    if not entries:
        return []
    names = [LABELS[mode] + ('' if m == 'no-model' else f'\n{m}') for m, mode, _ in entries]
    fig, ax = plt.subplots(figsize=(7.5, 0.6 * len(entries) + 1.4))
    f1 = [g['f1'] for *_, g in entries]
    err = [[g['f1'] - g['f1_ci95'][0] for *_, g in entries], [g['f1_ci95'][1] - g['f1'] for *_, g in entries]]
    ax.barh(names[::-1], f1[::-1], xerr=[e[::-1] for e in err], color='#2a78d6', height=0.55, capsize=3)
    ax.set_xlim(0, 1.05)
    ax.set_xlabel('F1 on the held-out dossiers (95% bootstrap interval)')
    ax.spines[['top', 'right']].set_visible(False)
    fig.tight_layout()
    fig.savefig(folder / 'f1_by_method.png', dpi=160)
    made = ['f1_by_method.png']
    live = [(m, mode, g) for m, mode, g in entries if m != 'no-model']
    if live:
        fig, ax = plt.subplots(figsize=(6.5, 4))
        for m, mode, g in live:
            ax.scatter(g['mean_tokens'], g['f1'], color='#2a78d6', s=50, zorder=3)
            ax.annotate(LABELS[mode], (g['mean_tokens'], g['f1']), textcoords='offset points', xytext=(8, -3), fontsize=8)
        ax.set_xlim(left=0)
        ax.set_ylim(0, 1.05)
        ax.set_xlabel('Tokens per dossier')
        ax.set_ylabel('F1')
        ax.grid(alpha=0.3)
        ax.spines[['top', 'right']].set_visible(False)
        fig.tight_layout()
        fig.savefig(folder / 'cost_quality.png', dpi=160)
        made.append('cost_quality.png')
    return made


def main():
    path = ROOT / 'artifacts' / 'benchmark.json'
    if not path.exists():
        sys.exit('Run scripts/evaluate.py first.')
    data = json.loads(path.read_text('utf-8'))
    b = data['benchmark']
    pct = lambda v: '–' if v is None else f'{100 * v:.1f}%'
    out = ['# Measured results', '',
           f'Generated from `artifacts/benchmark.json` ({data["generated_at"][:16]} UTC). Every number is copied from that file.', '',
           f'Benchmark: {b["size"]} synthetic dossiers (seed {b["seed"]}); {b["dev"]} development, {b["test"]} held-out test. '
           'All tables use the held-out test split unless stated.', '']
    live = [r for r in rows(data) if r[0] != 'no-model']
    if not live:
        out += ['> **Model methods have not been run yet.** Only the two no-model rows are measured. '
                'Run `python scripts/evaluate.py --live` and then this script again.', '']
    out += ['## Overall', '',
            '| Model | Method | Dossiers | Failed | Precision | Recall | F1 | F1 95% interval | Fully right | Clean dossiers with a false alarm | Quotes found | Calls | Tokens |',
            '|---|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|']
    for model, mode, g in rows(data):
        out.append(f'| {model} | {LABELS[mode]} | {g["completed"]} | {g["failed"]} | {g["precision"]:.3f} | {g["recall"]:.3f} | {g["f1"]:.3f} | '
                   f'{g["f1_ci95"][0]:.2f} to {g["f1_ci95"][1]:.2f} | {pct(g["exact_dossiers"])} | {pct(g["clean_dossier_false_alarm_rate"])} | '
                   f'{pct(g["quote_valid_rate"])} | {g["mean_calls"]} | {g["mean_tokens"]} |')
    out += ['', 'The "label check" row feeds the generator\'s own facts to the code checks. It is not a method; it verifies that '
            'the answer key and the checks agree.', '', '## Familiar wording against unseen wording (F1)', '',
            '| Model | Method | Wording also in dev | Wording only in test |', '|---|---|---:|---:|']
    for model, mode, _ in rows(data):
        groups = data['models'][model][mode]
        seen, unseen = groups.get('test_seen_wording', {}), groups.get('test_unseen_wording', {})
        if mode != 'oracle':
            out.append(f'| {model} | {LABELS[mode]} | {seen.get("f1", float("nan")):.3f} (n={seen.get("completed", 0)}) | '
                       f'{unseen.get("f1", float("nan")):.3f} (n={unseen.get("completed", 0)}) |')
    out += ['', '## Recall by kind of problem', '', '| Model | Method | ' + ' | '.join(KINDS) + ' |', '|---|---|' + '---:|' * len(KINDS)]
    for model, mode, g in rows(data):
        if mode != 'oracle':
            out.append(f'| {model} | {LABELS[mode]} | ' + ' | '.join(f'{g["per_kind"][k]["recall"]:.2f} (n={g["per_kind"][k]["support"]})' for k in KINDS) + ' |')
    out += ['', '## False positives per dossier, by harmless look-alike present', '']
    traps = sorted({t for *_, g in rows(data) for t in g['false_positives_per_dossier_by_trap']})
    out += ['| Model | Method | ' + ' | '.join(traps) + ' |', '|---|---|' + '---:|' * len(traps)]
    for model, mode, g in rows(data):
        if mode != 'oracle':
            out.append(f'| {model} | {LABELS[mode]} | ' + ' | '.join(str(g['false_positives_per_dossier_by_trap'].get(t, '–')) for t in traps) + ' |')
    r = data['retrieval']
    out += ['', '## Retrieval (document-level, test split)', '', '| Ranker | Queries | Recall@1 | Recall@3 | MRR |', '|---|---:|---:|---:|---:|']
    out += [f'| {k} | {v["queries"]} | {v["recall_at_1"]:.3f} | {v["recall_at_3"]:.3f} | {v["mrr"]:.3f} |' for k, v in r.items()]
    out += ['', '## Protocol', ''] + [f'- **{k}**: {v}' for k, v in data['protocol'].items()]
    made = figures(data, ROOT / 'docs')
    if made:
        out += ['', '## Figures', ''] + [f'![{name}]({name})' for name in made]
    (ROOT / 'docs' / 'RESULTS.md').write_text('\n'.join(out) + '\n', encoding='utf-8')
    print('Wrote docs/RESULTS.md' + (f' and {", ".join(made)}' if made else ''))


if __name__ == '__main__':
    main()
