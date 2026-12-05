"""Render a compilation from an edit decision list (EDL JSON).

usage:  python3 render.py edl.json [--jobs 3] [--allow-long]

EDL (paths are absolute, or relative to the EDL's folder):
  {"title": "Highlights for 3/14/26", "names": [...], "out": "Highlights_3-14-26.mp4",
   "music": "track.mp3" or null,                     plays under photos only
   "max_seconds": 300,                               optional; over it, render refuses
   "look": {"bg": "#1F2933",                         optional; card and name-card colour
            "kicker": "TEAM HIGHLIGHTS",             small line above the title
            "end_title": "Thanks for watching", "end_kicker": "POST YOURS",
            "before": "BEFORE", "after": "AFTER"},   label text, e.g. "AVANT · BEFORE"
   "clips": [
     {"src": "raw/clip.mov", "name": "Full Name", "caption": "...", "caption2": "...",
      "keep": [[start, end, speed?], ...],           source seconds; speed 2.0 = twice as fast
      "subs": [[t0, t1, "text"], ...],               source seconds
      "labels": [[t0, t1, "before" | "after"], ...], source seconds
      "sub_margin_v": 200},                          optional: lift subs above a poster's burned-in captions
     {"image": "raw/photo.jpg", "dur": 5, "name": "...", "caption": "...", "caption2": "...",
      "labels": [[0, 5, "after"]]}]}                 a photo: slow zoom, light music under it
`caption2` is the caption in the second language, drawn in italics under `caption`.
Subs and labels use the SOURCE clip's clock (a photo's own 0..dur). They are mapped onto the
trimmed, sped-up output clock here, so Whisper timestamps can be used as they come.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import shutil
import subprocess
import sys

from common import FONTS, ffmpeg

W, H, FPS = 1920, 1080, 30
TITLE_S, END_S, MAX_S = 4.0, 3.0, 300.0
HEAD, BODY = "Montserrat Thin ExtraBold", "Open Sans SemiBold"
LOOK = {"bg": "#1F2933", "kicker": "", "end_title": "Thanks for watching", "end_kicker": "",
        "before": "BEFORE", "after": "AFTER"}


def styles(bg: str) -> str:
    """The ASS header. `bg` (RRGGBB) is the box behind each name; ASS wants it as BBGGRR."""
    box = f"&H00{bg[4:6]}{bg[2:4]}{bg[0:2]}"
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{BODY},50,&H00FFFFFF,&H00FFFFFF,&H50000000,&H00000000,0,0,0,0,100,100,0,0,3,12,0,2,240,240,40,1
Style: Name,{HEAD},62,&H00FFFFFF,&H00FFFFFF,{box},&H00000000,0,0,0,0,100,100,0.5,0,3,18,0,7,70,70,60,1
Style: Cap,{BODY},42,&H00FFFFFF,&H00FFFFFF,&H38000000,&H00000000,0,0,0,0,100,100,0,0,3,14,0,7,70,70,165,1
Style: Before,{HEAD},64,&H00FFFFFF,&H00FFFFFF,&H002828C6,&H00000000,0,0,0,0,100,100,1,0,3,18,0,9,70,70,60,1
Style: After,{HEAD},64,&H00FFFFFF,&H00FFFFFF,&H00327D2E,&H00000000,0,0,0,0,100,100,1,0,3,18,0,9,70,70,60,1
Style: Title,{HEAD},120,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,1,0,1,0,0,5,100,100,0,1
Style: Kicker,{BODY},46,&H00E1D5CB,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,2,0,1,0,0,5,100,100,0,1
Style: Names,{BODY},40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,5,200,200,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def ts(t: float) -> str:
    t = round(max(t, 0), 2)  # 59.996 would otherwise print as "0:00:60.00"
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def ev(t0: float, t1: float, style: str, text: str, layer: int = 0, margin_v: int = 0) -> str:
    return f"Dialogue: {layer},{ts(t0)},{ts(t1)},{style},,0,0,{margin_v},,{text}\n"


def remap(keep: list, t0: float, t1: float) -> tuple[list[tuple[float, float]], float]:
    """A source span -> its output spans across the keep ranges, plus the total output length."""
    out, off = [], 0.0
    for k in keep:
        s, e, sp = k[0], k[1], (k[2] if len(k) > 2 else 1.0)
        a, b = max(t0, s), min(t1, e)
        if b > a:
            out.append((off + (a - s) / sp, off + (b - s) / sp))
        off += (e - s) / sp
    return out, off


def keep_of(c: dict) -> list:
    return [[0.0, float(c.get("dur", 5))]] if c.get("image") else c["keep"]


def clip_seconds(c: dict) -> float:
    return remap(keep_of(c), 0, 0)[1]


def edl_seconds(edl: dict) -> float:
    """The finished video's length: title card + every clip + end card."""
    return TITLE_S + END_S + sum(clip_seconds(c) for c in edl["clips"])


