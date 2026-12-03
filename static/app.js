'use strict';
/* CaseTrace interface. Plain DOM code, no framework and no external dependency. */

const $ = id => document.getElementById(id);
const state = { config: null, cases: [], case: null, runs: [], run: null, doc: null, quote: '', poll: null, selected: -1 };

const MODES = {
  hybrid: ['Hybrid: model reads, code checks, model reviews', 'Two model calls. The model extracts facts with their exact quotes, code compares dates and redoes the arithmetic, then the model confirms or dismisses each candidate.'],
  agents: ['Agents: investigator with tools, then verifier', 'Three to six model calls. An investigator searches, reads pages and calculates, then a second role challenges every finding.'],
  baseline: ['Single-pass RAG', 'One model call on the six best-matching passages. No tools, no second look.'],
  hybrid_no_llm_review: ['Hybrid without the review step', 'Ablation: one model call. Every candidate raised by the code checks is reported as is.'],
  hybrid_no_rules: ['Hybrid without code checks', 'Ablation: two model calls. The model compares the extracted facts itself.'],
  offline: ['Rules only (no model)', 'No model and no key. Facts are extracted with fixed patterns, so it only works on wording it was written for.'],
};
const KINDS = { contradiction: 'Contradiction', arithmetic: 'Arithmetic', duplicate: 'Duplicate', missing_information: 'Missing document', timeline: 'Timeline', supported: 'Checked, consistent' };

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === 'class') node.className = value;
    else if (key === 'text') node.textContent = value;
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (value !== undefined && value !== null && value !== false) node.setAttribute(key, value === true ? '' : value);
  }
  node.append(...children.filter(c => c !== null && c !== undefined));
  return node;
}
function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs)) if (k === 'text') node.textContent = v; else node.setAttribute(k, v);
  node.append(...children);
  return node;
}
function notice(message) { $('notice').textContent = message || ''; $('notice').hidden = !message; }
async function api(path, options = {}) {
  const response = await fetch('/api' + path, options);
  if (!response.ok) {
    let detail = 'Request failed.';
    try { const body = await response.json(); detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail); } catch { /* keep default */ }
    throw new Error(detail);
  }
  return response.json();
}
const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
const guard = fn => async event => { try { notice(''); await fn(event); } catch (error) { notice(error.message); } };
const pct = x => x === null || x === undefined ? '–' : (100 * x).toFixed(1) + '%';

/* ------------------------------------------------------------------ views and tabs */

function showView(name) {
  for (const view of document.querySelectorAll('.view')) view.hidden = view.id !== name;
  for (const b of document.querySelectorAll('[data-view]')) b.classList.toggle('active', b.dataset.view === name);
  if (name === 'compare') renderCompare();
  if (name === 'benchmark') guard(renderBenchmark)();
}
function showTab(name) {
  for (const tab of document.querySelectorAll('.tab')) tab.hidden = tab.id !== name;
  for (const b of document.querySelectorAll('[data-tab]')) b.classList.toggle('active', b.dataset.tab === name);
}

/* ------------------------------------------------------------------ dossiers */

async function loadCases(selectFirst) {
  state.cases = await api('/cases');
  $('cases').replaceChildren(...state.cases.map(c => {
    const where = c.synthetic ? `sample, ${c.lang === 'fr' ? 'French' : 'English'}` : 'your documents';
    return el('button', { class: 'case' + (state.case?.id === c.id ? ' active' : ''), onclick: guard(() => selectCase(c.id)) },
      el('strong', { text: c.title }), el('small', { text: `${c.document_count} documents, ${where}` }));
  }));
  $('no-cases').hidden = state.cases.length > 0;
  $('seed').hidden = state.cases.some(c => c.synthetic);
  if (selectFirst && state.cases.length && !state.case) await selectCase(state.cases[state.cases.length - 1].id);
}

