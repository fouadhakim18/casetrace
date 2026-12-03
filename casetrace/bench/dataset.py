"""Render generated dossiers to PDF, write them to disk and load them back as cases."""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from ..config import ROOT
from ..documents import normalise, parse_document
from .generator import DEFAULT_SEED, Document, Dossier, generate

BENCHMARK_DIR = ROOT / 'benchmark'


def render_pdf(doc: Document) -> bytes:
    """Deterministic PDF bytes for one generated document."""
    base = getSampleStyleSheet()
    styles = {
        'title': ParagraphStyle('t', parent=base['Title'], fontSize=18, spaceAfter=10, textColor=colors.HexColor('#14323d')),
        'h': ParagraphStyle('h', parent=base['Heading3'], spaceBefore=10, spaceAfter=4, textColor=colors.HexColor('#14323d')),
        'p': ParagraphStyle('p', parent=base['BodyText'], fontSize=10.5, leading=15, spaceAfter=7),
        'note': ParagraphStyle('n', parent=base['BodyText'], fontSize=8, textColor=colors.HexColor('#7a4b00'), spaceAfter=10),
    }
    story = []
    for kind, content in doc.blocks:
        if kind == 'pagebreak':
            story.append(PageBreak())
        elif kind == 'table':
            table = Table([[Paragraph(str(a), styles['p']), Paragraph(str(b), styles['p'])] for a, b in content],
                          colWidths=[115 * mm, 45 * mm])
            table.setStyle(TableStyle([
                ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#9aa7ad')),
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e7eef0')),
                ('BACKGROUND', (0, -3), (-1, -1), colors.HexColor('#f5f7f8')),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ]))
            story += [Spacer(1, 6), table, Spacer(1, 10)]
        else:
            story.append(Paragraph(content, styles[kind]))
    stream = io.BytesIO()
    SimpleDocTemplate(stream, pagesize=A4, leftMargin=22 * mm, rightMargin=22 * mm, topMargin=20 * mm, bottomMargin=20 * mm,
                      title='CaseTrace synthetic document', author='CaseTrace benchmark generator', invariant=1).build(story)
    return stream.getvalue()


def write_benchmark(n: int = 200, seed: int = DEFAULT_SEED, directory: Path = BENCHMARK_DIR) -> list[Dossier]:
    """Generate ``n`` dossiers and write PDFs plus ``truth.json`` under ``directory``."""
    dossiers = generate(n, seed)
    for dossier in dossiers:
        folder = directory / dossier.id
        folder.mkdir(parents=True, exist_ok=True)
        for doc in dossier.documents:
            (folder / doc.name).write_bytes(render_pdf(doc))
        (folder / 'truth.json').write_text(json.dumps(dossier.truth(), indent=1, ensure_ascii=False), encoding='utf-8')
    manifest = {'seed': seed, 'size': n, 'dev': sum(d.split == 'dev' for d in dossiers),
                'test': sum(d.split == 'test' for d in dossiers)}
    (directory / 'manifest.json').write_text(json.dumps(manifest, indent=1), encoding='utf-8')
    return dossiers


def stable_id(dossier_id: str, name: str) -> str:
    return hashlib.sha256(f'{dossier_id}/{name}'.encode()).hexdigest()[:24]


def load_case(folder: Path) -> dict:
    """Parse one benchmark folder into the case dictionary used by the workflows.

    The returned case carries ``truth`` (labels) and ``oracle_facts`` (perfect
    extraction with document ids and page numbers), which only the evaluation reads.
    """
    truth = json.loads((folder / 'truth.json').read_text('utf-8'))
    documents = []
    for name in truth['documents']:
        doc = parse_document(name, (folder / name).read_bytes())
        doc['id'] = stable_id(truth['id'], name)
        documents.append(doc)
    by_name = {d['name']: d for d in documents}

    def locate(document, item):
        """Attach the page on which the oracle quote appears."""
        for page in document['pages']:
            if normalise(item['quote']) in normalise(page['text']):
                return dict(item, page=page['number'])
        raise ValueError(f'Oracle quote not found in {document["name"]}: {item["quote"]!r}')

    oracle = []
    for name, facts in truth.pop('oracle_facts').items():
        document, entry = by_name[name], {'document_id': by_name[name]['id']}
        for key, value in facts.items():
            if isinstance(value, dict) and 'quote' in value:
                entry[key] = locate(document, value)
            elif key == 'required_documents':
                entry[key] = [locate(document, v) for v in value]
            else:
                entry[key] = value
        oracle.append(entry)
    return {'id': truth['id'], 'title': truth['title'], 'documents': documents, 'truth': truth,
            'oracle_facts': {'documents': oracle}, 'folder': str(folder)}


def load_split(split: str | None = None, directory: Path = BENCHMARK_DIR) -> list[dict]:
    if not (directory / 'manifest.json').exists():
        raise FileNotFoundError('Benchmark not generated yet. Run: python scripts/generate_benchmark.py')
    cases = [load_case(p) for p in sorted(directory.iterdir()) if (p / 'truth.json').exists()]
    return [c for c in cases if split in (None, 'all', c['truth']['split'])]
