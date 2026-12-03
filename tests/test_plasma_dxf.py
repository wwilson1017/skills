"""plasma-dxf: the worked example draws a clean DXF, and the share page carries that exact file.

Run: python3 -m unittest discover -s tests -v
"""
import base64
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SK = Path(__file__).resolve().parent.parent / "skills" / "plasma-dxf"
sys.path.insert(0, str(SK))
import plasma_dxf  # noqa: E402


class PlasmaDxf(unittest.TestCase):
    def test_example_and_page(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run([sys.executable, str(SK / "examples" / "conveyor_guard.py"), d], check=True, capture_output=True)
            dxf = Path(d) / "conveyor guard v1.dxf"
            self.assertTrue(plasma_dxf.check(str(dxf)))
            raw = dxf.read_bytes()
            self.assertIn(b"\r\n", raw)                      # CRLF, like the Fusion export
            self.assertIn(b"AC1014", raw)                    # R14
            page = Path(d) / "page.html"
            plasma_dxf.page(str(dxf), str(page), notes_html="<p id=n>notes</p>")
            html = page.read_text()
            embedded = re.search(r'href="data:application/dxf;base64,([^"]+)" download="conveyor guard v1.dxf"', html)
            self.assertEqual(base64.b64decode(embedded.group(1)), raw)
            self.assertIn("<p id=n>notes</p>", html)
            self.assertIn("35-1/4", html)                    # overall height label


if __name__ == "__main__":
    unittest.main()