async function selectCase(id) {
  clearTimeout(state.poll);
  state.case = await api('/cases/' + id);
  state.run = null; state.doc = null; state.quote = ''; state.selected = -1;
  $('empty').hidden = true; $('case-panel').hidden = false;
  $('case-title').textContent = state.case.title;
  $('case-meta').textContent = state.case.synthetic
    ? 'Sample dossier: every person, company and amount in it is fictional.'
    : 'Your documents, stored on this computer.';
  $('truth-tab').hidden = !state.case.truth;
  $('doc-tabs').replaceChildren(...state.case.documents.map(d =>
    el('button', { text: d.name.replace(/\.[a-z]+$/, ''), 'data-doc': d.id, onclick: () => openDocument(d.id, 1, '') })));
  await loadCases(false);
  await loadRuns();
  openDocument(state.case.documents[0].id, 1, '');
}

/* ------------------------------------------------------------------ document reader */

function openDocument(id, page, quote) {
  state.doc = state.case.documents.find(d => d.id === id);
  if (!state.doc) { notice('That document is not in this dossier.'); return; }
  state.quote = quote;
  for (const b of $('doc-tabs').children) b.classList.toggle('active', b.dataset.doc === id);
  $('reader-bar').hidden = false;
  $('page').replaceChildren(...state.doc.pages.map(p => el('option', { value: p.number, text: `${p.number} of ${state.doc.pages.length}` })));
  $('page').value = page;
  $('download').href = `/api/cases/${state.case.id}/documents/${id}/file`;
  renderPage();
}

async function renderPage() {
  const number = Number($('page').value), doc = state.doc, quote = state.quote;
  const base = `/api/cases/${state.case.id}/documents/${doc.id}/pages/${number}`;
  const sheet = el('div', { class: 'sheet' });
  if (doc.name.toLowerCase().endsWith('.pdf')) {
    sheet.append(el('img', { src: base + '/image', alt: `Page ${number} of ${doc.name}` }));
    $('page-wrap').replaceChildren(sheet);
    if (quote) {
      try {
        const { rects } = await api(`${base.slice(4)}/locate?quote=${encodeURIComponent(quote)}`);
        if (state.doc !== doc || state.quote !== quote) return;
        rects.forEach((r, i) => {
          const mark = el('div', { class: 'mark' });
          mark.style.left = 100 * r[0] + '%'; mark.style.top = 100 * r[1] - 0.15 + '%';
          mark.style.width = 100 * (r[2] - r[0]) + '%'; mark.style.height = 100 * (r[3] - r[1]) + 0.3 + '%';
          sheet.append(mark);
          if (i === 0) mark.scrollIntoView({ block: 'center', behavior: 'smooth' });
        });
        if (!rects.length) notice('This quote could not be found on the page: the passage may not be an exact copy of the source.');
      } catch (error) { notice(error.message); }
    }
  } else {
    const text = doc.pages.find(p => p.number === number)?.text || '', pre = el('pre');
    const at = quote ? text.indexOf(quote) : -1;
    if (at >= 0) pre.append(text.slice(0, at), el('mark', { text: quote }), text.slice(at + quote.length)); else pre.textContent = text;
    sheet.append(pre);
    $('page-wrap').replaceChildren(sheet);
  }
}

/* ------------------------------------------------------------------ runs */

async function loadRuns(selectId) {
  state.runs = await api(`/cases/${state.case.id}/runs`);
  $('history').replaceChildren(...state.runs.map(r => el('option', { value: r.id,
    text: `${MODES[r.mode]?.[0].split(':')[0] || r.mode}, ${r.status}${r.recorded ? ' (recorded)' : ''}, ${new Date(r.created_at).toLocaleString()}` })));
  if (!state.runs.length) $('history').append(el('option', { text: 'No investigation yet', value: '' }));
  const target = selectId || state.run?.id || state.runs[0]?.id;
  if (target) { $('history').value = target; await loadRun(target); } else renderRun();
}

async function loadRun(id) {
  clearTimeout(state.poll);
  state.run = await api('/runs/' + id);
  renderRun();
  if (['queued', 'running'].includes(state.run.status)) state.poll = setTimeout(guard(() => loadRun(id)), 800);
  else if (state.runs.find(r => r.id === id)?.status !== state.run.status) await loadRuns(id);
}

function setBusy(busy) { $('start').disabled = busy; $('cancel').hidden = !busy; }

