import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / 'skills' / 'morning-meeting' / 'kit'
ENGINE = re.compile(r'<script>\n\(\(\) => \{\n  const \$ = id.*?</script>', re.S)

# Next Up cases, run by node against kit/nextup.js. o = owner op, e = visitor presented event.
NEXTUP_CASES = r'''
const { fold, after } = require(process.argv[1]);
const o = (id, d) => ({ id, by: 'owner', data: { kind: 'nextup', ...d } });
const e = (id, date, host, by = 'visitor') => ({ id, by, data: { kind: 'presented', date, host } });
const roster = (id, hosts, from = '2026-01-01') => o(id, { op: 'roster', hosts, from });
const out = {};
// Duplicates across a rotation reset: events before the new roster's `from` don't count; one per date.
out.reset = fold([roster(1, ['A', 'B', 'C']), roster(5, ['A', 'B', 'C'], '2026-02-01')],
  [e(1, '2026-01-10', 'A'), e(2, '2026-01-11', 'B'), e(3, '2026-02-02', 'B'), e(4, '2026-02-02', 'B'), e(5, '2026-02-02', 'C')]).next;
// A late first presentation (posted after later dates) still counts.
out.late = fold([roster(1, ['A', 'B', 'C'])], [e(1, '2026-01-12', 'B'), e(9, '2026-01-11', 'A')]).next;
// A reopened archived meeting (same date presented again) doesn't count twice.
out.reopened = fold([roster(1, ['A', 'B', 'C'])], [e(1, '2026-01-10', 'A'), e(2, '2026-01-10', 'A'), e(3, '2026-01-10', 'B')]).next;
// An Out host is skipped and, back In, comes up in turn.
out.away = fold([roster(1, ['A', 'B', 'C']), o(2, { op: 'out', host: 'B' })], [e(1, '2026-01-10', 'A')]).next;
out.back = fold([roster(1, ['A', 'B', 'C']), o(2, { op: 'out', host: 'B' }), o(3, { op: 'in', host: 'B' })], [e(1, '2026-01-10', 'A')]).next;
// A visitor record shaped like an owner op, and an owner-shaped event, are ignored; unknown hosts too.
out.forged = fold([roster(1, ['A', 'B']), { id: 2, by: 'visitor', data: { kind: 'nextup', op: 'roster', hosts: ['M'] } }],
  [e(1, '2026-01-10', 'A', 'owner'), e(2, '2026-01-11', 'M')]).next;
// The owner's uncross beats the event for that host and date, whatever the ids.
out.uncross = fold([roster(1, ['A', 'B']), o(2, { op: 'uncross', host: 'A', date: '2026-01-10' })], [e(99, '2026-01-10', 'A')]).next;
// A full round starts the next one.
out.round = fold([roster(1, ['A', 'B'])], [e(1, '2026-01-10', 'A'), e(2, '2026-01-11', 'B'), e(3, '2026-01-12', 'A')]).next;
// 25 pending events in any id order.
const many = Array.from({ length: 25 }, (_, k) => e(100 - k, `2026-03-${String(k + 1).padStart(2, '0')}`, ['A', 'B', 'C', 'D'][k % 4]));
out.backlog = fold([roster(1, ['A', 'B', 'C', 'D'])], many).next;
// Setup's rotation edits: move up and down, add, remove.
out.moved = fold([roster(1, ['A', 'B', 'C']), o(2, { op: 'move', host: 'C', to: 0 }), o(3, { op: 'move', host: 'A', to: 2 })], []).hosts;
out.addRemove = fold([roster(1, ['A', 'B']), o(2, { op: 'add', host: 'D' }), o(3, { op: 'remove', host: 'A' }), o(4, { op: 'add', host: 'B' })], []).hosts;
// The closing slide's Next up: never this meeting's host, starting from the host after them.
const four = fold([roster(1, ['A', 'B', 'C', 'D'])], [e(1, '2026-01-10', 'B')]);      // next: A, C, D
out.afterA = after(four, 'A');
out.afterC = after(four, 'C');
out.afterLast = after(fold([roster(1, ['A', 'B', 'C'])], [e(1, '2026-01-10', 'A'), e(2, '2026-01-11', 'B')]), 'C');
out.afterStranger = after(four, 'Z');
console.log(JSON.stringify(out));
'''

