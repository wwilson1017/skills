"""Get every pulled clip ready to edit: probe it, transcribe it, and make a frame sheet.

usage:  python3 prep.py <dir> [--no-transcribe]

For each file in <dir>/raw it writes <dir>/prep/<stem>.sheet.jpg (24 frames with timestamps,
to LOOK at), <stem>.whisper.json (Whisper verbose_json: language, segments, word timings) and
prints a summary: duration, size (after rotation), and the transcript as `word@seconds`, which
is what the edit's keep ranges and subtitle times are written from. Photos get a sheet only.
Transcripts need OPENAI_API_KEY (environment, or secrets.json in the config folder).
"""

import concurrent.futures as cf
import json
import os
import subprocess
import sys
import urllib.request
import uuid

from common import FONTS, IMAGE_EXT, ffmpeg, secret


def probe(path: str) -> dict:
    out = subprocess.run([ffmpeg("ffprobe"), "-v", "error", "-print_format", "json", "-show_format",
                          "-show_streams", path], capture_output=True, text=True, check=True).stdout
    j = json.loads(out)
    v = next((s for s in j["streams"] if s.get("codec_type") == "video"), {})
    rot = 0
    for sd in v.get("side_data_list") or []:
        rot = int(sd.get("rotation", rot) or 0)
    w, h = v.get("width", 0), v.get("height", 0)
    if abs(rot) == 90:
        w, h = h, w
    return {"duration": float(j["format"].get("duration") or 0), "width": w, "height": h,
            "audio": any(s.get("codec_type") == "audio" for s in j["streams"])}


def sheet(path: str, out: str, duration: float) -> None:
    step = max(1.0, duration / 24) if duration else 1.0
    # The font is named relative to cwd=FONTS, so no install path ever needs filter escaping.
    vf = (f"fps=1/{step},scale=480:-2,drawtext=fontfile=open-sans-latin-600-normal.ttf:"
          "text='%{pts\\:hms}':x=8:y=8:fontsize=28:fontcolor=yellow:box=1:boxcolor=black@0.6,tile=6x4")
    if not duration:  # a photo
        vf = "scale=1600:-2"
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", path, "-map", "0:v:0", "-vf", vf,
                    "-frames:v", "1", out], check=True, cwd=FONTS)


def transcribe(path: str, mp3: str, key: str) -> dict:
    # simplification: the OpenAI Whisper API only. A local Whisper works too once its JSON is
    # mapped to {"language", "words": [{"word", "start", "end"}]}, which is all the edit reads.
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-i", path, "-map", "0:a:0", "-ac", "1",
                    "-ar", "16000", "-b:a", "48k", mp3], check=True)
    b = uuid.uuid4().hex
    fields = [("model", "whisper-1"), ("response_format", "verbose_json"),
              ("timestamp_granularities[]", "word"), ("timestamp_granularities[]", "segment")]
    body = "".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in fields).encode()
    with open(mp3, "rb") as fh:
        body += (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="audio.mp3"\r\n'
                 "Content-Type: audio/mpeg\r\n\r\n").encode() + fh.read() + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request("https://api.openai.com/v1/audio/transcriptions", body, {
        "Authorization": f"Bearer {key}", "Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--no-transcribe"]
    if len(args) != 1:
        sys.exit(__doc__)
    base = os.path.abspath(args[0])
    raw, prep = os.path.join(base, "raw"), os.path.join(base, "prep")
    os.makedirs(prep, exist_ok=True)
    key = None if "--no-transcribe" in sys.argv else secret("OPENAI_API_KEY")
    files = sorted(f for f in os.listdir(raw) if not f.endswith(".part") and not f.startswith("."))

    def one(name: str) -> str:
        path, stem = os.path.join(raw, name), os.path.splitext(name)[0]
        is_photo = os.path.splitext(name)[1].lower() in IMAGE_EXT
        info = {"duration": 0.0, "width": 0, "height": 0, "audio": False} if is_photo else probe(path)
        sheet(path, os.path.join(prep, f"{stem}.sheet.jpg"), info["duration"])
        lines = [f"== {name}  {info['duration']:.1f}s  {info['width']}x{info['height']}"
                 f"{'  PORTRAIT' if info['height'] > info['width'] else ''}{'  PHOTO' if is_photo else ''}"]
        if info["audio"] and key:
            wj = os.path.join(prep, f"{stem}.whisper.json")
            if not os.path.exists(wj):  # transcribe first, then write atomically: a failure leaves no cache
                result = transcribe(path, os.path.join(prep, f"{stem}.mp3"), key)
                with open(wj + ".tmp", "w") as fh:
                    json.dump(result, fh, indent=1)
                os.replace(wj + ".tmp", wj)
            with open(wj) as fh:
                w = json.load(fh)
            lines.append(f"   language: {w.get('language')}")
            lines.append("   " + " ".join(f"{x['word']}@{x['start']:.1f}" for x in w.get("words", [])))
        elif info["audio"]:
            lines.append("   (not transcribed: --no-transcribe)")
        elif not is_photo:
            lines.append("   (no audio track)")
        return "\n".join(lines)

    with cf.ThreadPoolExecutor(4) as ex:
        for block in ex.map(one, files):
            print(block, flush=True)
    print(f"sheets and transcripts in {prep}")


if __name__ == "__main__":
    main()
