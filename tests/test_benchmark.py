from casetrace.bench.dataset import render_pdf
from casetrace.bench.generator import DEV_SIZE, generate
from casetrace.bench.scoring import aggregate, score_report
from casetrace.models import ISSUE_KINDS


def test_generation_is_deterministic_and_balanced():
    first, second = generate(60), generate(60)
    assert [d.truth() for d in first] == [d.truth() for d in second]
    assert render_pdf(first[5].documents[0]) == render_pdf(second[5].documents[0])
    assert {a['kind'] for d in first for a in d.anomalies} == set(ISSUE_KINDS)
    assert {d.lang for d in first} == {'fr', 'en'}
    assert all(d.template == 'seen' for d in first[:DEV_SIZE])          # wording family B is test-only
    assert any(d.template == 'unseen' for d in first[DEV_SIZE:])
    assert any(not d.anomalies for d in first)                           # clean dossiers exist


def test_every_anomaly_points_at_documents_in_the_dossier():
    for dossier in generate(80):
        names = {d.name for d in dossier.documents}
        for anomaly in dossier.anomalies:
            assert set(anomaly['documents']) <= names


def test_scoring_counts_matches_misses_and_false_alarms(demo_case):
    ids = {d['name']: d['id'] for d in demo_case['documents']}
    cite = lambda name: {'document_id': ids[name], 'page': 1, 'quote': 'whatever'}
    report = {'findings': [
        {'kind': 'contradiction', 'title': 'dates', 'citations': [cite('02_rapport_expertise.pdf')]},   # correct
        {'kind': 'duplicate', 'title': 'dup', 'citations': [cite('04_facture.pdf')]},                    # false alarm
        {'kind': 'supported', 'title': 'ok', 'citations': []}]}                                          # ignored
    score = score_report(report, demo_case)
    assert (score['tp'], score['fp'], score['fn']) == (1, 1, 1)
    assert score['missed'] == ['arithmetic/total']
    assert score['detected'] == 2   # the wrong-kind finding still pointed at the faulty invoice
    row = {'status': 'completed', 'score': score, 'lang': 'fr', 'traps': [], 'quotes_valid': 2, 'quotes_total': 3,
           'usage': {'calls': 2, 'total_tokens': 100, 'latency_seconds': 1.0}}
    summary = aggregate([row, dict(row, status='failed')], bootstrap=50)
    assert summary['completed'] == 1 and summary['failed'] == 1
    assert summary['precision'] == 0.5 and summary['recall'] == 0.5
