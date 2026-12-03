"""Hybrid workflow: the model reads, code computes, the model judges.

    extract  ->  ground  ->  check  ->  review  ->  finalise
    (LLM)        (code)      (code)     (LLM)       (code)

1. **extract** – one model call turns every document into structured facts, each with
   the exact passage it was read from.
2. **ground**  – facts whose quote is not found in the source are discarded.
3. **check**   – deterministic rules compare dates, policy numbers and amounts, redo
   the arithmetic, look for duplicate invoice numbers and missing attachments.
4. **review**  – a second model call confirms or dismisses each candidate against the
   full text (is that "duplicate" a labelled copy?) and may add issues rules cannot see.
5. **finalise** – the report is assembled in code; any added finding with an invalid
   quote is dropped.

Two ablations share this graph: ``use_rules=False`` replaces step 3 by a model
comparison of the facts, ``use_review=False`` skips step 4.
"""
import json
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from ..models import Adjudication, DossierFacts, Report
from ..rules import candidates_to_findings, check_facts, ground_facts
from .common import POLICY, REPORT_SCHEMA, drop_invalid_findings, full_text, inventory, result

EXTRACT = POLICY + '''
TASK: read every document and extract facts. Return one entry per document, with its document_id.
For each fact give:
- "value": normalised — dates as YYYY-MM-DD, amounts as plain decimals with a dot (1250.00), vat_rate as a number (20).
- "quote": the exact characters copied from the document for that value (keep it short: the date, the amount or
  the reference as written, e.g. "12 mars 2026" or "1 250,00 €").
- "page": the page it appears on.
Fields:
- doc_type: declaration | expert_report | estimate | invoice | police_report | other.
- is_copy: true only if the document itself says it is a copy / duplicate sent for information.
- policy_number: the insurance policy number.
- incident_date: the day the incident happened (not the policy start date, not the day the document was written).
- document_date: the day this document was issued, written, signed or sent.
- inspection_date: the day of the expert's on-site visit.
- invoice_number: the number of this invoice (invoices only; not the estimate number it refers to).
- claimed_amount: the amount the policyholder asks the insurer to cover (not the deductible).
- incident_location: where the damage is, in the document's own words.
- line_items: every priced line of an estimate or invoice, including discounts as negative amounts; exclude the
  subtotal, VAT and total rows.
- subtotal (before VAT), vat_rate, vat_amount, total (including VAT).
- required_documents: each document the declaration says is attached; value = one doc_type from the list above.
Use null when a fact is not stated. Do not guess, do not compute, do not correct the documents.
'''

REVIEW = POLICY + '''
TASK: you are the reviewer. Deterministic checks compared facts extracted from the dossier and produced CANDIDATE
issues. You receive them with the full text of the documents.
1. For each candidate (by index) answer "confirm" or "dismiss" with a short reason. Dismiss only when the documents
   themselves explain the point (for example the document is labelled as a copy) or when the extracted value is
   clearly not what the document says. A candidate marked "soft" compares wording: confirm it only if the two
   passages really describe different things.
2. In "additional_findings", add real issues that the candidates do not already cover, with exact quotes.
   Do not repeat a candidate. Leave the list empty when there is nothing to add.
3. Write a short summary for a human claims handler.
'''

COMPARE = POLICY + '''
TASK: you receive facts extracted from each document of a dossier (with their source quotes) and the full text.
Compare them yourself and report every real issue. Return a report matching this JSON schema: ''' + REPORT_SCHEMA


class State(TypedDict, total=False):
    facts: dict
    notes: list
    candidates: list
    decisions: list
    findings: list
    summary: str
    dropped: int