# Finish: the Builder's own publish() and blank(), cut from kit/builder.html, against a stub server that holds one deck.
PUBLISH_CASES = r'''
const src = require('fs').readFileSync(process.argv[1], 'utf8');
const cut = (a, b) => { const i = src.indexOf(a), j = src.indexOf(b); if (i < 0 || j < i) throw new Error('moved: ' + a); return src.slice(i, j); };
const code = 'let state = { next: [] }, template = {}, draft = {}; const problems = () => [], preview = () => {}; hook.next = () => state.next; hook.changed = () => changed();'
  + cut('  let saveTimer, previewTimer', '  // The today record counts only') + cut('  // Finish reads on from', '  // ---- what each step is')
  + cut('  const blank = () =>', "  (async () => {\n    try {\n      const store = await read(STORE)");
const FINISH = 'https://x/finish', STORE = 'https://x/store-old/data', NEW = 'https://x/store-new/data', EVENTS = 'https://x/events/data', PAGE = 'https://me/';
// What this page's source, the Store and Events answer. `live` is the Store's address now; `onRead` runs during a Finish's re-read.
let live = STORE, page = STORE, roster = [], gone = [], onRead = null, reads = [], hook = {}, inRead, limit = null, caches = [];
const answer = (status, text) => ({ ok: status < 400, status, text: async () => text, json: async () => JSON.parse(text) });
const served = (url, o) => {
  reads.push(url.split('?')[0]); inRead = nodes.finish.disabled;
  if (onRead) { const f = onRead; onRead = null; f(); }
  if (gone.includes(url.split('?')[0])) throw new Error('no network');
  if (limit) return answer(429, limit);
  if (url === PAGE) caches.push((o || {}).cache);
  if (url === PAGE) return page ? answer(200, `<script>const STORE = "${page}", EVENTS = 1;</script>`) : answer(404, 'const STORE = "wrong"');
  if (url.startsWith(EVENTS)) return answer(200, JSON.stringify({ records: [], more: false }));
  if (!url.startsWith(live + '?')) return answer(404, JSON.stringify({ error: 'Page data not found' }));
  return answer(200, JSON.stringify({ records: roster.map((data, k) => ({ id: k + 1, by: 'owner', data })).filter(r => r.id > +url.match(/since-id=(\d+)/)[1]), more: false }));
};
let during, onPost = null, reply = null, mine = 'mine', blocked = false;
let deck = null, posts = [], day = '2026-12-01', steps = [{ s: { type: 'text', filled_by: 'done' }, k: 0 }], values = {};
const node = () => ({ style: {}, classList: { toggle() {} }, replaceChildren() {} });
const nodes = { size: node(), meter: { firstChild: node() }, problems: node(), draft: node(), nextup: { replaceChildren() {} }, finish: {}, result: { kids: [], text: '', get textContent() { return this.text; }, set textContent(v) { this.text = v; this.kids = []; }, replaceChildren(...k) { this.text = ''; this.kids = k; } } };
const fetch = async (url, o) => {
  if (!url.startsWith(FINISH)) return served(url, o);
  posts.push(url.slice(FINISH.length)); during = nodes.finish.disabled; if (onPost) { const f = onPost; onPost = null; await f(); }
  if (reply === 'down') throw new Error('no network');
  if (reply) return reply;
  if (url.endsWith('?new=1') && deck) return { ok: false, status: 409, json: async () => ({ ok: false, exists: true }) };
  deck = o.body;
  return { ok: true, status: 200, json: async () => ({ ok: true, url: 'https://deck' }) };
};
const el = (tag, props) => ({ tag, ...props });
new Function('steps', 'filledBy', 'resolve', '$', 'body', 'date', 'fetch', 'el', 'ext', 'R', 'setTimeout', 'clearTimeout', 'FINISH', 'STORE', 'EVENTS', 'location', 'NextUp', 'hook', code)(
  steps, s => s.filled_by, x => values[x.s.type + x.k] || {}, id => nodes[id], () => mine + (hook.next().length ? ' next ' + hook.next() : ''), () => day, fetch, el, u => u, { bodyBytes: b => b.length, fits: () => !blocked, isDate: () => true, LIMIT: 300000 }, () => {}, () => {},
  FINISH, STORE, EVENTS, { href: PAGE }, require(process.argv[2]), hook);
const tick = () => new Promise(r => setTimeout(r));
const press = async f => { await f(); await tick(); };
const said = () => nodes.result.kids.filter(k => typeof k === 'string').join('');
const button = () => nodes.result.kids.find(k => k.tag === 'button');
(async () => {
  const out = {};
  await press(nodes.finish.onclick); out.first = [deck, said()];
  deck = 'another host'; posts = [];
  await press(nodes.finish.onclick); out.again = [deck, said(), button().textContent, [...posts]];
  await press(button().onclick); out.replaced = [deck, posts.at(-1)];
  deck = 'someone else'; await press(nodes.finish.onclick); out.third = [deck, posts.at(-1)];
  const b = button(); day = '2026-12-02'; await press(b.onclick); out.otherDay = [deck, said()];   // the date moved: no publish
  day = '2026-12-01';
  steps.push({ s: { type: 'text', filled_by: 'host' }, k: 1 }, { s: { type: 'text', filled_by: 'host' }, k: 2 },
    { s: { type: 'text', filled_by: 'done' }, k: 3 }, { own: true, s: { type: 'text' }, k: 4 }, { s: { type: 'today', filled_by: 'host' }, k: 5 });
  values = { text2: { text: 'hi' } };
  await press(nodes.finish.onclick); out.blank = said();
  // "Replace it" keeps Finish's checks, and is only for the deck that was asked about.
  const open = button(); posts = [];
  blocked = nodes.finish.disabled = true; await press(open.onclick); out.blocked = [deck, posts.length, nodes.result.textContent];
  blocked = nodes.finish.disabled = false; await press(nodes.finish.onclick); posts = [];
  mine = 'edited'; values.text1 = { text: 'now filled' };
  await press(button().onclick); out.edited = [deck, [...posts], said()];
  await press(button().onclick); out.editedYes = [deck, posts.at(-1), during, nodes.finish.disabled];
  deck = null; await press(nodes.finish.onclick); out.during = [during, nodes.finish.disabled];
  const kept = deck;
  for (const [k, r] of Object.entries({ error: { ok: false, status: 429, json: async () => ({ ok: false, error: 'Too soon.' }) },
    notOk: { ok: true, status: 200, json: async () => ({ ok: false, error: 'No.' }) },
    badStatus: { ok: false, status: 502, json: async () => ({ ok: true, url: 'x' }) },
    notJson: { ok: false, status: 500, json: async () => { throw new Error('html'); } }, down: 'down' })) {
    reply = r; nodes.finish.disabled = false; await press(nodes.finish.onclick);
    out[k] = [nodes.result.textContent, nodes.finish.disabled, deck === kept];
  }
  // Finish re-reads Next Up just before it builds the deck: a host removed in an open tab is never named in it.
  reply = null; blocked = nodes.finish.disabled = false; mine = 'mine'; deck = null; page = STORE;
  const op = (...h) => ({ kind: 'nextup', op: 'roster', hosts: h, from: '2026-01-01' });
  const go = async () => { nodes.result.textContent = ''; nodes.result.kids = []; posts = []; reads = []; nodes.finish.disabled = false; await press(nodes.finish.onclick); };
  roster = [op('Sam', 'Jordan')]; await go(); out.before = [deck, inRead];
  deck = null; roster = [op('Sam', 'Jordan'), { kind: 'nextup', op: 'remove', host: 'Jordan' }]; live = page = NEW;   // a revoke: the Store moved
  await go(); out.moved = [deck, reads, caches.every(c => c === 'no-store')];
  // A read that fails publishes nothing, whichever it is, and Finish is back on.
  deck = null; out.failed = [];
  for (const [g, pg] of [[[EVENTS], NEW], [[NEW], NEW], [[PAGE], STORE], [[], null]]) {
    gone = g; page = pg; await go(); out.failed.push([deck, posts.length, nodes.result.textContent, nodes.finish.disabled]);
  }
  // This page unreadable while the Store stayed: its own address still works.
  live = STORE; gone = [PAGE]; await go(); out.stayed = deck;
  // Edited, moved to another date, or no longer finishable while it read: the draft as it is now, or nothing.
  gone = []; page = STORE; deck = null; onRead = () => { mine = 'typed'; }; await go(); out.typed = deck;
  deck = null; onRead = () => { day = '2026-12-03'; }; await go(); out.moveDay = [deck, posts.length, nodes.result.textContent, nodes.finish.disabled];
  day = '2026-12-01'; onRead = () => { blocked = true; }; await go(); out.tooBig = [deck, posts.length, nodes.result.textContent, nodes.finish.disabled];
  blocked = false;
  // "Replace it" is for what was asked about: an edit during its own read, or a new Next Up, asks again.
  deck = 'other'; await go(); posts = []; onRead = () => { mine = 'typed more'; }; await press(button().onclick); out.editedInRead = [deck, [...posts], !!button()];
  posts = []; roster = [op('Ana')]; await press(button().onclick); out.nextChanged = [deck, [...posts]];
  posts = []; await press(button().onclick); out.agreed = [deck, [...posts]];
  deck = 'other'; await go(); gone = [EVENTS]; posts = []; await press(button().onclick); out.replaceFailed = [deck, posts.length, nodes.result.textContent];
  // A read or a Finish over the limit says to wait, and sends nothing; other 429s keep the server's words.
  gone = []; deck = null; out.limits = [];
  for (const body of ['{"error":"rate limit"}', '<html>', '{"error":"not found"}']) { limit = body; await go(); out.limits.push([nodes.result.textContent, posts.length]); }
  limit = null; reply = { ok: false, status: 429, json: async () => ({ ok: false, error: 'rate limit' }) }; await go(); out.postLimit = nodes.result.textContent;
  // A second press, or typing, while a Finish reads or posts neither sends nor turns Finish on.
  reply = null; deck = null; out.busy = [];
  const meddle = () => { hook.changed(); out.busy.push(nodes.finish.disabled); return nodes.finish.onclick(); };
  onRead = meddle; await go(); out.busyRead = [posts.length, deck]; deck = null; onPost = meddle; await go(); out.busyPost = [posts.length, nodes.finish.disabled];
  console.log(JSON.stringify(out));
})();
'''

