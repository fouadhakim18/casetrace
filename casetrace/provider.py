"""Chat-completion client for any OpenAI-compatible endpoint (Groq, Mistral, Gemini, Ollama).

What it adds on top of a plain HTTP call:

* **Retries** on HTTP 429 / 5xx, waiting for the ``Retry-After`` delay the API returns.
* **Fallback** to a second endpoint when the first one stays unavailable. The switch is
  written to the trace; a result is never silently substituted.
* **Response cache**: the same request (model, prompts, schema, trial) is answered from
  disk, with the original token usage, so a benchmark can be resumed or re-scored for free.
* **Structured output**: strict JSON schema when the endpoint supports it, plain JSON
  mode plus Pydantic validation otherwise.
"""
import hashlib
import json
import sqlite3
import threading
import time

import httpx
from pydantic import ValidationError

from .config import data_dir, settings


class ProviderError(RuntimeError):
    pass


def decode_json(text):
    text = text.strip()
    if text.startswith('```'):
        text = text.split('\n', 1)[1].rsplit('```', 1)[0].strip()
    return json.loads(text)


def serving_schema(value):
    """Keep types, enums and structure; length bounds are enforced locally by Pydantic.

    Deeply nested length bounds exceed the constrained-decoding budget of some providers.
    """
    if isinstance(value, list):
        return [serving_schema(v) for v in value]
    if isinstance(value, dict):
        return {k: serving_schema(v) for k, v in value.items()
                if k not in ('default', 'minLength', 'maxLength', 'minItems', 'maxItems', 'minimum', 'maximum')}
    return value


