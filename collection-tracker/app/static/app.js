/* Collection Tracker UI. All URLs are relative so the app works behind HA ingress. */
(function () {
'use strict';

// ── Helpers ─────────────────────────────────────────────────────────────────
function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'value') el.value = v;
    else if (k === 'style') Object.entries(v).forEach(([p, x]) => el.style.setProperty(p, x));
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...children.flat(3).filter(c => c !== null && c !== undefined && c !== false));
  return el;
}
const icon = name => h('i', { class: 'lucide lucide-' + name, 'aria-hidden': 'true' });
const iconBtn = (name, label, onclick, cls = '', extra = {}) =>
  h('button', { type: 'button', class: 'icon-btn ' + cls, title: label, 'aria-label': label, onclick, ...extra }, icon(name));
const btn = (label, onclick, cls = '', ic) => h('button', { type: 'button', class: 'btn ' + cls, onclick }, ic && icon(ic), label);
const $ = id => document.getElementById(id);
const store = {
  get(key, fallback) { return localStorage.getItem('ct-' + key) || fallback; },
  set(key, value) { localStorage.setItem('ct-' + key, value); },
};

async function api(path, method = 'GET', payload) {
  const opts = { method, headers: { 'X-Requested-With': 'fetch' } };
  if (payload instanceof FormData) opts.body = payload;
  else if (payload !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(payload);
  }
  let res;
  try { res = await fetch('api/' + path, opts); }
  catch (e) { throw new Error('Keine Verbindung zum Add-on'); }
  const json = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(json.error || 'Fehler ' + res.status), { status: res.status, info: json });
  return json;
}

let toastTimer;
function toast(message, { undo, error } = {}) {
  const el = $('toast');
  // A modal dialog covers everything outside it, so the toast moves into it.
  (document.querySelector('dialog[open]:last-of-type') || document.body).append(el);
  el.className = 'toast' + (error ? ' error' : '');
  el.replaceChildren(h('span', {}, message), undo ? h('button', {
    type: 'button', onclick: () => { el.hidden = true; guard(undo)(); },
  }, 'Rückgängig') : '');
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, undo ? 8000 : 4000);
}
/** Wrap an async handler so failures are shown instead of swallowed. */
const guard = fn => async (...args) => {
  try { return await fn(...args); } catch (e) { console.error(e); toast(e.message, { error: true }); }
};
/** Like guard, and keeps the button disabled while running (no double submit). */
const busy = fn => guard(async ev => {
  const b = ev.currentTarget;
  b.disabled = true;
  try { await fn(ev); } finally { b.disabled = false; }
});

function openDialog(title, { small, onclose, canClose } = {}) {
  const head = h('div', { class: 'dlg-head' }, h('h2', {}, title));
  const content = h('div', { class: 'dlg-body' });
  const foot = h('div', { class: 'dlg-foot' });
  const dlg = h('dialog', { class: small ? 'small' : '' }, head, content, foot);
  const tryClose = async () => { if (!canClose || await canClose()) dlg.close(); };
  head.append(iconBtn('x', 'Schliessen', tryClose));
  dlg.addEventListener('cancel', ev => { ev.preventDefault(); tryClose(); });
  dlg.addEventListener('close', () => {
    if (dlg.contains($('toast'))) document.body.append($('toast'));
    dlg.remove();
    if (onclose) onclose();
  });
  document.body.append(dlg);
  dlg.showModal();
  return { dlg, head, content, foot, close: () => dlg.close() };
}
function ask(title, lines, action, danger = true) {
  return new Promise(resolve => {
    let answer = false;
    const d = openDialog(title, { small: true, onclose: () => resolve(answer) });
    d.content.append(...[lines].flat().map(l => h('p', {}, l)));
    d.foot.append(btn('Abbrechen', d.close), btn(action, () => { answer = true; d.close(); }, danger ? 'danger' : 'primary'));
  });
}

