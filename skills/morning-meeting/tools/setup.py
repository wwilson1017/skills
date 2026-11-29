#!/usr/bin/env python3
"""Set up a morning meeting on Simple Sites: create the pages, then populate them. Python standard library only.

usage: setup.py <agent-link-file> <meeting.json> <state.json> [--repair | --revoke <host> | --boards]

--revoke <host>: unpublish that host's Builder and move the Store (a fresh page with the owner records copied over
and a new key; the old Store is unpublished), so the host's copy of the Store URL stops working. Setup and the other
Builders are republished with the new Store URL.
--repair, after a restore (which turns every grant off and can bring retired pages back): copy the newest Store that
still exists (or start from meeting.json if none does) to a fresh Store, unpublish every current and retired Store and
Builder, publish fresh Builders for the hosts in meeting.json (the roster the owner confirmed in chat, never one read
from the restored Setup), and republish Setup and Meeting.
--boards: republish Meeting, Setup and the Builders with each board's current link (after one was turned off or
rotated).

meeting.json: {"title": "...", "schedule": [1,2,3,4,5], "hosts": ["Ana", "Ben"], "from": "YYYY-MM-DD",
               "slides": [{"type": "text"|"picture"|"video"|"board", ...}]}   (picture src: an absolute URL on the assets
               site; a board slide names its board by key: {"type": "board", "title": "Safety", "board": "safety"})
               optional "boards": {"safety": "Safety", "ofi": "OFI", "henkaten": "Henkaten"} (key -> Projects board name)
Every run gets or creates those Projects boards (a second meeting reuses them) and each one's board link (minting one
where a link is off); Meeting and the Builders' Preview carry the links.
The state file holds the owner key and every Builder link, so it is written mode 600. Keep it private. It also
lists every Store and Builder ever revoked or replaced ("retired"), and it is rewritten after each step: if a run
stops part-way, run the same command again.
"""
import json
import os
from pathlib import Path
import sys
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

KIT = Path(__file__).resolve().parent.parent / 'kit'


def command(link, name, body=None, **args):
    """One Agent Command: POST LINK?cmd=NAME&args with a JSON body."""
    parts = urlsplit(link)
    query = urlencode({**dict(parse_qsl(parts.query)), 'cmd': name, **{k: str(v) for k, v in args.items()}})
    req = Request(urlunsplit(parts._replace(query=query)), data=json.dumps(body or {}).encode(), method='POST',
                  headers={'Content-Type': 'application/json', 'User-Agent': 'morning-meeting-setup'})
    try:
        with urlopen(req, timeout=60) as r:
            out = json.load(r)
    except OSError as exc:  # HTTPError included: show the server's error, never the link
        detail = exc.read(4000).decode(errors='replace') if hasattr(exc, 'read') else type(exc).__name__
        sys.exit(f'{name} failed: {detail}')
    if not out.get('ok', True):
        sys.exit(f'{name} failed: {out.get("error")}')
    return out


def script_json(value):
    """JSON safe inside a <script> element: every < escaped, as the server does for records."""
    return json.dumps(value).replace('<', '\\u003c')


def fill(text, **values):
    for key, value in values.items():
        marker = f'"__{key}__"'
        if marker not in text:
            sys.exit(f'kit file is missing the {key} slot')
        text = text.replace(marker, value)
    return text


STORE_DATA_MODE = 'owner'  # visitor POSTs refused; owner-key writes only
PLACEHOLDER = '<!doctype html><meta name="robots" content="noindex"><title>Setting up</title><p>Setting up.</p>'
EMPTY = '<!doctype html><meta name="robots" content="noindex"><title>Nothing here</title><p>Nothing here.</p>'


def read(link, name, **args):
    """One Agent Command read: GET LINK?cmd=NAME&args."""
    parts = urlsplit(link)
    query = urlencode({**dict(parse_qsl(parts.query)), 'cmd': name, **{k: str(v) for k, v in args.items()}})
    with urlopen(Request(urlunsplit(parts._replace(query=query)), headers={'User-Agent': 'morning-meeting-setup'}),
                 timeout=60) as r:
        return json.load(r)


def owner_write(store, key, record):
    """An owner record written the way Setup writes it: X-Owner-Key to the Store's own data URL, no redirects."""
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *a):
            raise OSError('redirect refused')
    req = Request(store['data_url'], data=json.dumps(record).encode(), method='POST',
                  headers={'Content-Type': 'application/json', 'X-Owner-Key': key, 'User-Agent': 'morning-meeting-setup'})
    with build_opener(NoRedirect).open(req, timeout=60) as r:
        if not json.load(r).get('ok'):
            sys.exit('owner write refused')