class Cache:
    """Tiny SQLite key/value store for model responses."""
    _lock = threading.Lock()

    def _db(self):
        db = sqlite3.connect(data_dir() / 'llm_cache.sqlite3', timeout=30)
        db.execute('CREATE TABLE IF NOT EXISTS responses (key TEXT PRIMARY KEY, payload TEXT NOT NULL)')
        return db

    def get(self, key):
        with self._lock, self._db() as db:
            row = db.execute('SELECT payload FROM responses WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, key, value):
        with self._lock, self._db() as db:
            db.execute('INSERT OR REPLACE INTO responses VALUES (?,?)', (key, json.dumps(value)))


class Provider:
    # Endpoints that rejected strict JSON schema; they are asked for plain JSON afterwards.
    _json_mode_only = set()
    _last_call = 0.0
    _pace = threading.Lock()

    def __init__(self, emit, cancelled=lambda: False, trial=0):
        self.cfg = settings()
        self.emit = emit
        self.cancelled = cancelled
        self.trial = trial
        self.cache = Cache() if self.cfg['cache'] else None
        self.usage = {'calls': 0, 'cached_calls': 0, 'retries': 0, 'input_tokens': 0, 'output_tokens': 0,
                      'total_tokens': 0, 'latency_seconds': 0.0, 'models': []}

    # ------------------------------------------------------------------ public API

    def ask(self, role, system, user, schema=None):
        """One model call returning parsed JSON. Raises ProviderError on any failure."""
        if self.cancelled():
            raise ProviderError('Investigation cancelled.')
        if self.usage['calls'] >= self.cfg['max_calls']:
            raise ProviderError('Configured model-call budget reached.')
        if self.cfg['provider'] == 'gemini' and not self.cfg['key']:
            raise ProviderError('GEMINI_API_KEY is missing. Configure .env and restart.')
        self.usage['calls'] += 1
        self.emit(role, 'model_call', f"Model request {self.usage['calls']}/{self.cfg['max_calls']}", {'model': self.cfg['model']})

        key = hashlib.sha256(json.dumps([self.cfg['base_url'], self.cfg['model'], system, user, schema, self.trial],
                                        sort_keys=True).encode()).hexdigest()
        record = self.cache.get(key) if self.cache else None
        if record:
            self.usage['cached_calls'] += 1
            self.emit(role, 'cache_hit', 'Answered from the local response cache (no API call)', {'model': record['model']})
        else:
            record = self._send(role, system, user, schema)
            if self.cache:
                self.cache.put(key, record)
        self._count(record)
        self.emit(role, 'usage', 'Usage recorded', dict(self.usage))
        self.emit(role, 'model_response', 'Structured model output', {'response': record['answer']})
        return record['answer']

    def ask_validated(self, role, model_cls, system, user):
        """Ask for an object of ``model_cls``; on a schema error, one bounded repair request."""
        schema = model_cls.model_json_schema()
        answer = self.ask(role, system, user, schema=schema)
        try:
            return model_cls.model_validate(answer)
        except ValidationError as exc:
            self.emit(role, 'schema_repair', 'Output did not match the schema; one repair request')
            repaired = self.ask(role, system + '\nYour previous answer did not match the schema. Return corrected JSON only.',
                                json.dumps({'request': json.loads(user) if user.startswith('{') else user,
                                            'previous_answer': answer, 'errors': exc.errors(include_input=False)[:12]}),
                                schema=schema)
            try:
                return model_cls.model_validate(repaired)
            except ValidationError:
                raise ProviderError('Model output did not match the expected schema after one repair.') from None

    # ------------------------------------------------------------------ internals

    def _count(self, record):
        for field in ('input_tokens', 'output_tokens', 'total_tokens'):
            self.usage[field] += record[field]
        self.usage['latency_seconds'] = round(self.usage['latency_seconds'] + record['latency_seconds'], 3)
        if record['model'] not in self.usage['models']:
            self.usage['models'].append(record['model'])

    def _targets(self):
        targets = [{'base_url': self.cfg['base_url'], 'model': self.cfg['model'], 'key': self.cfg['key']}]
        if self.cfg['fallback']:
            targets.append(self.cfg['fallback'])
        return targets

    def _send(self, role, system, user, schema):
        last_error = 'Provider unavailable.'
        for position, target in enumerate(self._targets()):
            if position:
                self.emit(role, 'fallback', f"Primary endpoint unavailable; switching to {target['model']}", {'model': target['model']})
            try:
                return self._send_to(role, target, system, user, schema)
            except _Unavailable as exc:
                last_error = str(exc)
        raise ProviderError(last_error)

    def _send_to(self, role, target, system, user, schema):
        endpoint = (target['base_url'], target['model'])
        attempt = 0
        while True:
            strict = schema is not None and endpoint not in self._json_mode_only
            payload = {'model': target['model'], 'temperature': 0, 'max_tokens': self.cfg['max_output_tokens'],
                       'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
                       'response_format': {'type': 'json_object'}}
            if strict:
                payload['response_format'] = {'type': 'json_schema', 'json_schema': {
                    'name': 'casetrace_output', 'strict': True, 'schema': serving_schema(schema)}}
            elif schema is not None:
                payload['messages'][0]['content'] += '\nReturn one JSON object matching this JSON schema:\n' + json.dumps(schema)
            if self.cfg['provider'] == 'gemini' and target['base_url'] == self.cfg['base_url']:
                payload['reasoning_effort'] = 'none' if '2.5-flash' in target['model'] else 'low'
            elif self.cfg['reasoning_effort']:
                payload['reasoning_effort'] = self.cfg['reasoning_effort']

            self._wait_for_pace()
            start = time.perf_counter()
            try:
                response = httpx.post(target['base_url'] + '/chat/completions', json=payload, timeout=120, follow_redirects=False,
                                      headers={'Authorization': 'Bearer ' + (target['key'] or 'ollama')})
            except httpx.HTTPError:
                response = None
            elapsed = round(time.perf_counter() - start, 3)

            if response is not None and response.status_code == 200:
                try:
                    body = response.json()
                    answer = decode_json(body['choices'][0]['message']['content'])
                except (KeyError, IndexError, TypeError, ValueError):
                    raise ProviderError('Model response was not valid JSON. The trace is preserved; no invented result was substituted.') from None
                usage = body.get('usage', {})
                return {'answer': answer, 'model': target['model'], 'latency_seconds': elapsed,
                        'input_tokens': usage.get('prompt_tokens', 0), 'output_tokens': usage.get('completion_tokens', 0),
                        'total_tokens': usage.get('total_tokens', 0)}

            status = response.status_code if response is not None else None
            if status == 400 and strict:
                # The endpoint (or this model) does not accept strict schemas: use JSON mode from now on.
                self._json_mode_only.add(endpoint)
                self.emit(role, 'json_mode', 'Strict JSON schema refused; using JSON mode with local validation')
                continue
            retryable = status is None or status == 429 or status >= 500
            if not retryable:
                raise ProviderError(f'Provider returned HTTP {status}. Check model name, key and access.')
            if attempt >= self.cfg['max_retries']:
                reason = 'quota/rate limit reached (HTTP 429)' if status == 429 else f'unavailable (HTTP {status})' if status else 'connection failed'
                raise _Unavailable(f'Provider {reason} after {attempt + 1} attempts. Billing was not changed.')
            asked = self._asked_delay(response)
            if asked > 300:  # the daily quota is exhausted: waiting a few seconds will not help
                raise _Unavailable(f'Provider daily quota reached (HTTP 429, retry in about {asked / 60:.0f} min). Run again later to resume.')
            delay = self._retry_delay(response, attempt)
            attempt += 1
            self.usage['retries'] += 1
            self.emit(role, 'retry', f'Provider busy (HTTP {status or "no response"}); retry {attempt}/{self.cfg["max_retries"]} in {delay:.0f}s')
            self._sleep(delay)

    @staticmethod
    def _asked_delay(response):
        """Seconds the API asks us to wait (Retry-After header), 0 if it does not say."""
        try:
            return float(response.headers.get('retry-after', '')) if response is not None else 0.0
        except ValueError:
            return 0.0

    @classmethod
    def _retry_delay(cls, response, attempt):
        return min(90.0, max(cls._asked_delay(response) + 0.5, 2.0 * 2 ** attempt))

    def _sleep(self, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.cancelled():
                raise ProviderError('Investigation cancelled.')
            time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))

    def _wait_for_pace(self):
        """Honour CASETRACE_MIN_INTERVAL seconds between two API calls (e.g. 1 request/second tiers)."""
        gap = self.cfg['min_interval']
        if gap <= 0:
            return
        with Provider._pace:
            wait = Provider._last_call + gap - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            Provider._last_call = time.monotonic()


class _Unavailable(Exception):
    """An endpoint stayed unavailable after all retries; the next target may be tried."""
