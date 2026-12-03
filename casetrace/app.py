"""CaseTrace API. Local single-user by default: ``python run.py``.

Set ``CASETRACE_PUBLIC_DEMO=1`` for a read-mostly public demo (e.g. a Hugging Face
Space): uploads and model calls are disabled, the rules-only mode and recorded runs work.
"""
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from xml.sax.saxutils import escape

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from . import store
from .bench.dataset import load_case
from .bench.scoring import score_report
from .config import ROOT, data_dir, public_settings, settings
from .documents import MAX_FILE_BYTES, locate_quote, parse_document, render_page
from .models import MODES, HumanReview, InvestigationRequest
from .provider import ProviderError
from .workflows import DEFAULT_OBJECTIVE, run_workflow

executor = ThreadPoolExecutor(max_workers=1)
lock = threading.RLock()
cancellations = {}


@asynccontextmanager
async def lifespan(app):
    store.mark_interrupted()
    if settings()['public_demo']:
        seed_demo()
    yield


app = FastAPI(title='CaseTrace', version='2.0.0', lifespan=lifespan)


@app.middleware('http')
async def guard(request: Request, call_next):
    public = settings()['public_demo']
    if not public and request.url.hostname not in ('127.0.0.1', 'localhost', 'testserver'):
        return JSONResponse({'detail': 'This application is for local use only.'}, status_code=403)
    origin = request.headers.get('origin')
    if not public and request.method not in ('GET', 'HEAD', 'OPTIONS') and origin and origin != str(request.base_url).rstrip('/'):
        return JSONResponse({'detail': 'Cross-origin writes are disabled.'}, status_code=403)
    try:
        if int(request.headers.get('content-length', '0')) > 26_000_000:
            return JSONResponse({'detail': 'Upload limit is 25 MB per request.'}, status_code=413)
    except ValueError:
        return JSONResponse({'detail': 'Invalid content length.'}, status_code=400)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    frame = "frame-ancestors https://huggingface.co https://*.hf.space" if public else "frame-ancestors 'none'"
    response.headers['Content-Security-Policy'] = f"default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; {frame}"
    return response


@app.exception_handler(KeyError)
async def missing(request, exc):
    return JSONResponse({'detail': 'Requested resource not found.'}, status_code=404)


# --------------------------------------------------------------------------- configuration

@app.get('/api/config')
def config():
    return public_settings() | {'modes': list(MODES), 'default_objective': DEFAULT_OBJECTIVE}


# --------------------------------------------------------------------------- cases and documents

def summary(case):
    truth = case.get('truth') or {}
    return {k: v for k, v in case.items() if k not in ('documents', 'truth')} | {
        'document_count': len(case['documents']), 'lang': truth.get('lang'), 'template': truth.get('template'),
        'expected_issues': len(truth['anomalies']) if truth else None}


@app.get('/api/cases')
def cases():
    return [summary(c) for c in store.list_cases()]


@app.get('/api/cases/{case_id}')
def case(case_id: str):
    return store.get_case(case_id)


async def ingest(files):
    if not files or len(files) > 12:
        raise HTTPException(400, 'Choose between 1 and 12 documents.')
    docs = []
    for file in files:
        content = await file.read(MAX_FILE_BYTES + 1)
        try:
            doc = parse_document(file.filename or 'document.txt', content)
        except Exception as exc:
            raise HTTPException(400, str(exc) if isinstance(exc, ValueError) else 'Could not extract this document.') from None
        docs.append((doc, content))
    if sum(d['characters'] for d, _ in docs) > 500_000:
        raise HTTPException(400, 'Maximum 500,000 extracted characters per case.')
    return docs


def persist_docs(case_id, parsed):
    directory = data_dir() / 'files' / case_id
    directory.mkdir(parents=True, exist_ok=True)
    for doc, content in parsed:
        (directory / doc['id']).write_bytes(content)
    return [d for d, _ in parsed]


@app.post('/api/cases', status_code=201)
async def create_case(title: str = Form(...), files: list[UploadFile] = File(...)):
    if settings()['public_demo']:
        raise HTTPException(403, 'Uploads are disabled in the public demo. Run CaseTrace locally to use your own documents.')
    if not 3 <= len(title.strip()) <= 100:
        raise HTTPException(400, 'Title must contain 3–100 characters.')
    parsed = await ingest(files)
    c = {'id': store.uid(), 'title': title.strip(), 'created_at': store.now(), 'synthetic': False}
    c['documents'] = persist_docs(c['id'], parsed)
    return store.save_case(c)


