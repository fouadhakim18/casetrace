"""Settings read from the environment (and the local, git-ignored ``.env`` file)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env', override=False)

GEMINI_URL = 'https://generativelanguage.googleapis.com/v1beta/openai'


def _int(name, default, low, high):
    try:
        return min(high, max(low, int(os.getenv(name, str(default)))))
    except ValueError:
        return default


def settings():
    provider = os.getenv('CASETRACE_PROVIDER', 'gemini')
    base_url = GEMINI_URL if provider == 'gemini' else os.getenv('CASETRACE_BASE_URL', 'http://127.0.0.1:11434/v1').rstrip('/')
    fallback = None
    if os.getenv('CASETRACE_FALLBACK_BASE_URL') and os.getenv('CASETRACE_FALLBACK_MODEL'):
        fallback = {'base_url': os.environ['CASETRACE_FALLBACK_BASE_URL'].rstrip('/'),
                    'model': os.environ['CASETRACE_FALLBACK_MODEL'],
                    'key': os.getenv('CASETRACE_FALLBACK_API_KEY', '')}
    return {
        'provider': provider,
        'model': os.getenv('CASETRACE_MODEL', 'gemini-2.5-flash'),
        'base_url': base_url,
        'key': os.getenv('GEMINI_API_KEY' if provider == 'gemini' else 'CASETRACE_API_KEY', ''),
        'fallback': fallback,
        'embeddings': os.getenv('CASETRACE_EMBEDDINGS', 'local'),
        'reasoning_effort': os.getenv('CASETRACE_REASONING_EFFORT', ''),
        'max_calls': _int('CASETRACE_MAX_CALLS', 8, 2, 12),
        'max_output_tokens': _int('CASETRACE_MAX_OUTPUT_TOKENS', 3500, 500, 8000),
        'max_retries': _int('CASETRACE_MAX_RETRIES', 3, 0, 6),
        'min_interval': float(os.getenv('CASETRACE_MIN_INTERVAL', '0') or 0),
        'cache': os.getenv('CASETRACE_CACHE', '1') not in ('0', 'false', 'no'),
        'public_demo': os.getenv('CASETRACE_PUBLIC_DEMO', '0') in ('1', 'true', 'yes'),
    }


def public_settings():
    """The subset of settings that is safe to show in the browser (never a key)."""
    s = settings()
    shown = {k: s[k] for k in ('provider', 'model', 'embeddings', 'max_calls', 'max_output_tokens', 'public_demo')}
    shown['fallback_model'] = s['fallback']['model'] if s['fallback'] else None
    shown['configured'] = bool(s['key']) or s['provider'] == 'compatible'
    return shown


def data_dir():
    p = Path(os.getenv('CASETRACE_DATA_DIR', str(ROOT / 'data')))
    if not p.is_absolute():
        p = ROOT / p
    p.mkdir(parents=True, exist_ok=True)
    return p