def run_hybrid(case, objective, llm, event, use_rules=True, use_review=True, extractor=None):
    """Run the hybrid graph. ``extractor`` overrides the model extraction (regex or oracle facts)."""
    documents = case['documents']

    def extract(state):
        if extractor is not None:
            event('extractor', 'facts', 'Facts supplied without a model call', {})
            return {'facts': extractor(case)}
        batches, batch, size = [], [], 0
        for doc in full_text(documents):
            length = sum(len(p['text']) for p in doc['pages'])
            if batch and size + length > 14_000:   # keep each request comfortably small
                batches.append(batch)
                batch, size = [], 0
            batch.append(doc)
            size += length
        batches.append(batch)
        extracted = []
        for part in batches:
            answer = llm.ask_validated('extractor', DossierFacts, EXTRACT, json.dumps({'documents': part}, ensure_ascii=False))
            extracted += answer.model_dump()['documents']
        event('extractor', 'facts', f'Extracted facts from {len(extracted)} documents', {})
        return {'facts': {'documents': extracted}}

    def ground(state):
        facts, notes = ground_facts(state['facts'], documents)
        kept = sum(1 for d in facts['documents'] for v in d.values() if isinstance(v, dict) and 'quote' in v)
        event('grounding', 'ground', f'{kept} facts grounded in exact quotes, {len(notes)} dropped', {'dropped': notes, 'facts': facts})
        return {'facts': facts, 'notes': notes}

    def check(state):
        candidates = check_facts(state['facts'])
        event('rules', 'checks', f'Deterministic checks raised {len(candidates)} candidate issue(s)', {'candidates': candidates})
        return {'candidates': candidates}

    def review(state):
        candidates = state['candidates']
        payload = {'objective': objective, 'documents': full_text(documents),
                   'candidates': [dict(index=i, **{k: c[k] for k in ('kind', 'certainty', 'title', 'explanation', 'citations')})
                                  for i, c in enumerate(candidates)]}
        verdict = llm.ask_validated('reviewer', Adjudication, REVIEW, json.dumps(payload, ensure_ascii=False)).model_dump()
        decided = {d['index']: d for d in verdict['decisions'] if d['index'] < len(candidates)}
        # A candidate the reviewer forgot stays in the report: silence is not a dismissal.
        confirmed = [i for i in range(len(candidates)) if decided.get(i, {}).get('verdict') != 'dismiss']
        findings = candidates_to_findings([candidates[i] for i in confirmed],
                                          {n: decided[i]['reason'] for n, i in enumerate(confirmed) if i in decided})
        added, dropped = drop_invalid_findings([f for f in verdict['additional_findings'] if f['kind'] != 'supported'], documents)
        event('reviewer', 'review', f'{len(confirmed)}/{len(candidates)} candidates confirmed, {len(added)} finding(s) added'
              + (f', {dropped} dropped for invalid quotes' if dropped else ''), {'decisions': verdict['decisions']})
        return {'findings': findings + added, 'decisions': verdict['decisions'], 'summary': verdict['summary'], 'dropped': dropped}

    def no_review(state):
        findings = candidates_to_findings(state['candidates'])
        return {'findings': findings, 'decisions': [], 'dropped': 0,
                'summary': f'Deterministic checks on extracted facts raised {len(findings)} potential issue(s). No reviewer step was run.'}

    def compare(state):
        """Ablation without rules: the model compares the extracted facts itself."""
        payload = {'objective': objective, 'facts': state['facts'], 'documents': full_text(documents)}
        report = llm.ask_validated('reviewer', Report, COMPARE, json.dumps(payload, ensure_ascii=False)).model_dump()
        event('reviewer', 'draft', f"Model comparison of facts: {len(report['findings'])} finding(s)", {})
        return {'findings': report['findings'], 'candidates': [], 'decisions': [], 'summary': report['summary'], 'dropped': 0}

    graph = StateGraph(State)
    graph.add_node('extract', extract)
    graph.add_node('ground', ground)
    graph.add_edge(START, 'extract')
    graph.add_edge('extract', 'ground')
    if use_rules:
        graph.add_node('check', check)
        graph.add_node('review', review if use_review else no_review)
        graph.add_edge('ground', 'check')
        graph.add_edge('check', 'review')
        graph.add_edge('review', END)
    else:
        graph.add_node('compare', compare)
        graph.add_edge('ground', 'compare')
        graph.add_edge('compare', END)
    state = graph.compile().invoke({})

    report = Report.model_validate({'summary': state['summary'], 'findings': state['findings'][:12],
                                    'unanswered_questions': []}).model_dump()
    verification = ('Facts grounded in exact quotes; ' + ('deterministic checks; ' if use_rules else 'model comparison; ')
                    + ('model review of each candidate. ' if use_rules and use_review else '') + 'Human review remains required.')
    return result(report, documents, dict(llm.usage) if llm else None, facts=state['facts'], candidates=state.get('candidates', []),
                  decisions=state.get('decisions', []), grounding_notes=state.get('notes', []),
                  dropped_findings=state.get('dropped', 0), retrieval='not used (whole dossier read)', verification=verification,
                  inventory=inventory(documents))
