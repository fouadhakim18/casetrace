import pytest

from casetrace.documents import locate_quote, render_page
from casetrace.retrieval import Index
from casetrace.workflows import run_workflow

OBJECTIVE = 'Check the dossier for inconsistencies.'
EMPTY_REPORT = {'summary': 'Nothing to report here.', 'findings': [], 'unanswered_questions': []}


def events():
    log = []
    return log, lambda *e: log.append(e)


def confirm_all(request):
    return {'decisions': [{'index': c['index'], 'verdict': 'confirm', 'reason': 'Confirmed against the text.'}
                          for c in request['candidates']], 'additional_findings': [], 'summary': 'Reviewed every candidate.'}


def test_rules_only_mode_needs_no_model(demo_case):
    log, emit = events()
    out = run_workflow(demo_case, OBJECTIVE, 'offline', emit)
    assert sorted(f['kind'] for f in out['report']['findings']) == ['arithmetic', 'contradiction']
    assert all(c['valid'] for c in out['citation_checks']) and out['usage']['calls'] == 0


def test_hybrid_extracts_checks_and_reviews(demo_case, scripted):
    model = scripted({'extractor': demo_case['oracle_facts'], 'reviewer': confirm_all})
    log, emit = events()
    out = run_workflow(demo_case, OBJECTIVE, 'hybrid', emit, provider=model)
    assert [role for role, _ in model.requests] == ['extractor', 'reviewer']
    assert sorted(f['kind'] for f in out['report']['findings']) == ['arithmetic', 'contradiction']
    assert all(c['valid'] for c in out['citation_checks'])
    assert [kind for _, kind, *_ in log] == ['facts', 'ground', 'checks', 'review']


def test_reviewer_can_dismiss_and_invalid_additions_are_dropped(demo_case, scripted):
    doc = demo_case['documents'][0]

    def reviewer(request):
        added = {'title': 'Invented problem', 'kind': 'contradiction', 'severity': 'medium', 'next_step': 'None.',
                 'explanation': 'This finding quotes text that is not in the dossier.',
                 'citations': [{'document_id': doc['id'], 'page': 1, 'quote': 'this sentence does not exist anywhere'}]}
        decisions = [{'index': c['index'], 'verdict': 'dismiss' if c['kind'] == 'arithmetic' else 'confirm',
                      'reason': 'Checked against the document.'} for c in request['candidates']]
        return {'decisions': decisions, 'additional_findings': [added], 'summary': 'One candidate dismissed.'}

    out = run_workflow(demo_case, OBJECTIVE, 'hybrid', lambda *e: None,
                       provider=scripted({'extractor': demo_case['oracle_facts'], 'reviewer': reviewer}))
    assert [f['kind'] for f in out['report']['findings']] == ['contradiction']
    assert out['dropped_findings'] == 1


def test_ablations_change_the_number_of_calls(demo_case, scripted):
    no_review = scripted({'extractor': demo_case['oracle_facts']})
    out = run_workflow(demo_case, OBJECTIVE, 'hybrid_no_llm_review', lambda *e: None, provider=no_review)
    assert no_review.usage['calls'] == 1 and len(out['report']['findings']) == 2
    no_rules = scripted({'extractor': demo_case['oracle_facts'], 'reviewer': EMPTY_REPORT})
    out = run_workflow(demo_case, OBJECTIVE, 'hybrid_no_rules', lambda *e: None, provider=no_rules)
    assert no_rules.usage['calls'] == 2 and out['candidates'] == [] and out['report']['findings'] == []


def test_baseline_is_one_call(demo_case, scripted):
    model = scripted({'baseline': EMPTY_REPORT})
    out = run_workflow(demo_case, OBJECTIVE, 'baseline', lambda *e: None, provider=model)
    assert model.usage['calls'] == 1 and out['retrieval'] == 'bm25' and len(out['evidence']) == 6


def test_agents_use_a_tool_then_get_verified(demo_case, scripted):
    doc = demo_case['documents'][0]
    steps = iter([{'action': 'read_page', 'args': {'document_id': doc['id'], 'page': 1}, 'note': 'Read the declaration'},
                  {'action': 'calculate', 'args': {'operation': 'days_between', 'a': '2026-02-21', 'b': '2026-02-25'}, 'note': 'Gap'},
                  {'action': 'finish', 'report': EMPTY_REPORT}])
    model = scripted({'investigator': lambda request: next(steps),
                      'verifier': {'assessments': [], 'summary': 'No findings to verify.'}})
    log, emit = events()
    out = run_workflow(demo_case, OBJECTIVE, 'agents', emit, provider=model)
    assert model.usage['calls'] == 4 and out['rounds'] == 0
    tool_events = [e for e in log if e[1] in ('read_page', 'calculate')]
    assert tool_events[1][3]['result'] == {'result': 4, 'unit': 'days'}


def test_unknown_mode_is_rejected(demo_case):
    with pytest.raises(ValueError):
        run_workflow(demo_case, OBJECTIVE, 'telepathy', lambda *e: None, provider=object())


def test_bm25_finds_the_invoice(demo_case):
    hits = Index(demo_case['documents'], method='bm25').search('numéro de facture total TTC', k=2)
    assert hits[0]['name'] == '04_facture.pdf'
    assert {h['name'] for h in Index(demo_case['documents'], method='fusion').search('date de la visite expert', k=3)}


def test_quote_is_located_on_the_rendered_page(demo_case):
    pdf = open(demo_case['folder'] + '/04_facture.pdf', 'rb').read()
    quote = next(d for d in demo_case['oracle_facts']['documents'] if d.get('invoice_number'))['total']['quote']
    rects = locate_quote(pdf, 1, quote)
    assert rects and all(0 <= v <= 1 for r in rects for v in r)
    assert locate_quote(pdf, 1, 'text that is not on the page') == []
    assert render_page(pdf, 1)[:8] == b'\x89PNG\r\n\x1a\n'
