import time

import pytest
from fastapi.testclient import TestClient

from casetrace.app import app


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def wait(client, run_id):
    for _ in range(200):
        run = client.get('/api/runs/' + run_id).json()
        if run['status'] not in ('queued', 'running'):
            return run
        time.sleep(0.02)
    raise AssertionError('run did not finish')


def test_demo_lifecycle_scoring_review_and_exports(client):
    cases = client.post('/api/demo').json()
    assert len(cases) == 8 and len(client.post('/api/demo').json()) == 8          # idempotent
    case = next(c for c in cases if c['demo_key'] == 'D003')
    assert case['expected_issues'] == 2 and case['lang'] == 'fr'
    r = client.post(f"/api/cases/{case['id']}/runs", json={'objective': 'Check dates and invoice arithmetic', 'mode': 'offline'})
    assert r.status_code == 202
    run = wait(client, r.json()['id'])
    assert run['status'] == 'completed' and len(run['result']['report']['findings']) == 2
    assert (run['score']['tp'], run['score']['fp'], run['score']['fn']) == (2, 0, 0)
    assert client.put(f"/api/runs/{run['id']}/review", json={'status': 'needs_followup', 'note': 'Ask for a corrected invoice.'}).status_code == 200
    for fmt in ('json', 'md', 'pdf'):
        export = client.get(f"/api/runs/{run['id']}/export/{fmt}")
        assert export.status_code == 200 and len(export.content) > 100
    assert client.get(f"/api/runs/{run['id']}/export/docx").status_code == 404


def test_page_image_and_quote_location(client):
    case = client.post('/api/demo').json()[0]
    full = client.get('/api/cases/' + case['id']).json()
    doc = full['documents'][0]
    base = f"/api/cases/{case['id']}/documents/{doc['id']}"
    image = client.get(base + '/pages/1/image')
    assert image.status_code == 200 and image.headers['content-type'] == 'image/png'
    quote = doc['pages'][0]['text'].splitlines()[2][:30]
    assert client.get(base + '/pages/1/locate', params={'quote': quote}).json()['rects']
    assert client.get(base + '/pages/99/image').status_code == 404
    assert client.get(base + '/file').status_code == 200


def test_model_modes_need_consent_and_validation(client):
    case = client.post('/api/demo').json()[0]
    url = f"/api/cases/{case['id']}/runs"
    assert client.post(url, json={'objective': 'Check dates and invoice arithmetic', 'mode': 'hybrid'}).status_code == 400
    assert client.post(url, json={'objective': 'short', 'mode': 'offline'}).status_code == 422
    assert client.post(url, json={'objective': 'Check dates and invoice arithmetic', 'mode': 'magic'}).status_code == 422
    assert client.get('/api/cases/unknown').status_code == 404


def test_upload_of_a_text_dossier(client):
    files = [('files', ('note.txt', 'Incident date: 2026-03-12. The kitchen ceiling was damaged by water.'.encode(), 'text/plain'))]
    created = client.post('/api/cases', data={'title': 'My own dossier'}, files=files)
    assert created.status_code == 201 and created.json()['synthetic'] is False
    assert client.post('/api/cases', data={'title': 'Bad'}, files=[('files', ('x.exe', b'MZ', 'application/octet-stream'))]).status_code == 400


def test_public_demo_blocks_uploads_and_model_calls(client, monkeypatch):
    case = client.post('/api/demo').json()[0]
    monkeypatch.setenv('CASETRACE_PUBLIC_DEMO', '1')
    files = [('files', ('note.txt', b'Some text long enough to be accepted by the parser.', 'text/plain'))]
    assert client.post('/api/cases', data={'title': 'My own dossier'}, files=files).status_code == 403
    body = {'objective': 'Check dates and invoice arithmetic', 'mode': 'hybrid', 'allow_external': True}
    assert client.post(f"/api/cases/{case['id']}/runs", json=body).status_code == 403
    assert client.get('/api/config').json()['public_demo'] is True


def test_config_never_exposes_a_key_and_benchmark_endpoint_answers(client):
    config = client.get('/api/config').json()
    assert 'key' not in config and 'test-placeholder' not in str(config)
    assert 'hybrid' in config['modes']
    assert client.get('/api/benchmark').status_code == 200