function renderRun() {
  const run = state.run, busy = run && ['queued', 'running'].includes(run.status);
  setBusy(busy);
  for (const id of ['findings', 'steps', 'facts', 'truth']) $(id).replaceChildren();
  renderTruth();
  if (!run) {
    $('run-stats').textContent = '';
    $('findings').append(el('p', { class: 'hint', text: 'Choose a method and start an investigation. Findings appear here, each with the passages it relies on.' }));
    return;
  }
  const usage = run.result?.usage;
  $('run-stats').textContent = usage
    ? `${usage.calls} model call${usage.calls === 1 ? '' : 's'}, ${usage.total_tokens.toLocaleString()} tokens${usage.cached_calls ? `, ${usage.cached_calls} from cache` : ''}${usage.retries ? `, ${usage.retries} retried` : ''}`
    : busy ? 'Working…' : '';
  renderSteps(run);
  if (busy) { $('findings').append(el('p', { class: 'hint', text: `Working: ${run.events.at(-1)?.message || 'starting'}…` })); return; }
  if (run.status !== 'completed') {
    $('findings').append(el('p', { class: 'summary', text: run.status === 'cancelled' ? 'This investigation was cancelled.' : 'This investigation stopped before finishing.' }),
      el('p', { class: 'hint', text: run.error || '' }));
    return;
  }
  renderFindings(run);
  renderFacts(run);
}

function renderFindings(run) {
  const { report, citation_checks: checks, review } = run.result, root = $('findings');
  const names = Object.fromEntries(state.case.documents.map(d => [d.id, d.name]));
  root.append(el('p', { class: 'summary', text: report.summary }));
  if (!report.findings.length) root.append(el('p', { class: 'hint', text: 'No issue reported. That is not proof the dossier is correct: a person still has to read it.' }));
  report.findings.forEach((f, i) => {
    const valid = checks[i]?.valid, verdict = review?.assessments.find(a => a.index === i);
    const card = el('article', { class: 'finding' + (f.kind === 'supported' ? ' supported' : '') + (state.selected === i ? ' selected' : '') },
      el('header', {}, el('h3', { text: f.title }), el('span', { class: 'chip', text: KINDS[f.kind] || f.kind }),
        f.kind !== 'supported' ? el('span', { class: 'chip', text: f.severity + ' severity' }) : null,
        el('span', { class: 'chip ' + (valid ? 'good' : 'bad'), text: valid ? 'quotes found in source' : 'quote not found in source' }),
        verdict ? el('span', { class: 'chip ' + (verdict.verdict === 'supported' ? 'good' : 'bad'), text: 'verifier: ' + verdict.verdict }) : null),
      el('p', { text: f.explanation }));
    for (const c of f.citations) {
      card.append(el('button', { class: 'quote', title: 'Show this passage on the page',
        onclick: () => { state.selected = i; for (const [n, a] of [...root.querySelectorAll('.finding')].entries()) a.classList.toggle('selected', n === i); openDocument(c.document_id, c.page, c.quote); } },
        el('span', { text: c.quote }), el('small', { text: `${names[c.document_id] || 'unknown document'}, page ${c.page}` })));
    }
    if (f.next_step) card.append(el('p', { class: 'next', text: 'Next step: ' + f.next_step }));
    root.append(card);
  });
  root.append(el('p', { class: 'hint', text: run.result.verification || '' }));

  const status = el('select', {}, ...[['unreviewed', 'Not reviewed yet'], ['accepted', 'Accepted'], ['needs_followup', 'Needs follow-up'], ['rejected', 'Rejected']]
    .map(([v, t]) => el('option', { value: v, text: t })));
  status.value = run.human_review.status;
  const note = el('input', { value: run.human_review.note || '', maxlength: 2000, placeholder: 'What you checked, what you decided' });
  root.append(el('form', { class: 'review', onsubmit: guard(async e => {
      e.preventDefault();
      await api(`/runs/${run.id}/review`, json('PUT', { status: status.value, note: note.value }));
      notice(''); e.target.querySelector('button').textContent = 'Review saved';
    }) },
    el('label', {}, 'Your decision', status), el('label', {}, 'Note', note), el('button', { class: 'button', text: 'Save review' }),
    el('span', { class: 'exports' }, ...['pdf', 'md', 'json'].map(f => el('a', { class: 'link', href: `/api/runs/${run.id}/export/${f}`, text: 'Export ' + f.toUpperCase() })))));
}