// ── State & formatting ──────────────────────────────────────────────────────
let S;
const loadState = async () => { S = await api('state'); };
const catById = id => S.categories.find(c => c.id === Number(id));
const visible = cat => cat.fields.filter(f => !f.hidden);
const num = (v, opts) => Number(v).toLocaleString('de-CH', opts);
const money = v => S.currency + ' ' + num(v, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const day = iso => iso.slice(0, 10).split('-').reverse().join('.');
const units = (cat, n) => num(n) + ' ' + (n === 1 ? cat.unit_one : cat.unit_many);
const catIcon = (c, small) => h('span', { class: 'cat-icon' + (small ? ' small' : ''), style: { '--cat': c.color } }, icon(c.icon));
const stars = n => h('span', { class: 'stars', role: 'img', 'aria-label': n + ' von 5 Sternen' },
  [1, 2, 3, 4, 5].map(i => icon(i <= n ? 'star-filled' : 'star')));
const STATUS = { expired: 'Abgelaufen', soon: 'Läuft bald ab', low: 'Nachkaufen' };
const photoUrl = name => 'uploads/' + name;

function text(f, v) {
  if (v === undefined || v === null) return '';
  if (f.type === 'bool') return v ? 'Ja' : '';
  if (f.type === 'price') return money(v);
  if (f.type === 'date' || f.type === 'expiry') return day(v);
  if (f.type === 'number' || f.type === 'minstock') return num(v, { maximumFractionDigits: 6 }) + (f.unit ? ' ' + f.unit : '');
  if (Array.isArray(v)) return v.join(', ');
  return String(v) + (f.unit ? ' ' + f.unit : '');
}
function rich(f, v) {
  if (f.type === 'rating') return stars(v);
  if (f.type === 'url') return h('a', { href: v, target: '_blank', rel: 'noopener noreferrer' }, v.replace(/^https?:\/\/(www\.)?/, ''));
  if (f.type === 'tags') return h('span', {}, v.map(t => h('span', { class: 'chip tag' }, t)));
  return text(f, v);
}
function dueClass(cat, f, v) {
  const today = new Date(); today.setHours(0, 0, 0, 0);
  if (f.type === 'expiry_year') return v < today.getFullYear() ? 'expired' : v === today.getFullYear() ? 'soon' : '';
  if (f.type !== 'expiry') return '';
  const days = Math.round((new Date(v + 'T00:00') - today) / 864e5);
  return days < 0 ? 'expired' : days <= cat.warn_days ? 'soon' : '';
}
function chip(cat, item, f) {
  const v = item.data[f.key];
  if (v === undefined) return null;
  if (f.type === 'textarea') return h('span', { class: 'note' }, v);
  if (f.type === 'rating') return stars(v);
  if (f.type === 'bool') return h('span', { class: 'chip' }, '✓ ' + f.label);
  if (f.type === 'url') return h('span', { class: 'chip' }, f.label);
  const labelled = ['date', 'expiry', 'expiry_year', 'price', 'minstock'].includes(f.type) || (f.type === 'number' && !f.unit);
  return h('span', { class: 'chip ' + (f.type === 'price' ? 'price' : item.quantity > 0 ? dueClass(cat, f, v) : ''), title: f.label },
    (labelled ? f.label + ': ' : '') + text(f, v));
}

// ── Router ──────────────────────────────────────────────────────────────────
const ROUTES = [
  [/^$/, pageHome], [/^k\/(\d+)$/, pageCategory], [/^neu$/, pageTemplates], [/^neu\/(\w+)$/, id => pageEditor(null, id)],
  [/^anpassen\/(\d+)$/, id => pageEditor(id)], [/^verlauf$/, pageTimeline], [/^statistik(?:\/(\d+))?$/, pageStats],
  [/^einstellungen$/, pageSettings], [/^hinweise$/, pageAlerts],
];
const go = hash => { if (location.hash === '#' + hash) render(); else location.hash = hash; };
let renderId = 0, leaveCheck = null, currentHash = null;

async function render() {
  const path = location.hash.replace(/^#\/?/, '');
  if (leaveCheck && currentHash !== null && location.hash !== currentHash) {
    const target = location.hash;
    history.replaceState(null, '', currentHash || '#');
    if (!await ask('Änderungen verwerfen?', 'Die Kategorie wurde noch nicht gespeichert.', 'Verwerfen')) return;
    leaveCheck = null;
    location.hash = target;
    return;
  }
  document.querySelectorAll('dialog[open]').forEach(d => d.close());
  leaveCheck = null;
  currentHash = location.hash;
  const id = ++renderId;
  const [, page, args] = ROUTES.map(([re, p]) => [re, p, path.match(re)]).find(r => r[2]) || [null, pageHome, []];
  try {
    await loadState();
    const out = await page(...args.slice(1));
    if (id !== renderId) return;
    header(path);
    const main = $('main');
    main.className = out.narrow ? 'narrow' : '';
    main.replaceChildren(...out.nodes.flat().filter(Boolean));
    window.scrollTo(0, 0);
  } catch (e) {
    console.error(e);
    if (id !== renderId) return;
    header(path);
    $('main').replaceChildren(h('div', { class: 'empty-state' }, icon('triangle-alert'), h('p', {}, e.message),
      btn('Erneut versuchen', render), h('a', { href: '#' }, 'Zur Übersicht')));
  }
}
function header(path) {
  const link = (hash, ic, label, active) => h('a', { href: '#' + hash, class: active ? 'active' : '', 'aria-label': label,
    'aria-current': active ? 'page' : null }, icon(ic), h('span', {}, label));
  $('header').replaceChildren(
    h('a', { href: '#', 'aria-label': 'Übersicht' }, h('img', { src: 'static/logo.png', alt: '', class: 'logo' })),
    h('nav', {},
      link('', 'layout-grid', 'Sammlungen', !path || /^(k|neu|anpassen)/.test(path)),
      link('verlauf', 'history', 'Verlauf', path === 'verlauf'),
      link('statistik', 'chart-column', 'Statistik', path.startsWith('statistik')),
      link('einstellungen', 'settings', 'Einstellungen', path === 'einstellungen')));
}
const missing = () => { throw new Error('Diese Kategorie gibt es nicht (mehr).'); };

// ── Overview ────────────────────────────────────────────────────────────────
function pageHome() {
  const results = h('div', { hidden: true });
  const tiles = h('div', { class: 'tiles' });
  const alerts = h('div', { class: 'bar' });
  let sorting = false, searchId = 0, timer;

  function draw() {
    tiles.replaceChildren(...S.categories.map((c, i) => {
      const content = [catIcon(c), h('strong', {}, c.name),
        h('span', { class: 'sub' }, units(c, c.quantity) + ' · ' + c.item_count + (c.item_count === 1 ? ' Eintrag' : ' Einträge')),
        h('span', { class: 'badges' }, Object.keys(STATUS).filter(s => c.alerts[s]).map(s =>
          h('span', { class: 'chip ' + s }, c.alerts[s] + ' ' + STATUS[s].toLowerCase())))];
      if (!sorting) return h('a', { class: 'tile', style: { '--cat': c.color }, href: '#k/' + c.id }, content);
      const move = by => guard(async () => {
        S.categories.splice(i + by, 0, S.categories.splice(i, 1)[0]);
        draw();
        await api('categories/order', 'POST', { ids: S.categories.map(x => x.id) });
      });
      return h('div', { class: 'tile', style: { '--cat': c.color } }, content, h('span', { class: 'move' },
        iconBtn('arrow-up', c.name + ' nach vorne', move(-1), '', { disabled: i === 0 }),
        iconBtn('arrow-down', c.name + ' nach hinten', move(1), '', { disabled: i === S.categories.length - 1 })));
    }), h('a', { class: 'tile add', href: '#neu' }, h('span', { class: 'cat-icon' }, icon('plus')),
      h('strong', {}, 'Kategorie hinzufügen'), h('span', { class: 'sub' }, 'Aus Vorlage oder ganz eigene')));
  }
  draw();
  const total = S.categories.reduce((n, c) => n + c.alerts.expired + c.alerts.soon + c.alerts.low, 0);
  if (total) alerts.append(h('a', { class: 'btn wrap', href: '#hinweise' }, icon('triangle-alert'),
    total + (total === 1 ? ' Hinweis' : ' Hinweise') + ': abgelaufen, bald fällig oder nachkaufen'));

  const search = h('input', { type: 'search', class: 'search', placeholder: 'In allen Sammlungen suchen', 'aria-label': 'In allen Sammlungen suchen',
    oninput: () => { clearTimeout(timer); timer = setTimeout(guard(run), 200); } });
  async function run() {
    const q = search.value.trim(), id = ++searchId;
    if (!q) { results.hidden = true; tiles.hidden = alerts.hidden = false; return; }
    const found = await api('search?q=' + encodeURIComponent(q));
    if (id !== searchId) return;
    results.replaceChildren(found.items.length ? itemList(found.items) : h('div', { class: 'empty-state' }, icon('search'), h('p', {}, 'Nichts gefunden')),
      found.total > found.items.length ? h('p', { class: 'sub' }, `${found.items.length} von ${found.total} Treffern`) : '');
    results.hidden = false; tiles.hidden = alerts.hidden = true;
  }
  const sortBtn = S.categories.length > 1 && btn('Sortieren', () => {
    sorting = !sorting; sortBtn.lastChild.textContent = sorting ? 'Fertig' : 'Sortieren'; draw();
  });
  return { nodes: [h('div', { class: 'bar' }, h('h1', {}, 'Meine Sammlungen'), S.categories.length ? search : null, sortBtn), alerts, results, tiles] };
}
/** Compact list of items from different categories. */
function itemList(items) {
  return h('div', { class: 'list' }, items.map(item => {
    const cat = catById(item.category_id);
    return itemCard(cat, item, { compact: true });
  }));
}
async function pageAlerts() {
  const { items } = await api('alerts');
  const nodes = [h('div', { class: 'bar' }, h('h1', {}, 'Hinweise'))];
  for (const [s, label] of Object.entries(STATUS)) {
    const hit = items.filter(i => i.status.includes(s));
    if (hit.length) nodes.push(h('h2', {}, `${label} (${hit.length})`), itemList(hit));
  }
  if (nodes.length === 1) nodes.push(h('div', { class: 'empty-state' }, icon('check'), h('p', {}, 'Alles in Ordnung.')));
  return { nodes, narrow: true };
}

// ── Items in a category ─────────────────────────────────────────────────────
function itemCard(cat, item, { compact } = {}) {
  const step = by => guard(async () => { await changeQuantity(item, by); render(); });
  const photo = item.image ? h('img', { src: photoUrl(item.image), alt: '', loading: 'lazy' }) : icon(cat.icon);
  const fields = visible(cat).filter(f => f.card);
  return h('article', { class: 'card' + (item.quantity ? '' : ' empty'), style: { '--cat': cat.color } },
    h('button', { type: 'button', class: 'open', onclick: () => viewItem(cat, item) },
      h('span', { class: 'photo' }, photo),
      h('span', { class: 'text' }, h('span', { class: 'name' }, item.name),
        compact ? h('span', { class: 'chip' }, cat.name + ' · ' + units(cat, item.quantity)) : null,
        item.status.map(s => h('span', { class: 'chip ' + s }, STATUS[s])),
        fields.map(f => chip(cat, item, f)))),
    h('span', { class: 'badge-top' }, units(cat, item.quantity)),
    compact ? null : h('div', { class: 'stepper' },
      iconBtn('minus', item.name + ': eins weniger', step(-1), '', { disabled: item.quantity === 0 }),
      h('span', { class: 'count' }, num(item.quantity)),
      iconBtn('plus', item.name + ': eins mehr', step(1))));
}
async function changeQuantity(item, delta) {
  const res = await api(`items/${item.id}/quantity`, 'POST', { delta });
  Object.assign(item, res.item);
  return item;
}
async function removeItem(item) {
  await api('items/' + item.id, 'DELETE');
  await render();
  toast(`«${item.name}» gelöscht`, { undo: async () => { await api(`items/${item.id}/restore`, 'POST', {}); await render(); } });
}

const filterMemory = {};
async function pageCategory(id) {
  const cat = catById(id) || missing();
  const { items } = await api(`categories/${cat.id}/items`);
  const fields = visible(cat);
  const mem = filterMemory[id] = filterMemory[id] || { q: '', values: {}, open: false };
  let view = store.get('view-' + id, 'cards');
  let [sortKey, sortDir] = store.get('sort-' + id, 'name:1').split(':');
  const valueOf = (item, key) => key.startsWith('.') ? item.data[key.slice(1)] : item[key];
  const area = h('div', { class: 'items' });
  const count = h('small', {});

  const filterable = fields.filter(f => f.filter && !['textarea', 'url'].includes(f.type)).map(f => {
    const values = new Set(items.flatMap(i => i.data[f.key] ?? []));
    let options = [...values].sort((a, b) => typeof a === 'number' ? a - b : String(a).localeCompare(String(b), 'de'));
    if (f.type === 'select') options = [...f.options.filter(o => values.has(o)), ...options.filter(o => !f.options.includes(o))];
    if (f.type === 'bool') options = values.size ? [true, false] : [];
    return { f, options };
  }).filter(x => x.options.length);
  const filterKeys = new Set(['status', 'stock', ...filterable.map(x => x.f.key)]);
  Object.keys(mem.values).forEach(k => { if (!filterKeys.has(k)) delete mem.values[k]; });

  function matches(item) {
    const q = mem.q.toLowerCase().split(/\s+/).filter(Boolean);
    const hay = [item.name, ...fields.map(f => item.data[f.key] === true ? f.label : text(f, item.data[f.key]))].join(' ').toLowerCase();
    if (!q.every(w => hay.includes(w))) return false;
    if (mem.values.status && !item.status.includes(mem.values.status)) return false;
    if (mem.values.stock === 'in' && !item.quantity) return false;
    if (mem.values.stock === 'out' && item.quantity) return false;
    return filterable.every(({ f, options }) => {
      const want = options.find(o => String(o) === mem.values[f.key]);
      if (want === undefined) return true;
      const v = item.data[f.key];
      return f.type === 'bool' ? Boolean(v) === want : Array.isArray(v) ? v.includes(want) : v === want;
    });
  }
  function sorted(list) {
    const dir = Number(sortDir);
    return [...list].sort((a, b) => {
      const x = valueOf(a, sortKey), y = valueOf(b, sortKey);
      if (x === undefined || y === undefined) return (x === undefined) - (y === undefined);
      const r = typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), 'de', { numeric: true });
      return r * dir || a.name.localeCompare(b.name, 'de');
    });
  }
  function draw() {
    const shown = sorted(items.filter(matches));
    count.textContent = units(cat, shown.reduce((n, i) => n + i.quantity, 0));
    const active = Object.values(mem.values).filter(Boolean).length;
    filterBtn.classList.toggle('on', active > 0);
    if (!shown.length) {
      area.className = '';
      area.replaceChildren(h('div', { class: 'empty-state' }, icon(items.length ? 'search' : cat.icon),
        h('p', {}, items.length ? 'Kein Eintrag passt zu Suche und Filter.' : 'Noch nichts erfasst.'),
        items.length ? btn('Filter zurücksetzen', () => { mem.q = ''; mem.values = {}; render(); }) : btn('Ersten Eintrag erfassen', () => editItem(cat, items), 'primary', 'plus')));
      return;
    }
    area.className = view === 'list' ? 'list' : view === 'cards' ? 'grid' : 'table-wrap';
    area.replaceChildren(...(view === 'table' ? [table(shown)] : shown.map(i => itemCard(cat, i))));
  }
  function setSort(key, dir) {
    sortKey = key; sortDir = dir; store.set('sort-' + id, key + ':' + dir); sortSel.value = key + ':' + dir; draw();
  }
  function table(shown) {
    const cols = [{ key: 'name', label: cat.name_label }, { key: 'quantity', label: 'Menge', num: true },
      ...fields.filter(f => f.card && f.type !== 'textarea').map(f => ({ key: '.' + f.key, label: f.label, f, num: ['number', 'price', 'minstock'].includes(f.type) }))];
    return h('table', {}, h('thead', {}, h('tr', {}, cols.map(c => {
      const on = sortKey === c.key;
      return h('th', { class: c.num ? 'num' : '', 'aria-sort': on ? (sortDir === '1' ? 'ascending' : 'descending') : null },
        h('button', { type: 'button', onclick: () => setSort(c.key, on && sortDir === '1' ? '-1' : '1') }, c.label + (on ? (sortDir === '1' ? ' ↑' : ' ↓') : '')));
    }))), h('tbody', {}, shown.map(i => h('tr', {}, cols.map(c => {
      if (c.key === 'name') return h('td', {}, h('button', { type: 'button', class: 'linkish', onclick: () => viewItem(cat, i) }, i.name));
      const v = valueOf(i, c.key);
      return h('td', { class: c.num ? 'num' : '' }, !c.f ? num(v) : v === undefined ? '' :
        dueClass(cat, c.f, v) && i.quantity ? h('span', { class: 'chip ' + dueClass(cat, c.f, v) }, text(c.f, v)) : rich(c.f, v));
    })))));
  }

  const search = h('input', { type: 'search', class: 'search', placeholder: 'Suchen', 'aria-label': 'Suchen', value: mem.q,
    oninput: () => { mem.q = search.value; draw(); } });
  const select = (key, label, options) => h('div', { class: 'field' }, h('label', { for: 'flt-' + key }, label),
    h('select', { id: 'flt-' + key, onchange: ev => { mem.values[key] = ev.target.value; draw(); } },
      h('option', { value: '' }, 'Alle'), options.map(([v, l]) => h('option', { value: v, selected: mem.values[key] === String(v) }, l))));
  const panel = h('div', { class: 'filters', hidden: !mem.open },
    select('stock', 'Bestand', [['in', 'Vorhanden'], ['out', 'Aufgebraucht']]),
    fields.some(f => ['expiry', 'expiry_year', 'minstock'].includes(f.type)) ? select('status', 'Hinweis', Object.entries(STATUS)) : null,
    filterable.map(({ f, options }) => select(f.key, f.label, options.map(o => [String(o), o === true ? 'Ja' : o === false ? 'Nein' : f.type === 'rating' ? '★'.repeat(o) : text(f, o)]))));
  const filterBtn = iconBtn('list-filter', 'Filter', () => { mem.open = panel.hidden; panel.hidden = !panel.hidden; }, 'bordered');
  const sortable = fields.filter(f => !['textarea', 'tags', 'url', 'bool'].includes(f.type));
  const sortOptions = [['name:1', cat.name_label + ' A–Z'], ['name:-1', cat.name_label + ' Z–A'], ['added:-1', 'Zuletzt erfasst'], ['added:1', 'Zuerst erfasst'],
    ['quantity:-1', 'Menge ↓'], ['quantity:1', 'Menge ↑'], ...sortable.flatMap(f => [[`.${f.key}:1`, f.label + ' ↑'], [`.${f.key}:-1`, f.label + ' ↓']])];
  if (!sortOptions.some(o => o[0] === sortKey + ':' + sortDir)) [sortKey, sortDir] = ['name', '1'];
  const sortSel = h('select', { 'aria-label': 'Sortierung', style: { width: 'auto', 'max-width': '190px' },
    onchange: () => { const at = sortSel.value.lastIndexOf(':'); setSort(sortSel.value.slice(0, at), sortSel.value.slice(at + 1)); } },
    sortOptions.map(([v, l]) => h('option', { value: v }, l)));
  sortSel.value = sortKey + ':' + sortDir;
  const views = h('div', { class: 'segment' }, [['cards', 'layout-grid', 'Karten'], ['list', 'list', 'Liste'], ['table', 'table', 'Tabelle']].map(([v, ic, l]) =>
    iconBtn(ic, l, ev => {
      view = v; store.set('view-' + id, v);
      views.querySelectorAll('button').forEach(b => { b.classList.toggle('on', b === ev.currentTarget); b.setAttribute('aria-pressed', b === ev.currentTarget); });
      draw();
    }, v === view ? 'on' : '', { 'aria-pressed': String(v === view) })));
  draw();
  return { nodes: [
    h('div', { class: 'bar' }, h('h1', {}, catIcon(cat, true), cat.name, count),
      h('a', { class: 'btn', href: '#anpassen/' + cat.id }, icon('pencil'), 'Kategorie anpassen')),
    items.length ? h('div', { class: 'bar' }, search, filterBtn, sortSel, views) : null, panel, area,
    h('button', { type: 'button', class: 'fab', 'aria-label': 'Eintrag hinzufügen', title: 'Eintrag hinzufügen', onclick: () => editItem(cat, items) }, icon('plus'))] };
}

