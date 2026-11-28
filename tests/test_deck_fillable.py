"""Fill-in deck checks: record escaping, asset extraction on real importer output, containment, crafted markup.

Run: python3 -m unittest discover -s tests -v
"""

from html.parser import HTMLParser
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
import zipfile


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'skills/deck/tools'
spec = importlib.util.spec_from_file_location('fillable', TOOLS / 'fillable.py')
fillable = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fillable)

PNG = bytes.fromhex('89504e470d0a1a0a0000000d4948445200000001000000010806000000'
                    '1f15c4890000000d49444154789c63000100000500010d0a2db40000000049454e44ae426082')
NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')


def xfrm():
    return '<a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm>'


def make_pptx(path, target='../media/image1.png', font='Arial', colour='FF0000'):
    """A one-slide PPTX with a picture and a text run, written with zipfile."""
    slide = (f'<p:sld {NS}><p:cSld><p:spTree>'
             f'<p:pic><p:nvPicPr><p:cNvPr id="2" name="pic" descr="photo"/></p:nvPicPr>'
             f'<p:blipFill><a:blip r:embed="rId2"/></p:blipFill><p:spPr>{xfrm()}</p:spPr></p:pic>'
             f'<p:sp><p:nvSpPr><p:cNvPr id="3" name="t"/></p:nvSpPr><p:spPr>{xfrm()}</p:spPr><p:txBody><a:bodyPr/>'
             f'<a:p><a:r><a:rPr sz="2400"><a:solidFill><a:srgbClr val="{colour}"/></a:solidFill>'
             f'<a:latin typeface="{font}"/></a:rPr><a:t>Hello</a:t></a:r></a:p></p:txBody></p:sp>'
             f'</p:spTree></p:cSld></p:sld>')
    rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="../slideLayouts/slideLayout1.xml"/>'
            f'<Relationship Id="rId2" Target="{target}"/></Relationships>')
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('ppt/presentation.xml', f'<p:presentation {NS}><p:sldSz cx="12192000" cy="6858000"/></p:presentation>')
        z.writestr('ppt/slides/slide1.xml', slide)
        z.writestr('ppt/slides/_rels/slide1.xml.rels', rels)
        z.writestr('ppt/slideLayouts/slideLayout1.xml', f'<p:sldLayout {NS}><p:cSld><p:spTree/></p:cSld></p:sldLayout>')
        z.writestr('ppt/media/image1.png', PNG)


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts, self._cur = [], None

    def handle_starttag(self, tag, attrs):
        if tag == 'script':
            self._cur = [dict(attrs), '']

    def handle_data(self, data):
        if self._cur:
            self._cur[1] += data

    def handle_endtag(self, tag):
        if tag == 'script' and self._cur:
            self.scripts.append(tuple(self._cur))
            self._cur = None


class FillableTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix='.deck-fill-')
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)

    def run_ok(self, *args):
        return subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True)

    def imported(self, **kw):
        """Real pptx2slides output for a generated PPTX, wrapped in the deck template."""
        make_pptx(self.tmp / 'in.pptx', **kw)
        with zipfile.ZipFile(self.tmp / 'in.pptx') as z:
            z.extractall(self.tmp / 'x')
        r = self.run_ok(TOOLS / 'pptx2slides.py', self.tmp / 'x', 1, 1, self.tmp / 'slides.html')
        return r, (self.tmp / 'slides.html').read_text() if r.returncode == 0 else ''

    def deck(self, sections):
        folder = self.tmp / 'deck'
        folder.mkdir(exist_ok=True)
        page = (ROOT / 'skills/deck/template.html').read_text()
        start, end = page.index('<div id="stage">') + len('<div id="stage">'), page.index('</div>\n<nav>')
        (folder / 'index.html').write_text(page[:start] + sections + page[end:])
        return folder / 'index.html'

    def test_record_escape_round_trip(self):
        record = {'date': '2026-11-28', 'title': '</script><script>alert(1)</script><!-- x', 'n': ['<b>&']}
        tpl = self.deck('<section><h1>x</h1></section>')
        (self.tmp / 'r.json').write_text(json.dumps(record))
        fillable.fill(tpl, self.tmp / 'r.json', self.tmp / 'out')
        text = (self.tmp / 'out/index.html').read_text()
        self.assertIn('\\u003c/script>', text)
        p = Scripts(); p.feed(text)
        slot = [s for a, s in p.scripts if a.get('id') == 'record']
        self.assertEqual(len(slot), 1)
        self.assertEqual(json.loads(slot[0]), record)
        self.assertEqual(len(p.scripts), 2)               # the slot and the engine: nothing broke out

    def test_extract_and_publish_rewrite_importer_output(self):
        r, slides = self.imported()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('data:image/png;base64,', slides)
        tpl = self.deck(slides)
        (tpl.parent / 'media').mkdir()
        (tpl.parent / 'media/clip.mp4').write_bytes(b'mp4')
        tpl.write_text(tpl.read_text().replace('</div>\n<nav>', '<section><video src="media/clip.mp4"></video></section></div>\n<nav>'))
        out = self.tmp / 'out'
        fillable.extract(tpl, out)
        page = (out / 'index.html').read_text()
        self.assertNotIn('data:', page)
        self.assertNotIn('media/clip.mp4', page)
        names = sorted(p.name for p in (out / 'assets').iterdir())
        self.assertIn('index.html', names)
        self.assertTrue(any(n.endswith('.png') for n in names) and any(n.endswith('.mp4') for n in names))
        for n in names:
            if n != 'index.html':
                self.assertIn(f'assets/{n}', page)

        fake = types.SimpleNamespace(SyncError=Exception, sync=lambda *a: {'id': 7, 'address': 'https://h.test/a-1/'})
        with patch.dict(sys.modules, sitesync=fake):
            fillable.publish(out, 'a-1')
        live = (out / 'template.html').read_text()
        self.assertNotIn('"assets/', live)
        self.assertIn('src="https://h.test/a-1/', live)
        self.assertEqual(live.count('<script type="application/json" id="record"></script>'), 1)

    def test_importer_refuses_dotdot_and_symlink(self):
        r, _ = self.imported(target='../../../outside.png')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('refused', r.stderr)

        (self.tmp / 'secret.png').write_bytes(PNG)
        make_pptx(self.tmp / 'in.pptx')
        with zipfile.ZipFile(self.tmp / 'in.pptx') as z:
            z.extractall(self.tmp / 'y')
        img = self.tmp / 'y/ppt/media/image1.png'
        img.unlink()
        img.symlink_to(self.tmp / 'secret.png')
        r = self.run_ok(TOOLS / 'pptx2slides.py', self.tmp / 'y', 1, 1, self.tmp / 's.html')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('refused', r.stderr)

    def test_fillable_refuses_dotdot_and_symlink(self):
        (self.tmp / 'secret.png').write_bytes(PNG)
        tpl = self.deck('<section><img src="../secret.png"></section>')
        with self.assertRaises(SystemExit) as e:
            fillable.extract(tpl, self.tmp / 'out')
        self.assertIn('refused', str(e.exception))
        (tpl.parent / 'link.png').symlink_to(self.tmp / 'secret.png')
        tpl = self.deck('<section><img src="link.png"></section>')
        with self.assertRaises(SystemExit) as e:
            fillable.extract(tpl, self.tmp / 'out2')
        self.assertIn('refused', str(e.exception))

    def test_ended_advances_only_data_advance_iframes(self):
        engine = (ROOT / 'skills/deck/template.html').read_text()
        self.assertIn("querySelectorAll('iframe[data-advance]')", engine)
        self.assertNotIn("querySelectorAll('iframe')].find", engine)

    def test_hash_only_touched_on_http(self):
        engine = (ROOT / 'skills/deck/template.html').read_text()
        self.assertEqual(engine.count('location.replace('), 1)
        self.assertIn("if (/^(https?|file):$/.test(location.protocol)) location.replace('#'", engine)

    def test_crafted_font_and_colour_are_dropped(self):
        r, slides = self.imported(font='X&apos;;}&lt;/style&gt;&lt;script&gt;alert(1)&lt;/script&gt;',
                                  colour='000;background:url(//evil)')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('<script', slides)
        self.assertNotIn('evil', slides)
        self.assertNotIn('alert', slides)
        self.assertIn('font-family:sans-serif;', slides)
        r, slides = self.imported(font="O&apos;Brien Sans", colour='00ff00')
        self.assertIn("font-family:'O\\'Brien Sans',sans-serif;", slides)
        self.assertIn('color:#00ff00;', slides)


if __name__ == '__main__':
    unittest.main()
