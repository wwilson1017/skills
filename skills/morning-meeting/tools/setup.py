#!/usr/bin/env python3
"""Set up a morning meeting on Simple Sites: create the pages, then populate them. Python standard library only.

usage: setup.py <agent-link-file> <meeting.json> <state.json> [--repair]

--repair, after a restore (which turns every grant off): reuse the Store, Events, Meeting and Setup pages in
state.json, unpublish every old Builder, publish fresh Builders for the hosts in meeting.json (the roster the owner
confirmed in chat, never one read from the restored Setup), mint a new owner key and republish Setup and Meeting.

meeting.json: {"title": "...", "schedule": [1,2,3,4,5], "hosts": ["Ana", "Ben"], "from": "YYYY-MM-DD",
               "slides": [{"type": "text"|"picture"|"video", ...}]}   (picture src: an absolute URL on the assets site)
The state file holds the owner key and every Builder link, so it is written mode 600. Keep it private.
"""
import json
import os
from pathlib import Path
import sys
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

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


def main():
    link_file, meeting_file, state_file = sys.argv[1:4]
    repair = sys.argv[4:] == ['--repair']
    link = Path(link_file).read_text().strip()
    cfg = json.loads(Path(meeting_file).read_text())
    kit = {name: (KIT / name).read_text() for name in ('meeting.html', 'builder.html', 'setup.html', 'render.js', 'nextup.js')}
    placeholder = '<!doctype html><meta name="robots" content="noindex"><title>Setting up</title><p>Setting up.</p>'

    # 1. Create every page with placeholder content, to learn its id and addresses.
    def publish(name, data=None):
        body = {'content': placeholder, 'format': 'html', 'name': name}
        if data:
            body['data'] = data
        return command(link, 'PUBLISH', body)['page']
    if repair:
        old = json.loads(Path(state_file).read_text())
        store, events, meeting, setup = old['store'], old['events'], old['meeting'], old['setup']
        for page in old['builders'].values():
            command(link, 'UNPUBLISH', id=page['id'])
    else:
        store, events, meeting, setup = publish('store', 'shared'), publish('events', 'shared'), publish('meeting'), publish('setup')
    builders = {host: publish('builder', 'collect') for host in cfg['hosts']}

    # 2. Grants: the Store's owner key, and each Builder linked to the Meeting template.
    key = command(link, 'SITE_OWNER_KEY', {'action': 'rotate'}, id=store['id'])['owner_key']
    for page in builders.values():
        command(link, 'SITE_TEMPLATE', {'template': meeting['id']}, builder=page['id'])

    # 3. Populate. The Meeting knows only the Events URL; Preview's copy of it not even that.
    deck = kit['meeting.html'].replace('/*RENDER_JS*/', kit['render.js'])
    published_deck = fill(deck, EVENTS_URL=json.dumps(events['data_url']))
    command(link, 'PUBLISH', {'content': published_deck}, id=meeting['id'])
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
    if repair:  # the Store's records came back with the restore
        return save(state_file, store, events, meeting, setup, builders, key)
    empty = '<!doctype html><meta name="robots" content="noindex"><title>Nothing here</title><p>Nothing here.</p>'
    command(link, 'PUBLISH', {'content': empty}, id=events['id'])
    command(link, 'PUBLISH', {'content': empty}, id=store['id'])
    template = {'kind': 'template', 'title': cfg['title'], 'schedule': cfg['schedule'], 'slides': cfg['slides']}
    command(link, 'SITE_DATA_ADD', {'data': template}, id=store['id'])
    command(link, 'SITE_DATA_ADD', {'data': {'kind': 'nextup', 'op': 'roster', 'hosts': cfg['hosts'], 'from': cfg['from']}},
            id=store['id'])
    save(state_file, store, events, meeting, setup, builders, key)


def save(state_file, store, events, meeting, setup, builders, key):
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