function viewItem(cat, item) {
  let changed = false;
  const d = openDialog(item.name, { onclose: () => { if (changed) render(); } });
  const count = h('span', { class: 'count' });
  const show = () => { count.textContent = units(cat, item.quantity); minus.disabled = item.quantity === 0; };
  const step = by => guard(async () => { await changeQuantity(item, by); changed = true; show(); });
  const minus = iconBtn('minus', 'Eins weniger', step(-1));
  show();
  const rows = visible(cat).filter(f => item.data[f.key] !== undefined);
  d.content.append(...[
    item.image && h('a', { href: photoUrl(item.image), target: '_blank', rel: 'noopener' }, h('img', { class: 'view-photo', src: photoUrl(item.image), alt: 'Foto: ' + item.name })),
    item.status.length > 0 && h('div', {}, item.status.map(s => h('span', { class: 'chip tag ' + s }, STATUS[s]))),
    h('div', { class: 'stepper', style: { border: '1px solid var(--border)', 'border-radius': '8px' } }, minus, count, iconBtn('plus', 'Eins mehr', step(1))),
    h('dl', {}, rows.map(f => [h('dt', {}, f.label), h('dd', {}, rich(f, item.data[f.key]))]), h('dt', {}, 'Erfasst am'), h('dd', {}, day(item.added))),
  ].filter(Boolean));
  const edit = copy => guard(async () => {
    const { items } = await api(`categories/${cat.id}/items`);
    changed = false; d.close(); editItem(cat, items, item, copy);
  });
  d.foot.append(btn('Löschen', guard(async () => { changed = false; d.close(); await removeItem(item); }), '', 'trash-2'),
    btn('Duplizieren', edit(true), '', 'copy'), btn('Bearbeiten', edit(false), 'primary', 'pencil'));
}