@app.post('/api/demo')
def seed_demo():
    """Load the bundled synthetic dossiers, their labels and any recorded runs."""
    with lock:
        existing = {c.get('demo_key') for c in store.list_cases()}
        for folder in sorted((ROOT / 'demo_cases').iterdir()):
            if not (folder / 'truth.json').exists() or folder.name in existing:
                continue
            loaded = load_case(folder)
            c = {'id': store.uid(), 'title': loaded['title'], 'created_at': store.now(), 'synthetic': True,
                 'demo_key': folder.name, 'truth': loaded['truth']}
            c['documents'] = persist_docs(c['id'], [(d, (folder / d['name']).read_bytes()) for d in loaded['documents']])
            store.save_case(c)
            import_recorded_runs(c)
    return cases()


def import_recorded_runs(c):
    """Attach runs saved by scripts/evaluate.py (artifacts/replay) to a freshly loaded demo dossier."""
    replay = ROOT / 'artifacts' / 'replay'
    for path in sorted(replay.glob(f'*/{c["demo_key"]}.json')) if replay.exists() else []:
        saved = json.loads(path.read_text('utf-8'))
        run = {'id': store.uid(), 'case_id': c['id'], 'case_title': c['title'], 'created_at': saved['created_at'],
               'finished_at': saved['created_at'], 'status': saved['status'], 'mode': saved['mode'], 'recorded': True,
               'objective': DEFAULT_OBJECTIVE, 'events': saved['events'], 'human_review': {'status': 'unreviewed', 'note': ''},
               'configuration': {'model': saved.get('model')},
               'documents': [{'id': d['id'], 'name': d['name'], 'sha256': d['sha256']} for d in c['documents']]}
        if saved.get('result'):
            run['result'] = saved['result']
            run['score'] = score_report(saved['result']['report'], c)
        if saved.get('error'):
            run['error'] = saved['error']
        store.save_run(run)


def find_document(case_id, document_id):
    c = store.get_case(case_id)
    doc = next((d for d in c['documents'] if d['id'] == document_id), None)
    if not doc:
        raise HTTPException(404, 'Document not found.')
    return doc, data_dir() / 'files' / c['id'] / doc['id']


@app.get('/api/cases/{case_id}/documents/{document_id}/file')
def document_file(case_id: str, document_id: str):
    doc, path = find_document(case_id, document_id)
    return FileResponse(path, filename=doc['name'], content_disposition_type='attachment')


@app.get('/api/cases/{case_id}/documents/{document_id}/pages/{number}/image')
def page_image(case_id: str, document_id: str, number: int):
    doc, path = find_document(case_id, document_id)
    if not doc['name'].lower().endswith('.pdf'):
        raise HTTPException(404, 'Page images exist for PDF documents only.')
    try:
        return Response(render_page(path.read_bytes(), number), media_type='image/png', headers={'Cache-Control': 'private, max-age=3600'})
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None


@app.get('/api/cases/{case_id}/documents/{document_id}/pages/{number}/locate')
def page_locate(case_id: str, document_id: str, number: int, quote: str):
    doc, path = find_document(case_id, document_id)
    if not doc['name'].lower().endswith('.pdf'):
        return {'rects': []}
    try:
        return {'rects': locate_quote(path.read_bytes(), number, quote[:1200])}
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None


# --------------------------------------------------------------------------- investigations

@app.get('/api/cases/{case_id}/runs')
def runs(case_id: str):
    store.get_case(case_id)
    return store.list_runs(case_id)


def execute(run, case, cancel):
    def emit(role, kind, message, data):
        with lock:
            run['events'].append({'at': store.now(), 'role': role, 'kind': kind, 'message': message, 'data': data})
            store.save_run(run)
    try:
        run['status'] = 'running'
        store.save_run(run)
        run['result'] = run_workflow(case, run['objective'], run['mode'], emit, cancel.is_set)
        if case.get('truth'):
            run['score'] = score_report(run['result']['report'], case)
        run['status'] = 'cancelled' if cancel.is_set() else 'completed'
    except Exception as exc:
        run['status'] = 'cancelled' if cancel.is_set() else 'failed'
        run['error'] = str(exc) if isinstance(exc, ProviderError) else f'{type(exc).__name__}: processing failed. Check document format and model response.'
    finally:
        with lock:
            run['finished_at'] = store.now()
            store.save_run(run)
            cancellations.pop(run['id'], None)


