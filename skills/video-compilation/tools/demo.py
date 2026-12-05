"""Prove the engine on this machine with made-up footage: no accounts, keys or real clips.

usage:  python3 demo.py [<out-dir>]      (default: ./video-compilation-demo)

Generates two test-pattern clips (one landscape with a tone, one portrait and silent), a
photo and a music track with ffmpeg, drops them in a source folder, then runs the real
steps: adapters/folder.py pull -> prep.py --no-transcribe -> an EDL -> render.py.
Look at <out-dir>/work/prep/*.sheet.jpg and <out-dir>/work/demo.mp4 afterwards.
"""

import json
import os
import subprocess
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
out = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "video-compilation-demo")
os.environ["VIDEO_COMPILATION_HOME"] = home = os.path.join(out, "config")
sys.path.insert(0, TOOLS)
from common import ffmpeg  # noqa: E402

src, work = os.path.join(out, "source"), os.path.join(out, "work")
for d in (home, src, work):
    os.makedirs(d, exist_ok=True)
with open(os.path.join(home, "config.json"), "w") as f:
    json.dump({"source": {"folder": src}}, f)


def gen(name: str, when: int, *args: str) -> None:
    path = os.path.join(src, name)
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", *args, path], check=True)
    os.utime(path, (when, when))  # the folder adapter orders posts by modified time


AAC, X264 = ["-c:a", "aac"], ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
gen("Avery Stone - The paint cans are sorted by colour.mp4", 1_700_000_000, "-f", "lavfi", "-i",
    "testsrc2=s=1280x720:r=30:d=8", "-f", "lavfi", "-i", "sine=f=440:d=8", *X264, *AAC)
gen("Morgan Reyes - Labels on every bin.mp4", 1_700_000_600, "-f", "lavfi", "-i", "smptebars=s=720x1280:r=30:d=6", *X264)
gen("Priya Nair - Shadow board for the wrenches.jpg", 1_700_001_200, "-f", "lavfi", "-i", "mandelbrot=s=1600x1200", "-frames:v", "1")
music = os.path.join(out, "music.wav")
subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=220:d=12", music], check=True)


def tool(*args: str) -> None:
    subprocess.run([sys.executable, *args], check=True)


tool(os.path.join(TOOLS, "adapters", "folder.py"), "pull", work)
tool(os.path.join(TOOLS, "prep.py"), work, "--no-transcribe")
with open(os.path.join(work, "posts.json")) as f:
    posts = json.load(f)
edl = {
    "title": "Highlights for 3/14/26", "names": [p["name"] for p in posts], "out": "demo.mp4", "music": music,
    "look": {"kicker": "TEAM HIGHLIGHTS", "end_title": "Thanks for watching", "end_kicker": "POST YOURS",
             "before": "AVANT · BEFORE", "after": "APRÈS · AFTER"},
    "clips": [
        {"src": posts[0]["path"], "name": posts[0]["name"], "caption": "The paint cans are sorted by colour",
         "caption2": "Les pots de peinture sont triés par couleur",
         "keep": [[0, 3], [4, 8, 2.0]],  # drop second 3-4, then play the rest twice as fast
         "labels": [[0, 3, "before"], [4, 8, "after"]],
         "subs": [[0.5, 2.8, "Avant, il fallait ouvrir chaque pot."], [4.5, 7.5, "Maintenant, on voit tout de suite."]]},
        {"src": posts[1]["path"], "name": posts[1]["name"], "caption": "Every bin is labelled",
         "caption2": "Chaque bac a son étiquette", "keep": [[0, 5]]},
        {"image": posts[2]["path"], "dur": 4, "name": posts[2]["name"], "caption": "A shadow board for the wrenches",
         "caption2": "Un panneau de silhouettes pour les clés", "labels": [[0, 4, "after"]]},
    ],
}
with open(os.path.join(work, "edl.json"), "w") as f:
    json.dump(edl, f, indent=1, ensure_ascii=False)
tool(os.path.join(TOOLS, "render.py"), os.path.join(work, "edl.json"))