// ── Item form ───────────────────────────────────────────────────────────────
let fieldNo = 0;
/** Input for one field: { node, get, set }. get() returns the raw value. */
function fieldInput(f, value, items) {
  const id = 'fld-' + (++fieldNo);
  const wrap = (input, ...more) => h('div', { class: 'field' + (['textarea', 'tags'].includes(f.type) ? ' wide' : '') }, h('label', { for: id }, f.label), input, ...more);
  const simple = (input, ...more) => ({ node: wrap(f.unit ? h('div', { class: 'with-unit' }, input, h('span', {}, f.unit)) : input, ...more),
    get: () => input.value, set: v => { input.value = v ?? ''; }, focus: () => input.focus() });
  if (f.type === 'textarea') return simple(h('textarea', { id, rows: 3, value: value ?? '' }));
  if (f.type === 'select') {
    const options = [...f.options];
    if (value !== undefined && !options.includes(value)) options.push(value);
    return simple(h('select', { id }, h('option', { value: '' }, '–'), options.map(o => h('option', { value: o, selected: o === value }, o))));
  }
  if (f.type === 'bool') {
    const input = h('input', { type: 'checkbox', id, checked: value === true });
    return { node: h('div', { class: 'field' }, h('span', { class: 'label' }, '\u00a0'), h('label', { class: 'check' }, input, f.label)),
      get: () => input.checked, set: v => { input.checked = v === true; }, focus: () => input.focus() };
  }
  if (f.type === 'rating') {
    let current = value || 0;
    const row = h('div', { class: 'star-input', role: 'group', 'aria-label': f.label });
    const draw = () => row.replaceChildren(...[1, 2, 3, 4, 5].map(n => h('button', { type: 'button', 'aria-label': n + ' Sterne', 'aria-pressed': String(n === current),
      onclick: () => { current = current === n ? 0 : n; draw(); row.children[n - 1].focus(); row.dispatchEvent(new Event('input', { bubbles: true })); } }, icon(n <= current ? 'star-filled' : 'star'))));
    draw();
    return { node: h('div', { class: 'field' }, h('span', { class: 'label' }, f.label), row), get: () => current || null, set: v => { current = v || 0; draw(); }, focus: () => row.firstChild.focus() };
  }
  if (f.type === 'date' || f.type === 'expiry') {
    const input = h('input', { type: 'date', id, value: value ?? '' });
    const quick = (label, months) => h('button', { type: 'button', onclick: () => {
      const d = new Date(), wanted = d.getDate();
      d.setDate(1); d.setMonth(d.getMonth() + months);
      d.setDate(Math.min(wanted, new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate()));
      input.value = [d.getFullYear(), String(d.getMonth() + 1).padStart(2, '0'), String(d.getDate()).padStart(2, '0')].join('-');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    } }, label);
    return simple(input, h('div', { class: 'quick' }, f.type === 'date' ? quick('Heute', 0)
      : [quick('+1 Monat', 1), quick('+3', 3), quick('+6', 6), quick('+1 Jahr', 12), quick('+2', 24)]));
  }
  if (f.type === 'tags') {
    const s = simple(h('input', { id, value: (value || []).join(', '), placeholder: 'Mit Komma trennen', autocomplete: 'off' }));
    const input = s.node.querySelector('input');
    const known = {};
    items.forEach(i => (i.data[f.key] || []).forEach(t => { known[t] = (known[t] || 0) + 1; }));
    const top = Object.keys(known).sort((a, b) => known[b] - known[a]).slice(0, 10);
    if (top.length) s.node.append(h('div', { class: 'quick' }, top.map(t => h('button', { type: 'button', onclick: () => {
      const now = input.value.split(',').map(x => x.trim()).filter(Boolean);
      if (!now.includes(t)) input.value = [...now, t].join(', ');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    } }, '+ ' + t))));
    return { ...s, set: v => { input.value = (v || []).join(', '); } };
  }
  if (['number', 'price', 'year', 'expiry_year', 'minstock'].includes(f.type)) {
    const s = simple(h('input', { id, inputmode: ['number', 'price'].includes(f.type) ? 'decimal' : 'numeric', value: value ?? '', autocomplete: 'off',
      placeholder: f.type === 'price' ? S.currency : '' }));
    return s;
  }
  if (f.type === 'url') return simple(h('input', { id, inputmode: 'url', value: value ?? '', placeholder: 'https://', autocomplete: 'off' }));
  const list = h('datalist', { id: id + '-list' }, [...new Set(items.map(i => i.data[f.key]).filter(v => typeof v === 'string'))].sort().map(v => h('option', { value: v })));
  return simple(h('input', { id, value: value ?? '', list: id + '-list', autocomplete: 'off' }), list);
}

