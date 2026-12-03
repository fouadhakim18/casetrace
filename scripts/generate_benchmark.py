"""Generate the synthetic benchmark: python scripts/generate_benchmark.py [--n 200] [--seed 2026]"""
import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from casetrace.bench.dataset import BENCHMARK_DIR, write_benchmark  # noqa: E402
from casetrace.bench.generator import DEFAULT_SEED  # noqa: E402

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--n', type=int, default=200)
    parser.add_argument('--seed', type=int, default=DEFAULT_SEED)
    args = parser.parse_args()
    dossiers = write_benchmark(args.n, args.seed)
    kinds = Counter(a['kind'] for d in dossiers for a in d.anomalies)
    print(f'{len(dossiers)} dossiers, {sum(len(d.documents) for d in dossiers)} PDFs written to {BENCHMARK_DIR}')
    print('languages:', dict(Counter(d.lang for d in dossiers)), '| clean dossiers:', sum(not d.anomalies for d in dossiers))
    print('anomalies:', dict(kinds), '| traps:', dict(Counter(t for d in dossiers for t in d.traps)))
