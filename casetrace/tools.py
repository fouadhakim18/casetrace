"""Tools the investigator agent may call: exact arithmetic and page reading."""
from datetime import date
from decimal import Decimal, InvalidOperation

def calculate(operation, a, b):
    try:
        if operation=='days_between': return {'result':(date.fromisoformat(b)-date.fromisoformat(a)).days,'unit':'days'}
        x,y = Decimal(str(a)),Decimal(str(b))
        if not x.is_finite() or not y.is_finite(): raise ValueError('Finite numbers required')
        if operation=='add': value=x+y
        elif operation=='subtract': value=x-y
        elif operation=='multiply': value=x*y
        else: raise ValueError('Unsupported operation')
        return {'result':str(value)}
    except (InvalidOperation,TypeError,OverflowError): raise ValueError('Invalid numeric input') from None

def read_page(documents, document_id, page):
    for d in documents:
        if d['id']==document_id:
            for p in d['pages']:
                if p['number']==page: return {'document_id':d['id'],'name':d['name'],'page':page,'text':p['text'][:12000]}
    raise ValueError('Unknown document/page')