function editItem(cat, items, item, copy) {
  let image = item ? item.image : null, dirty = false;
  const isNew = !item || copy;
  const d = openDialog(copy ? 'Duplizieren' : item ? 'Bearbeiten' : 'Neuer Eintrag: ' + cat.name, {
    canClose: () => !dirty || ask('Änderungen verwerfen?', 'Der Eintrag wurde noch nicht gespeichert.', 'Verwerfen') });
  const name = h('input', { id: 'item-name', value: item ? item.name : '', required: true, autocomplete: 'off', maxlength: 300 });
  const quantity = h('input', { id: 'item-qty', type: 'number', min: 0, step: 1, inputmode: 'numeric', value: item ? item.quantity : 1 });
  const fields = visible(cat);
  const inputs = fields.map(f => ({ f, ...fieldInput(f, item ? item.data[f.key] : undefined, items) }));
  const preview = h('div', { class: 'preview' });
  const file = h('input', { type: 'file', accept: 'image/*', hidden: true, onchange: guard(upload) });
  const pick = btn('Foto', () => file.click(), '', 'camera');
  const drop = btn('Entfernen', () => { image = null; dirty = true; showPhoto(); }, '', 'x');
  const recognise = btn('Mit KI ausfüllen', busy(analyse), '', 'sparkles');
  const save = btn('Speichern', busy(submit), 'primary', 'check');
  const error = h('p', { class: 'error-text', role: 'alert', hidden: true });

  function showPhoto() {
    preview.replaceChildren(image ? h('img', { src: photoUrl(image), alt: 'Vorschau' }) : icon(cat.icon));
    drop.hidden = !image; recognise.hidden = !image || !S.ai;
  }
  async function upload() {
    if (!file.files[0]) return;
    const form = new FormData();
    form.append('image', file.files[0]);
    file.value = '';
    pick.disabled = save.disabled = true;
    preview.replaceChildren(h('i', { class: 'lucide lucide-loader-circle lucide-spin' }));
    try { image = (await api('images', 'POST', form)).image; dirty = true; }
    finally { pick.disabled = save.disabled = false; showPhoto(); }
  }
  async function analyse() {
    const label = recognise.lastChild;
    label.textContent = 'Wird erkannt …';
    try {
      const res = await api(`categories/${cat.id}/analyze`, 'POST', { image });
      let filled = 0;
      if (res.name && !name.value.trim()) { name.value = res.name; filled++; }
      // Only fill gaps, never overwrite what the user typed.
      inputs.forEach(i => {
        const now = i.get();
        if (res.data[i.f.key] !== undefined && (now === '' || now === null || now === false)) { i.set(res.data[i.f.key]); filled++; }
      });
      if (filled) dirty = true;
      toast(filled ? `${filled} ${filled === 1 ? 'Feld' : 'Felder'} ausgefüllt, bitte prüfen` : 'Nichts Neues erkannt');
    } finally { label.textContent = 'Mit KI ausfüllen'; }
  }
  async function submit() {
    error.hidden = true;
    const data = {};
    inputs.forEach(i => { data[i.f.key] = i.get(); });
    // Hidden fields are not in the form but keep their values.
    cat.fields.filter(f => f.hidden).forEach(f => { if (item && item.data[f.key] !== undefined) data[f.key] = item.data[f.key]; });
    const payload = { name: name.value, quantity: quantity.value === '' ? null : Number(quantity.value), image, data };
    try { await api(isNew ? `categories/${cat.id}/items` : 'items/' + item.id, isNew ? 'POST' : 'PUT', payload); }
    catch (e) {
      error.textContent = e.message; error.hidden = false;
      const bad = inputs.find(i => i.f.key === e.info?.field);
      if (bad) bad.focus(); else if (!name.value.trim()) name.focus();
      error.scrollIntoView({ block: 'nearest' });
      return;
    }
    d.close();
    await render();
    toast('Gespeichert');
  }
  const form = h('form', { class: 'form-grid', onsubmit: ev => { ev.preventDefault(); if (!save.disabled) save.click(); } },
    h('div', { class: 'field wide' }, h('label', { for: 'item-name' }, cat.name_label + ' *'), name),
    h('div', { class: 'field' }, h('label', { for: 'item-qty' }, `Menge (${cat.unit_many})`), quantity),
    inputs.map(i => i.node), h('button', { type: 'submit', hidden: true }));
  d.content.append(h('div', { class: 'photo-edit' }, preview, h('div', { class: 'actions' }, pick, recognise, drop, file)), form, error,
    h('p', { class: 'sub' }, 'Fehlt ein Feld? ', h('a', { href: '#anpassen/' + cat.id, onclick: async ev => {
      if (!dirty) return;
      ev.preventDefault();
      if (await ask('Änderungen verwerfen?', 'Der Eintrag wurde noch nicht gespeichert.', 'Verwerfen')) { d.close(); go('anpassen/' + cat.id); }
    } }, 'Felder dieser Kategorie anpassen')));
  d.content.addEventListener('input', () => { dirty = true; });
  d.foot.append(btn('Abbrechen', () => d.head.querySelector('button').click()), save);
  showPhoto();
  if (isNew && matchMedia('(hover: hover)').matches) name.focus();
}

