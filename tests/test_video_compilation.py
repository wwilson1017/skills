"""Local checks for video-compilation; never contacts YouTube, OpenAI or a real webhook.

The YouTube tests need google-api-python-client and google-auth-oauthlib, and the render test
needs an ffmpeg with libass; each is skipped without them.

Run: python3 -m unittest discover -s tests -v
"""

import contextlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

TOOLS = Path(__file__).resolve().parents[1] / 'skills/video-compilation/tools'
HAS_GOOGLE = all(importlib.util.find_spec(m) for m in ('googleapiclient', 'google_auth_oauthlib'))


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, TOOLS / rel)
    mod = importlib.util.module_from_spec(spec)
    with patch.object(sys, 'path', [str(TOOLS), *sys.path]):
        spec.loader.exec_module(mod)
    return mod


common = load('common', 'common.py')
with patch.dict(sys.modules, {'common': common}):
    render = load('vc_render', 'render.py')
    yt = load('vc_yt_api', 'adapters/yt_api.py') if HAS_GOOGLE else None


class Tmp(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def config(self, cfg):
        (self.dir / 'config.json').write_text(json.dumps(cfg))

    def tool(self, rel, *args, **env):
        return subprocess.run([sys.executable, str(TOOLS / rel), *map(str, args)], capture_output=True, text=True,
                              env={**os.environ, 'VIDEO_COMPILATION_HOME': str(self.dir), **env})


class Timing(unittest.TestCase):
    def test_source_times_map_through_cuts_and_speed(self):
        keep = [[0, 3], [4, 8, 2.0]]
        self.assertEqual(render.remap(keep, 2, 6), ([(2.0, 3.0), (3.0, 4.0)], 5.0))
        self.assertEqual(render.remap(keep, 3, 4)[0], [])  # inside the cut
        self.assertEqual(render.edl_seconds({'clips': [{'keep': keep}, {'image': 'x.jpg', 'dur': 4}]}), 16.0)

    def test_ass_time_never_shows_sixty_seconds(self):
        self.assertEqual(render.ts(59.996), '0:01:00.00')


class Folder(Tmp):
    def setUp(self):
        super().setUp()
        self.src = self.dir / 'src'
        self.src.mkdir()
        self.config({'source': {'folder': str(self.src)}})
        for i, n in enumerate(['Avery Stone - Hook.mp4', 'Morgan Reyes - Bins.mp4', 'notes.txt']):
            (self.src / n).write_bytes(b'x')
            os.utime(self.src / n, (1_700_000_000 + i * 60,) * 2)

    def pull(self, *args):
        return self.tool('adapters/folder.py', 'pull', self.dir / 'w', *args)

    def test_oldest_first_and_cursor(self):
        self.assertEqual(self.pull().returncode, 0)
        posts = json.loads((self.dir / 'w/posts.json').read_text())
        self.assertEqual([(p['name'], p['comment']) for p in posts], [('Avery Stone', 'Hook'), ('Morgan Reyes', 'Bins')])
        self.assertTrue(all(os.path.exists(p['path']) for p in posts))
        self.pull('--after', posts[0]['id'])
        self.assertEqual([p['name'] for p in json.loads((self.dir / 'w/posts.json').read_text())], ['Morgan Reyes'])

    def test_since_the_cursor_time_does_not_bring_it_back(self):
        os.utime(self.src / 'Avery Stone - Hook.mp4', (1_700_000_000.7,) * 2)
        self.pull()
        first = json.loads((self.dir / 'w/posts.json').read_text())[0]
        self.pull('--since', first['time'])
        self.assertEqual([p['name'] for p in json.loads((self.dir / 'w/posts.json').read_text())], ['Morgan Reyes'])

    def test_lost_cursor_and_missing_name_stop(self):
        self.assertIn('--since', self.pull('--after', 'gone.mp4').stderr)
        (self.src / 'IMG_1.mp4').write_bytes(b'x')
        r = self.pull()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('IMG_1.mp4', r.stderr)
        self.assertEqual(self.pull('--name', 'IMG_1.mp4=Priya Nair').returncode, 0)


class Webhook(Tmp):
    def test_posts_once_and_hides_the_url(self):
        got, status = [], [200]

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                got.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                self.send_response(status[0])
                self.end_headers()

            def log_message(self, *a):
                pass

        srv = HTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.config({'share': {'field': 'content'}})
        hook = f'http://127.0.0.1:{srv.server_port}/SECRETPATH'

        def post(url, *a):
            return self.tool('adapters/webhook.py', 'post', url, f'Watch {url}', *a, SHARE_WEBHOOK_URL=hook)

        self.assertIn('DRY RUN', post('https://v.example/1').stdout)
        self.assertEqual(got, [])
        self.assertIn('POSTED', post('https://v.example/1', '--send').stdout)
        self.assertIn('ALREADY_POSTED', post('https://v.example/1', '--send').stdout)
        self.assertEqual(got, [{'content': 'Watch https://v.example/1'}])
        status[0] = 500
        r = post('https://v.example/2', '--send')
        self.assertEqual(r.returncode, 1)
        self.assertNotIn('SECRETPATH', r.stdout + r.stderr)
        status[0] = 200  # a failed post was not logged, so the retry goes out
        self.assertEqual(post('https://v.example/2', '--send').stdout.strip(), 'POSTED')


@unittest.skipUnless(HAS_GOOGLE, 'google-api-python-client and google-auth-oauthlib not installed')
class YouTube(Tmp):
    CH = 'UC' + 'x' * 5

    def setUp(self):
        super().setUp()
        self.api = MagicMock()
        self.api.channels().list().execute.return_value = {'items': [{'id': self.CH, 'snippet': {'title': 'Test'}}]}
        self.reply('unlisted')
        self.uploads = self.dir / 'uploads.json'
        cfg = {'publish': {'channel_id': self.CH, 'playlist_id': 'PLx'}}
        for p in (patch.object(yt, 'config', lambda: cfg), patch.object(yt, 'service', lambda: self.api),
                  patch.object(yt, 'MediaFileUpload'), patch.object(yt, 'UPLOADS', str(self.uploads))):
            p.start()
            self.addCleanup(p.stop)

    def reply(self, privacy):
        self.api.videos().insert().next_chunk.return_value = (None, {'id': 'vid1', 'status': {'privacyStatus': privacy}})

    def run_cli(self, *args):
        out = io.StringIO()
        with patch.object(sys, 'argv', ['yt_api.py', *args]), contextlib.redirect_stdout(out):
            return yt.main(), out.getvalue()

    def test_upload_then_delete_only_its_own(self):
        code, out = self.run_cli('upload', 'x.mp4', '--title', 'T')
        self.assertEqual(code, 0)
        self.assertIn('IN_PLAYLIST true', out)
        self.assertEqual(self.uploads.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.run_cli('delete', 'someone-elses')[0], 4)
        self.api.videos().delete.assert_not_called()
        self.assertEqual(self.run_cli('delete', 'vid1')[0], 0)
        self.assertEqual(json.loads(self.uploads.read_text()), [])

    def test_forced_private_is_deleted(self):
        self.reply('private')
        self.assertEqual(self.run_cli('upload', 'x.mp4', '--title', 'T')[0], 6)
        self.api.videos().delete.assert_called_once_with(id='vid1')
        self.assertFalse(self.uploads.exists())

    def test_wrong_channel_never_uploads(self):
        self.api.channels().list().execute.return_value['items'][0]['id'] = 'UCother'
        self.api.videos().insert.reset_mock()
        self.assertEqual(self.run_cli('upload', 'x.mp4', '--title', 'T')[0], 3)
        self.api.videos().insert.assert_not_called()

    def test_playlist_failure_keeps_the_video(self):
        self.api.playlistItems().insert().execute.side_effect = OSError('down')
        code, out = self.run_cli('upload', 'x.mp4', '--title', 'T')
        self.assertEqual(code, 5)
        self.assertIn('URL ', out)

    def test_revoked_token_is_exit_3(self):
        self.api.channels().list().execute.side_effect = yt.RefreshError('revoked')
        self.assertEqual(self.run_cli('check')[0], 3)


class Secrets(Tmp):
    def test_open_mode_is_refused_on_posix_only(self):
        (self.dir / 'secrets.json').write_text(json.dumps({'K': 'v'}))
        os.chmod(self.dir / 'secrets.json', 0o644)
        with patch.object(common, 'HOME', str(self.dir)), patch.dict(os.environ, {'K': ''}):
            with patch.object(common.os, 'name', 'nt'):
                self.assertEqual(common.secret('K'), 'v')  # Windows can't chmod 600
            if os.name != 'nt':
                self.assertRaises(SystemExit, common.secret, 'K')


class Demo(Tmp):
    def test_renders_made_up_clips(self):
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                probe = common.ffmpeg('ffprobe')
        except SystemExit:
            self.skipTest('no ffmpeg with libass and freetype')
        r = self.tool('demo.py', self.dir / 'demo')
        self.assertEqual(r.returncode, 0, r.stderr)
        secs = subprocess.run([probe, '-v', 'error', '-show_entries', 'stream=duration', '-of', 'csv=p=0',
                               str(self.dir / 'demo/work/demo.mp4')], capture_output=True, text=True).stdout.split()
        self.assertEqual(len(secs), 2)
        for s in secs:  # 4 title + 5 + 5 + 4 + 3 end
            self.assertAlmostEqual(float(s), 21, delta=0.4)


if __name__ == '__main__':
    unittest.main()
