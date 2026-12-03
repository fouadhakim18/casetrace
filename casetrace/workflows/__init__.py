"""Entry point: ``run_workflow`` dispatches to one of the investigation modes.

========================  =====  ==========================================================
mode                      calls  what it does
========================  =====  ==========================================================
``hybrid``                2      model extracts facts -> code checks them -> model reviews
``hybrid_no_llm_review``  1      ablation: no reviewer step
``hybrid_no_rules``       2      ablation: the model compares the facts, no code checks
``agents``                3-6    investigator with tools, then a verifier (one revision)
``baseline``              1      single-pass RAG
``offline``               0      regex extraction -> code checks (no model, no key)
========================  =====  ==========================================================
"""
from ..heuristics import extract_facts
from ..provider import Provider, ProviderError
from .agents import run_agents
from .baseline import run_baseline
from .common import ZERO_USAGE
from .hybrid import run_hybrid

DEFAULT_OBJECTIVE = ('Check the dossier for contradictions between documents, arithmetic errors, duplicate invoices, '
                     'announced attachments that are missing and impossible chronologies. Cite exact source passages.')


def run_workflow(case, objective, mode, emit, cancelled=lambda: False, provider=None, trial=0):
    def event(role, kind, message, data=None):
        if cancelled():
            raise ProviderError('Investigation cancelled.')
        emit(role, kind, message, data or {})

    if mode == 'offline':
        event('system', 'mode', 'Rules only: regex fact extraction and deterministic checks. No model call.')
        outcome = run_hybrid(case, objective, None, event, use_review=False, extractor=lambda c: extract_facts(c['documents']))
        outcome['usage'] = dict(ZERO_USAGE)
        return outcome
    if mode == 'oracle':  # evaluation only: perfect extraction, to check labels and rules agree
        outcome = run_hybrid(case, objective, None, event, use_review=False, extractor=lambda c: c['oracle_facts'])
        outcome['usage'] = dict(ZERO_USAGE)
        return outcome

    llm = provider or Provider(event, cancelled, trial=trial)
    if mode == 'baseline':
        return run_baseline(case, objective, llm, event)
    if mode == 'agents':
        return run_agents(case, objective, llm, event)
    if mode == 'hybrid':
        return run_hybrid(case, objective, llm, event)
    if mode == 'hybrid_no_llm_review':
        return run_hybrid(case, objective, llm, event, use_review=False)
    if mode == 'hybrid_no_rules':
        return run_hybrid(case, objective, llm, event, use_rules=False)
    raise ValueError(f'Unknown mode {mode!r}.')