# Reading on from the last record a tab has, against a tab that reads everything: the same Next Up, whatever happened between.
READ_CASES = r'''
const src = require('fs').readFileSync(process.argv[1], 'utf8'), NextUp = require(process.argv[2]);
const code = src.slice(src.indexOf('  // Finish reads on from'), src.indexOf('  // ---- what each step is'));
let pages = {}, asked = [], nextId = 1;
const fetch = async url => {
  const u = new URL(url), q = u.searchParams, all = pages[u.pathname], since = +q.get('since-id'); asked.push(u.pathname);
  if (!all) return { ok: false, status: 404, json: async () => ({ error: 'not found' }) };
  const rest = all.filter(r => r.id > since && r.by === q.get('by')), got = rest.slice(0, +q.get('last'));
  return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify({ records: got, next: got.length ? got.at(-1).id : since, more: rest.length > got.length })) };
};
const tab = () => new Function('fetch', 'EVENTS', 'NextUp', '$', 'el', 'template', 'STORE', 'location',
  'let state; ' + code + '; return async at => { const store = await read(at); return JSON.stringify([state, store]); };')(
  fetch, 'https://x/events', NextUp, () => ({ replaceChildren() {} }), () => 0, {}, '', {});
let seed = 7; const rnd = n => (seed = (seed * 1103515245 + 12345) % 2147483648) % n;
const H = ['A', 'B', 'C', 'D'], day = () => '2026-' + String(1 + rnd(12)).padStart(2, '0') + '-' + String(1 + rnd(28)).padStart(2, '0');
const owner = () => ({ kind: 'nextup', ...[{ op: 'roster', hosts: H.slice(rnd(3)), from: '2026-01-01' }, { op: 'add', host: H[rnd(4)] }, { op: 'remove', host: H[rnd(4)] },
  { op: 'out', host: H[rnd(4)] }, { op: 'cross', host: H[rnd(4)], date: day() }, { op: 'uncross', host: H[rnd(4)], date: day() }][rnd(6)] });
const add = (p, n) => { for (; n > 0; n--) { const v = p === '/events'; pages[p].push({ id: nextId++, at: 't' + nextId, by: v && rnd(9) ? 'visitor' : 'owner', data: v ? { kind: 'presented', date: day(), host: H[rnd(4)] } : owner() }); } };
(async () => {
  const out = { wrong: [], steps: 0 }; let at = '/s0', n = 0, snap = null;
  const reset = (s, e) => { pages = { '/s0': [], '/events': [] }; at = '/s0'; add('/s0', s); add('/events', e); snap = null; };
  const same = async (t, what) => { out.steps++; const a = await t('https://x' + at), b = await tab()('https://x' + at); if (a !== b) out.wrong.push(what); };
  const move = copy => { const to = '/s' + ++n; pages[to] = copy ? pages[at].filter(r => r.by === 'owner').map(r => ({ ...r, id: nextId++ })) : pages[at]; delete pages[at]; at = to; };
  // Batch boundaries: what a tab has, and what arrives after, on each side of 20.
  for (const had of [0, 1, 19, 20, 21, 40]) for (const more of [0, 1, 18, 19, 20, 21, 41]) {
    reset(had, had); const t = tab(); await same(t, 'load'); add(at, more); add('/events', more); await same(t, `boundary ${had}+${more}`);
    add(at, 1); await same(t, 'a record between two Finishes'); }
  for (const kind of ['clear', 'clear and add', 'move', 'copy', 'restore', 'copy then add', 'move then clear', 'rewind']) for (const k of [1, 20, 45]) {
    reset(k, k); const t = tab(); await same(t, 'load'); snap = JSON.stringify(pages[at]); add(at, 3); await same(t, 'add');
    if (kind.startsWith('clear')) { pages[at] = []; pages['/events'] = []; }
    if (kind.startsWith('move')) move(false);
    if (kind.startsWith('copy')) move(true);
    if (kind === 'rewind') { pages[at] = JSON.parse(snap); nextId -= 3; add(at, 3); pages[at].slice(-3).forEach((r, i) => { r.at = 'later' + i; r.data = { kind: 'nextup', op: 'roster', hosts: ['Z'] }; }); }   // the whole database put back: ids used again
    if (kind === 'restore') pages[at] = JSON.parse(snap);
    if (kind.endsWith('then clear')) pages[at] = [];
    if (kind.endsWith('add')) { add(at, k); add('/events', k); }
    await same(t, kind + ' ' + k); await same(t, kind + ' again ' + k); }
  reset(5, 5); let t = tab();
  for (let i = 0; i < 400; i++) {
    const what = rnd(9);
    if (what < 4) add(at, rnd(26)); if (what < 5) add('/events', rnd(26));
    if (what === 5) pages[at] = []; if (what === 6) pages['/events'] = [];
    if (what === 7) move(rnd(2)); if (what === 8 && pages[at].length > 9) pages[at] = pages[at].slice(0, rnd(9));
    if (i % 7 === 0) t = tab(); await same(t, 'random ' + i); }
  // A year of records: the load reads them all, each Finish two requests, and one batch more only once 20 are new.
  reset(310, 0); for (let i = 0; i < 1300; i++) pages['/events'].push({ id: nextId++, at: 't', by: 'visitor', data: { kind: 'presented', date: day(), host: 'A' } });
  t = tab(); asked = []; await t('https://x' + at); out.load = asked.length; asked = []; await t('https://x' + at); out.finish = asked.length;
  add(at, 19); asked = []; await t('https://x' + at); out.nineteen = asked.length; add(at, 20); asked = []; await t('https://x' + at); out.twenty = asked.length;
  // A read that fails part-way keeps what the tab had.
  const keep = pages['/events']; delete pages['/events']; add(at, 5); out.failed = await t('https://x' + at).then(() => 'read', e => e.message);
  pages['/events'] = keep; await same(t, 'after a failure');
  console.log(JSON.stringify(out));
})();
'''