def name_lines(names: list[str]) -> str:
    """Two balanced lines; a name never breaks in the middle (\\h is a hard space)."""
    names = [n.replace(" ", r"\h") for n in names]
    half = (len(names) + 1) // 2
    rest = "  ·  ".join(names[half:])
    return "  ·  ".join(names[:half]) + (r"\N" + rest if rest else "")


def overlay_events(c: dict, look: dict) -> str:
    """Name card + caption for the first 4.5 s, then labels and subtitles on the output clock."""
    keep, total = keep_of(c), clip_seconds(c)
    name_end = min(4.5, total)
    body = ev(0, name_end, "Name", c["name"])
    cap = c.get("caption", "")
    if c.get("caption2"):
        cap += r"\N{\i1}" + c["caption2"] + r"{\i0}"
    if cap:
        body += ev(0, name_end, "Cap", cap)
    for t0, t1, kind in c.get("labels", []):
        for a, b in remap(keep, t0, t1)[0]:
            body += ev(a, b, kind.capitalize(), look[kind], 1)
    for t0, t1, text in c.get("subs", []):
        for a, b in remap(keep, t0, t1)[0]:
            if b - a > 0.25:
                body += ev(a, b, "Sub", text, 2, c.get("sub_margin_v", 0))
    return body


def run(cmd: list[str], cwd: str) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    if r.returncode:
        raise RuntimeError(f"ffmpeg failed: {' '.join(cmd)[:300]}\n{r.stderr[-2500:]}")


def has_audio(src: str) -> bool:
    r = subprocess.run([ffmpeg("ffprobe"), "-v", "error", "-select_streams", "a", "-show_entries",
                        "stream=index", "-of", "csv=p=0", src], capture_output=True, text=True)
    return bool(r.stdout.strip())


ENCODE = ["-r", str(FPS), "-c:v", "libx264", "-preset", "medium", "-crf", "20",
          "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]


def write_ass(path: str, body: str, look: dict) -> str:
    """The overlay file beside its part. ffmpeg runs in the parts folder and names it (and the
    fonts folder copied there) relatively, so no path ever needs filter escaping."""
    with open(path + ".ass", "w") as f:
        f.write(styles(look["bg"]) + body)
    # out_range=tv: a JPEG photo is full range, and one full-range part in the middle of the
    # stream-copied concat makes players (and a frame sheet of the result) trip over the switch.
    return f"scale=out_range=tv,ass={os.path.basename(path)}.ass:fontsdir=fonts,format=yuv420p"


def card(path: str, body: str, dur: float, look: dict) -> None:
    run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=0x{look['bg']}:s={W}x{H}:r={FPS}:d={dur}",
         "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={dur}",
         "-vf", write_ass(path, body, look), "-shortest", *ENCODE, path], os.path.dirname(path))


