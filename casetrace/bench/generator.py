"""Synthetic insurance-claim dossiers with injected, labelled anomalies.

Every dossier is fictional and fully determined by ``(seed, index)``. A dossier is
first built as a consistent "truth" (dates, amounts, references), then each document
gets its own *view* of that truth. Anomalies are injected by editing one view, so the
ground truth is known by construction:

* ``contradiction``       – two documents disagree (incident date, policy number,
                            claimed amount, place of the damage)
* ``arithmetic``          – totals of an estimate or invoice do not add up
* ``duplicate``           – the same invoice number is billed twice (not a labelled copy)
* ``missing_information`` – a document listed as attached is not in the dossier
* ``timeline``            – an impossible chronology (invoice or inspection before the incident)

Two wording families exist. Family A is used for the development split and half of the
test split; family B (different titles, labels and sentence structure) appears only in
the test split, to measure how methods cope with wording they were not developed on.

Benign *traps* look suspicious but are not anomalies: a labelled invoice copy, a
one-cent VAT rounding, an abbreviated name, a commercial discount on the invoice.
Documents also carry distractor dates and amounts (policy start date, deductible,
payment due date, estimate validity).
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

DEFAULT_SEED = 2026
DEV_SIZE = 40  # dossiers 0..39 are the development split; the rest is the held-out test split

MONTHS = {
    'fr': ['janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août',
           'septembre', 'octobre', 'novembre', 'décembre'],
    'en': ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
           'September', 'October', 'November', 'December'],
}


def money(value) -> Decimal:
    return Decimal(value).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def fmt_date(d: date, style: str, lang: str) -> str:
    if style == 'iso':
        return d.isoformat()
    if style == 'slash':  # French documents only: day/month/year
        return d.strftime('%d/%m/%Y')
    if style == 'us':
        return f'{MONTHS["en"][d.month - 1]} {d.day}, {d.year}'
    return f'{d.day} {MONTHS[lang][d.month - 1]} {d.year}'


def fmt_amount(x: Decimal, style: str) -> str:
    x = money(x)
    sign = '-' if x < 0 else ''
    whole, cents = f'{abs(x):.2f}'.split('.')
    groups = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    if style == 'fr':
        return f'{sign}{" ".join(groups)},{cents} €'
    if style == 'en':
        return f'{sign}€{",".join(groups)}.{cents}'
    return f'{sign}{"".join(groups)}.{cents} EUR'


# --------------------------------------------------------------------------- vocabulary

SCENARIOS = {
    'water': {
        'fr': {'incident': 'dégât des eaux', 'cause': ["la rupture d'un flexible d'alimentation", "une fuite sur un raccord de canalisation", "le débordement d'un appareil ménager"],
               'places': ['dans la cuisine', 'dans la salle de bain', 'dans la buanderie', 'dans le cellier']},
        'en': {'incident': 'water damage', 'cause': ['a burst supply hose', 'a leaking pipe joint', 'an overflowing appliance'],
               'places': ['in the kitchen', 'in the bathroom', 'in the laundry room', 'in the utility room']},
        'items': [('Recherche de fuite et diagnostic', 'Leak detection and diagnosis', 120, 260),
                  ('Remplacement du flexible et des raccords', 'Replacement of hose and fittings', 90, 240),
                  ('Séchage technique des murs', 'Technical drying of walls', 280, 640),
                  ('Reprise des peintures', 'Repainting', 350, 900),
                  ('Remplacement du revêtement de sol', 'Floor covering replacement', 480, 1400),
                  ('Dépose et repose du mobilier', 'Removal and refitting of furniture', 110, 320)],
    },
    'burglary': {
        'police': True,
        'fr': {'incident': 'vol par effraction', 'cause': ["le forçage de la porte d'entrée", "le bris d'une fenêtre", "l'arrachement d'un volet"],
               'places': ["au niveau de la porte d'entrée", 'au niveau de la fenêtre du salon', 'au niveau de la porte du garage', 'au niveau de la baie vitrée']},
        'en': {'incident': 'burglary', 'cause': ['the front door being forced', 'a broken window', 'a shutter being torn off'],
               'places': ['at the front door', 'at the living-room window', 'at the garage door', 'at the patio door']},
        'items': [("Remplacement de la serrure multipoints", 'Replacement of multipoint lock', 280, 620),
                  ("Remplacement du vitrage", 'Glazing replacement', 190, 540),
                  ("Réparation du dormant de porte", 'Door frame repair', 150, 420),
                  ("Fermeture provisoire d'urgence", 'Emergency temporary closure', 120, 260),
                  ("Pose d'un volet neuf", 'New shutter installation', 380, 880)],
    },
    'storm': {
        'fr': {'incident': 'dommage causé par la tempête', 'cause': ["l'arrachement de tuiles par le vent", "la chute d'une branche", 'des infiltrations sous toiture'],
               'places': ['sur la toiture du garage', 'sur la toiture principale', 'sur la véranda', "sur l'abri de jardin"]},
        'en': {'incident': 'storm damage', 'cause': ['roof tiles torn off by the wind', 'a fallen branch', 'water seeping under the roof'],
               'places': ['on the garage roof', 'on the main roof', 'on the conservatory', 'on the garden shed']},
        'items': [('Bâchage provisoire', 'Temporary tarpaulin cover', 140, 360),
                  ('Remplacement de tuiles', 'Roof tile replacement', 420, 1300),
                  ('Réfection de la gouttière', 'Gutter repair', 160, 480),
                  ('Remplacement de liteaux', 'Batten replacement', 210, 560),
                  ('Évacuation des gravats', 'Debris removal', 90, 240)],
    },
    'fire': {
        'fr': {'incident': "début d'incendie", 'cause': ["un court-circuit sur un appareil électrique", "une friteuse laissée sans surveillance", "un défaut sur une multiprise"],
               'places': ['dans la cuisine', 'dans le salon', 'dans le garage', 'dans la chambre parentale']},
        'en': {'incident': 'small fire', 'cause': ['a short circuit in an electrical appliance', 'an unattended deep fryer', 'a faulty power strip'],
               'places': ['in the kitchen', 'in the living room', 'in the garage', 'in the main bedroom']},
        'items': [('Nettoyage des suies', 'Soot cleaning', 260, 720),
                  ("Remplacement du tableau électrique", 'Electrical panel replacement', 520, 1250),
                  ('Reprise du plafond', 'Ceiling repair', 340, 860),
                  ('Remplacement de la hotte', 'Extractor hood replacement', 230, 560),
                  ("Désodorisation des locaux", 'Odour removal', 150, 380)],
    },
    'glass': {
        'fr': {'incident': 'bris de glace', 'cause': ["un choc accidentel", "la projection d'un objet", 'un choc thermique'],
               'places': ['sur la baie vitrée du séjour', 'sur la porte-fenêtre de la cuisine', 'sur la vitrine du rez-de-chaussée', 'sur la fenêtre de la chambre']},
        'en': {'incident': 'glass breakage', 'cause': ['an accidental impact', 'a thrown object', 'a thermal shock'],
               'places': ['on the living-room picture window', 'on the kitchen French window', 'on the ground-floor shopfront', 'on the bedroom window']},
        'items': [('Dépose du vitrage endommagé', 'Removal of damaged glazing', 90, 220),
                  ('Fourniture du double vitrage', 'Supply of double glazing', 380, 1150),
                  ('Pose et calfeutrement', 'Fitting and sealing', 160, 420),
                  ('Mise en sécurité provisoire', 'Temporary safety closure', 100, 230),
                  ('Réglage de la menuiserie', 'Joinery adjustment', 80, 190)],
    },
}

PEOPLE = [('Camille', 'Lefèvre'), ('Julien', 'Marchand'), ('Nadia', 'Benali'), ('Thomas', 'Girard'), ('Sophie', 'Lambert'),
          ('Karim', 'Haddad'), ('Élise', 'Moreau'), ('Antoine', 'Roussel'), ('Inès', 'Fontaine'), ('Hugo', 'Perrin'),
          ('Claire', 'Dumont'), ('Yanis', 'Mercier'), ('Laura', 'Chevalier'), ('Mathieu', 'Renard'), ('Sarah', 'Colin')]
STREETS = ['rue des Tilleuls', 'avenue du Parc', 'rue de la Fontaine', 'allée des Acacias', 'boulevard Voltaire',
           'rue du Moulin', 'impasse des Lilas', 'chemin des Vignes']
CITIES = ['Valmont-sur-Seine', 'Clairbourg', 'Saint-Aubin-le-Lac', 'Rochefontaine', 'Villeneuve-des-Prés', 'Montclair']
COMPANIES = ['Atelier Bâti Services', 'Rénov Habitat Conseil', 'Entreprise Duval & Fils', 'Artisans Réunis du Val',
             'Sarl Toit & Façade', 'Maison Leblanc Travaux']
EXPERTS = ['Cabinet Expertise Méridienne', 'Cabinet Aubert Expertises', 'Experts Associés du Centre']
INSURER = 'Assurances Fictives de Démonstration'

FILE_NAMES = {
    'fr': {'declaration': 'declaration.pdf', 'expert_report': 'rapport_expertise.pdf', 'estimate': 'devis.pdf',
           'invoice': 'facture.pdf', 'copy': 'facture_copie.pdf', 'second_invoice': 'facture_2.pdf',
           'police_report': 'recepisse_plainte.pdf', 'email': 'courriel_accuse_reception.pdf'},
    'en': {'declaration': 'declaration.pdf', 'expert_report': 'expert_report.pdf', 'estimate': 'estimate.pdf',
           'invoice': 'invoice.pdf', 'copy': 'invoice_copy.pdf', 'second_invoice': 'invoice_2.pdf',
           'police_report': 'police_report.pdf', 'email': 'acknowledgement_email.pdf'},
}

# How a required attachment is named inside the declaration letter.
ATTACHMENT_LABELS = {
    'fr': {'estimate': 'le devis de réparation', 'invoice': 'la facture des travaux',
           'expert_report': "le rapport d'expertise", 'police_report': 'le récépissé de dépôt de plainte'},
    'en': {'estimate': 'the repair estimate', 'invoice': 'the invoice for the works',
           'expert_report': 'the expert report', 'police_report': 'the police report'},
}

ATTACHMENT_LABELS_ALT = {
    'fr': {'estimate': "devis de l'artisan", 'invoice': 'facture acquittée',
           'expert_report': "compte rendu de l'expert", 'police_report': 'récépissé de plainte'},
    'en': {'estimate': "contractor's quotation", 'invoice': 'paid invoice',
           'expert_report': "loss adjuster's report", 'police_report': 'police complaint receipt'},
}

ANOMALY_SUBTYPES = [
    ('contradiction', 'incident_date'), ('contradiction', 'policy_number'), ('contradiction', 'claimed_amount'),
    ('contradiction', 'location'), ('arithmetic', 'subtotal'), ('arithmetic', 'vat'), ('arithmetic', 'total'),
    ('duplicate', 'second_invoice'), ('missing_information', 'attachment'),
    ('timeline', 'invoice_before_incident'), ('timeline', 'inspection_before_incident'),
]
TRAPS = ['labelled_copy', 'vat_rounding', 'name_abbreviation', 'invoice_discount']


# --------------------------------------------------------------------------- data classes

@dataclass
class Document:
    name: str
    doc_type: str          # value of models.DocType
    blocks: list           # ('title'|'h'|'p'|'note', text) or ('table', rows)
    facts: dict            # oracle facts, same shape as models.DocumentFacts (without document_id)


@dataclass
class Dossier:
    id: str
    index: int
    split: str
    lang: str
    scenario: str
    title: str
    template: str = 'seen'   # 'seen' = wording family A (dev + part of test); 'unseen' = family B (test only)
    documents: list[Document] = field(default_factory=list)
    anomalies: list[dict] = field(default_factory=list)
    traps: list[str] = field(default_factory=list)
    retrieval_queries: list[dict] = field(default_factory=list)

    def truth(self) -> dict:
        return {'id': self.id, 'index': self.index, 'split': self.split, 'lang': self.lang, 'scenario': self.scenario,
                'template': self.template, 'title': self.title, 'documents': [d.name for d in self.documents], 'anomalies': self.anomalies,
                'traps': self.traps, 'retrieval_queries': self.retrieval_queries,
                'oracle_facts': {d.name: d.facts for d in self.documents}}


def fact(value, quote) -> dict:
    return {'value': str(value), 'quote': quote}


# --------------------------------------------------------------------------- generation

def build_dossier(index: int, seed: int = DEFAULT_SEED) -> Dossier:
    rng = random.Random(seed * 100_003 + index)
    lang = rng.choice(['fr', 'en'])
    key = rng.choice(list(SCENARIOS))
    scenario, words = SCENARIOS[key], SCENARIOS[key][lang]
    first, last = rng.choice(PEOPLE)
    city = rng.choice(CITIES)

    # ---- the consistent truth
    incident = date(2026, 1, 5) + timedelta(days=rng.randrange(0, 240))
    truth = {
        'name': f'{first} {last}', 'address': f'{rng.randrange(2, 90)} {rng.choice(STREETS)}, {city}',
        'policy': f'POL-{rng.randrange(100000, 999999)}', 'claim_ref': f'SIN-2026-{rng.randrange(10000, 99999)}',
        'incident': incident, 'declared': incident + timedelta(days=rng.randrange(1, 5)),
        'inspection': incident + timedelta(days=rng.randrange(5, 12)),
        'estimate_date': incident + timedelta(days=rng.randrange(6, 14)),
        'subscription': incident - timedelta(days=rng.randrange(200, 1500)),
        'place': rng.choice(words['places']), 'cause': rng.choice(words['cause']),
        'company': f'{rng.choice(COMPANIES)} — {rng.randrange(1, 40)} zone artisanale, {city}', 'expert': rng.choice(EXPERTS),
        'estimate_no': f'DV-2026-{rng.randrange(1000, 9999)}', 'invoice_no': f'FA-2026-{rng.randrange(1000, 9999)}',
        'deductible': money(rng.choice([120, 150, 180, 230, 300])), 'vat_rate': Decimal(rng.choice(['20', '20', '10'])),
    }
    truth['invoice_date'] = truth['estimate_date'] + timedelta(days=rng.randrange(8, 25))
    chosen = rng.sample(scenario['items'], rng.randrange(3, min(5, len(scenario['items'])) + 1))
    items = [(fr if lang == 'fr' else en, money(rng.randrange(lo * 2, hi * 2) / 2)) for fr, en, lo, hi in chosen]

    required = ['estimate', 'invoice', 'expert_report'] + (['police_report'] if scenario.get('police') else [])
    present = set(required)

    # ---- pick anomalies and traps
    # At most one anomaly per kind, kinds drawn uniformly, so the benchmark stays balanced
    # and every anomaly has a single unambiguous label.
    n_anomalies = rng.choices([0, 1, 2, 3], weights=[30, 35, 25, 10])[0]
    kinds = rng.sample(sorted({k for k, _ in ANOMALY_SUBTYPES}), n_anomalies)
    picked: list[tuple[str, str]] = []
    for kind in kinds:
        options = [s for k, s in ANOMALY_SUBTYPES if k == kind]
        if 'timeline' in kinds:  # a shifted incident date would blur what "before the incident" means
            options = [s for s in options if s != 'incident_date']
        picked.append((kind, rng.choice(options)))
    traps = [t for t in rng.sample(TRAPS, rng.choice([0, 1, 1, 2]))
             if not (t == 'labelled_copy' and ('duplicate', 'second_invoice') in picked)]

    # ---- per-document views of the truth
    def totals(lines, vat_rate):
        subtotal = sum((a for _, a in lines), Decimal('0'))
        vat = money(subtotal * vat_rate / 100)
        return {'items': list(lines), 'subtotal': money(subtotal), 'vat': vat, 'total': money(subtotal + vat)}

    estimate = totals(items, truth['vat_rate'])
    invoice_lines = list(items)
    if 'invoice_discount' in traps:
        rebate = -money(estimate['subtotal'] * Decimal(rng.choice(['0.05', '0.08', '0.10'])))
        invoice_lines.append(('Remise commerciale' if lang == 'fr' else 'Commercial discount', rebate))
    invoice = totals(invoice_lines, truth['vat_rate'])
    if 'vat_rounding' in traps:  # one cent off: a rounding difference, not an error
        invoice['vat'] += Decimal('0.01')
        invoice['total'] += Decimal('0.01')

    view = {
        'declaration': {'incident': truth['incident'], 'policy': truth['policy'], 'place': truth['place']},
        'expert_report': {'incident': truth['incident'], 'policy': truth['policy'], 'place': truth['place'],
                          'inspection': truth['inspection'],
                          'name': f'{first[0]}. {last}' if 'name_abbreviation' in traps else truth['name']},
        'estimate': dict(estimate, policy=truth['policy'], date=truth['estimate_date']),
        'invoice': dict(invoice, policy=truth['policy'], date=truth['invoice_date']),
        'police_report': {'incident': truth['incident']},
    }
    names = FILE_NAMES[lang]
    anomalies: list[dict] = []

    def record(kind, subtype, docs, description):
        anomalies.append({'kind': kind, 'subtype': subtype, 'documents': docs, 'description': description})

    for kind, subtype in picked:
        if subtype == 'incident_date':
            shifted = truth['incident'] + timedelta(days=rng.randrange(2, 6))
            view['expert_report']['incident'] = shifted
            view['expert_report']['inspection'] = max(view['expert_report']['inspection'], shifted + timedelta(days=2))
            record(kind, subtype, [names['declaration'], names['expert_report']],
                   f'Declaration says the incident happened on {truth["incident"]}, the expert report says {shifted}.')
        elif subtype == 'policy_number':
            target = rng.choice(['expert_report', 'invoice'])
            wrong = f'POL-{(int(truth["policy"][4:]) + rng.randrange(1000, 90000)) % 900000 + 100000}'
            view[target]['policy'] = wrong
            record(kind, subtype, [names['declaration'], names[target]],
                   f'Policy number {truth["policy"]} in the declaration but {wrong} in the {target}.')
        elif subtype == 'location':
            other = rng.choice([p for p in words['places'] if p != truth['place']])
            view['expert_report']['place'] = other
            record(kind, subtype, [names['declaration'], names['expert_report']],
                   f'Declaration places the damage "{truth["place"]}", the expert report "{other}".')
        elif kind == 'arithmetic':
            target = rng.choice(['estimate', 'invoice'])
            error = money(rng.choice([1, -1]) * rng.randrange(40, 400))
            doc = view[target]
            if subtype == 'subtotal':    # wrong sum of lines; VAT and total follow the wrong subtotal
                doc['subtotal'] += error
                doc['vat'] = money(doc['subtotal'] * truth['vat_rate'] / 100)
                doc['total'] = doc['subtotal'] + doc['vat']
            elif subtype == 'vat':       # wrong VAT amount; total follows
                doc['vat'] += error
                doc['total'] = doc['subtotal'] + doc['vat']
            else:                        # total does not equal subtotal + VAT
                doc['total'] += error
            record(kind, subtype, [names[target]], f'The {subtype} of the {target} is off by {abs(error)} EUR.')
        elif subtype == 'second_invoice':
            view['second_invoice'] = dict(view['invoice'], date=truth['invoice_date'] + timedelta(days=rng.randrange(9, 30)))
            record(kind, subtype, [names['invoice'], names['second_invoice']],
                   f'Invoice number {truth["invoice_no"]} is billed on two different dates without any copy label.')
        elif subtype == 'attachment':
            missing = rng.choice([d for d in required if d != 'invoice'])
            present.discard(missing)
            record(kind, subtype, [names['declaration']],
                   f'The declaration lists {missing} as attached but the dossier does not contain it.')
        elif subtype == 'invoice_before_incident':
            early = truth['incident'] - timedelta(days=rng.randrange(4, 40))
            view['invoice']['date'] = early
            record(kind, subtype, [names['invoice'], names['declaration']],
                   f'The repair invoice is dated {early}, before the incident ({truth["incident"]}).')
        elif subtype == 'inspection_before_incident':
            early = truth['incident'] - timedelta(days=rng.randrange(2, 20))
            view['expert_report']['inspection'] = early
            record(kind, subtype, [names['expert_report']],
                   f'The expert visit is dated {early}, before the incident ({truth["incident"]}).')

    # The policyholder claims what the invoice states, unless that contradiction is injected.
    claimed = view['invoice']['total']
    if ('contradiction', 'claimed_amount') in picked:
        claimed = money(claimed * Decimal(rng.choice(['1.12', '1.18', '1.25', '1.35'])))
        record('contradiction', 'claimed_amount', [names['declaration'], names['invoice']],
               f'The declaration claims {claimed} EUR while the invoice total is {view["invoice"]["total"]} EUR.')
    view['declaration']['claimed'] = claimed
    # Every document an anomaly refers to must exist; otherwise redraw the dossier.
    available = {names['declaration']} | {names[d] for d in present} | ({names['second_invoice']} & {names[k] for k in view if k in names})
    if any(n not in available for a in anomalies for n in a['documents']):
        raise _Retry()

    # Half of the held-out test split uses a second wording family that never appears in dev.
    template = 'unseen' if index >= DEV_SIZE and rng.random() < 0.5 else 'seen'
    writer = _Writer(lang, rng, truth, words, view, required, present, template)
    order = ['declaration', 'expert_report', 'estimate', 'invoice', 'second_invoice', 'police_report']
    documents = [writer.build(kind) for kind in order
                 if kind == 'declaration' or kind in present or (kind == 'second_invoice' and kind in view)]
    if 'labelled_copy' in traps:
        documents.append(writer.build('copy'))
    if rng.random() < 0.5:
        documents.append(writer.build('email'))
    for number, doc in enumerate(documents, 1):
        doc.name = f'{number:02d}_{doc.name}'
    renamed = {d.name[3:]: d.name for d in documents}
    for a in anomalies:
        a['documents'] = [renamed[n] for n in a['documents']]

    base = {names[k] for k in ('declaration', 'expert_report', 'estimate', 'invoice')}
    queries = _retrieval_queries(lang, {d.doc_type: d.name for d in documents if d.name[3:] in base})
    title = f'{words["incident"].capitalize()} · {truth["name"]} · {truth["claim_ref"]}'
    return Dossier(id=f'D{index:03d}', index=index, split='dev' if index < DEV_SIZE else 'test', lang=lang, scenario=key,
                   title=title, template=template, documents=documents, anomalies=anomalies, traps=traps, retrieval_queries=queries)


class _Retry(Exception):
    """Raised for the rare inconsistent draw; the caller redraws with a derived seed."""


def generate(n: int = 200, seed: int = DEFAULT_SEED) -> list[Dossier]:
    dossiers = []
    for index in range(n):
        attempt = seed
        while True:
            try:
                dossiers.append(build_dossier(index, attempt))
                break
            except _Retry:
                attempt += 7919
    return dossiers


def _retrieval_queries(lang, by_type):
    wording = {
        'fr': {'declaration': "date du sinistre déclarée par l'assuré et montant demandé",
               'expert_report': "date de la visite de l'expert et constatations sur place",
               'estimate': 'montant total du devis de réparation et durée de validité',
               'invoice': 'numéro de facture, total TTC et date limite de règlement'},
        'en': {'declaration': 'incident date stated by the policyholder and amount claimed',
               'expert_report': 'date of the expert visit and on-site observations',
               'estimate': 'total amount of the repair estimate and validity period',
               'invoice': 'invoice number, total including VAT and payment due date'},
    }[lang]
    return [{'query': wording[t], 'expected_file': name} for t, name in by_type.items() if t in wording]


# --------------------------------------------------------------------------- document writers

class _Writer:
    """Turns the per-document views into text blocks and oracle facts."""

    def __init__(self, lang, rng, truth, words, view, required, present, template='seen'):
        self.lang, self.rng, self.t, self.words, self.view = lang, rng, truth, words, view
        self.alt = template == 'unseen'
        self.labels = (ATTACHMENT_LABELS_ALT if self.alt else ATTACHMENT_LABELS)[lang]
        self.required, self.present = required, present
        self.fr = lang == 'fr'
        self.banner = ('DOSSIER FICTIF — données synthétiques générées pour une démonstration logicielle.' if self.fr else
                       'FICTIONAL DOSSIER — synthetic data generated for a software demonstration.')

    def date_style(self):
        return self.rng.choice(['long', 'slash', 'iso'] if self.fr else ['long', 'us', 'iso'])

    def amount_style(self):
        return self.rng.choice(['fr', 'fr', 'iso'] if self.fr else ['en', 'en', 'iso'])

    def build(self, kind) -> Document:
        doc = getattr(self, '_' + kind)()
        doc.blocks.insert(0, ('note', self.banner))
        return doc

    # ---- declaration letter
    def _declaration(self):
        t, v, ds, am = self.t, self.view['declaration'], self.date_style(), self.amount_style()
        incident, declared = fmt_date(v['incident'], ds, self.lang), fmt_date(t['declared'], ds, self.lang)
        subscription = fmt_date(t['subscription'], ds, self.lang)
        claimed, deductible = fmt_amount(v['claimed'], am), fmt_amount(t['deductible'], am)
        labels = [self.labels[d] for d in self.required]
        if self.alt and self.fr:
            blocks = [
                ('title', 'Formulaire de déclaration en ligne — récapitulatif'),
                ('p', f'Dossier {t["claim_ref"]} · {INSURER}'),
                ('p', f'Assuré(e) : {t["name"]}<br/>Adresse du risque : {t["address"]}<br/>Numéro de police : {v["policy"]} '
                      f'(prise d\'effet : {subscription})'),
                ('h', 'Événement'),
                ('p', f'Nature : {self.words["incident"]}<br/>Date de l\'événement : {incident}<br/>Localisation des dommages : {v["place"]}'),
                ('p', f'Circonstances décrites par l\'assuré(e) : {t["cause"]}. Des mesures conservatoires ont été prises immédiatement.'),
                ('h', 'Demande'),
                ('p', f'Indemnisation demandée : {claimed}<br/>Franchise prévue au contrat (non déduite) : {deductible}'),
                ('p', 'Justificatifs transmis avec ce formulaire : ' + ', '.join(labels) + '.'),
                ('p', f'Formulaire validé électroniquement le {declared} par {t["name"]}.'),
            ]
        elif self.alt:
            blocks = [
                ('title', 'Online claim form — summary'),
                ('p', f'File {t["claim_ref"]} · {INSURER}'),
                ('p', f'Policyholder: {t["name"]}<br/>Insured address: {t["address"]}<br/>Policy reference: {v["policy"]} '
                      f'(cover started {subscription})'),
                ('h', 'Event'),
                ('p', f'Type: {self.words["incident"]}<br/>Date of loss: {incident}<br/>Where the damage is: {v["place"]}'),
                ('p', f'Circumstances described by the policyholder: {t["cause"]}. Protective measures were taken immediately.'),
                ('h', 'Request'),
                ('p', f'Compensation requested: {claimed}<br/>Policy deductible (not yet deducted): {deductible}'),
                ('p', 'Supporting documents sent with this form: ' + ', '.join(labels) + '.'),
                ('p', f'Form submitted electronically on {declared} by {t["name"]}.'),
            ]
        elif self.fr:
            blocks = [
                ('title', 'Déclaration de sinistre'),
                ('p', f'{t["name"]}<br/>{t["address"]}'),
                ('p', f'À l\'attention du service indemnisation — {INSURER}'),
                ('p', f'Objet : déclaration de sinistre, contrat n° {v["policy"]} (dossier {t["claim_ref"]})'),
                ('p', 'Madame, Monsieur,'),
                ('p', self.rng.choice([
                    f'Titulaire du contrat multirisque habitation n° {v["policy"]}, souscrit le {subscription}, je vous informe '
                    f'qu\'un {self.words["incident"]} est survenu le {incident} {v["place"]} de mon logement.',
                    f'Je me permets de vous déclarer un {self.words["incident"]} qui s\'est produit le {incident} {v["place"]}, '
                    f'à mon domicile assuré par le contrat n° {v["policy"]} (en vigueur depuis le {subscription}).'])),
                ('p', f'D\'après les premiers éléments, le sinistre a pour origine {t["cause"]}. J\'ai pris sans délai les mesures '
                      'conservatoires nécessaires afin de limiter l\'aggravation des dommages.'),
                ('p', f'Le montant total dont je sollicite la prise en charge s\'élève à {claimed}, avant application de la '
                      f'franchise contractuelle de {deductible}.'),
                ('p', 'Vous trouverez en pièces jointes : ' + ' ; '.join(labels) + '.'),
                ('p', 'Je reste à votre disposition pour tout renseignement complémentaire et vous prie d\'agréer, Madame, '
                      'Monsieur, l\'expression de mes salutations distinguées.'),
                ('p', f'Fait à {t["address"].split(", ")[1]}, le {declared}.<br/>{t["name"]}'),
            ]
        else:
            blocks = [
                ('title', 'Claim declaration'),
                ('p', f'{t["name"]}<br/>{t["address"]}'),
                ('p', f'To the claims department — {INSURER}'),
                ('p', f'Subject: claim declaration, policy no. {v["policy"]} (file {t["claim_ref"]})'),
                ('p', 'Dear Sir or Madam,'),
                ('p', self.rng.choice([
                    f'As the holder of home insurance policy no. {v["policy"]}, taken out on {subscription}, I am writing to report '
                    f'{self.words["incident"]} that occurred on {incident} {v["place"]} of my home.',
                    f'I wish to report {self.words["incident"]} which took place on {incident} {v["place"]}, at my home insured '
                    f'under policy no. {v["policy"]} (in force since {subscription}).'])),
                ('p', f'From what could be established so far, the incident was caused by {t["cause"]}. I immediately took the '
                      'necessary protective measures to prevent further damage.'),
                ('p', f'The total amount I am asking you to cover is {claimed}, before the contractual deductible of {deductible}.'),
                ('p', 'Please find attached: ' + '; '.join(labels) + '.'),
                ('p', 'I remain at your disposal for any further information.<br/>Yours faithfully,'),
                ('p', f'{t["address"].split(", ")[1]}, {declared}.<br/>{t["name"]}'),
            ]
        facts = {'doc_type': 'declaration', 'policy_number': fact(v['policy'], v['policy']),
                 'incident_date': fact(v['incident'], incident), 'document_date': fact(t['declared'], declared),
                 'claimed_amount': fact(v['claimed'], claimed), 'incident_location': fact(v['place'], v['place']),
                 'required_documents': [fact(d, self.labels[d]) for d in self.required]}
        return Document(FILE_NAMES[self.lang]['declaration'], 'declaration', blocks, facts)

    # ---- expert report (two pages of narrative)
    def _expert_report(self):
        t, v, ds = self.t, self.view['expert_report'], self.date_style()
        incident, inspection = fmt_date(v['incident'], ds, self.lang), fmt_date(v['inspection'], ds, self.lang)
        written = fmt_date(max(v['inspection'], v['incident']) + timedelta(days=2), ds, self.lang)
        written_iso = max(v['inspection'], v['incident']) + timedelta(days=2)
        if self.alt and self.fr:
            blocks = [
                ('title', "Compte rendu d'expertise"),
                ('p', f'{t["expert"]} pour le compte de {INSURER}'),
                ('p', f'Dossier {t["claim_ref"]} — police {v["policy"]} — assuré : {v["name"]}'),
                ('p', f'Sinistre du {incident} · Passage de l\'expert : {inspection}'),
                ('h', 'Ce que nous avons vu'),
                ('p', f'Lors de notre passage, en présence de l\'assuré, nous avons relevé des dégradations {v["place"]}. '
                      f'Elles correspondent à un {self.words["incident"]} dont l\'origine probable est {t["cause"]}.'),
                ('p', 'Des photographies et des mesures ont été réalisées. Le reste du bien ne présente pas de désordre visible.'),
                ('pagebreak', ''),
                ('h', 'Notre avis'),
                ('p', 'Rien ne permet de retenir un défaut d\'entretien. Les mesures prises par l\'assuré étaient adaptées. '
                      'Nous ne chiffrons pas les réparations : le chiffrage relève de l\'entreprise choisie par l\'assuré.'),
                ('p', 'Cet avis est donné sous réserve des justificatifs et ne préjuge pas des garanties du contrat.'),
                ('p', f'Rédigé le {written}.'),
            ]
        elif self.alt:
            blocks = [
                ('title', "Loss adjuster's report"),
                ('p', f'{t["expert"]} on behalf of {INSURER}'),
                ('p', f'File {t["claim_ref"]} — policy {v["policy"]} — policyholder: {v["name"]}'),
                ('p', f'Loss dated {incident} · Adjuster on site: {inspection}'),
                ('h', 'What we saw'),
                ('p', f'During our call, with the policyholder present, we noted deterioration {v["place"]}. '
                      f'It matches {self.words["incident"]} whose likely origin is {t["cause"]}.'),
                ('p', 'Photographs and measurements were taken. The rest of the property shows no visible disorder.'),
                ('pagebreak', ''),
                ('h', 'Our opinion'),
                ('p', 'Nothing suggests a lack of maintenance. The measures taken by the policyholder were appropriate. '
                      'We do not cost the repairs: costing is a matter for the contractor chosen by the policyholder.'),
                ('p', 'This opinion is subject to supporting documents and does not prejudge policy cover.'),
                ('p', f'Written on {written}.'),
            ]
        elif self.fr:
            blocks = [
                ('title', "Rapport d'expertise"),
                ('p', f'{t["expert"]} — mission confiée par {INSURER}'),
                ('p', f'Références : dossier {t["claim_ref"]}, contrat n° {v["policy"]}. Assuré : {v["name"]}, {t["address"]}.'),
                ('h', '1. Objet de la mission'),
                ('p', f'Nous avons été mandatés afin de constater les dommages consécutifs à un {self.words["incident"]} '
                      f'déclaré comme étant survenu le {incident}, d\'en rechercher l\'origine et d\'en apprécier l\'étendue.'),
                ('h', '2. Déroulement des opérations'),
                ('p', f'Notre visite sur place s\'est tenue le {inspection}, en présence de l\'assuré. Les opérations ont été '
                      'menées de manière contradictoire. Aucune difficulté d\'accès n\'a été rencontrée.'),
                ('h', '3. Constatations'),
                ('p', f'Les dommages sont localisés {v["place"]}. Les désordres observés sont compatibles avec {t["cause"]}. '
                      'Nous avons procédé à des relevés photographiques ainsi qu\'à des mesures sur les éléments atteints.'),
                ('p', 'Les parties voisines ne présentent pas de dégradation apparente au jour de notre passage. '
                      'L\'état général du bien est conforme à un usage normal et à un entretien régulier.'),
                ('pagebreak', ''),
                ('h', '4. Analyse'),
                ('p', 'Les éléments recueillis ne font pas apparaître de défaut d\'entretien caractérisé. Les mesures '
                      'conservatoires prises par l\'assuré apparaissent adaptées. Le chiffrage détaillé des réparations '
                      'relève du devis établi par l\'entreprise sollicitée par l\'assuré ; il ne nous appartient pas de le reproduire ici.'),
                ('p', 'Sous réserve des justificatifs produits, les travaux décrits nous paraissent en rapport avec les dommages constatés.'),
                ('h', '5. Conclusion'),
                ('p', 'Le présent rapport est établi sur la base des constatations effectuées et des déclarations recueillies. '
                      'Il ne préjuge pas de l\'application des garanties du contrat.'),
                ('p', f'Rapport établi le {written}.'),
            ]
        else:
            blocks = [
                ('title', 'Expert report'),
                ('p', f'{t["expert"]} — assignment commissioned by {INSURER}'),
                ('p', f'References: file {t["claim_ref"]}, policy no. {v["policy"]}. Policyholder: {v["name"]}, {t["address"]}.'),
                ('h', '1. Purpose of the assignment'),
                ('p', f'We were instructed to record the damage resulting from {self.words["incident"]} reported as having '
                      f'occurred on {incident}, to establish its origin and to assess its extent.'),
                ('h', '2. Conduct of the inspection'),
                ('p', f'Our on-site visit took place on {inspection}, in the presence of the policyholder. '
                      'The inspection was carried out jointly. No access difficulty was encountered.'),
                ('h', '3. Observations'),
                ('p', f'The damage is located {v["place"]}. The disorders observed are consistent with {t["cause"]}. '
                      'We took photographs and measurements of the affected elements.'),
                ('p', 'Adjacent areas show no apparent deterioration on the day of our visit. '
                      'The general condition of the property is consistent with normal use and regular maintenance.'),
                ('pagebreak', ''),
                ('h', '4. Analysis'),
                ('p', 'The information gathered does not reveal any clear lack of maintenance. The protective measures taken '
                      'by the policyholder appear appropriate. The detailed costing of the repairs is a matter for the estimate '
                      'drawn up by the contractor chosen by the policyholder; it is not reproduced here.'),
                ('p', 'Subject to the supporting documents provided, the works described appear consistent with the damage observed.'),
                ('h', '5. Conclusion'),
                ('p', 'This report is based on the observations made and the statements collected. '
                      'It does not prejudge the application of the policy cover.'),
                ('p', f'Report issued on {written}.'),
            ]
        facts = {'doc_type': 'expert_report', 'policy_number': fact(v['policy'], v['policy']),
                 'incident_date': fact(v['incident'], incident), 'inspection_date': fact(v['inspection'], inspection),
                 'document_date': fact(written_iso, written), 'incident_location': fact(v['place'], v['place'])}
        return Document(FILE_NAMES[self.lang]['expert_report'], 'expert_report', blocks, facts)

    # ---- estimate / invoice / copy / second invoice share one layout
    def _commercial(self, kind, v, number, name_key, copy=False):
        t, ds, am = self.t, self.date_style(), self.amount_style()
        is_invoice = kind == 'invoice'
        issued = fmt_date(v['date'], ds, self.lang)
        extra_date = fmt_date(v['date'] + timedelta(days=30), ds, self.lang)
        rate = f'{t["vat_rate"]} %' if self.fr else f'{t["vat_rate"]}%'
        vat_label = f'TVA ({rate})' if self.fr else f'VAT ({rate})'
        sub_label, total_label = ('Total HT', 'Total TTC') if self.fr else ('Subtotal excl. VAT', 'Total incl. VAT')
        rows = [('Désignation', 'Montant HT') if self.fr else ('Description', 'Amount excl. VAT')]
        if self.alt:
            vat_label = f'Taxe sur la valeur ajoutée à {rate}' if self.fr else f'Value added tax at {rate}'
            sub_label, total_label = ('Montant net hors taxes', 'Net à payer toutes taxes comprises') if self.fr else ('Net amount before tax', 'Amount due including tax')
            rows = [('Prestation', 'Prix hors taxes') if self.fr else ('Work item', 'Price before tax')]
        rows += [(label, fmt_amount(amount, am)) for label, amount in v['items']]
        subtotal, vat, total = (fmt_amount(v[k], am) for k in ('subtotal', 'vat', 'total'))
        rows += [(sub_label, subtotal), (vat_label, vat), (total_label, total)]
        if self.alt:
            if self.fr:
                heading = f'FACTURE {number}' if is_invoice else f'PROPOSITION CHIFFRÉE {number}'
                blocks = [('title', 'Facture de travaux' if is_invoice else 'Proposition chiffrée')]
                if copy:
                    blocks.append(('p', 'Second exemplaire remis à titre de justificatif — ne pas régler deux fois.'))
                blocks += [
                    ('p', f'{t["company"]} (société fictive)'),
                    ('p', f'{heading} du {issued}'),
                    ('p', f'Destinataire : {t["name"]}, {t["address"]} — police d\'assurance {v["policy"]}'),
                    ('p', (f'Suite à notre proposition {t["estimate_no"]}, voici le détail des travaux exécutés.' if is_invoice else
                           f'Remise en état après {self.words["incident"]} : détail de notre proposition.')),
                    ('table', rows),
                    ('p', (f'Règlement attendu pour le {extra_date}.' if is_invoice else
                           f'Proposition valable jusqu\'au {extra_date}, acompte de 30 % à la commande.')),
                ]
            else:
                heading = f'INVOICE {number}' if is_invoice else f'QUOTATION {number}'
                blocks = [('title', 'Invoice for works' if is_invoice else 'Quotation')]
                if copy:
                    blocks.append(('p', 'Second copy provided for your records — do not pay twice.'))
                blocks += [
                    ('p', f'{t["company"]} (fictional business)'),
                    ('p', f'{heading} dated {issued}'),
                    ('p', f'Bill to: {t["name"]}, {t["address"]} — insurance policy {v["policy"]}'),
                    ('p', (f'Further to our quotation {t["estimate_no"]}, here are the works carried out.' if is_invoice else
                           f'Making good after {self.words["incident"]}: details of our quotation.')),
                    ('table', rows),
                    ('p', (f'Payment expected by {extra_date}.' if is_invoice else
                           f'Quotation valid until {extra_date}, 30% deposit on order.')),
                ]
        elif self.fr:
            heading = f'Facture n° {number}' if is_invoice else f'Devis n° {number}'
            blocks = [('title', 'Facture' if is_invoice else 'Devis de réparation')]
            if copy:
                blocks.append(('p', 'COPIE CONFORME — duplicata transmis pour information. Ce document ne constitue pas '
                                    'une nouvelle demande de paiement.'))
            blocks += [
                ('p', f'{t["company"]} (entreprise fictive)'),
                ('p', f'{heading} — établi{"e" if is_invoice else ""} le {issued}'),
                ('p', f'Client : {t["name"]}, {t["address"]}. Référence assurance : contrat n° {v["policy"]}.'),
                ('p', (f'Travaux réalisés conformément au devis n° {t["estimate_no"]}.' if is_invoice else
                       f'Travaux de remise en état à la suite d\'un {self.words["incident"]}.')),
                ('table', rows),
                ('p', (f'Facture payable au plus tard le {extra_date}. Pénalités de retard au taux légal.' if is_invoice else
                       f'Devis valable jusqu\'au {extra_date}. Un acompte de 30 % est demandé à la commande.')),
            ]
        else:
            heading = f'Invoice no. {number}' if is_invoice else f'Estimate no. {number}'
            blocks = [('title', 'Invoice' if is_invoice else 'Repair estimate')]
            if copy:
                blocks.append(('p', 'TRUE COPY — duplicate sent for information only. This document is not a new request for payment.'))
            blocks += [
                ('p', f'{t["company"]} (fictional company)'),
                ('p', f'{heading} — issued on {issued}'),
                ('p', f'Customer: {t["name"]}, {t["address"]}. Insurance reference: policy no. {v["policy"]}.'),
                ('p', (f'Works carried out in accordance with estimate no. {t["estimate_no"]}.' if is_invoice else
                       f'Repair works following {self.words["incident"]}.')),
                ('table', rows),
                ('p', (f'Invoice payable no later than {extra_date}. Late-payment interest at the statutory rate.' if is_invoice else
                       f'Estimate valid until {extra_date}. A 30% deposit is requested on order.')),
            ]
        facts = {'doc_type': kind, 'is_copy': copy, 'policy_number': fact(v['policy'], v['policy']),
                 'document_date': fact(v['date'], issued),
                 'line_items': [{'label': label, 'amount': str(amount)} for label, amount in v['items']],
                 'subtotal': fact(v['subtotal'], subtotal), 'vat_rate': fact(t['vat_rate'], vat_label),
                 'vat_amount': fact(v['vat'], vat), 'total': fact(v['total'], total)}
        if is_invoice:
            facts['invoice_number'] = fact(number, heading)
        return Document(FILE_NAMES[self.lang][name_key], kind, blocks, facts)

    def _estimate(self):
        return self._commercial('estimate', self.view['estimate'], self.t['estimate_no'], 'estimate')

    def _invoice(self):
        return self._commercial('invoice', self.view['invoice'], self.t['invoice_no'], 'invoice')

    def _second_invoice(self):
        return self._commercial('invoice', self.view['second_invoice'], self.t['invoice_no'], 'second_invoice')

    def _copy(self):
        return self._commercial('invoice', self.view['invoice'], self.t['invoice_no'], 'copy', copy=True)

    # ---- police report (burglary only)
    def _police_report(self):
        t, ds = self.t, self.date_style()
        incident = fmt_date(self.view['police_report']['incident'], ds, self.lang)
        filed_iso = t['incident'] + timedelta(days=1)
        filed = fmt_date(filed_iso, ds, self.lang)
        if self.fr:
            blocks = [('title', 'Récépissé de dépôt de plainte'),
                      ('p', f'Brigade fictive de {t["address"].split(", ")[1]} — procès-verbal n° {self.rng.randrange(1000, 9999)}/2026'),
                      ('p', f'Le {filed}, {t["name"]}, demeurant {t["address"]}, a déposé plainte contre X pour des faits de '
                            f'{self.words["incident"]} commis le {incident} à son domicile.'),
                      ('p', 'Le présent récépissé est remis au plaignant pour servir et valoir ce que de droit.')]
        else:
            blocks = [('title', 'Police report — acknowledgement of complaint'),
                      ('p', f'Fictional station of {t["address"].split(", ")[1]} — report no. {self.rng.randrange(1000, 9999)}/2026'),
                      ('p', f'On {filed}, {t["name"]}, residing at {t["address"]}, filed a complaint against persons unknown '
                            f'for {self.words["incident"]} committed on {incident} at their home.'),
                      ('p', 'This acknowledgement is given to the complainant for all lawful purposes.')]
        facts = {'doc_type': 'police_report', 'incident_date': fact(self.view['police_report']['incident'], incident),
                 'document_date': fact(filed_iso, filed)}
        return Document(FILE_NAMES[self.lang]['police_report'], 'police_report', blocks, facts)

    # ---- acknowledgement e-mail (distractor: no checkable fact conflicts with the dossier)
    def _email(self):
        t, ds = self.t, self.date_style()
        sent_iso = t['declared'] + timedelta(days=self.rng.randrange(1, 4))
        sent = fmt_date(sent_iso, ds, self.lang)
        reply_by = fmt_date(sent_iso + timedelta(days=15), ds, self.lang)
        if self.fr:
            blocks = [('title', 'Accusé de réception'),
                      ('p', f'De : service indemnisation, {INSURER}<br/>À : {t["name"]}<br/>Date : {sent}'),
                      ('p', f'Nous accusons réception de votre déclaration enregistrée sous la référence {t["claim_ref"]}. '
                            f'Un gestionnaire reviendra vers vous avant le {reply_by}.'),
                      ('p', 'Ce message est généré automatiquement ; merci de ne pas y répondre.')]
        else:
            blocks = [('title', 'Acknowledgement of receipt'),
                      ('p', f'From: claims department, {INSURER}<br/>To: {t["name"]}<br/>Date: {sent}'),
                      ('p', f'We acknowledge receipt of your declaration registered under reference {t["claim_ref"]}. '
                            f'A claims handler will get back to you before {reply_by}.'),
                      ('p', 'This message is generated automatically; please do not reply.')]
        return Document(FILE_NAMES[self.lang]['email'], 'other', blocks, {'doc_type': 'other', 'document_date': fact(sent_iso, sent)})