# Slide rules, run by node against kit/rules.js.
RULES_CASES = r'''
const R = require(process.argv[1]);
const wk = [1, 2, 3, 4, 5], out = {};
out.firstMon = R.firstMeetingOfMonth([1], '2026-12-15');
out.firstWeekday = R.firstMeetingOfMonth(wk, '2026-08-20');
out.firstOnFirst = R.firstMeetingOfMonth(wk, '2026-12-09');
out.dueFirst = ['2026-08-01', '2026-08-03', '2026-08-04'].map(d => R.due({ when: 'first' }, d, wk));
out.dueDays = ['2026-11-30', '2026-12-01', '2026-12-02'].map(d => R.due({ when: [1, 3] }, d, wk));
out.dueDaily = ['2026-11-30', '2026-12-04'].map(d => R.due({}, d, wk) && R.due({ when: 'daily' }, d, wk));
// Off the schedule nothing is due, whatever the slide's when: Sat and Sun for a weekday meeting, Tue for a Mon/Wed one.
out.offSchedule = [['2026-12-05', wk], ['2026-12-06', wk], ['2026-12-01', [1, 3]]].flatMap(([d, s]) =>
  [{}, { when: 'daily' }, { when: [d === '2026-12-01' ? 2 : 6, 0] }, { when: 'first' }].map(x => R.due(x, d, s)));
const list = { filled_by: 'rotating', items: ['a', 'b', 'c'] };
out.rotate = ['2026-11-30', '2026-12-01', '2026-12-02', '2026-12-03', '2026-12-07'].map(d => R.rotation(list, d, wk, '2026-11-30'));
out.rotateMondays = ['2026-11-30', '2026-12-07', '2026-12-14'].map(d => R.rotation({ ...list, when: [1] }, d, wk, '2026-11-30'));
out.bytes = ['a', 'é', '€', '😀', 'x'.repeat(300000), 'é' + 'x'.repeat(299999)].map(R.bodyBytes);
out.fits = [R.fits('€'.repeat(100000)), R.fits('€'.repeat(100000) + 'x')];
out.yt = ['https://www.youtube.com/watch?v=aqz-KE-bpKQ', 'https://youtu.be/aqz-KE-bpKQ?t=3', 'https://www.youtube.com/watch?list=x&v=aqz-KE-bpKQ',
          'https://evil.example/watch?v=aqz-KE-bpKQ'].map(u => R.youtubeId(u) || null);
out.tt = ['https://www.tiktok.com/@some.one/video/7301234567890123456?lang=en', 'https://vm.tiktok.com/ZMabc/'].map(u => R.tiktokId(u) || null);
console.log(JSON.stringify(out));
'''


