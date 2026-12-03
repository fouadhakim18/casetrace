import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from casetrace.bench.dataset import load_case  # noqa: E402
from casetrace.config import ROOT  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Every test gets its own data directory and a neutral provider configuration."""
    monkeypatch.setenv('CASETRACE_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('CASETRACE_PROVIDER', 'compatible')
    monkeypatch.setenv('CASETRACE_BASE_URL', 'http://model.test/v1')
    monkeypatch.setenv('CASETRACE_MODEL', 'test-model')
    monkeypatch.setenv('CASETRACE_API_KEY', 'test-placeholder')
    monkeypatch.setenv('CASETRACE_MIN_INTERVAL', '0')
    for name in ('CASETRACE_FALLBACK_BASE_URL', 'CASETRACE_FALLBACK_MODEL', 'CASETRACE_PUBLIC_DEMO', 'CASETRACE_REASONING_EFFORT'):
        monkeypatch.delenv(name, raising=False)
    from casetrace.provider import Provider
    Provider._json_mode_only.clear()


@pytest.fixture
def demo_case():
    """A French dossier with a date contradiction and a wrong invoice total (plus two traps)."""
    return load_case(ROOT / 'demo_cases' / 'D003')


class ScriptedModel:
    """Stands in for the provider: answers each role from a script, counts calls."""

    def __init__(self, answers):
        self.answers = answers
        self.usage = {'calls': 0, 'cached_calls': 0, 'retries': 0, 'input_tokens': 0, 'output_tokens': 0,
                      'total_tokens': 0, 'latency_seconds': 0.0, 'models': ['scripted']}
        self.requests = []

    def ask(self, role, system, user, schema=None):
        self.usage['calls'] += 1
        self.requests.append((role, json.loads(user)))
        answer = self.answers[role]
        return answer(json.loads(user)) if callable(answer) else answer

    def ask_validated(self, role, model_cls, system, user):
        return model_cls.model_validate(self.ask(role, system, user))


@pytest.fixture
def scripted():
    return ScriptedModel