function renderSteps(run) {
  const who = { extractor: 'Extractor', grounding: 'Grounding', rules: 'Code checks', reviewer: 'Reviewer', investigator: 'Investigator',
    verifier: 'Verifier', retriever: 'Retrieval', baseline: 'Model', system: 'CaseTrace' };
  const shown = run.events.filter(e => !['usage', 'model_call'].includes(e.kind));
  if (!shown.length) $('steps').append(el('p', { class: 'hint', text: 'No step recorded yet.' }));
  for (const e of shown) {
    const body = el('div', {}, el('span', { text: e.message }));
    if (e.data && Object.keys(e.data).length) body.append(el('details', {}, el('summary', { text: 'Details' }), el('pre', { text: JSON.stringify(e.data, null, 1) })));
    $('steps').append(el('div', { class: 'step' }, el('span', { class: 'who', text: who[e.role] || e.role }), body));
  }
}

function renderFacts(run) {
  const { facts, candidates = [], decisions = [], grounding_notes: notes = [] } = run.result, root = $('facts');
  if (!facts) { root.append(el('p', { class: 'hint', text: 'This method does not extract structured facts. Run a hybrid method or "Rules only" to see them.' })); return; }
  const names = Object.fromEntries(state.case.documents.map(d => [d.id, d.name]));
  const fields = [['doc_type', 'Type'], ['policy_number', 'Policy'], ['incident_date', 'Incident'], ['document_date', 'Document date'], ['inspection_date', 'Visit'],
    ['invoice_number', 'Invoice no.'], ['claimed_amount', 'Claimed'], ['subtotal', 'Subtotal'], ['vat_amount', 'VAT'], ['total', 'Total']];
  const cell = (d, key) => {
    const v = d[key];
    if (key === 'doc_type') return el('td', { text: v.replace('_', ' ') + (d.is_copy ? ' (copy)' : '') });
    if (!v) return el('td', { text: '' });
    return el('td', {}, el('button', { class: 'link', text: v.value, title: 'Show where this was read', onclick: () => openDocument(d.document_id, v.page, v.quote) }));
  };
  root.append(el('p', { class: 'hint', text: 'Every value below was read from the passage it links to. Values whose quote was not found in the source were discarded.' }),
    el('table', {}, el('thead', {}, el('tr', {}, el('th', { text: 'Document' }), ...fields.map(([, label]) => el('th', { text: label })))),
      el('tbody', {}, ...facts.documents.map(d => el('tr', {}, el('th', { text: names[d.document_id] || d.document_id }), ...fields.map(([key]) => cell(d, key)))))));
  if (notes.length) root.append(el('p', { class: 'hint', text: `Discarded: ${notes.join('; ')}` }));
  if (candidates.length) {
    root.append(el('h3', { text: 'What the code checks raised' }), el('table', {},
      el('thead', {}, el('tr', {}, ...['Check', 'Result', 'Reviewer'].map(t => el('th', { text: t })))),
      el('tbody', {}, ...candidates.map((c, i) => {
        const d = decisions.find(x => x.index === i);
        return el('tr', {}, el('td', { text: `${KINDS[c.kind]}: ${c.title}` }), el('td', { text: c.explanation }),
          el('td', { text: d ? `${d.verdict === 'confirm' ? 'Confirmed' : 'Dismissed'}. ${d.reason}` : 'Not reviewed' }));
      }))));
  }
}

