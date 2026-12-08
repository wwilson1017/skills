"""Shared bits for the video-compilation tools: the config folder, secrets, and the right ffmpeg."""

import functools
import json
import os
import shutil
import subprocess
import sys

# Everything this skill keeps between runs lives here: config.json, state.json, journal.md,
# secrets.json and the YouTube token (mode 600), and the adapters the setup interview writes.
HOME = os.path.expanduser(os.environ.get("VIDEO_COMPILATION_HOME") or "~/.config/video-compilation")
FONTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".heic", ".webp"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}


def config() -> dict:
    path = os.path.join(HOME, "config.json")
    if not os.path.exists(path):
        sys.exit(f"no {path}: run the setup interview (setup.md) first")
    with open(path) as f:
        return json.load(f)


def secret(name: str) -> str:
    """A secret from the environment, else from secrets.json (mode 600). Callers never print it."""
    if (os.environ.get(name) or "").strip():  # stripped: a pasted key often ends in a newline
        return os.environ[name].strip()
    path = os.path.join(HOME, "secrets.json")
    if os.path.exists(path):
        # Windows reports 0o666 for ordinary files and chmod can't change it, so check POSIX only.
        if os.name != "nt" and os.stat(path).st_mode & 0o077:
            sys.exit(f"{path} is readable by others: chmod 600 it")
        with open(path) as f:
            value = json.load(f).get(name)
        if value and value.strip():
            return value.strip()
    sys.exit(f"no {name}: export it, or put it in {path} (chmod 600)")


def write_private(path: str, text: str) -> None:
    """Write then rename, mode 600: an interrupted write never clobbers the good file."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(path + ".tmp", path)


@functools.lru_cache(None)
def ffmpeg(tool: str = "ffmpeg") -> str:
    """An ffmpeg/ffprobe built with libass and freetype (the `ass` and `drawtext` filters draw
    every subtitle, label and timestamp). Homebrew's stock ffmpeg has neither; its keg-only
    ffmpeg-full has both, so that one wins when it is installed."""
    dirs = [os.environ.get("VIDEO_COMPILATION_FFMPEG_DIR"), "/opt/homebrew/opt/ffmpeg-full/bin",
            "/usr/local/opt/ffmpeg-full/bin", os.path.dirname(shutil.which("ffmpeg") or "")]
    for d in filter(None, dirs):
        exe = shutil.which("ffmpeg", path=d)  # which adds .exe on Windows
        if not exe:
            continue
        filters = subprocess.run([exe, "-hide_banner", "-filters"], capture_output=True, text=True).stdout
        found = shutil.which(tool, path=d)
        if found and " ass " in filters and " drawtext " in filters:
            return found
    sys.exit("no ffmpeg with the ass and drawtext filters (libass, freetype). macOS: brew install "
             "ffmpeg-full. Linux: the distro's ffmpeg usually has both. Windows: winget install Gyan.FFmpeg. Or point "
             "VIDEO_COMPILATION_FFMPEG_DIR at a build that does.")
