"""Two-role agent workflow: an investigator with tools, then a verifier.

    investigate (search / read_page / calculate, at most 3 tool actions)
        -> verify (challenges every finding against the cited pages)
        -> revise once if needed -> verify -> finalise
"""
import json
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from ..documents import validate_citations
from ..models import Report, Review
from ..provider import ProviderError
from ..retrieval import Index
from ..tools import calculate, read_page
from .common import POLICY, REPORT_SCHEMA, inventory, result

TOOLS = '''Choose ONE action per response, as JSON:
{"action":"search","args":{"query":"specific query"},"note":"short action description"}
{"action":"read_page","args":{"document_id":"id","page":1},"note":"short action description"}
{"action":"calculate","args":{"operation":"add|subtract|multiply|days_between","a":"value or ISO date","b":"value or ISO date"},"note":"short action description"}
{"action":"finish","report": REPORT}
At most 3 tool actions. You must finish with a report conforming to this schema:
''' + REPORT_SCHEMA

VERIFY = '''You are the verification agent. Independently challenge every finding.
Check whether the evidence logically supports it, including context, units, chronology and arithmetic.
Return exactly one assessment for each finding index (0-based). Flag ungrounded conclusions.
Do not accept an investigator's interpretation just because a quote exists.
Return JSON matching: ''' + json.dumps(Review.model_json_schema())

MAX_TOOL_ACTIONS = 3


class State(TypedDict, total=False):
    report: dict
    review: dict
    evidence: list
    history: list
    steps: int
    rounds: int
    action: str


def run_agents(case, objective, llm, event):
    documents = case['documents']
    index = Index(documents)
    initial = index.search(objective, k=6)
    event('retriever', 'search', f'Retrieved {len(initial)} initial passages', {'query': objective, 'hits': initial})
    base = {'objective': objective, 'documents': inventory(documents)}

    def investigate(state):
        force = state.get('steps', 0) >= MAX_TOOL_ACTIONS
        system = POLICY + (('Return the final REPORT JSON only, schema: ' + REPORT_SCHEMA) if force else TOOLS)
        payload = dict(base, evidence=state['evidence'], tool_history=state.get('history', []))
        answer = llm.ask('investigator', system, json.dumps(payload, ensure_ascii=False),
                         schema=Report.model_json_schema() if force else None)
        if not isinstance(answer, dict):
            raise ProviderError('Model action must be a JSON object.')
        direct_report = 'summary' in answer and 'findings' in answer
        if force or answer.get('action') == 'finish' or direct_report:
            candidate = answer if force or direct_report else answer.get('report')
            try:
                report = Report.model_validate(candidate).model_dump()
            except ValidationError as exc:
                event('investigator', 'schema_repair', 'Report schema invalid; one constrained repair request')
                repaired = llm.ask('investigator', POLICY + 'Correct the report to match the schema. Preserve evidence and do not invent facts. ' + REPORT_SCHEMA,
                                   json.dumps({'candidate': candidate, 'errors': exc.errors(include_input=False)[:12], 'evidence': state['evidence']}),
                                   schema=Report.model_json_schema())
                try:
                    report = Report.model_validate(repaired).model_dump()
                except ValidationError:
                    raise ProviderError('Investigator report did not match the schema after one repair.') from None
            event('investigator', 'draft', f"Drafted {len(report['findings'])} findings")
            return {'report': report, 'action': 'finish'}

        action, args = answer.get('action'), answer.get('args', {})
        if action not in ('search', 'read_page', 'calculate'):
            raise ProviderError('Investigator selected an unsupported action.')
        if not isinstance(args, dict):
            raise ProviderError('Tool arguments must be an object.')
        try:
            if action == 'search':
                outcome = index.search(str(args.get('query', ''))[:500], k=4)
            elif action == 'read_page':
                outcome = read_page(documents, str(args.get('document_id', '')), int(args.get('page', 1)))
            else:
                outcome = calculate(str(args.get('operation', '')), str(args.get('a', ''))[:100], str(args.get('b', ''))[:100])
        except (ValueError, TypeError) as exc:
            outcome = {'error': str(exc)}
        event('investigator', action, str(answer.get('note', action))[:250], {'arguments': args, 'result': outcome})
        evidence = list(state['evidence'])
        if action == 'search' and isinstance(outcome, list):
            evidence += outcome
        if action == 'read_page' and 'text' in outcome:
            evidence.append(outcome)
        return {'evidence': evidence[-20:], 'steps': state.get('steps', 0) + 1, 'action': action,
                'history': state.get('history', []) + [{'tool': action, 'args': args, 'result': outcome}]}

    def verify(state):
        report = state['report']
        checks = validate_citations(report, documents)
        cited = []  # the verifier re-reads the cited pages itself, not the investigator's snippets
        for finding in report['findings']:
            for c in finding['citations']:
                try:
                    page = read_page(documents, c['document_id'], c['page'])
                    if page not in cited:
                        cited.append(page)
                except ValueError:
                    pass
        payload = dict(base, report=report, cited_pages=cited, additional_evidence=initial, citation_checks=checks)
        try:
            review = Review.model_validate(llm.ask('verifier', POLICY + VERIFY, json.dumps(payload, ensure_ascii=False),
                                                   schema=Review.model_json_schema())).model_dump()
        except ValidationError:
            raise ProviderError('Verifier output did not match the schema.') from None
        if sorted(a['index'] for a in review['assessments']) != list(range(len(report['findings']))):
            raise ProviderError('Verifier did not assess every finding exactly once.')
        event('verifier', 'review', review['summary'], {'review': review, 'citation_checks': checks})
        return {'review': review}

    def route_review(state):
        contested = any(a['verdict'] != 'supported' for a in state['review']['assessments'])
        bad_quotes = any(not c['valid'] for c in validate_citations(state['report'], documents))
        return 'revise' if (contested or bad_quotes) and state.get('rounds', 0) == 0 else END

    def revise(state):
        event('investigator', 'revision', 'One bounded revision based on verifier objections')
        payload = dict(base, report=state['report'], review=state['review'], evidence=state['evidence'],
                       citation_checks=validate_citations(state['report'], documents))
        report = llm.ask_validated('investigator', Report, POLICY + 'Revise the report using the verifier feedback. Remove unsupported '
                                   'claims or explicitly mark missing information. Return REPORT JSON: ' + REPORT_SCHEMA,
                                   json.dumps(payload, ensure_ascii=False)).model_dump()
        return {'report': report, 'rounds': 1}

    graph = StateGraph(State)
    graph.add_node('investigate', investigate)
    graph.add_node('verify', verify)
    graph.add_node('revise', revise)
    graph.add_edge(START, 'investigate')
    graph.add_conditional_edges('investigate', lambda s: 'verify' if s['action'] == 'finish' else 'investigate')
    graph.add_conditional_edges('verify', route_review)
    graph.add_edge('revise', 'verify')
    state = graph.compile().invoke({'evidence': initial, 'history': [], 'steps': 0, 'rounds': 0}, {'recursion_limit': 20})
    return result(state['report'], documents, dict(llm.usage), review=state['review'], evidence=state['evidence'],
                  rounds=state.get('rounds', 0), retrieval=index.method,
                  verification='Model review plus exact-quote validation. Human review remains required.')