def render_clip(path: str, c: dict, music: str | None, index: int, look: dict) -> float:
    """One clip (or photo) with its overlays -> a 1920x1080 30 fps part. Portrait or odd-sized
    footage sits on a blurred, darkened copy of itself."""
    keep, total = keep_of(c), clip_seconds(c)
    finish = "setsar=1," + write_ass(path, overlay_events(c, look), look)
    blur_bg = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=40:6,eq=brightness=-0.18"
    fit_fg = f"scale={W}:{H}:force_original_aspect_ratio=decrease"
    if c.get("image"):
        inputs = ["-framerate", str(FPS), "-loop", "1", "-t", f"{total}", "-i", c["image"]]
        zoom = f"scale=w='trunc({W}*(1+0.06*t/{total})/2)*2':h=-2:eval=frame,crop={W}:{H}"
        fc = ["[0:v]split[b][f]", f"[b]{blur_bg}[bg]", f"[f]{fit_fg}[fg]",
              f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{zoom},{finish}[vo]"]
        if music and os.path.exists(music):
            inputs += ["-stream_loop", "-1", "-i", music]
            start = (index * 11) % 40  # a different stretch of the track for each photo
            fc.append(f"[1:a]atrim=start={start}:duration={total},asetpts=PTS-STARTPTS,"
                      f"aformat=sample_rates=48000:channel_layouts=stereo,afade=t=in:d=0.6,"
                      f"afade=t=out:st={max(total - 0.8, 0)}:d=0.8,loudnorm=I=-26:TP=-3:LRA=11,aresample=48000[ao]")
        else:
            fc.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={total}[ao]")
    else:
        inputs = ["-i", c["src"]]
        audio = has_audio(c["src"])
        fc, pairs = [], ""
        for i, k in enumerate(keep):
            s, e, sp = k[0], k[1], (k[2] if len(k) > 2 else 1.0)
            fc.append(f"[0:v]trim=start={s}:end={e},setpts=(PTS-STARTPTS)/{sp},fps={FPS}[v{i}]")
            if audio:
                fc.append(f"[0:a]atrim=start={s}:end={e},asetpts=PTS-STARTPTS,atempo={sp},"
                          f"aformat=sample_rates=48000:channel_layouts=stereo[a{i}]")
            else:
                fc.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={(e - s) / sp}[a{i}]")
            pairs += f"[v{i}][a{i}]"
        fc += [f"{pairs}concat=n={len(keep)}:v=1:a=1[vc][ac]", "[vc]split[b][f]", f"[b]{blur_bg}[bg]",
               f"[f]{fit_fg}[fg]", f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{finish}[vo]",
               "[ac]loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[ao]"]
    tmp = path + ".tmp.mp4"  # a failed encode never leaves a part that looks finished
    run([ffmpeg(), "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(fc),
         "-map", "[vo]", "-map", "[ao]", *ENCODE, tmp], os.path.dirname(path))
    os.replace(tmp, path)
    return total


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("edl")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--allow-long", action="store_true", help="render even if over max_seconds")
    args = ap.parse_args()
    with open(args.edl) as f:
        edl = json.load(f)
    here = os.path.dirname(os.path.abspath(args.edl))
    for c in [edl, *edl["clips"]]:  # every path absolute: ffmpeg runs from the parts folder
        for k in ("out", "music", "src", "image"):
            if c.get(k):
                c[k] = os.path.join(here, os.path.expanduser(c[k]))
    look = {**LOOK, **(edl.get("look") or {})}
    look["bg"] = look["bg"].replace("0x", "").lstrip("#")
    planned, limit = edl_seconds(edl), float(edl.get("max_seconds") or MAX_S)
    print(f"PLAN {len(edl['clips'])} clips, {planned:.1f} s", flush=True)
    if planned > limit and not args.allow_long:
        sys.exit(f"over {limit:.0f} s: trim the keep ranges first")
    work = os.path.splitext(edl["out"])[0] + "_parts"
    shutil.copytree(FONTS, os.path.join(work, "fonts"), dirs_exist_ok=True)
    stamp = os.path.getmtime(args.edl)
    parts = [(os.path.join(work, f"{i:02d}.mp4"), c, i) for i, c in enumerate(edl["clips"], 1)]
    todo = [p for p in parts if not (os.path.exists(p[0]) and os.path.getmtime(p[0]) > stamp)]

    def one(item: tuple[str, dict, int]) -> tuple[str, str, float]:
        path, c, i = item
        try:
            return path, c["name"], render_clip(path, c, edl.get("music"), i, look)
        except RuntimeError as e:  # an encode can die under load and pass on a rerun
            print(f"retrying {os.path.basename(path)}: {str(e)[:200]}", flush=True)
            return path, c["name"], render_clip(path, c, edl.get("music"), i, look)

    with cf.ThreadPoolExecutor(max(1, args.jobs)) as ex:
        for path, name, secs in ex.map(one, todo):
            print(f"{os.path.basename(path)} {name} {secs:.1f}s", flush=True)

    title = os.path.join(work, "00_title.mp4")
    card(title, ev(0, TITLE_S, "Kicker", r"{\pos(960,330)}" + look["kicker"])
         + ev(0, TITLE_S, "Title", r"{\pos(960,470)}" + edl["title"])
         + ev(0, TITLE_S, "Names", r"{\pos(960,700)}" + name_lines(edl.get("names") or [])), TITLE_S, look)
    end = os.path.join(work, "99_end.mp4")
    card(end, ev(0, END_S, "Title", r"{\pos(960,480)}" + look["end_title"])
         + ev(0, END_S, "Kicker", r"{\pos(960,640)}" + look["end_kicker"]), END_S, look)
    lst = os.path.join(work, "list.txt")
    with open(lst, "w") as f:
        f.write("".join(f"file '{p}'\n" for p in [title, *[p[0] for p in parts], end]))
    run([ffmpeg(), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst,
         "-c", "copy", "-movflags", "+faststart", edl["out"]], work)
    got = subprocess.run([ffmpeg("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", edl["out"]], capture_output=True, text=True).stdout.strip()
    print("OUT", edl["out"], got, "s")


if __name__ == "__main__":
    main()