@app.post('/api/cases/{case_id}/runs', status_code=202)
def investigate(case_id: str, body: InvestigationRequest):
    c = store.get_case(case_id)
    s = settings()
    if body.mode != 'offline':
        if s['public_demo']:
            raise HTTPException(403, 'Model calls are disabled in the public demo. Use "Rules only" or open a recorded run.')
        if not body.allow_external:
            raise HTTPException(400, 'Confirm that the configured model may receive document excerpts.')
        if s['provider'] == 'gemini' and not s['key']:
            raise HTTPException(400, 'Configure an API key in the local .env file first.')
    with lock:
        if cancellations:
            raise HTTPException(409, 'One investigation is already running. Finish or cancel it first.')
        run = {'id': store.uid(), 'case_id': case_id, 'case_title': c['title'], 'created_at': store.now(), 'status': 'queued',
               'mode': body.mode, 'objective': body.objective, 'events': [], 'human_review': {'status': 'unreviewed', 'note': ''},
               'configuration': {k: v for k, v in public_settings().items() if k != 'configured'} if body.mode != 'offline' else {'model': None},
               'documents': [{'id': d['id'], 'name': d['name'], 'sha256': d['sha256']} for d in c['documents']]}
        cancel = threading.Event()
        cancellations[run['id']] = cancel
        store.save_run(run)
        executor.submit(execute, run, c, cancel)
    return {'id': run['id'], 'status': 'queued'}


@app.get('/api/runs/{run_id}')
def run(run_id: str):
    return store.get_run(run_id)


@app.post('/api/runs/{run_id}/cancel')
def cancel(run_id: str):
    store.get_run(run_id)
    with lock:
        flag = cancellations.get(run_id)
        if flag:
            flag.set()
    return {'message': 'Cancellation requested; any in-flight model request may finish first.'}


@app.put('/api/runs/{run_id}/review')
def review(run_id: str, body: HumanReview):
    with lock:
        r = store.get_run(run_id)
        if r['status'] != 'completed':
            raise HTTPException(409, 'Only completed investigations can be reviewed.')
        r['human_review'] = body.model_dump() | {'at': store.now()}
        store.save_run(r)
    return r['human_review']


# --------------------------------------------------------------------------- exports

def markdown(r):
    result = r.get('result', {})
    report = result.get('report', {})
    lines = [f"# CaseTrace — {r['case_title']}", f"Run: {r['id']} | {r['created_at']}", f"Mode: {r['mode']} | Status: {r['status']}",
             f"Human review: {r['human_review']['status']}", r['human_review'].get('note', ''), '',
             report.get('summary', r.get('error', 'No report.'))]
    names = {d['id']: d['name'] for d in r['documents']}
    for f in report.get('findings', []):
        lines += ['', f"## {f['title']}", f"{f['kind']} · {f['severity']}", f['explanation'], f"Next check: {f['next_step']}"]
        for c in f['citations']:
            lines.append(f"- {names.get(c['document_id'], c['document_id'])}, p. {c['page']}: {c['quote']}")
    lines += ['', '## Unanswered questions'] + ['- ' + q for q in report.get('unanswered_questions', [])]
    lines += ['', result.get('verification', ''), 'Decision support only; this report does not determine fraud or insurance coverage.']
    return '\n\n'.join(lines)


@app.get('/api/runs/{run_id}/export/{format}')
def export(run_id: str, format: str):
    r = store.get_run(run_id)
    headers = {'Content-Disposition': f'attachment; filename="casetrace-{run_id[:8]}.{format}"'}
    if format == 'json':
        return Response(json.dumps(r, indent=2), media_type='application/json', headers=headers)
    if format == 'md':
        return Response(markdown(r), media_type='text/markdown', headers=headers)
    if format == 'pdf':
        stream, styles, story = io.BytesIO(), getSampleStyleSheet(), []
        for line in markdown(r).split('\n\n'):
            style = 'Title' if line.startswith('# ') else 'Heading2' if line.startswith('## ') else 'BodyText'
            story += [Paragraph(escape(line.lstrip('# ')), styles[style]), Spacer(1, 8)]
        SimpleDocTemplate(stream, title='CaseTrace evidence report', author='CaseTrace').build(story)
        return Response(stream.getvalue(), media_type='application/pdf', headers=headers)
    raise HTTPException(404, 'Supported formats: json, md, pdf.')


# --------------------------------------------------------------------------- benchmark results

@app.get('/api/benchmark')
def benchmark():
    path = ROOT / 'artifacts' / 'benchmark.json'
    if not path.exists():
        return {'status': 'not_run', 'message': 'No measured benchmark has been saved yet. Run scripts/evaluate.py.'}
    return json.loads(path.read_text('utf-8'))


app.mount('/', StaticFiles(directory=ROOT / 'static', html=True), name='interface')
