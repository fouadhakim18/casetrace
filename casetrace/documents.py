"""Document parsing, exact-quote validation, page rendering and quote location."""
import hashlib
import io
import re
from pathlib import Path

import pypdfium2 as pdfium
from pypdf import PdfReader

from .store import uid

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TOTAL_CHARS = 200_000

def parse_document(filename, data):
    name = Path(filename.replace('\\', '/')).name[:160]
    suffix = Path(name).suffix.lower()
    if len(data) > MAX_FILE_BYTES: raise ValueError('Each file must be 5 MB or less.')
    if suffix == '.pdf':
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted: raise ValueError('Encrypted PDFs are not supported.')
            if len(reader.pages) > 40: raise ValueError('Maximum 40 pages per document.')
            pages = [{'number': i+1, 'text': page.extract_text() or ''} for i, page in enumerate(reader.pages)]
        except ValueError: raise
        except Exception: raise ValueError('Cannot read this PDF. Try a text-based PDF or a UTF-8 text file.') from None
    elif suffix in ('.txt', '.md', '.csv', '.eml'):
        try: text = data.decode('utf-8-sig')
        except UnicodeDecodeError: raise ValueError('Text files must be UTF-8.') from None
        if '\x00' in text: raise ValueError('Binary content is not supported.')
        pages = [{'number': 1, 'text': text}]
    else: raise ValueError('Supported formats: PDF, TXT, MD, CSV, EML.')
    total = sum(len(p['text']) for p in pages)
    if total < 20: raise ValueError('No usable text found. Scanned PDFs need OCR, which is outside this version.')
    if total > MAX_TOTAL_CHARS: raise ValueError('Extracted document text exceeds the 200,000-character limit.')
    return {'id': uid(), 'name': name, 'sha256': hashlib.sha256(data).hexdigest(), 'pages': pages,
            'characters': total, 'warnings': ['Some pages have no extractable text.'] if any(len(p['text'].strip())<10 for p in pages) else []}

def normalise(text): return re.sub(r'\s+', ' ', text).strip().casefold()

def validate_citations(report, documents):
    lookup = {d['id']: d for d in documents}
    checks = []
    for i, finding in enumerate(report['findings']):
        errors = []
        if not finding['citations'] and finding['kind'] != 'missing_information':
            errors.append('This claim has no source citation.')
        for cite in finding['citations']:
            doc = lookup.get(cite['document_id'])
            page = next((p for p in doc['pages'] if p['number']==cite['page']), None) if doc else None
            if not page: errors.append('Unknown document or page.')
            elif normalise(cite['quote']) not in normalise(page['text']): errors.append('Quoted text is not present on the cited page.')
        checks.append({'index': i, 'valid': not errors, 'errors': errors})
    return checks


# --------------------------------------------------------------------------- visual evidence

def render_page(pdf_bytes, number, scale=1.7):
    """PNG image of one PDF page."""
    pdf = pdfium.PdfDocument(pdf_bytes)
    try:
        if not 1 <= number <= len(pdf):
            raise ValueError('Unknown page.')
        image = pdf[number - 1].render(scale=scale).to_pil()
        stream = io.BytesIO()
        image.save(stream, format='PNG', optimize=True)
        return stream.getvalue()
    finally:
        pdf.close()


def locate_quote(pdf_bytes, number, quote):
    """Rectangles covering ``quote`` on a PDF page, as fractions of the page (x0, y0, x1, y1; origin top-left).

    Matching ignores all whitespace and letter case, because PDF text extraction breaks
    lines and table cells differently from the text the model was shown.
    """
    pdf = pdfium.PdfDocument(pdf_bytes)
    try:
        if not 1 <= number <= len(pdf):
            raise ValueError('Unknown page.')
        page = pdf[number - 1]
        width, height = page.get_size()
        textpage = page.get_textpage()
        text = textpage.get_text_range()
        kept = [(i, ch.casefold()) for i, ch in enumerate(text) if not ch.isspace()]
        squeezed = ''.join(ch for _, ch in kept)
        needle = ''.join(quote.split()).casefold()
        start = squeezed.find(needle) if needle else -1
        if start < 0:
            return []
        first, last = kept[start][0], kept[start + len(needle) - 1][0]
        rects = []
        for i in range(textpage.count_rects(first, last - first + 1)):
            left, bottom, right, top = textpage.get_rect(i)
            rects.append([round(left / width, 4), round(1 - top / height, 4), round(right / width, 4), round(1 - bottom / height, 4)])
        return rects
    finally:
        pdf.close()