// ── Templates ───────────────────────────────────────────────────────────────
function pageTemplates() {
  const list = h('div', {});
  const used = new Set(S.categories.map(c => c.name));
  const search = h('input', { type: 'search', class: 'search', placeholder: 'Vorlage suchen', 'aria-label': 'Vorlage suchen', oninput: draw });
  function draw() {
    const q = search.value.trim().toLowerCase();
    const hit = S.templates.filter(t => (t.name + ' ' + t.group).toLowerCase().includes(q));
    const own = h('a', { class: 'tile add', href: '#neu/eigene' }, h('span', { class: 'cat-icon' }, icon('plus')), h('strong', {}, 'Eigene Kategorie'),
      h('span', { class: 'sub' }, 'Leer starten und alle Felder selbst festlegen'));
    list.replaceChildren(h('div', { class: 'tiles' }, own), ...[...new Set(hit.map(t => t.group))].flatMap(group => [h('p', { class: 'section-title' }, group),
      h('div', { class: 'tiles' }, hit.filter(t => t.group === group).map(t => h('a', { class: 'tile' + (used.has(t.name) ? ' off' : ''), style: { '--cat': t.color }, href: '#neu/' + t.id },
        catIcon(t), h('strong', {}, t.name),
        h('span', { class: 'sub' }, used.has(t.name) ? 'Bereits vorhanden' : t.description || t.fields.slice(0, 4).map(f => f.label).join(', ') + ' …'))))]));
  }
  draw();
  return { nodes: [h('div', { class: 'bar' }, h('h1', {}, 'Kategorie hinzufügen'), search),
    h('p', { class: 'sub', style: { 'margin-bottom': '1rem' } }, 'Jede Vorlage ist nur ein Startpunkt: Felder kannst du vor dem Speichern und später jederzeit ändern.'), list] };
}

