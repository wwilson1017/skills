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
const { fold, after, firstMeetingOfMonth } = require(process.argv[1]);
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
// First meeting of the month comes from the schedule: Dec 2026 starts on a Tuesday; a Mon-only meeting's is the 7th.
out.firstMon = firstMeetingOfMonth([1], '2026-12-15');
out.firstWeekday = firstMeetingOfMonth([1, 2, 3, 4, 5], '2026-11-20');
// The closing slide's Next up: never this meeting's host, starting from the host after them.
const four = fold([roster(1, ['A', 'B', 'C', 'D'])], [e(1, '2026-01-10', 'B')]);      // next: A, C, D
out.afterA = after(four, 'A');
out.afterC = after(four, 'C');
out.afterLast = after(fold([roster(1, ['A', 'B', 'C'])], [e(1, '2026-01-10', 'A'), e(2, '2026-01-11', 'B')]), 'C');
out.afterStranger = after(four, 'Z');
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
        for slot in ('__DECK_JSON__', '__STORE_DATA__', '__EVENTS_DATA__', '__FINISH_URL__', '__HOST__', '/*NEXTUP_JS*/'):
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
        self.assertEqual(out['firstMon'], '2026-12-07')
        self.assertEqual(out['firstWeekday'], '2026-11-02')


if __name__ == '__main__':
    unittest.main()
