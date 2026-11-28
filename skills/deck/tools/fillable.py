#!/usr/bin/env python3
"""fillable: turn a deck into a fill-in template, and fill one. Python standard library only.

usage:
  fillable.py extract deck.html out/          data: images and relative files -> out/assets/, deck -> out/index.html
  fillable.py publish out/ <name> [--id N]    upload out/assets/ with sitesync.py -> out/template.html with absolute URLs
  fillable.py fill template.html record.json out/   embed the record -> out/index.html (a static folder, no account)
"""
import argparse
import base64
import hashlib
import html
import json
import mimetypes
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit

# References in markup: src/href/poster/data-src attributes and CSS url(). Script contents are never touched.
REF = re.compile(r'''(\b(?:src|href|poster|data-src)=)(["'])(.*?)\2|(url\()(["']?)(.*?)\5\)''', re.S)
SCRIPT = re.compile(r'(<script\b.*?</script>)', re.S | re.I)
SLOT = re.compile(r'(<script type="application/json" id="record">).*?(</script>)', re.S)
ASSETS_INDEX = '<!doctype html><meta name="robots" content="noindex"><title>Deck assets</title>\n'


def refs(text, rewrite):
    """Apply rewrite(value) -> new value or None to every reference outside <script>; attributes are HTML-decoded."""
    def sub(m):
        if m.group(1):
            new = rewrite(html.unescape(m.group(3)))
            return m.group(0) if new is None else f'{m.group(1)}{m.group(2)}{html.escape(new)}{m.group(2)}'
        new = rewrite(m.group(6))
        return m.group(0) if new is None else f'url({m.group(5)}{new}{m.group(5)})'
    parts = SCRIPT.split(text)
    return ''.join(p if k % 2 else REF.sub(sub, p) for k, p in enumerate(parts))


def inside(path, folder):
    """Resolve symlinks and refuse anything outside folder."""
    real = Path(path).resolve()
    if not real.is_relative_to(Path(folder).resolve()):
        sys.exit(f'refused: {path} is outside {folder}')
    return real


def extract(deck, out):
    """Write out/index.html with every data: image and relative file moved into out/assets/<hash>.<ext>."""
    deck, out = Path(deck), Path(out)
    assets = out / 'assets'
    assets.mkdir(parents=True, exist_ok=True)
    (assets / 'index.html').write_text(ASSETS_INDEX)   # a folder site needs a root index.html

    def store(data, ext):
        name = hashlib.sha256(data).hexdigest()[:16] + ext
        (assets / name).write_bytes(data)
        return 'assets/' + name

    def rewrite(val):
        if val.startswith('data:image/'):
            head, _, body = val.partition(',')
            mime = head[5:].split(';')[0]
            data = base64.b64decode(body) if head.endswith(';base64') else unquote(body).encode()
            return store(data, mimetypes.guess_extension(mime) or '.bin')
        parts = urlsplit(val)
        if parts.scheme or parts.netloc or not parts.path or val.startswith(('/', '#')):
            return None                                  # absolute, fragment or other scheme: leave it
        src = inside(deck.parent / unquote(parts.path), deck.parent)
        if not src.is_file():
            sys.exit(f'missing file: {parts.path}')
        return store(src.read_bytes(), src.suffix.lower())

    (out / 'index.html').write_text(refs(deck.read_text(), rewrite))


def absolute(text, base):
    """Point every assets/ reference at the published assets site."""
    return refs(text, lambda v: base.rstrip('/') + '/' + v[7:] if v.startswith('assets/') else None)


def publish(out, name, site_id=None):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import sitesync
    out = Path(out)
    try:
        site = sitesync.sync(out / 'assets', name, site_id)
    except sitesync.SyncError as exc:
        sys.exit(f'Error: {sitesync.safe(exc)}')
    (out / 'template.html').write_text(absolute((out / 'index.html').read_text(), site['address']))
    print(f'Template: {out / "template.html"}')


def embed(template_text, record):
    """Put the record in the #record slot. Escaping every < keeps </script> and <!-- inside JSON strings inert."""
    text, n = SLOT.subn(lambda m: m.group(1) + json.dumps(record).replace('<', '\\u003c') + m.group(2), template_text, 1)
    if not n:
        sys.exit('no <script type="application/json" id="record"></script> slot in the template')
    return text


def fill(template, record_file, out):
    """A static folder: relative assets come along (contained), then the record goes in the slot."""
    extract(template, out)
    page = Path(out) / 'index.html'
    page.write_text(embed(page.read_text(), json.loads(Path(record_file).read_text())))
    print(f'Filled: {page}')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cmd = ap.add_subparsers(dest='command', required=True)
    e = cmd.add_parser('extract'); e.add_argument('deck'); e.add_argument('out')
    p = cmd.add_parser('publish'); p.add_argument('out'); p.add_argument('name'); p.add_argument('--id', type=int)
    f = cmd.add_parser('fill'); f.add_argument('template'); f.add_argument('record'); f.add_argument('out')
    a = ap.parse_args()
    if a.command == 'extract': extract(a.deck, a.out)
    elif a.command == 'publish': publish(a.out, a.name, a.id)
    else: fill(a.template, a.record, a.out)


if __name__ == '__main__':
    main()