// ── Category editor ─────────────────────────────────────────────────────────
function pageEditor(id, templateId) {
  const old = id ? catById(id) || missing() : null;
  const blank = { name: '', icon: 'package', color: '#3f7fbf', unit_one: 'Stück', unit_many: 'Stück', name_label: 'Name', warn_days: 30,
    fields: [{ key: 'notes', label: 'Notizen', type: 'textarea', options: [], unit: '', card: true, filter: false, hidden: false }] };
  const source = old || (templateId === 'eigene' ? blank : S.templates.find(t => t.id === templateId)) || missing();
  const c = structuredClone(source);
  const touch = () => { leaveCheck = true; };

  const input = (key, label, attrs = {}) => h('div', { class: 'field' }, h('label', { for: 'c-' + key }, label),
    h('input', { id: 'c-' + key, value: c[key], autocomplete: 'off', ...attrs, oninput: ev => { c[key] = attrs.type === 'number' ? ev.target.valueAsNumber : ev.target.value; } }));
  const icons = h('div', { class: 'icon-grid', style: { '--cat': c.color } }, S.icons.map(name => h('button', { type: 'button', title: name, 'aria-label': 'Symbol ' + name,
    'aria-pressed': String(name === c.icon), onclick: ev => {
      c.icon = name; touch();
      icons.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b === ev.currentTarget)));
    } }, icon(name))));
  const color = h('div', { class: 'field' }, h('label', { for: 'c-color' }, 'Farbe'), h('input', { type: 'color', id: 'c-color', value: c.color,
    oninput: ev => { c.color = ev.target.value; icons.style.setProperty('--cat', c.color); } }));

  const rows = h('div', {});
  const open = new Set();
  function drawFields(focus) {
    rows.replaceChildren(...c.fields.map((f, i) => {
      const redraw = fn => () => { fn(); touch(); drawFields(); };
      const move = by => () => {
        c.fields.splice(i + by, 0, c.fields.splice(i, 1)[0]); touch(); drawFields();
        const b = rows.children[i + by].querySelectorAll('.arrows button');
        (b[by < 0 ? 0 : 1].disabled ? b[by < 0 ? 1 : 0] : b[by < 0 ? 0 : 1]).focus();
      };
      const toggle = (key, label) => h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: f[key], onchange: ev => { f[key] = ev.target.checked; } }), label);
      const label = h('input', { class: 'f-label', value: f.label, placeholder: 'Feldname', 'aria-label': 'Feldname', maxlength: 100, oninput: ev => { f.label = ev.target.value; } });
      if (focus === i) setTimeout(() => label.focus());
      const more = open.has(f) && h('div', { class: 'field-more' },
        f.type === 'select' && h('div', { class: 'field wide' }, h('label', {}, 'Auswahlwerte (einer pro Zeile)',
          h('textarea', { rows: Math.min(Math.max(f.options.length + 1, 4), 12), value: f.options.join('\n'),
            oninput: ev => { f.options = ev.target.value.split('\n').map(x => x.trim()).filter(Boolean); } }))),
        ['number', 'text', 'select', 'year'].includes(f.type) && h('div', { class: 'field wide' }, h('label', {}, 'Einheit (optional, z. B. g, cm, Min.)',
          h('input', { value: f.unit, maxlength: 20, oninput: ev => { f.unit = ev.target.value; } }))),
        toggle('card', 'Auf der Karte und in der Tabelle zeigen'),
        !['textarea', 'url'].includes(f.type) && toggle('filter', 'Als Filter anbieten'));
      return h('div', { class: 'field-row' + (f.hidden ? ' is-hidden' : '') },
        h('div', { class: 'field-main' },
          h('span', { class: 'arrows' }, iconBtn('arrow-up', 'Nach oben', move(-1), '', { disabled: i === 0 }), iconBtn('arrow-down', 'Nach unten', move(1), '', { disabled: i === c.fields.length - 1 })),
          label,
          h('select', { class: 'f-type', 'aria-label': 'Feldtyp', onchange: ev => { f.type = ev.target.value; if (f.type === 'select') open.add(f); touch(); drawFields(); } },
            Object.entries(S.field_types).map(([v, l]) => h('option', { value: v, selected: v === f.type }, l))),
          h('span', { class: 'tools' },
            iconBtn('settings', 'Optionen', () => { if (open.has(f)) open.delete(f); else open.add(f); drawFields(); }, open.has(f) ? 'on' : '', { 'aria-expanded': String(open.has(f)) }),
            iconBtn(f.hidden ? 'eye-off' : 'eye', f.hidden ? 'Wieder einblenden' : 'Ausblenden (Werte bleiben erhalten)', redraw(() => { f.hidden = !f.hidden; })),
            iconBtn('trash-2', 'Feld löschen', redraw(() => { c.fields.splice(i, 1); })))), more);
    }));
  }
  drawFields();
  const addField = btn('Feld hinzufügen', () => {
    const f = { key: '', label: '', type: 'text', options: [], unit: '', card: true, filter: false, hidden: false };
    c.fields.push(f); open.add(f); touch(); drawFields(c.fields.length - 1);
  }, '', 'plus');

  const send = confirm => {
    const payload = { ...c, confirm };
    return old ? api('categories/' + old.id, 'PUT', payload) : api('categories', 'POST', payload);
  };
  const save = btn(old ? 'Speichern' : 'Kategorie anlegen', busy(async () => {
    let res;
    try { res = await send(false); }
    catch (e) {
      if (e.status !== 409 || !e.info.losses) throw e;
      const lines = e.info.losses.map(l => `«${l.label}»: ${l.count} ${l.count === 1 ? 'Wert' : 'Werte'} ` + (l.removed ? 'im gelöschten Feld' : 'passen nicht zum neuen Typ'));
      if (!await ask('Werte gehen verloren', [...lines, 'Das lässt sich nicht rückgängig machen. Tipp: Ein ausgeblendetes Feld behält seine Werte.'], 'Trotzdem speichern')) return;
      res = await send(true);
    }
    leaveCheck = null;
    go('k/' + res.category.id);
  }), 'primary', 'check');
  const remove = old && btn('Kategorie löschen', guard(async () => {
    const n = old.item_count;
    if (!await ask(`«${old.name}» löschen?`, n ? `Die Kategorie enthält ${n} ${n === 1 ? 'Eintrag' : 'Einträge'}, die mitgelöscht werden.` : 'Die Kategorie ist leer.', 'Löschen')) return;
    await api('categories/' + old.id, 'DELETE');
    leaveCheck = null; location.hash = '';
    toast(`«${old.name}» gelöscht`, { undo: async () => { await api(`categories/${old.id}/restore`, 'POST', {}); await render(); } });
  }), 'danger', 'trash-2');

  const page = h('div', { oninput: touch },
    h('div', { class: 'bar' }, h('h1', {}, old ? 'Kategorie anpassen' : 'Neue Kategorie'), remove),
    h('div', { class: 'panel' }, h('div', { class: 'form-grid' }, input('name', 'Name der Kategorie *', { maxlength: 100 }), color,
      input('unit_one', 'Einheit, Einzahl (z. B. Packung)', { maxlength: 30 }), input('unit_many', 'Einheit, Mehrzahl (z. B. Packungen)', { maxlength: 30 }),
      input('name_label', 'Bezeichnung des Namensfelds', { maxlength: 60 }), input('warn_days', 'Vor Ablauf warnen (Tage)', { type: 'number', min: 0, max: 3650 }),
      h('div', { class: 'wide' }, h('span', { class: 'label' }, 'Symbol'), icons))),
    h('h2', {}, 'Informationsfelder'),
    h('p', { class: 'sub', style: { 'margin-bottom': '.75rem' } }, 'Name, Menge und Foto hat jeder Eintrag. Alles Weitere bestimmst du hier: umbenennen, Typ ändern, verschieben, ausblenden, löschen.'),
    rows, addField,
    h('div', { class: 'sticky-foot' }, h('a', { class: 'btn', href: old ? '#k/' + old.id : '#neu' }, 'Abbrechen'), save));
  return { nodes: [page], narrow: true };
}

// ── Timeline ────────────────────────────────────────────────────────────────
const ACTIONS = { added: ['plus', 'erfasst', '+'], restocked: ['arrow-up', 'aufgestockt', '+'], consumed: ['arrow-down', 'entnommen', '−'], removed: ['trash-2', 'gelöscht', '−'] };
async function pageTimeline() {
  let category = '', last = null;
  const list = h('div', { class: 'panel' });
  const more = btn('Ältere anzeigen', busy(() => load(false)));
  async function load(reset) {
    if (reset) last = null;
    const res = await api('timeline?category=' + category + (last ? '&before=' + last : ''));
    if (reset) list.replaceChildren();
    res.entries.forEach(e => {
      const cat = catById(e.category_id), [ic, word, sign] = ACTIONS[e.action];
      list.append(h('div', { class: 'log' }, catIcon(cat, true), h('div', { class: 'grow' },
        e.available ? h('button', { type: 'button', onclick: guard(async () => viewItem(cat, (await api('items/' + e.item_id)).item)) }, e.item_name) : e.item_name,
        h('div', { class: 'sub' }, icon(ic), ` ${word} · ${day(e.timestamp)}, ${e.timestamp.slice(11, 16)}`)), h('span', { class: 'sub' }, sign + units(cat, e.quantity))));
      last = e.id;
    });
    if (!list.children.length) list.append(h('p', { class: 'sub' }, 'Noch keine Einträge.'));
    more.hidden = !res.more;
  }
  await load(true);
  const pick = h('select', { 'aria-label': 'Kategorie', style: { width: 'auto' }, onchange: guard(() => { category = pick.value; return load(true); }) },
    h('option', { value: '' }, 'Alle Kategorien'), S.categories.map(c => h('option', { value: c.id }, c.name)));
  return { nodes: [h('div', { class: 'bar' }, h('h1', {}, 'Verlauf'), pick), list, more], narrow: true };
}

