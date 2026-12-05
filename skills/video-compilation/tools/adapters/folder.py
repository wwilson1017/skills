"""Source adapter: a folder people drop clips and photos into (local, or kept in step by
Dropbox, Google Drive, Syncthing or rclone). The contract every source adapter meets is in
adapters.md; this is the worked one.

usage:  python3 folder.py pull <dir> [--after <post-id>] [--since <ISO time>] [--name <file>="Full Name"]

Each media file directly inside config.json's source.folder is one post, named
`Full Name - what it shows.ext`. The post id is the file name and its time is the file's
modified time. Files are copied to <dir>/raw/ and listed, oldest first, in <dir>/posts.json.
A file without a full name stops the pull rather than being credited by a nickname or a
guess: rename it, or re-run with --name.
"""

import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import IMAGE_EXT, VIDEO_EXT, config  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["pull"])
    ap.add_argument("dir")
    ap.add_argument("--after", help="cursor: a post id; it and everything older are dropped")
    ap.add_argument("--since", help="ISO time; posts at or before it are dropped")
    ap.add_argument("--name", action="append", default=[], metavar='FILE="Full Name"', help="repeatable")
    a = ap.parse_args()
    folder, base = os.path.expanduser(config()["source"]["folder"]), os.path.abspath(a.dir)
    given = dict(n.split("=", 1) for n in a.name)

    def mtime(f: str) -> float:
        return os.path.getmtime(os.path.join(folder, f))

    files = sorted((f for f in os.listdir(folder) if not f.startswith(".")
                    and os.path.splitext(f)[1].lower() in IMAGE_EXT | VIDEO_EXT), key=lambda f: (mtime(f), f))
    if a.after:
        if a.after not in files:  # silently keeping everything would re-use posts already shown
            sys.exit(f"cursor {a.after!r} is not in {folder}: pass --since <the cursor's time> instead")
        files = files[files.index(a.after) + 1:]
    if a.since:
        since = datetime.fromisoformat(a.since).astimezone().timestamp()
        files = [f for f in files if int(mtime(f)) > since]  # whole seconds, like the saved cursor time

    posts, unknown = [], []
    for f in files:
        stem, ext = os.path.splitext(f)
        name, _, comment = stem.partition(" - ")
        name = given.get(f, name.strip())
        if len(name.split()) < 2:
            unknown.append(f)
            continue
        when = datetime.fromtimestamp(mtime(f)).astimezone()
        first = re.sub(r"[^a-z]+", "", name.split()[0].lower()) or "x"
        dest = os.path.join(base, "raw", f"{when:%m%d_%H%M}_{first}{ext.lower()}")
        while dest in [p["path"] for p in posts]:  # same person, same minute
            dest = dest.replace(ext.lower(), f"b{ext.lower()}")
        posts.append({"id": f, "time": when.isoformat(timespec="seconds"), "name": name,
                      "comment": comment.strip(), "path": dest})
    if unknown:  # never credit a nickname: everyone stays, so get the full name and re-run
        sys.exit("no full name for: " + ", ".join(unknown) + '. Find it and re-run with '
                 '--name "<file>=First Last" for each')

    os.makedirs(os.path.join(base, "raw"), exist_ok=True)
    for p in posts:
        src = os.path.join(folder, p["id"])
        if not (os.path.exists(p["path"]) and os.path.getsize(p["path"]) == os.path.getsize(src)):
            shutil.copyfile(src, p["path"] + ".part")  # a failed copy never looks like a clip
            os.replace(p["path"] + ".part", p["path"])
        print(f"{p['time'][5:16]}  {p['name']:<22} {os.path.getsize(p['path']):>12,}  {p['comment'][:60]}")
    with open(os.path.join(base, "posts.json"), "w") as fh:
        json.dump(posts, fh, indent=1, ensure_ascii=False)
    print(f"{len(posts)} media posts -> {os.path.join(base, 'posts.json')}")


if __name__ == "__main__":
    main()