def publish(link, name, data=None):
    body = {'content': PLACEHOLDER, 'format': 'html', 'name': name, **({'data': data} if data else {})}
    return command(link, 'PUBLISH', body)['page']


def new_store(link):
    store = publish(link, 'store', STORE_DATA_MODE)
    command(link, 'PUBLISH', {'content': EMPTY}, id=store['id'])
    return store, command(link, 'SITE_OWNER_KEY', {'action': 'rotate'}, id=store['id'])['owner_key']


def owner_records(link, store_id):
    """A Store's owner records, oldest first (SITE_DATA reads an unpublished page too)."""
    records, since = [], 0
    while True:
        page = read(link, 'SITE_DATA', id=store_id, since=since, limit=200)
        records += [r['data'] for r in page['records'] if r['by'] == 'owner' and isinstance(r['data'], dict)]
        if not page['more']:
            return records
        since = page['next']


def move_store(link, records, drop_host=None):
    """A fresh Store with these owner records (template and today: the latest; Next Up ops: all, in order)."""
    latest = {k: [r for r in records if r.get('kind') == k][-1:] for k in ('template', 'today')}
    ops = [r for r in records if r.get('kind') == 'nextup']
    if drop_host:
        ops.append({'kind': 'nextup', 'op': 'remove', 'host': drop_host})
    store, key = new_store(link)
    for record in latest['template'] + ops + latest['today']:
        owner_write(store, key, record)
    return store, key


def unpublish_quietly(link, site_id):
    """Take a page down; a page a restore removed (or one already down) is fine."""
    try:
        command(link, 'UNPUBLISH', id=site_id)
    except SystemExit as exc:
        print(f'note: page {site_id} not taken down ({str(exc)[:80]})', file=sys.stderr)


BOARDS = {'safety': 'Safety', 'ofi': 'OFI', 'henkaten': 'Henkaten'}


def board_links(link, names, slides):
    """The link of each board the slides use, by key: the board found by name (a second meeting reuses it) or made,
    and its current link, or a new one when it has none (a restore turns every board link off). A meeting with no
    board slides touches no board. An archived board of that name stops setup: no command restores a project, and
    a new one can't take its name."""
    used = {s.get('board') for s in slides if s.get('type') == 'board'}
    if not used:
        return {}
    found = read(link, 'BOARDS', include_archived='true')
    have = {p['name'].lower(): p['id'] for p in found['projects']}
    archived = {p['name'].lower() for p in found.get('archived', [])}
    out = {}
    for key, name in names.items():
        if key not in used:
            continue
        if name.lower() not in have and name.lower() in archived:
            sys.exit(f'The project "{name}" is archived. Restore it in Projects (or rename it), then run this again.')
        board = have.get(name.lower()) or command(link, 'CREATE_BOARD', {'name': name})['project']['id']
        out[key] = (command(link, 'BOARD_LINK', {'action': 'get'}, project=board)['url']
                    or command(link, 'BOARD_LINK', {'action': 'rotate'}, project=board)['url'])
    return out


def populate(link, kit, store, events, meeting, setup, builders, key, boards):
    """Meeting knows only the Events URL (Preview's copy not even that) and the board links; Builders and Setup get the
    Store URL."""
    deck = fill(kit['meeting.html'].replace('/*RENDER_JS*/', kit['render.js']), BOARDS=script_json(boards))
    command(link, 'PUBLISH', {'content': fill(deck, EVENTS_URL=json.dumps(events['data_url']))}, id=meeting['id'])
    preview_deck = fill(deck, EVENTS_URL='""')
    for host, page in builders.items():
        html = fill(kit['builder.html'].replace('/*NEXTUP_JS*/', kit['nextup.js']),
                    DECK_JSON=script_json(preview_deck), STORE_DATA=json.dumps(store['data_url']),
                    EVENTS_DATA=json.dumps(events['data_url']), FINISH_URL=json.dumps(page['finish_url']),
                    HOST=json.dumps(host).replace('<', '\\u003c'))
        command(link, 'PUBLISH', {'content': html}, id=page['id'])
    links = [{'host': h, 'url': p['address']} for h, p in builders.items()]
    html = fill(kit['setup.html'].replace('/*NEXTUP_JS*/', kit['nextup.js']), STORE_DATA=json.dumps(store['data_url']),
                OWNER_KEY=json.dumps(key), EVENTS_DATA=json.dumps(events['data_url']), BUILDERS_JSON=script_json(links))
    command(link, 'PUBLISH', {'content': html}, id=setup['id'])