function renderTruth() {
  const truth = state.case?.truth, root = $('truth');
  if (!truth) return;
  const score = state.run?.score;
  root.append(el('p', { class: 'hint', text: 'This sample dossier was generated with known problems planted in it. Real dossiers have no such answer key.' }));
  if (!truth.anomalies.length) root.append(el('p', { class: 'summary', text: 'Nothing was planted: a correct report finds no issue here.' }));
  else root.append(el('table', {}, el('thead', {}, el('tr', {}, ...['Planted problem', 'Documents', score ? 'This run' : null].filter(Boolean).map(t => el('th', { text: t })))),
    el('tbody', {}, ...truth.anomalies.map(a => {
      const missed = score?.missed.includes(`${a.kind}/${a.subtype}`);
      return el('tr', {}, el('td', { text: `${KINDS[a.kind]}. ${a.description}` }), el('td', { text: a.documents.join(', ') }),
        score ? el('td', { class: missed ? 'no' : 'yes', text: missed ? 'Missed' : 'Found' }) : null);
    }))));
  if (truth.traps.length) root.append(el('p', { class: 'hint', text: 'Harmless look-alikes also present: ' + truth.traps.map(t => t.replace(/_/g, ' ')).join(', ') + '.' }));
  if (score) root.append(el('p', { class: 'summary', text: score.extra.length ? `False alarms in this run: ${score.extra.join('; ')}` : 'No false alarm in this run.' }));
}

/* ------------------------------------------------------------------ compare view */

function renderCompare() {
  const root = $('compare-body');
  root.replaceChildren();
  if (!state.case) { root.append(el('p', { class: 'hint', text: 'Pick a dossier in the Investigate view first.' })); return; }
  const latest = {};
  for (const r of state.runs) if (r.status === 'completed' && !latest[r.mode]) latest[r.mode] = r;
  const modes = Object.keys(MODES).filter(m => latest[m]);
  root.append(el('h2', { text: state.case.title }));
  if (!modes.length) { root.append(el('p', { class: 'hint', text: 'No finished investigation on this dossier yet. Run at least two methods to compare them.' })); return; }
  const head = el('tr', {}, el('th', { text: '' }), ...modes.map(m => el('th', { text: MODES[m][0].split(':')[0] })));
  const rows = [];
  for (const a of state.case.truth?.anomalies || []) {
    rows.push(el('tr', {}, el('th', { text: `${KINDS[a.kind]}: ${a.description}` }), ...modes.map(m => {
      const missed = latest[m].score?.missed.includes(`${a.kind}/${a.subtype}`);
      return el('td', { class: missed ? 'no' : 'yes', text: missed ? 'Missed' : 'Found' });
    })));
  }
  const line = (label, value) => rows.push(el('tr', {}, el('th', { text: label }), ...modes.map(m => el('td', { class: 'num', text: value(latest[m]) }))));
  if (state.case.truth) line('False alarms', r => r.score ? String(r.score.fp) : '–');
  line('Findings reported', r => String(r.result.report.findings.filter(f => f.kind !== 'supported').length));
  line('Quotes found in source', r => `${r.result.citation_checks.filter(c => c.valid).length} of ${r.result.citation_checks.length}`);
  line('Model calls', r => String(r.result.usage.calls));
  line('Tokens', r => r.result.usage.total_tokens.toLocaleString());
  root.append(el('table', {}, el('thead', {}, head), el('tbody', {}, ...rows)));
  if (!state.case.truth) root.append(el('p', { class: 'hint', text: 'This dossier is yours, so there is no answer key: compare the findings themselves in the Investigate view.' }));
}

/* ------------------------------------------------------------------ benchmark view */

function tip(node, text) {
  node.addEventListener('mousemove', e => { const t = $('tip'); t.textContent = text; t.hidden = false; t.style.left = Math.min(e.clientX + 14, innerWidth - 290) + 'px'; t.style.top = e.clientY + 14 + 'px'; });
  node.addEventListener('mouseleave', () => { $('tip').hidden = true; });
}

