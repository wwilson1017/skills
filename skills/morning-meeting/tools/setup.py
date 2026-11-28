#!/usr/bin/env python3
"""Set up a morning meeting on Simple Sites: create the pages, then populate them. Python standard library only.

usage: setup.py <agent-link-file> <meeting.json> <state.json> [--repair | --revoke <host>]

--revoke <host>: unpublish that host's Builder and move the Store (a fresh page with the owner records copied over
and a new key; the old Store is unpublished), so the host's copy of the Store URL stops working. Setup and the other
Builders are republished with the new Store URL.
--repair, after a restore (which turns every grant off): unpublish every old Builder, publish fresh Builders for the
hosts in meeting.json (the roster the owner confirmed in chat, never one read from the restored Setup), move the
Store, and republish Setup and Meeting.

meeting.json: {"title": "...", "schedule": [1,2,3,4,5], "hosts": ["Ana", "Ben"], "from": "YYYY-MM-DD",
               "slides": [{"type": "text"|"picture"|"video", ...}]}   (picture src: an absolute URL on the assets site)
The state file holds the owner key and every Builder link, so it is written mode 600. Keep it private.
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


def move_store(link, old, drop_host=None):
    """A fresh Store with the old one's owner records (template and today: the latest; Next Up ops: all, in order),
    then the old Store unpublished, so every copy of its URL stops answering."""
    records, since = [], 0
    while True:
        page = read(link, 'SITE_DATA', id=old['id'], since=since, limit=200)
        records += [r['data'] for r in page['records'] if r['by'] == 'owner' and isinstance(r['data'], dict)]
        if not page['more']:
            break
        since = page['next']
    latest = {k: [r for r in records if r.get('kind') == k][-1:] for k in ('template', 'today')}
    ops = [r for r in records if r.get('kind') == 'nextup']
    if drop_host:
        ops.append({'kind': 'nextup', 'op': 'remove', 'host': drop_host})
    store, key = new_store(link)
    for record in latest['template'] + ops + latest['today']:
        owner_write(store, key, record)
    command(link, 'UNPUBLISH', id=old['id'])
    return store, key


def populate(link, kit, store, events, meeting, setup, builders, key):
    """Meeting knows only the Events URL (Preview's copy not even that); Builders and Setup get the Store URL."""
    deck = kit['meeting.html'].replace('/*RENDER_JS*/', kit['render.js'])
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


def main():
    link_file, meeting_file, state_file, *mode = sys.argv[1:]
    link = Path(link_file).read_text().strip()
    cfg = json.loads(Path(meeting_file).read_text())
    kit = {name: (KIT / name).read_text() for name in ('meeting.html', 'builder.html', 'setup.html', 'render.js', 'nextup.js')}

    if mode[:1] == ['--revoke']:
        s = json.loads(Path(state_file).read_text())
        host = mode[1]
        command(link, 'UNPUBLISH', id=s['builders'].pop(host)['id'])
        store, key = move_store(link, s['store'], drop_host=host)
        events, meeting, setup, builders = s['events'], s['meeting'], s['setup'], s['builders']
    elif mode == ['--repair']:
        s = json.loads(Path(state_file).read_text())
        events, meeting, setup = s['events'], s['meeting'], s['setup']
        for page in s['builders'].values():
            command(link, 'UNPUBLISH', id=page['id'])
        builders = new_builders(link, cfg['hosts'], meeting)
        store, key = move_store(link, s['store'])
    elif not mode:
        # Create every page with placeholder content to learn its id and addresses, then populate.
        events, meeting, setup = publish(link, 'events', 'shared'), publish(link, 'meeting'), publish(link, 'setup')
        command(link, 'PUBLISH', {'content': EMPTY}, id=events['id'])
        builders = new_builders(link, cfg['hosts'], meeting)
        store, key = new_store(link)
        owner_write(store, key, {'kind': 'template', 'title': cfg['title'], 'schedule': cfg['schedule'], 'slides': cfg['slides']})
        owner_write(store, key, {'kind': 'nextup', 'op': 'roster', 'hosts': cfg['hosts'], 'from': cfg['from']})
    else:
        sys.exit(__doc__)
    populate(link, kit, store, events, meeting, setup, builders, key)

    state = {'store': store, 'events': events, 'meeting': meeting, 'setup': setup, 'builders': builders, 'owner_key': key}
    fd = os.open(state_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(state, f, indent=1)
    print(f'Setup page (keep private): {setup["address"]}')
    for host, page in builders.items():
        print(f'Builder for {host}: {page["address"]}')
    print(f'State with the owner key: {state_file} (mode 600)')


if __name__ == '__main__':
    main()
