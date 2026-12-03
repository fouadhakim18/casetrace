"""Keyword-and-regex fact extraction: the no-model baseline.

It needs no API key, so it powers the "Rules only" mode of the interface. It is a
hand-written pipeline for French and English claim documents: it works when a document
uses the wording it expects and silently misses facts otherwise. That brittleness is
exactly what the language-model extraction of the hybrid workflow is compared against.
"""
import re

DATE = (r'(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2}(?:er)? [A-Za-zéûÉ]+ \d{4}|[A-Z][a-z]+ \d{1,2}, \d{4})')
AMOUNT = r'(-?€?\s?\d[\d\s.,]*\d\s?(?:€|EUR)|-?€\s?\d[\d.,]*)'

TITLES = [('police_report', r'plainte|police report'), ('expert_report', r"rapport d'expertise|expert report"),
          ('estimate', r'\bdevis de|repair estimate'), ('invoice', r'\bfacture\b|\binvoice\b'),
          ('declaration', r'déclaration de sinistre|claim declaration')]


def _first(pattern, text, flags=re.I | re.S):
    m = re.search(pattern, text, flags)
    return m.group(1).strip() if m else None


def _fact(value, page):
    return {'value': value, 'quote': value, 'page': page} if value else None


def extract_document(doc: dict) -> dict:
    pages = doc['pages']
    text = '\n'.join(p['text'] for p in pages)
    flat = re.sub(r'\s+', ' ', text)
    head = flat[:260]
    doc_type = next((kind for kind, pattern in TITLES if re.search(pattern, head, re.I)), 'other')

    def page_of(value):
        return next((p['number'] for p in pages if value in re.sub(r'\s+', ' ', p['text'])), 1)

    def fact(pattern):
        value = _first(pattern, flat)
        return _fact(value, page_of(value)) if value else None

    out = {'document_id': doc['id'], 'doc_type': doc_type,
           'is_copy': bool(re.search(r'\b(copie conforme|duplicata|true copy|duplicate sent)\b', flat, re.I)),
           'policy_number': fact(r'(?:contrat|policy)\s+(?:n°|no\.)\s*([A-Z]{2,5}-\d+)'),
           'incident_date': fact(r'(?:survenu|produit|commis|occurred|took place|committed)\w*\s+(?:le|on)\s+' + DATE),
           'inspection_date': fact(r'(?:visite[^.]{0,40}?tenue le|visit took place on)\s+' + DATE),
           'document_date': fact(r'(?:établie? le|issued on|Date ?:|, le|Report issued on)\s+' + DATE),
           'invoice_number': fact(r'((?:Facture|Invoice) (?:n°|no\.) ?[A-Z]{1,4}-[\d-]+)') if doc_type == 'invoice' else None,
           'claimed_amount': fact(r"(?:s'élève à|to cover is)\s+" + AMOUNT),
           'incident_location': fact(r'(?:localisés|is located)\s+([^.]{4,60})\.') or
                                fact(r'(?:survenu|produit|occurred|took place)[^.]*?\d{4}\s+((?:dans|sur|au niveau|in|on|at|through)\s[^.,]{4,60}?)(?: de mon| of my|,)'),
           'line_items': [], 'subtotal': None, 'vat_rate': None, 'vat_amount': None, 'total': None, 'required_documents': []}

    if doc_type in ('estimate', 'invoice'):
        out['subtotal'] = fact(r'(?:Total HT|Subtotal excl\. VAT)\s+' + AMOUNT)
        out['vat_amount'] = fact(r'(?:TVA|VAT) \([\d.,]+ ?%\)\s+' + AMOUNT)
        out['total'] = fact(r'(?:Total TTC|Total incl\. VAT)\s+' + AMOUNT)
        rate = _first(r'((?:TVA|VAT) \([\d.,]+ ?%\))', flat)
        if rate:
            out['vat_rate'] = {'value': re.search(r'[\d.,]+', rate[4:])[0], 'quote': rate, 'page': page_of(rate)}
        body = _first(r'(?:Montant HT|Amount excl\. VAT)\s+(.*?)\s+(?:Total HT|Subtotal excl\. VAT)', flat)
        if body:
            out['line_items'] = [{'label': label.strip(), 'amount': amount}
                                 for label, amount in re.findall(r'(.+?)\s+' + AMOUNT + r'(?=\s|$)', body)]
    attached = _first(r'(?:pièces jointes ?:|find attached:)\s*([^.]+)\.', flat)
    if attached:
        out['required_documents'] = [{'value': item.strip(), 'quote': item.strip(), 'page': page_of(item.strip())}
                                     for item in attached.split(';') if item.strip()]
    return out


def extract_facts(documents: list[dict]) -> dict:
    return {'documents': [extract_document(d) for d in documents]}