/* Horizontal bars, one or two series per row, optional interval whiskers. Values are 0..1. */
function barChart(rows, series) {
  const W = 520, left = 170, right = 46, rowH = series.length > 1 ? 44 : 30, H = rows.length * rowH + 26, x = v => left + v * (W - left - right);
  const chart = svg('svg', { viewBox: `0 0 ${W} ${H}`, class: 'chart', role: 'img' });
  for (const t of [0, 0.25, 0.5, 0.75, 1]) {
    chart.append(svg('line', { x1: x(t), x2: x(t), y1: 0, y2: H - 22, stroke: 'var(--grid)' }), svg('text', { x: x(t), y: H - 6, 'text-anchor': 'middle', text: t.toFixed(2) }));
  }
  rows.forEach((row, i) => {
    const y0 = i * rowH + 5, barH = (rowH - 12) / series.length;
    chart.append(svg('text', { x: left - 8, y: y0 + (rowH - 12) / 2 + 4, 'text-anchor': 'end', class: 'lab', text: row.label }));
    series.forEach((s, j) => {
      const v = row.values[j];
      if (v === null || v === undefined) return;
      const y = y0 + j * barH, bar = svg('rect', { x: left, y: y + 1, width: Math.max(1, x(v) - left), height: barH - 2, rx: 3, fill: s.color });
      tip(bar, `${row.label}${series.length > 1 ? ', ' + s.name : ''}\n${row.tips?.[j] || v.toFixed(3)}`);
      const ci = row.ci?.[j];
      chart.append(bar, svg('text', { x: x(Math.max(v, ci ? ci[1] : 0)) + 6, y: y + barH / 2 + 4, class: 'lab', text: v.toFixed(2) }));
      if (ci) chart.append(svg('line', { x1: x(ci[0]), x2: x(ci[1]), y1: y + barH / 2, y2: y + barH / 2, stroke: 'var(--ink)', 'stroke-width': 1.5 }));
    });
  });
  return chart;
}

/* Cost against quality: one labelled dot per method. */
function scatter(points) {
  const W = 520, H = 300, m = { l: 50, r: 20, t: 14, b: 40 }, maxX = Math.max(...points.map(p => p.x), 1) * 1.15;
  const x = v => m.l + v / maxX * (W - m.l - m.r), y = v => H - m.b - v * (H - m.t - m.b);
  const chart = svg('svg', { viewBox: `0 0 ${W} ${H}`, class: 'chart', role: 'img' });
  for (const t of [0, 0.25, 0.5, 0.75, 1]) chart.append(svg('line', { x1: m.l, x2: W - m.r, y1: y(t), y2: y(t), stroke: 'var(--grid)' }), svg('text', { x: m.l - 6, y: y(t) + 4, 'text-anchor': 'end', text: t.toFixed(2) }));
  for (let i = 0; i <= 4; i++) chart.append(svg('text', { x: x(maxX * i / 4), y: H - m.b + 16, 'text-anchor': 'middle', text: Math.round(maxX * i / 4).toLocaleString() }));
  chart.append(svg('text', { x: (W + m.l) / 2, y: H - 4, 'text-anchor': 'middle', text: 'Tokens per dossier' }), svg('text', { x: 12, y: 12, text: 'F1' }));
  for (const p of points) {
    const dot = svg('circle', { cx: x(p.x), cy: y(p.y), r: 6, fill: 'var(--series-1)', stroke: '#fff', 'stroke-width': 2 });
    tip(dot, `${p.label}\nF1 ${p.y.toFixed(3)}, ${Math.round(p.x).toLocaleString()} tokens, ${p.calls} calls per dossier`);
    chart.append(dot, svg('text', { x: x(p.x) + 10, y: y(p.y) + 4, class: 'lab', text: p.label }));
  }
  return chart;
}

