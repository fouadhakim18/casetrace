import httpx
import pytest

from casetrace.models import Report
from casetrace.provider import Provider, ProviderError, serving_schema

REPORT = '{"summary":"A valid report summary.","findings":[],"unanswered_questions":[]}'


def ok(content=REPORT, tokens=20):
    return httpx.Response(200, json={'choices': [{'message': {'content': content}}],
                                     'usage': {'prompt_tokens': 12, 'completion_tokens': 8, 'total_tokens': tokens}})


def serve(monkeypatch, responses):
    """Replace httpx.post by a queue of responses; return the list of recorded requests."""
    calls = []

    def fake(url, **kwargs):
        calls.append((url, kwargs['json']))
        return responses.pop(0)
    monkeypatch.setattr(httpx, 'post', fake)
    monkeypatch.setattr('casetrace.provider.time.sleep', lambda s: None)
    return calls


def test_serving_schema_preserves_named_fields_and_enums():
    schema = serving_schema(Report.model_json_schema())
    assert 'title' in schema['$defs']['Finding']['properties']
    assert 'contradiction' in schema['$defs']['Finding']['properties']['kind']['enum']
    assert 'minLength' not in schema['$defs']['Finding']['properties']['title']


def test_rate_limit_is_retried_then_succeeds(monkeypatch):
    calls = serve(monkeypatch, [httpx.Response(429, headers={'retry-after': '3'}, json={}), ok()])
    events = []
    p = Provider(lambda *e: events.append(e))
    assert p.ask('test', 'system', 'user', Report.model_json_schema())['findings'] == []
    assert len(calls) == 2 and p.usage['retries'] == 1 and p.usage['total_tokens'] == 20
    assert any(kind == 'retry' for _, kind, *_ in events)


def test_persistent_rate_limit_fails_with_a_clear_message(monkeypatch):
    monkeypatch.setenv('CASETRACE_MAX_RETRIES', '2')
    calls = serve(monkeypatch, [httpx.Response(429, json={}) for _ in range(3)])
    with pytest.raises(ProviderError, match='429'):
        Provider(lambda *e: None).ask('test', 'system', 'user')
    assert len(calls) == 3


def test_exhausted_daily_quota_stops_at_once(monkeypatch):
    calls = serve(monkeypatch, [httpx.Response(429, headers={'retry-after': '5400'}, json={})])
    with pytest.raises(ProviderError, match='daily quota'):
        Provider(lambda *e: None).ask('test', 'system', 'user')
    assert len(calls) == 1


def test_fallback_endpoint_is_used_and_recorded(monkeypatch):
    monkeypatch.setenv('CASETRACE_MAX_RETRIES', '0')
    monkeypatch.setenv('CASETRACE_FALLBACK_BASE_URL', 'http://backup.test/v1')
    monkeypatch.setenv('CASETRACE_FALLBACK_MODEL', 'backup-model')
    calls = serve(monkeypatch, [httpx.Response(429, json={}), ok()])
    events = []
    p = Provider(lambda *e: events.append(e))
    p.ask('test', 'system', 'user')
    assert calls[1][0].startswith('http://backup.test') and calls[1][1]['model'] == 'backup-model'
    assert p.usage['models'] == ['backup-model']
    assert any(kind == 'fallback' for _, kind, *_ in events)


def test_strict_schema_refusal_switches_to_json_mode(monkeypatch):
    calls = serve(monkeypatch, [httpx.Response(400, json={}), ok(), ok()])
    p = Provider(lambda *e: None)
    p.ask('test', 'system', 'first', Report.model_json_schema())
    p.ask('test', 'system', 'second', Report.model_json_schema())
    kinds = [payload['response_format']['type'] for _, payload in calls]
    assert kinds == ['json_schema', 'json_object', 'json_object']   # remembered for the next call
    assert 'JSON schema' in calls[1][1]['messages'][0]['content']


def test_identical_request_is_answered_from_cache_with_original_usage(monkeypatch):
    calls = serve(monkeypatch, [ok(tokens=50)])
    first = Provider(lambda *e: None)
    first.ask('test', 'system', 'user')
    second = Provider(lambda *e: None)
    second.ask('test', 'system', 'user')
    assert len(calls) == 1
    assert second.usage['cached_calls'] == 1 and second.usage['total_tokens'] == 50
    third = Provider(lambda *e: None, trial=1)              # another trial is a different request: not cached
    with pytest.raises(IndexError):                         # the scripted server has no response left
        third.ask('test', 'system', 'user')
    assert len(calls) == 2


def test_call_budget_and_invalid_json(monkeypatch):
    monkeypatch.setenv('CASETRACE_MAX_CALLS', '2')
    serve(monkeypatch, [ok('not json'), ok()])
    p = Provider(lambda *e: None)
    with pytest.raises(ProviderError, match='not valid JSON'):
        p.ask('test', 'system', 'a')
    p.ask('test', 'system', 'b')
    with pytest.raises(ProviderError, match='budget'):
        p.ask('test', 'system', 'c')


def test_ask_validated_repairs_once(monkeypatch):
    serve(monkeypatch, [ok('{"summary":"x","findings":[]}'), ok()])
    p = Provider(lambda *e: None)
    report = p.ask_validated('test', Report, 'system', '{"a":1}')
    assert report.summary.startswith('A valid') and p.usage['calls'] == 2