// ── Statistics ──────────────────────────────────────────────────────────────
async function pageStats(id) {
  if (!S.categories.length) return { nodes: [h('div', { class: 'empty-state' }, icon('chart-column'), h('p', {}, 'Lege zuerst eine Kategorie an.'), h('a', { class: 'btn primary', href: '#neu' }, 'Kategorie hinzufügen'))] };
  const cat = id ? catById(id) || missing() : S.categories.reduce((a, b) => b.item_count > a.item_count ? b : a);
  const s = await api(`categories/${cat.id}/stats`);
  const figure = (value, label, sub) => h('div', { class: 'figure' }, h('b', {}, value), h('span', { class: 'sub' }, label, sub ? h('br') : '', sub || ''));
  const bars = values => { const max = Math.max(...values.map(v => v[1]), 1); return values.map(([label, n]) => h('div', { class: 'bar-row' }, h('span', {}, label),
    h('span', { class: 'track' }, h('span', { class: 'fill', style: { width: (n / max * 100) + '%' } })), h('span', {}, num(n)))); };
  const pick = h('select', { 'aria-label': 'Kategorie', style: { width: 'auto' }, onchange: () => go('statistik/' + pick.value) },
    S.categories.map(c => h('option', { value: c.id, selected: c.id === cat.id }, c.name)));
  const known = n => n < s.items ? `bei ${n} von ${s.items} Einträgen erfasst` : '';
  const month = m => new Date(m + '-01T00:00').toLocaleDateString('de-CH', { month: 'short', year: 'numeric' });
  const moves = s.months.filter(m => m.in || m.out);
  return { narrow: true, nodes: [
    h('div', { class: 'bar' }, h('h1', {}, catIcon(cat, true), 'Statistik'), pick),
    h('div', { class: 'figures' }, figure(num(s.quantity), cat.unit_many + ' vorhanden'), figure(num(s.items), 'verschiedene Einträge', s.empty ? s.empty + ' aufgebraucht' : ''),
      s.sums.map(x => figure(money(x.total), x.label + ' total', known(x.known))), s.averages.map(x => figure('Ø ' + num(x.value), x.label, known(x.known))),
      Object.keys(STATUS).filter(k => s.alerts[k]).map(k => figure(num(s.alerts[k]), STATUS[k]))),
    h('div', { class: 'chart-cols' },
      moves.length ? h('section', { class: 'panel' }, h('h2', {}, 'Zu- und Abgänge, 12 Monate'), h('table', {}, h('thead', {}, h('tr', {}, h('th', {}, 'Monat'), h('th', { class: 'num' }, 'Zugang'), h('th', { class: 'num' }, 'Abgang'))),
        h('tbody', {}, moves.reverse().map(m => h('tr', {}, h('td', {}, month(m.month)), h('td', { class: 'num' }, num(m.in)), h('td', { class: 'num' }, num(m.out))))))) : null,
      s.groups.map(g => h('section', { class: 'panel' }, h('h2', {}, g.label), bars(g.values), g.more ? h('p', { class: 'sub' }, `und ${g.more} weitere`) : '')))] };
}

// ── Settings ────────────────────────────────────────────────────────────────
function pageSettings() {
  const pick = (key, label, options, fallback) => h('div', { class: 'field' }, h('label', { for: 's-' + key }, label),
    h('select', { id: 's-' + key, onchange: ev => { store.set(key, ev.target.value); window.applyTheme(); } },
      options.map(([v, l]) => h('option', { value: v, selected: v === store.get(key, fallback) }, l))));
  const file = h('input', { type: 'file', accept: '.zip', hidden: true, onchange: guard(async () => {
    if (!file.files[0]) return;
    const form = new FormData();
    form.append('file', file.files[0]);
    file.value = '';
    toast('Sicherung wird eingelesen …');
    const r = await api('import', 'POST', form);
    await render();
    toast(`${r.items} Einträge und ${r.categories} Kategorien importiert` + (r.skipped ? `, ${r.skipped} waren schon da` : ''));
  }) });
  return { narrow: true, nodes: [
    h('div', { class: 'bar' }, h('h1', {}, 'Einstellungen')),
    h('section', { class: 'panel' }, h('h2', {}, 'Darstellung'), h('div', { class: 'form-grid' },
      pick('theme', 'Farbschema', [['modern', 'Modern'], ['homeassistant', 'Home Assistant'], ['noir', 'Noir'], ['classic', 'Classic'], ['vineyard', 'Vineyard'], ['champagne', 'Champagne'], ['slate', 'Slate'], ['burgundy', 'Burgundy']], 'modern'),
      pick('mode', 'Hell / Dunkel', [['system', 'Wie das Gerät'], ['light', 'Hell'], ['dark', 'Dunkel']], 'system'))),
    h('section', { class: 'panel' }, h('h2', {}, 'Sicherung'), h('p', { class: 'sub', style: { 'margin-bottom': '.75rem' } },
      'Die ZIP-Datei enthält alles inklusive Fotos, dazu pro Kategorie eine CSV-Tabelle für Excel. Beim Einlesen wird nur ergänzt, was fehlt. Nichts wird überschrieben.'),
      h('div', { class: 'bar' }, h('a', { class: 'btn', href: 'api/export', download: '' }, icon('download'), 'Exportieren'), btn('Importieren', () => file.click(), '', 'upload'), file)),
    h('section', { class: 'panel' }, h('h2', {}, 'KI-Fotoerkennung'), h('p', { class: 'sub' }, S.ai
      ? `Aktiv über «${S.ai_provider}». Im Eintrag nach dem Foto auf «Mit KI ausfüllen» tippen. Das Foto wird dabei an diesen Anbieter gesendet.`
      : 'Nicht eingerichtet. Anbieter und Schlüssel trägst du in Home Assistant auf der Konfigurationsseite des Add-ons ein.')),
    h('p', { class: 'sub' }, 'Collection Tracker ' + document.body.dataset.version)] };
}

window.addEventListener('hashchange', render);
window.addEventListener('beforeunload', ev => { if (leaveCheck) ev.preventDefault(); });
render();
})();