async function renderBenchmark() {
  const data = await api('/benchmark'), root = $('bench-body');
  root.replaceChildren();
  if (data.status === 'not_run') { $('bench-lede').textContent = 'No benchmark result has been saved yet. Run "python scripts/evaluate.py" to produce them.'; return; }
  const b = data.benchmark;
  $('bench-lede').textContent = `${b.size} generated claim dossiers in French and English with planted problems. ${b.dev} were used to write prompts and rules; the ${b.test} others are held out, and half of those use document wording that never appears in the first set. Every number below is measured on the held-out dossiers.`;
  const short = m => (MODES[m]?.[0] || (m === 'oracle' ? 'Perfect extraction + code checks' : m)).split(':')[0];
  const order = ['hybrid', 'hybrid_no_llm_review', 'hybrid_no_rules', 'agents', 'baseline', 'offline', 'oracle'];
  const entries = [];
  for (const [model, modes] of Object.entries(data.models)) for (const m of order) if (modes[m]?.test?.completed) entries.push({ model, mode: m, groups: modes[m], t: modes[m].test });
  const live = entries.filter(e => e.model !== 'no-model'), models = [...new Set(live.map(e => e.model))];
  const name = e => short(e.mode) + (models.length > 1 && e.model !== 'no-model' ? ` (${e.model})` : '');

  if (!live.length) root.append(el('div', { class: 'panel' }, el('h2', { text: 'Model methods have not been run yet' }),
    el('p', { text: 'Only the two methods that need no model are shown. Run "python scripts/evaluate.py --live" with a key in .env to measure the others.' })));
  else root.append(el('p', { class: 'hint', text: `Model${models.length > 1 ? 's' : ''}: ${models.join(', ')}. Generated ${new Date(data.generated_at).toLocaleString()}.` }));

  const scored = entries.filter(e => e.mode !== 'oracle');
  root.append(el('div', { class: 'grid2' },
    el('div', { class: 'panel' }, el('h2', { text: 'How many planted problems each method finds without false alarms' }),
      el('p', { class: 'hint', text: 'F1 on the held-out dossiers. The thin line is the 95% interval.' }),
      barChart(scored.map(e => ({ label: name(e), values: [e.t.f1], ci: [e.t.f1_ci95], tips: [`F1 ${e.t.f1.toFixed(3)} (precision ${e.t.precision.toFixed(3)}, recall ${e.t.recall.toFixed(3)}) on ${e.t.completed} dossiers`] })), [{ name: 'F1', color: 'var(--series-1)' }])),
    el('div', { class: 'panel' }, el('h2', { text: 'Familiar wording against wording never seen before' }),
      el('div', { class: 'legend' }, el('span', {}, el('i', { class: 's1' }), 'Wording also used during development'), el('span', {}, el('i', { class: 's2' }), 'Wording only in the held-out set')),
      barChart(scored.map(e => ({ label: name(e), values: [e.groups.test_seen_wording?.f1, e.groups.test_unseen_wording?.f1] })), [{ name: 'familiar wording', color: 'var(--series-1)' }, { name: 'new wording', color: 'var(--series-2)' }]))));
  for (const [cls, color] of [['s1', 'var(--series-1)'], ['s2', 'var(--series-2)']]) for (const i of root.querySelectorAll('.' + cls)) i.style.background = color;

  if (live.length) root.append(el('div', { class: 'panel' }, el('h2', { text: 'What each method costs for what it finds' }), scatter(live.map(e => ({ label: name(e), x: e.t.mean_tokens, y: e.t.f1, calls: e.t.mean_calls })))));

  const num = (v, d = 3) => el('td', { class: 'num', text: v === null || v === undefined ? '–' : typeof v === 'number' ? v.toFixed(d) : v });
  root.append(el('div', { class: 'panel' }, el('h2', { text: 'All measures, held-out dossiers' }), el('table', {},
    el('thead', {}, el('tr', {}, ...['Method', 'Dossiers', 'Failed', 'Precision', 'Recall', 'F1', 'F1 interval', 'Dossiers fully right', 'Clean dossiers with a false alarm', 'Quotes found', 'Calls', 'Tokens']
      .map((t, i) => el('th', { class: i ? 'num' : '', text: t })))),
    el('tbody', {}, ...entries.map(e => el('tr', {}, el('th', { text: name(e) }), num(e.t.completed, 0), num(e.t.failed, 0), num(e.t.precision), num(e.t.recall), num(e.t.f1),
      num(`${e.t.f1_ci95[0].toFixed(2)} to ${e.t.f1_ci95[1].toFixed(2)}`), num(pct(e.t.exact_dossiers)), num(pct(e.t.clean_dossier_false_alarm_rate)), num(pct(e.t.quote_valid_rate)),
      num(e.t.mean_calls, 1), num(e.t.mean_tokens.toLocaleString()))))),
    el('p', { class: 'hint', text: '"Perfect extraction + code checks" uses the generator\'s own facts instead of reading the documents. It is not a method: it only verifies that the answer key and the code checks agree.' })));

  const kinds = ['contradiction', 'arithmetic', 'duplicate', 'missing_information', 'timeline'];
  root.append(el('div', { class: 'panel' }, el('h2', { text: 'Recall by kind of problem' }), el('table', {},
    el('thead', {}, el('tr', {}, el('th', { text: 'Method' }), ...kinds.map(k => el('th', { class: 'num', text: `${KINDS[k]} (${scored[0]?.t.per_kind[k].support ?? 0})` })))),
    el('tbody', {}, ...scored.map(e => el('tr', {}, el('th', { text: name(e) }), ...kinds.map(k => num(e.t.per_kind[k].recall, 2))))))));

  const r = data.retrieval;
  root.append(el('div', { class: 'panel' }, el('h2', { text: 'Retrieval: is the right document ranked first?' }),
    el('p', { text: 'Fusing the two rankers did not help on these documents, so the single-pass and agent methods use BM25 alone.' }),
    el('table', {}, el('thead', {}, el('tr', {}, ...['Ranker', 'Queries', 'Right document first', 'In the first three', 'Mean reciprocal rank'].map((t, i) => el('th', { class: i ? 'num' : '', text: t })))),
      el('tbody', {}, ...[['bm25', 'BM25'], ['lexical', 'TF-IDF vectors (FAISS)'], ['fusion', 'Both, rank fusion']].map(([k, label]) =>
        el('tr', {}, el('th', { text: label }), num(r[k].queries, 0), num(pct(r[k].recall_at_1)), num(pct(r[k].recall_at_3)), num(r[k].mrr)))))));
  root.append(el('div', { class: 'panel' }, el('h2', { text: 'How it is scored' }), ...Object.values(data.protocol).slice(1).map(t => el('p', { text: t }))));
}

