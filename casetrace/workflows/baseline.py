"""Single-pass RAG baseline: retrieve the top passages, ask once, no tools, no second step."""
import json

from ..models import Report
from ..retrieval import Index
from .common import POLICY, REPORT_SCHEMA, inventory, result


def run_baseline(case, objective, llm, event, k=6):
    documents = case['documents']
    index = Index(documents)
    evidence = index.search(objective, k=k)
    event('retriever', 'search', f'Retrieved {len(evidence)} passages (BM25)', {'query': objective, 'hits': evidence})
    event('baseline', 'draft', 'Single RAG answer: no tool loop and no second step')
    payload = {'objective': objective, 'documents': inventory(documents), 'evidence': evidence}
    report = llm.ask_validated('baseline', Report, POLICY + 'Return a report matching this JSON schema: ' + REPORT_SCHEMA,
                               json.dumps(payload, ensure_ascii=False)).model_dump()
    return result(report, documents, dict(llm.usage), evidence=evidence, retrieval=index.method,
                  verification='Citation checks only; no second step.')