class MorningMeetingKit(unittest.TestCase):
    def test_kit_slots(self):
        meeting = (KIT / 'meeting.html').read_text()
        self.assertEqual(meeting.count('<script type="application/json" id="record"></script>'), 1)
        self.assertIn('/*RENDER_JS*/', meeting)
        self.assertIn('"__EVENTS_URL__"', meeting)
        self.assertIn('window.DECK_BOARDS = "__BOARDS__"', meeting)
        self.assertNotIn('STORE', meeting)                       # a deck never carries the Store URL
        self.assertNotIn('no-referrer', meeting)                 # outputs keep the default, so YouTube plays
        builder = (KIT / 'builder.html').read_text()
        for slot in ('__DECK_JSON__', '__STORE_DATA__', '__EVENTS_DATA__', '__FINISH_URL__', '__HOST__', '__CATALOG_JSON__',
                     '/*NEXTUP_JS*/', '/*RULES_JS*/'):
            self.assertIn(slot, builder)
        setup = (KIT / 'setup.html').read_text()
        for slot in ('__STORE_DATA__', '__OWNER_KEY__', '__EVENTS_DATA__', '__BUILDERS_JSON__', "redirect: 'error'"):
            self.assertIn(slot, setup)
        for page in (builder, setup):
            self.assertIn('<meta name="referrer" content="no-referrer">', page)
            for a in re.findall(r"\.target = '_blank'[^;]*;[^\n]*", page):
                self.assertIn('noreferrer', a)

    def test_board_slides_read_only_in_preview(self):
        render = (KIT / 'render.js').read_text()
        self.assertIn("s.type === 'board'", render)
        self.assertIn('const ro = !!window.DECK_PREVIEW', render)
        self.assertIn('for (const i of [title, owner, add]) i.disabled = ro', render)
        self.assertIn('btn.disabled = ro', render)
        self.assertIn('if (ro || !title.value.trim()) return', render)   # no write even if a button is re-enabled
        self.assertIn("'Link turned off'", render)

    def test_setup_reuses_boards_and_mints_links(self):
        sys.path.insert(0, str(ROOT / 'skills' / 'morning-meeting' / 'tools'))
        import setup
        calls, links = [], {7: None, 8: 'https://x/api/b/old'}
        def command(link, name, body=None, **args):
            calls.append((name, body, args))
            if name == 'CREATE_BOARD':
                return {'project': {'id': 9}}
            if body['action'] == 'rotate':
                links[args['project']] = f'https://x/api/b/new{args["project"]}'
            return {'url': links.get(args['project'])}
        slides = [{'type': 'board', 'board': k} for k in ('safety', 'ofi', 'henkaten')] + [{'type': 'text'}]
        found = {'projects': [{'id': 7, 'name': 'safety'}, {'id': 8, 'name': 'OFI'}], 'archived': []}
        with mock.patch.object(setup, 'read', return_value=found) as read, mock.patch.object(setup, 'command', command):
            out = setup.board_links('L', setup.BOARDS, slides)
        read.assert_called_once_with('L', 'BOARDS', include_archived='true')
        self.assertEqual(out, {'safety': 'https://x/api/b/new7', 'ofi': 'https://x/api/b/old', 'henkaten': 'https://x/api/b/new9'})
        self.assertEqual([c for c in calls if c[0] == 'CREATE_BOARD'], [('CREATE_BOARD', {'name': 'Henkaten'}, {})])
        self.assertNotIn(('BOARD_LINK', {'action': 'rotate'}, {'project': 8}), calls)   # a live link is kept

    def test_setup_touches_only_the_boards_the_slides_use(self):
        sys.path.insert(0, str(ROOT / 'skills' / 'morning-meeting' / 'tools'))
        import setup
        command = mock.Mock(side_effect=AssertionError('no command'))
        with mock.patch.object(setup, 'read', side_effect=AssertionError('no read')), mock.patch.object(setup, 'command', command):
            self.assertEqual(setup.board_links('L', setup.BOARDS, [{'type': 'text'}]), {})
        # An archived board of that name stops setup with a plain message, and makes nothing.
        found = {'projects': [], 'archived': [{'id': 3, 'name': 'Safety'}]}
        with mock.patch.object(setup, 'read', return_value=found), mock.patch.object(setup, 'command', command):
            with self.assertRaises(SystemExit) as stop:
                setup.board_links('L', setup.BOARDS, [{'type': 'board', 'board': 'safety'}])
        self.assertIn('"Safety" is archived', str(stop.exception))
        command.assert_not_called()

    def test_meeting_engine_matches_deck(self):
        deck = (ROOT / 'skills' / 'deck' / 'template.html').read_text()
        meeting = (KIT / 'meeting.html').read_text()
        self.assertEqual(ENGINE.search(meeting).group(0), ENGINE.search(deck).group(0))

    @unittest.skipUnless(shutil.which('node'), 'node not installed')
    def test_finish_asks_before_replacing_every_time(self):
        run = subprocess.run(['node', '-e', PUBLISH_CASES, str(KIT / 'builder.html'), str(KIT / 'nextup.js')], capture_output=True, text=True, check=True, timeout=60)
        out = json.loads(run.stdout)
        self.assertEqual(out['first'], ['mine', 'Published: https://deck'])
        self.assertEqual(out['again'], [
            'another host', 'There is already a deck for 2026-12-01. Publishing replaces all of it. Not published yet. ', 'Replace it', ['?new=1']])
        self.assertEqual(out['replaced'], ['mine', ''])
        self.assertEqual(out['third'], ['someone else', '?new=1'])
        self.assertEqual(out['otherDay'], ['someone else', 'Not published: the date changed. Press Finish again.'])
        self.assertIn('replaces all of it, and 2 of your slides here are empty. Not published yet.', out['blank'])
        self.assertEqual(out['blocked'], ['someone else', 0, "Not published: the deck changed and can't be published as it is. Fix it, then press Finish again."])
        self.assertEqual(out['edited'][:2], ['someone else', ['?new=1']])
        self.assertIn('1 of your slides here is empty', out['edited'][2])
        self.assertEqual(out['editedYes'], ['edited', '', True, False])
        self.assertEqual(out['during'], [True, False])
        self.assertEqual(out['error'], ['Not published: Too soon.', False, True])
        self.assertEqual(out['notOk'], ['Not published: No.', False, True])
        self.assertEqual(out['badStatus'], ['Not published: The server answered 502', False, True])
        self.assertEqual(out['notJson'], ['Not published: The server answered 500', False, True])
        self.assertEqual(out['down'], ['Not published: no network', False, True])
        self.assertEqual(out['before'], ['mine next Sam,Jordan', True])
        self.assertEqual(out['moved'], ['mine next Sam', ['https://me/', 'https://x/store-new/data', 'https://x/events/data'], True])
        for failed, why in zip(out['failed'], ['no network', 'no network', 'Page data not found', 'Page data not found'], strict=True):
            self.assertEqual(failed, [None, 0, 'Not published: ' + why, False])
        self.assertEqual(out['stayed'], 'mine next Sam')
        self.assertEqual(out['typed'], 'typed next Sam')
        self.assertEqual(out['moveDay'], [None, 0, 'Not published: the date changed. Press Finish again.', False])
        self.assertEqual(out['tooBig'], [None, 0, "Not published: the deck changed and can't be published as it is. Fix it, then press Finish again.", True])
        wait = 'Not published: too many reads from this network in the last minute. Wait a minute, then press Finish again'
        self.assertEqual(out['limits'], [[wait, 0], [wait, 0], ['Not published: not found', 0]])
        self.assertEqual(out['postLimit'], wait)
        self.assertEqual([out['busy'], out['busyRead'], out['busyPost']], [[True, True], [1, 'typed more next Ana'], [1, False]])
        self.assertEqual(out['editedInRead'], ['other', ['?new=1'], True])
        self.assertEqual(out['nextChanged'], ['other', ['?new=1']])
        self.assertEqual(out['agreed'], ['typed more next Ana', ['']])
        self.assertEqual(out['replaceFailed'], ['other', 0, 'Not published: no network'])

    @unittest.skipUnless(shutil.which('node'), 'node not installed')
    def test_reading_on_gives_the_same_next_up_as_reading_everything(self):
        run = subprocess.run(['node', '-e', READ_CASES, str(KIT / 'builder.html'), str(KIT / 'nextup.js')], capture_output=True, text=True, check=True, timeout=60)
        out = json.loads(run.stdout)
        self.assertEqual(out['wrong'], [])
        self.assertGreater(out['steps'], 500)
        self.assertEqual([out['load'], out['finish'], out['nineteen'], out['twenty']], [16 + 65, 2, 2, 3])
        self.assertEqual(out['failed'], 'not found')

    @unittest.skipUnless(shutil.which('node'), 'node not installed')
    def test_a_youtube_live_link_plays(self):
        find = re.search(r'const ytId = .*', (KIT / 'render.js').read_text(encoding='utf-8')).group(0)
        cases = ['https://www.youtube.com/live/abcdefghijk?si=x', 'https://youtu.be/abcdefghijk', 'https://www.youtube.com/live/short']
        js = find + f'console.log(JSON.stringify({json.dumps(cases)}.map(v => ytId(v) || "")))'
        run = subprocess.run(['node', '-e', js], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(run.stdout), ['abcdefghijk', 'abcdefghijk', ''])

    @unittest.skipUnless(shutil.which('node'), 'node not installed')
    def test_next_up_fold(self):
        run = subprocess.run(['node', '-e', NEXTUP_CASES, str(KIT / 'nextup.js')], capture_output=True, text=True, check=True)
        out = json.loads(run.stdout)
        self.assertEqual(out['reset'], ['A', 'C'])
        self.assertEqual(out['late'], ['C'])
        self.assertEqual(out['reopened'], ['B', 'C'])
        self.assertEqual(out['away'], ['C'])
        self.assertEqual(out['back'], ['B', 'C'])
        self.assertEqual(out['forged'], ['A', 'B'])
        self.assertEqual(out['uncross'], ['A', 'B'])
        self.assertEqual(out['round'], ['B'])
        self.assertEqual(out['backlog'], ['B', 'C', 'D'])
        self.assertEqual(out['afterA'], ['C', 'D'])
        self.assertEqual(out['afterC'], ['D', 'A'])
        self.assertEqual(out['afterLast'], ['A', 'B'])
        self.assertEqual(out['afterStranger'], ['A', 'C', 'D'])
        self.assertEqual(out['moved'], ['C', 'B', 'A'])
        self.assertEqual(out['addRemove'], ['B', 'D'])

    @unittest.skipUnless(shutil.which('node'), 'node not installed')
    def test_slide_rules(self):
        run = subprocess.run(['node', '-e', RULES_CASES, str(KIT / 'rules.js')], capture_output=True, text=True, check=True)
        out = json.loads(run.stdout)
        self.assertEqual(out['firstMon'], '2026-12-07')            # Dec 2026 starts on a Tuesday
        self.assertEqual(out['firstWeekday'], '2026-08-03')        # Aug 2026 starts on a Saturday
        self.assertEqual(out['firstOnFirst'], '2026-12-01')
        self.assertEqual(out['dueFirst'], [False, True, False])    # Aug 1, Aug 3, Aug 4
        self.assertEqual(out['dueDays'], [True, False, True])      # Mon, Tue, Wed for [1, 3]
        self.assertEqual(out['dueDaily'], [True, True])
        self.assertEqual(out['offSchedule'], [False] * 12)
        self.assertEqual(out['rotate'], ['a', 'b', 'c', 'a', 'c'])   # one per meeting; the weekend doesn't count
        self.assertEqual(out['rotateMondays'], ['a', 'b', 'c'])      # a Mondays-only slide moves on weekly
        self.assertEqual(out['bytes'], [1, 2, 3, 4, 300000, 300001])
        self.assertEqual(out['fits'], [True, False])
        self.assertEqual(out['yt'], ['aqz-KE-bpKQ', 'aqz-KE-bpKQ', 'aqz-KE-bpKQ', None])
        self.assertEqual(out['tt'], ['7301234567890123456', None])

    def test_catalog_fetch_failures_link_out(self):
        # Any failure while fetching or reading the library means link out; none may stop setup part-way.
        sys.path.insert(0, str(ROOT / 'skills' / 'morning-meeting' / 'tools'))
        import http.client
        import io
        import setup

        class Page(io.BytesIO):
            def __enter__(self):
                return self

        def page(html):
            return lambda *a, **k: Page(html.encode())

        def raise_(exc):
            def fail(*a, **k):
                raise exc
            return fail

        bad_categories = '<script id="tr-catalog">{"categories": [[]], "videos": []}</script>'
        failures = {
            'IncompleteRead': raise_(http.client.IncompleteRead(b'partial')),
            'BadStatusLine': raise_(http.client.BadStatusLine('')),
            'IndexError': page(bad_categories),
            'JSONDecodeError': page('<script id="tr-catalog">{"videos": [</script>'),
            'ValueError': page('x' * 2_000),                         # over the byte cap (lowered below)
        }
        for name, opener in failures.items():
            with self.subTest(name), mock.patch.object(setup, 'urlopen', opener), \
                    mock.patch.object(setup, 'CATALOG_BYTES', 1_000), mock.patch('sys.stderr', new=io.StringIO()) as err:
                self.assertIsNone(setup.fetch_catalog())
                self.assertIn(name, err.getvalue())
                self.assertIn('link out', err.getvalue())
        # Too slow: the whole read is bounded, not just each socket call.
        with mock.patch.object(setup, 'urlopen', page('x' * 10)), mock.patch.object(setup, 'CATALOG_SECONDS', -1), \
                mock.patch('sys.stderr', new=io.StringIO()):
            self.assertIsNone(setup.fetch_catalog())

    def test_moving_the_store_keeps_ideas(self):
        sys.path.insert(0, str(ROOT / 'skills' / 'morning-meeting' / 'tools'))
        import setup
        records = [{'kind': 'template', 'v': 1}, {'kind': 'ideas', 'v': 1}, {'kind': 'nextup', 'op': 'roster', 'hosts': ['A']},
                   {'kind': 'today', 'v': 1}, {'kind': 'ideas', 'v': 2}, {'kind': 'template', 'v': 2}]
        written = []
        with mock.patch.object(setup, 'new_store', return_value=({'id': 9}, 'k')), \
                mock.patch.object(setup, 'owner_write', lambda store, key, r: written.append(r)):
            setup.move_store('L', records, drop_host='A')
        self.assertEqual(written, [{'kind': 'template', 'v': 2}, {'kind': 'nextup', 'op': 'roster', 'hosts': ['A']},
                                   {'kind': 'nextup', 'op': 'remove', 'host': 'A'}, {'kind': 'today', 'v': 1},
                                   {'kind': 'ideas', 'v': 2}])

    def test_catalog_trim_and_fit(self):
        sys.path.insert(0, str(ROOT / 'skills' / 'morning-meeting' / 'tools'))
        import setup
        rows = [['dVHJWLkcEpk', 'Interview', [[3, 1], [3, 0]], 'a long description'],
                ['https://example.com/x', 'Not YouTube', [[1, 0]], 'resource'],
                ['VLyBd6DF7Is', 'Desk </script> 3S', [[1, 0]], 'more', 'extra']]
        page = ('<html><script type="application/json" id="tr-catalog">'
                + json.dumps({'categories': [['Wastes', ['a', 'b']], ['Culture', ['General']]], 'videos': rows}).replace('</', '<\/')
                + '</script></html>')
        cat = setup.trim_catalog(page)
        self.assertEqual(cat['videos'], [['dVHJWLkcEpk', 'Interview', [3]], ['VLyBd6DF7Is', 'Desk </script> 3S', [1]]])
        self.assertEqual(cat['categories'], [['Wastes'], ['Culture']])
        self.assertIn('Thomas Riner', cat['credit'])
        self.assertIsNone(setup.trim_catalog('<html>no library</html>'))
        builder = '<script type="application/json" id="catalog">"__CATALOG_JSON__"</script>'
        with mock.patch('sys.stderr'):
            embedded, small = setup.with_catalog(builder, cat, 10_000), setup.with_catalog(builder, cat, 100)
        self.assertNotIn('</script> 3S', embedded)                    # escaped inside the script element
        self.assertEqual(json.loads(embedded.split('>', 1)[1].rsplit('<', 1)[0]), cat)
        self.assertIn('>null<', small)                                 # too big: the Builder links out instead
        self.assertIn('>null<', setup.with_catalog(builder, None, 10_000))
        self.assertFalse(list(ROOT.rglob('*catalog*.json')))           # the library is never in the repo


if __name__ == '__main__':
    unittest.main()