/* ------------------------------------------------------------------ start-up */

async function init() {
  for (const b of document.querySelectorAll('[data-view]')) b.addEventListener('click', () => showView(b.dataset.view));
  for (const b of document.querySelectorAll('[data-tab]')) b.addEventListener('click', () => showTab(b.dataset.tab));
  state.config = await api('/config');
  const c = state.config;
  $('model').textContent = c.public_demo ? 'Public demo: recorded runs and rules only' : c.configured ? `Model: ${c.model}` : 'No model key configured';
  $('mode').replaceChildren(...c.modes.map(m => el('option', { value: m, text: MODES[m][0] })));
  if (c.public_demo || !c.configured) $('mode').value = 'offline';
  $('new-case').hidden = c.public_demo;
  $('objective').value = c.default_objective;
  const modeChanged = () => { $('mode-help').textContent = MODES[$('mode').value][1]; $('consent-row').hidden = $('mode').value === 'offline'; };
  $('mode').addEventListener('change', modeChanged); modeChanged();

  $('seed').addEventListener('click', guard(async () => { await api('/demo', { method: 'POST' }); await loadCases(true); }));
  $('page').addEventListener('change', () => { state.quote = ''; renderPage(); });
  $('history').addEventListener('change', guard(() => $('history').value && loadRun($('history').value)));
  $('run-form').addEventListener('submit', guard(async e => {
    e.preventDefault();
    const mode = $('mode').value;
    if (mode !== 'offline' && !$('consent').checked) throw new Error('Tick the box to allow the text of these documents to be sent to the model.');
    setBusy(true);
    try {
      const { id } = await api(`/cases/${state.case.id}/runs`, json('POST', { objective: $('objective').value, mode, allow_external: $('consent').checked }));
      showTab('findings'); state.selected = -1;
      await loadRuns(id);
    } catch (error) { setBusy(false); throw error; }
  }));
  $('cancel').addEventListener('click', guard(() => api(`/runs/${state.run.id}/cancel`, { method: 'POST' })));
  $('new-case').addEventListener('click', () => $('upload').showModal());
  $('upload-form').addEventListener('submit', guard(async e => {
    if (e.submitter?.value !== 'ok') return;
    const form = new FormData();
    form.append('title', $('upload-title').value);
    for (const f of $('upload-files').files) form.append('files', f);
    const created = await api('/cases', { method: 'POST', body: form });
    e.target.reset();
    await loadCases(false); await selectCase(created.id);
  }));
  await loadCases(true);
}
init().catch(error => notice(error.message));
