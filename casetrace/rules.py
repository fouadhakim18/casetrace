"""Deterministic consistency checks over extracted facts.

The hybrid workflow lets a language model *read* (turn free text into facts with exact
quotes) and lets this module *compute*: date comparisons, sums, VAT, duplicate
references and missing attachments are plain code, so they are exact, free and
reproducible. Each check returns a *candidate* finding with its citations.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation

TOLERANCE = Decimal('0.02')  # absorbs one-cent rounding differences

MONTHS = {name: number for number, names in enumerate([
    ('janvier', 'january'), ('fevrier', 'february'), ('mars', 'march'), ('avril', 'april'), ('mai', 'may'),
    ('juin', 'june'), ('juillet', 'july'), ('aout', 'august'), ('septembre', 'september'),
    ('octobre', 'october'), ('novembre', 'november'), ('decembre', 'december')], 1) for name in names}

DOC_WORDS = {'estimate': ('devis', 'estimate', 'quote'), 'invoice': ('facture', 'invoice'),
             'expert_report': ('expert', 'expertise'), 'police_report': ('plainte', 'police'),
             'declaration': ('declaration',)}


def _plain(text) -> str:
    """Lower-case, accent-free, single-spaced text for tolerant comparisons."""
    text = unicodedata.normalize('NFKD', str(text)).encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', text).strip().casefold()


def parse_date(text) -> date | None:
    """Read ISO, ``12/03/2026``, ``12 mars 2026``, ``12 March 2026`` or ``March 12, 2026``."""
    s = _plain(text)
    try:
        if m := re.search(r'(\d{4})-(\d{2})-(\d{2})', s):
            return date(int(m[1]), int(m[2]), int(m[3]))
        if m := re.search(r'(\d{1,2})/(\d{1,2})/(\d{4})', s):
            return date(int(m[3]), int(m[2]), int(m[1]))
        if m := re.search(r'(\d{1,2})(?:er)? ([a-z]+) (\d{4})', s):
            return date(int(m[3]), MONTHS[m[2]], int(m[1]))
        if m := re.search(r'([a-z]+) (\d{1,2}), (\d{4})', s):
            return date(int(m[3]), MONTHS[m[1]], int(m[2]))
    except (KeyError, ValueError):
        return None
    return None


def parse_amount(text) -> Decimal | None:
    """Read ``1 250,00 €``, ``€1,250.00``, ``1250.00 EUR`` or a bare number."""
    s = re.sub(r'[^\d,.\-]', '', str(text).replace(' ', '').replace('\xa0', ''))
    if not re.search(r'\d', s):
        return None
    if ',' in s and '.' in s:  # the right-most separator is the decimal one
        s = s.replace('.', '').replace(',', '.') if s.rfind(',') > s.rfind('.') else s.replace(',', '')
    elif ',' in s:
        s = s.replace(',', '.') if re.search(r',\d{1,2}$', s) else s.replace(',', '')
    try:
        return Decimal(s).quantize(Decimal('0.01'))
    except InvalidOperation:
        return None


def doc_type_of(text) -> str | None:
    """Map a free-text attachment name ("le devis de réparation") to a document type."""
    s = _plain(text)
    if s in DOC_WORDS:
        return s
    return next((kind for kind, words in DOC_WORDS.items() if any(w in s for w in words)), None)


# --------------------------------------------------------------------------- grounding

def ground_facts(facts: dict, documents: list[dict]) -> tuple[dict, list[str]]:
    """Keep only facts whose quote really appears in the source document.

    Returns the cleaned facts and a list of human-readable notes about what was dropped.
    Page numbers are corrected to the page where the quote was found.
    """
    by_id = {d['id']: d for d in documents}
    notes, kept_docs = [], []

    def locate(doc, item, label):
        if not item:
            return None
        needle = re.sub(r'\s+', ' ', item.get('quote', '')).strip().casefold()
        for page in doc['pages']:
            haystack = re.sub(r'\s+', ' ', page['text']).casefold()
            if needle and needle in haystack:
                quote = item['quote'].strip()
                if len(quote) < 8:  # widen very short quotes to their full line
                    line = next((ln.strip() for ln in page['text'].splitlines() if quote.casefold() in ln.casefold()), quote)
                    quote = line[:300] if len(line) >= len(quote) else quote
                return {'value': item['value'], 'quote': quote, 'page': page['number']}
        notes.append(f'{doc["name"]}: dropped {label} (quote not found in the document)')
        return None

    for entry in facts.get('documents', []):
        doc = by_id.get(entry.get('document_id'))
        if not doc:
            notes.append(f'dropped facts for unknown document {entry.get("document_id")!r}')
            continue
        clean = {'document_id': doc['id'], 'doc_type': entry.get('doc_type', 'other'), 'is_copy': bool(entry.get('is_copy')),
                 'line_items': entry.get('line_items') or []}
        for key in ('policy_number', 'incident_date', 'document_date', 'inspection_date', 'invoice_number',
                    'claimed_amount', 'incident_location', 'subtotal', 'vat_rate', 'vat_amount', 'total'):
            clean[key] = locate(doc, entry.get(key), key)
        clean['required_documents'] = [f for f in (locate(doc, item, 'required document')
                                                   for item in entry.get('required_documents') or []) if f]
        kept_docs.append(clean)
    return {'documents': kept_docs}, notes


# --------------------------------------------------------------------------- checks

def _cite(doc, fact):
    return {'document_id': doc['document_id'], 'page': fact['page'], 'quote': fact['quote']}


def _candidate(kind, rule, title, explanation, citations, severity='medium', certainty='hard'):
    return {'kind': kind, 'rule': rule, 'title': title, 'explanation': explanation, 'severity': severity,
            'certainty': certainty, 'citations': citations[:6]}


def check_facts(facts: dict) -> list[dict]:
    """Run every deterministic check and return candidate findings."""
    docs = facts['documents']
    originals = [d for d in docs if not d['is_copy']]
    out: list[dict] = []

    # 1. the incident date must be the same everywhere
    dated = [(parse_date(d['incident_date']['value']) or parse_date(d['incident_date']['quote']), d)
             for d in docs if d.get('incident_date')]
    dated = [(when, d) for when, d in dated if when]
    by_date = {}
    for when, d in dated:
        by_date.setdefault(when, d)
    if len(by_date) > 1:
        out.append(_candidate('contradiction', 'incident_date', 'Conflicting incident dates',
                              'The documents give different dates for the incident: ' + ', '.join(sorted(str(k) for k in by_date)) + '.',
                              [_cite(d, d['incident_date']) for d in by_date.values()], 'high'))
    incident = min(by_date) if by_date else None

    # 2. one policy number per dossier
    policies = {}
    for d in docs:
        if d.get('policy_number'):
            policies.setdefault(re.sub(r'[^A-Z0-9]', '', d['policy_number']['value'].upper()), d)
    if len(policies) > 1:
        out.append(_candidate('contradiction', 'policy_number', 'Different policy numbers',
                              'The documents do not all refer to the same insurance policy number: ' + ', '.join(sorted(policies)) + '.',
                              [_cite(d, d['policy_number']) for d in policies.values()]))

    # 3. the amount claimed must match the invoice total
    invoices = [d for d in originals if d['doc_type'] == 'invoice' and d.get('total')]
    for d in docs:
        claimed = parse_amount(d['claimed_amount']['value']) if d.get('claimed_amount') else None
        totals = [(parse_amount(i['total']['value']), i) for i in invoices]
        totals = [(t, i) for t, i in totals if t is not None]
        if claimed is not None and totals and all(abs(claimed - t) > TOLERANCE for t, _ in totals):
            total, invoice = totals[0]
            out.append(_candidate('contradiction', 'claimed_amount', 'Claimed amount differs from the invoice',
                                  f'The amount claimed ({claimed} EUR) does not match the invoice total ({total} EUR); '
                                  f'difference {abs(claimed - total)} EUR.',
                                  [_cite(d, d['claimed_amount']), _cite(invoice, invoice['total'])], 'high'))

    # 4. where the damage happened — wording varies, so this one is only a soft candidate
    places = {}
    for d in docs:
        if d.get('incident_location'):
            places.setdefault(_plain(d['incident_location']['value']), d)
    keys = list(places)
    if len(keys) > 1 and not any(a in b or b in a for i, a in enumerate(keys) for b in keys[i + 1:]):
        out.append(_candidate('contradiction', 'location', 'Different locations of the damage',
                              'The documents do not describe the damage in the same place: ' + ' / '.join(keys) + '.',
                              [_cite(d, d['incident_location']) for d in places.values()], certainty='soft'))

    # 5. arithmetic of estimates and invoices (once per invoice number, copies ignored)
    seen = set()
    for d in originals:
        problems, cites = [], []
        subtotal, vat, total = (parse_amount(d[k]['value']) if d.get(k) else None for k in ('subtotal', 'vat_amount', 'total'))
        lines = [parse_amount(item.get('amount')) for item in d.get('line_items') or []]
        if lines and None not in lines and subtotal is not None and abs(sum(lines) - subtotal) > TOLERANCE:
            problems.append(f'the lines add up to {sum(lines)} EUR but the subtotal says {subtotal} EUR')
            cites.append(_cite(d, d['subtotal']))
        rate = parse_amount(d['vat_rate']['value']) if d.get('vat_rate') else None
        if None not in (rate, subtotal, vat) and abs((subtotal * rate / 100).quantize(Decimal('0.01')) - vat) > TOLERANCE:
            problems.append(f'VAT at {rate}% of {subtotal} EUR should be {(subtotal * rate / 100).quantize(Decimal("0.01"))} EUR, not {vat} EUR')
            cites.append(_cite(d, d['vat_amount']))
        if None not in (subtotal, vat, total) and abs(subtotal + vat - total) > TOLERANCE:
            problems.append(f'subtotal + VAT is {subtotal + vat} EUR but the total says {total} EUR')
            cites.append(_cite(d, d['total']))
        key = (d['doc_type'], (d.get('invoice_number') or {}).get('value'), str(subtotal), str(vat), str(total))
        if problems and key not in seen:
            seen.add(key)
            out.append(_candidate('arithmetic', 'totals', 'Amounts do not add up',
                                  'In this document, ' + '; '.join(problems) + '.', cites, 'high'))

    # 6. the same invoice number on two documents that are not labelled copies
    numbers = {}
    for d in originals:
        if d['doc_type'] == 'invoice' and d.get('invoice_number'):
            ref = re.sub(r'.*?([A-Z]{1,4}[-\s]?\d[\d\-/]*)\s*$', r'\1', d['invoice_number']['value'].upper()).replace(' ', '')
            numbers.setdefault(ref, []).append(d)
    for ref, same in numbers.items():
        if len(same) > 1:
            out.append(_candidate('duplicate', 'invoice_number', f'Invoice {ref} appears twice',
                                  f'{len(same)} documents carry invoice number {ref} and none is labelled as a copy.',
                                  [_cite(d, d['invoice_number']) for d in same], 'high'))

    # 7. attachments announced but not supplied
    supplied = {d['doc_type'] for d in docs}
    for d in docs:
        for item in d.get('required_documents') or []:
            wanted = doc_type_of(item['value']) or doc_type_of(item['quote'])
            if wanted and wanted not in supplied:
                out.append(_candidate('missing_information', 'attachment', f'Announced attachment not supplied: {wanted.replace("_", " ")}',
                                      f'The dossier lists "{item["quote"]}" as attached, but no such document was provided.',
                                      [_cite(d, item)], 'medium'))

    # 8. nothing can be inspected, invoiced or reported before the incident
    if incident:
        reference = next(d for when, d in dated if when == incident)
        flagged = set()
        for d in originals:
            for key, label in (('inspection_date', 'inspection'), ('document_date', 'document')):
                if key == 'document_date' and d['doc_type'] not in ('invoice', 'estimate', 'expert_report', 'police_report'):
                    continue
                when = (parse_date(d[key]['value']) or parse_date(d[key]['quote'])) if d.get(key) else None
                if when and when < incident and (d['doc_type'], key, when) not in flagged:
                    flagged.add((d['doc_type'], key, when))
                    out.append(_candidate('timeline', key, f'{d["doc_type"].replace("_", " ").capitalize()} dated before the incident',
                                          f'The {label} date ({when}) is earlier than the incident date ({incident}).',
                                          [_cite(d, d[key]), _cite(reference, reference['incident_date'])], 'high'))
    return out


def candidates_to_findings(candidates: list[dict], reasons: dict[int, str] | None = None) -> list[dict]:
    """Turn (confirmed) candidates into report findings."""
    next_steps = {
        'contradiction': 'Ask the policyholder which value is correct and request a corrected document.',
        'arithmetic': 'Ask the contractor for a corrected document before any payment.',
        'duplicate': 'Check whether the invoice was submitted or paid twice.',
        'missing_information': 'Request the missing document from the policyholder.',
        'timeline': 'Ask for an explanation of the dates; check for a typing error.',
    }
    findings = []
    for index, c in enumerate(candidates):
        explanation = c['explanation'] + (f' Reviewer note: {reasons[index]}' if reasons and reasons.get(index) else '')
        findings.append({'title': c['title'][:180], 'kind': c['kind'], 'severity': c['severity'], 'explanation': explanation[:2500],
                         'citations': c['citations'], 'next_step': next_steps[c['kind']]})
    return findings