def new_builders(link, hosts, meeting):
    builders = {host: publish(link, 'builder', 'collect') for host in hosts}
    for page in builders.values():
        command(link, 'SITE_TEMPLATE', {'template': meeting['id']}, builder=page['id'])
    return builders


def save(state_file, state):
    """Written after every step, so a crash part-way can be resumed by running the same command again."""
    fd = os.open(state_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(state, f, indent=1)


def initial_records(cfg):
    return [{'kind': 'template', 'title': cfg['title'], 'schedule': cfg['schedule'], 'slides': cfg['slides']},
            {'kind': 'nextup', 'op': 'roster', 'hosts': cfg['hosts'], 'from': cfg['from']}]


def main():
    link_file, meeting_file, state_file, *mode = sys.argv[1:]
    link = Path(link_file).read_text().strip()
    cfg = json.loads(Path(meeting_file).read_text())
    kit = {name: (KIT / name).read_text() for name in ('meeting.html', 'builder.html', 'setup.html', 'render.js', 'nextup.js')}

    if mode[:1] == ['--revoke'] and len(mode) == 2:
        s = json.loads(Path(state_file).read_text())
        s.setdefault('retired', [])
        old_builder, old_store = s['builders'].pop(mode[1]), s['store']
        s['retired'] += [{'kind': 'builder', 'id': old_builder['id']}, {'kind': 'store', 'id': old_store['id']}]
        save(state_file, s)
        unpublish_quietly(link, old_builder['id'])
        s['store'], s['owner_key'] = move_store(link, owner_records(link, old_store['id']), drop_host=mode[1])
        save(state_file, s)
        unpublish_quietly(link, old_store['id'])  # after the copy, so every copy of its URL stops answering
    elif mode == ['--repair']:
        # A restore rewrites the pages: Stores and Builders made after the snapshot may be gone, and retired ones
        # come back published. So retire everything this meeting ever had, copy from whichever Store still exists
        # (the newest), and take every old page down.
        s = json.loads(Path(state_file).read_text())
        s.setdefault('retired', [])
        s['retired'] += [{'kind': 'builder', 'id': p['id']} for p in s['builders'].values()]
        if s.get('store'):
            s['retired'].append({'kind': 'store', 'id': s['store']['id']})
        s['builders'], s['store'] = {}, None
        save(state_file, s)
        live = {p['id'] for p in read(link, 'SITES', kind='page')['sites']}
        stores = sorted({r['id'] for r in s['retired'] if r['kind'] == 'store'} & live)
        records = owner_records(link, stores[-1]) if stores else initial_records(cfg)
        s['store'], s['owner_key'] = move_store(link, records)
        save(state_file, s)
        for r in s['retired']:
            if r['id'] in live:
                unpublish_quietly(link, r['id'])
        s['builders'] = new_builders(link, cfg['hosts'], s['meeting'])
        save(state_file, s)
    elif mode == ['--boards']:  # after a board link was turned off or rotated: republish with the current links
        s = json.loads(Path(state_file).read_text())
    elif not mode:
        # Create every page with placeholder content to learn its id and addresses, then populate.
        s = {'events': publish(link, 'events', 'shared'), 'meeting': publish(link, 'meeting'), 'setup': publish(link, 'setup'),
             'retired': []}
        command(link, 'PUBLISH', {'content': EMPTY}, id=s['events']['id'])
        s['builders'] = new_builders(link, cfg['hosts'], s['meeting'])
        s['store'], key = new_store(link)
        s['owner_key'] = key
        save(state_file, s)
        for record in initial_records(cfg):
            owner_write(s['store'], key, record)
    else:
        sys.exit(__doc__)
    s['boards'] = board_links(link, cfg.get('boards', BOARDS), cfg['slides'])
    populate(link, kit, s['store'], s['events'], s['meeting'], s['setup'], s['builders'], s['owner_key'], s['boards'])
    save(state_file, s)
    print(f'Setup page (keep private): {s["setup"]["address"]}')
    for host, page in s['builders'].items():
        print(f'Builder for {host}: {page["address"]}')
    print(f'State with the owner key: {state_file} (mode 600)')


if __name__ == '__main__':
    main()
