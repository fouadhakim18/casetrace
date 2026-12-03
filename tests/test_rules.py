from datetime import date
from decimal import Decimal

import pytest

from casetrace.rules import check_facts, doc_type_of, ground_facts, parse_amount, parse_date


@pytest.mark.parametrize('text, expected', [
    ('2026-03-12', date(2026, 3, 12)), ('12/03/2026', date(2026, 3, 12)), ('12 mars 2026', date(2026, 3, 12)),
    ('1er août 2026', date(2026, 8, 1)), ('12 March 2026', date(2026, 3, 12)), ('March 12, 2026', date(2026, 3, 12)),
    ('no date here', None), ('31/02/2026', None)])
def test_parse_date(text, expected):
    assert parse_date(text) == expected


@pytest.mark.parametrize('text, expected', [
    ('1 250,00 €', '1250.00'), ('€1,250.00', '1250.00'), ('1250.00 EUR', '1250.00'), ('-150,50 €', '-150.50'),
    ('450', '450.00'), ('1,250', '1250.00'), ('12,5', '12.50'), ('n/a', None)])
def test_parse_amount(text, expected):
    assert parse_amount(text) == (Decimal(expected) if expected else None)


def test_attachment_names_map_to_document_types():
    assert doc_type_of('le devis de réparation') == 'estimate'
    assert doc_type_of("the expert report") == 'expert_report'
    assert doc_type_of('estimate') == 'estimate'
    assert doc_type_of('a photo of my cat') is None


def test_oracle_facts_reproduce_the_labels(demo_case):
    facts, notes = ground_facts(demo_case['oracle_facts'], demo_case['documents'])
    assert notes == []
    kinds = sorted(c['kind'] for c in check_facts(facts))
    assert kinds == sorted(a['kind'] for a in demo_case['truth']['anomalies']) == ['arithmetic', 'contradiction']


def test_facts_with_invented_quotes_are_dropped(demo_case):
    facts = {'documents': [dict(d) for d in demo_case['oracle_facts']['documents']]}
    facts['documents'][0]['incident_date'] = {'value': '2026-01-01', 'quote': 'le 1er janvier 2026 (invented)', 'page': 1}
    grounded, notes = ground_facts(facts, demo_case['documents'])
    assert grounded['documents'][0]['incident_date'] is None
    assert len(notes) == 1 and 'incident_date' in notes[0]


def test_one_cent_rounding_and_labelled_copy_are_not_flagged():
    doc = lambda i, **kw: dict({'document_id': i, 'doc_type': 'invoice', 'is_copy': False, 'line_items': [], 'required_documents': []}, **kw)
    f = lambda v: {'value': v, 'quote': v, 'page': 1}
    invoice = doc('a', invoice_number=f('FA-1'), subtotal=f('100.00'), vat_rate=f('20'), vat_amount=f('20.01'), total=f('120.01'),
                  line_items=[{'label': 'x', 'amount': '100.00'}])
    copy = doc('b', is_copy=True, invoice_number=f('FA-1'), subtotal=f('100.00'), vat_rate=f('20'), vat_amount=f('20.01'), total=f('120.01'))
    assert check_facts({'documents': [invoice, copy]}) == []
    second = dict(copy, is_copy=False)
    assert [c['kind'] for c in check_facts({'documents': [invoice, second]})] == ['duplicate']
