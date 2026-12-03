#!/usr/bin/env python3
"""Plasma DXF helper for the Tormach 1300PL (PathPilot Conversational -> DXF tab).

Library (import from a per-part script):
    write_dxf(path, loops, circles)   cut geometry -> DXF in the Fusion 360 R14 format the cutter loads
    bend_deduction(t, ri, k, angle)   outside-dimension bend deduction for flat patterns
CLI:
    plasma_dxf.py check PART.dxf [preview.png]    re-read the file, verify closed shapes, render a labelled preview
    plasma_dxf.py usb                             list mounted USB drives (macOS/Linux), one path per line
    plasma_dxf.py deliver PART.dxf DIR [--eject]  copy data only (no Mac metadata), verify checksum, optionally eject
    plasma_dxf.py page PART.dxf OUT.html [--sub LINE] [--notes FRAG.html]
                                                  self-contained share page: SVG drawing + embedded DXF download
Remote machine: ssh HOST python3 - usb < plasma_dxf.py
Python 3.9, stdlib only (Pillow optional, for the preview PNG).
"""
import hashlib
import math
import os
import plistlib
import shutil
import subprocess
import sys
from fractions import Fraction

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fusion_r14_template.dxf")


def bend_deduction(t, ri=None, k=0.44, angle=90.0):
    """Flat length = sum of OUTSIDE dims - BD per bend. Default inside radius = t (air bend)."""
    ri = t if ri is None else ri
    a = math.radians(angle)
    return 2 * math.tan(a / 2) * (ri + t) - a * (ri + k * t)


def _norm(loop):
    return [(float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else 0.0) for p in loop]


def _area(v):
    return sum(x0 * y1 - x1 * y0 for (x0, y0, _), (x1, y1, _) in zip(v, v[1:] + v[:1])) / 2


def _cw(v):
    """Clockwise, like Fusion's exports. Reversing moves each bulge onto its segment's new start vertex."""
    if _area(v) <= 0:
        return v
    n = len(v)
    return [(v[n - 1 - j][0], v[n - 1 - j][1], -v[(n - 2 - j) % n][2]) for j in range(n)]


def write_dxf(path, loops, circles=()):
    """loops: closed outlines in inches, each a list of (x, y) or (x, y, bulge). bulge = tan(arc/4) on the
    vertex that STARTS the arc, + = CCW (a 180deg slot end is +-1). circles: (cx, cy, r).
    Output: layer 0, R14, CRLF, header/tables/objects copied from a Fusion 360 export that cuts."""
    out, h = [], 0x100
    for loop in loops:
        v = _cw(_norm(loop))
        out += ["0", "LWPOLYLINE", "5", "%X" % h, "100", "AcDbEntity", "8", "0", "100", "AcDbPolyline",
                "90", str(len(v)), "70", "1", "43", "0.0"]
        for x, y, b in v:
            out += ["10", repr(x), "20", repr(y)] + (["42", repr(b)] if b else [])
        h += 1
    for cx, cy, r in circles:
        out += ["0", "CIRCLE", "5", "%X" % h, "100", "AcDbEntity", "8", "0", "100", "AcDbCircle",
                "10", repr(float(cx)), "20", repr(float(cy)), "30", "0", "40", repr(float(r)),
                "210", "0", "220", "0", "230", "1"]
        h += 1
    t = open(TEMPLATE).read().splitlines()
    i = t.index("ENTITIES") + 1
    with open(path, "w", newline="") as f:
        f.write("\r\n".join(t[:i] + out + t[i:]))


# --- reading back ---------------------------------------------------------------------------------
def read_dxf(path):
    """Minimal reader for LWPOLYLINE / CIRCLE / LINE / ARC in the ENTITIES section."""
    raw = open(path, "rb").read()
    if not raw.lstrip()[:1] == b"0" or b"SECTION" not in raw[:64]:
        raise SystemExit(f"{path}: not a DXF (first bytes {raw[:16]!r}) - corrupted copy?")
    lines = [s.strip() for s in raw.decode("latin-1").splitlines()]
    pairs = list(zip(lines[0::2], lines[1::2]))
    head = {pairs[k][1]: pairs[k + 1][1] for k in range(len(pairs) - 1) if pairs[k][0] == "9"}
    ents, cur, in_ents = [], None, False
    for code, val in pairs:
        if code == "2" and val == "ENTITIES":
            in_ents = True
        elif code == "0":
            if cur:
                ents.append(cur)
            cur = None
            if val == "ENDSEC":
                in_ents = False
            elif in_ents:
                cur = {"type": val, "pts": [], "g": {}}
        elif cur is not None:
            if cur["type"] == "LWPOLYLINE" and code in ("10", "20", "42"):
                if code == "10":
                    cur["pts"].append([float(val), 0.0, 0.0])
                else:
                    cur["pts"][-1][1 if code == "20" else 2] = float(val)
            else:
                cur["g"][code] = val
    return head, ents


def _arc_pts(x0, y0, x1, y1, b, step=0.05):
    th = 4 * math.atan(b)
    d = math.hypot(x1 - x0, y1 - y0)
    h = d / 2 / math.tan(th / 2)
    cx, cy = (x0 + x1) / 2 - h * (y1 - y0) / d, (y0 + y1) / 2 + h * (x1 - x0) / d
    r, a0 = math.hypot(x0 - cx, y0 - cy), math.atan2(y0 - cy, x0 - cx)
    n = max(4, int(abs(th) * r / step))
    return [(cx + r * math.cos(a0 + th * i / n), cy + r * math.sin(a0 + th * i / n)) for i in range(1, n + 1)]


def shapes(ents):
    """-> list of (points, closed, straight_edges) and a list of problems."""
    out, problems, chain = [], [], []
    for e in ents:
        g = e["g"]
        if e["type"] == "LWPOLYLINE":
            v, closed = e["pts"], int(g.get("70", "0")) & 1
            pts, edges = [tuple(v[0][:2])], []
            for (x0, y0, b), (x1, y1, _) in zip(v, (v[1:] + v[:1]) if closed else v[1:]):
                pts += _arc_pts(x0, y0, x1, y1, b) if b else [(x1, y1)]
                if not b:
                    edges.append(((x0, y0), (x1, y1)))
            out.append((pts, bool(closed), edges))
            if not closed:
                problems.append("open LWPOLYLINE (the torch would cut it as a line)")
        elif e["type"] == "CIRCLE":
            cx, cy, r = float(g["10"]), float(g["20"]), float(g["40"])
            out.append(([(cx + r * math.cos(a / 32 * math.pi), cy + r * math.sin(a / 32 * math.pi)) for a in range(65)], True, []))
        elif e["type"] in ("LINE", "ARC"):
            chain.append(e)
        else:
            problems.append(f"note: ignored {e['type']} (not cut)")
    if chain:  # Fusion sometimes writes loose LINE/ARC: every endpoint must be shared by exactly two
        ends = {}
        for e in chain:
            g = e["g"]
            if e["type"] == "LINE":
                p = [(float(g["10"]), float(g["20"])), (float(g["11"]), float(g["21"]))]
            else:
                cx, cy, r = float(g["10"]), float(g["20"]), float(g["40"])
                p = [(cx + r * math.cos(math.radians(float(g[c]))), cy + r * math.sin(math.radians(float(g[c])))) for c in ("50", "51")]
            out.append((p, False, [tuple(p)] if e["type"] == "LINE" else []))
            for q in p:
                key = (round(q[0], 3), round(q[1], 3))
                ends[key] = ends.get(key, 0) + 1
        loose = [k for k, n in ends.items() if n != 2]
        if loose:
            problems.append(f"{len(loose)} unconnected LINE/ARC endpoints, e.g. {loose[:3]}")
    return out, problems


def frac(x):
    f = Fraction(round(abs(x) * 16), 16)
    w, r = divmod(f, 1)
    return (f"{w}" if w else "") + ("-" if w and r else "") + (f"{r.numerator}/{r.denominator}" if r else "") + '"' if f else '0"'


def check(path, png=None):
    head, ents = read_dxf(path)
    shp, problems = shapes(ents)
    xs = [p[0] for s in shp for p in s[0]]
    ys = [p[1] for s in shp for p in s[0]]
    if not xs:
        raise SystemExit(f"{path}: no cut geometry")
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    units = {"1": "inches", "4": "mm"}.get(head.get("$INSUNITS", "").strip(), "unset")
    kinds = {t: sum(1 for e in ents if e["type"] == t) for t in ("LWPOLYLINE", "CIRCLE", "LINE", "ARC")}
    print(f"{path}: {head.get('$ACADVER', '?')}, units {units}, "
          f"{', '.join(f'{n} {t}' for t, n in kinds.items() if n)}, size {w:.3f} x {h:.3f} ({frac(w)} x {frac(h)}), "
          f"min corner ({min(xs):.3f}, {min(ys):.3f})")
    for p in problems:
        print(p if p.startswith("note:") else "PROBLEM: " + p)
    if png:
        try:
            from PIL import Image, ImageDraw, ImageFont
        except ImportError:
            print("no Pillow - preview skipped")
        else:
            s = min(40.0, 1400 / max(w, h)); m = 120
            W, H = int(w * s + 2 * m), int(h * s + 2 * m)
            im = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(im)
            try:
                f = ImageFont.load_default(size=16)
            except TypeError:
                f = ImageFont.load_default()
            P = lambda x, y: (m + (x - min(xs)) * s, H - m - (y - min(ys)) * s)
            for pts, closed, edges in shp:
                d.line([P(*p) for p in (pts + pts[:1] if closed else pts)], fill="black", width=2)
                for (x0, y0), (x1, y1) in edges:
                    L = math.hypot(x1 - x0, y1 - y0)
                    if L >= 0.75:
                        d.text(P((x0 + x1) / 2, (y0 + y1) / 2), frac(L), fill=(30, 30, 170), font=f, anchor="mm")
            d.text((m, 20), f"{os.path.basename(path)}   {frac(w)} x {frac(h)}   (edge labels = straight-edge lengths)",
                   fill="black", font=f)
            im.save(png)
            print("preview:", png)
    return not [p for p in problems if not p.startswith("note:")]


# --- USB ------------------------------------------------------------------------------------------
def usb_drives():
    if sys.platform == "darwin":
        found = []
        for name in sorted(os.listdir("/Volumes")):
            vol = os.path.join("/Volumes", name)
            if os.path.realpath(vol) == "/":
                continue
            r = subprocess.run(["diskutil", "info", "-plist", vol], capture_output=True)
            info = plistlib.loads(r.stdout) if r.returncode == 0 else {}
            if info.get("BusProtocol") == "USB" or (info.get("Ejectable") and not info.get("Internal", True)
                                                    and info.get("BusProtocol") != "Disk Image"):
                found.append(vol)
        return found
    return [l.split()[1] for l in open("/proc/mounts") if l.split()[1].startswith(("/media/", "/run/media/"))]


def deliver(src, dest, eject=False):
    dst = os.path.join(dest, os.path.basename(src))
    shutil.copyfile(src, dst)                       # data only: no ._ AppleDouble file on FAT/exFAT
    with open(dst, "rb+") as fh:
        os.fsync(fh.fileno())
    junk = os.path.join(dest, "._" + os.path.basename(src))
    if os.path.exists(junk):
        os.remove(junk)
    md5 = lambda p: hashlib.md5(open(p, "rb").read()).hexdigest()
    if md5(src) != md5(dst):
        raise SystemExit(f"checksum mismatch after copy: {dst}")
    print(f"copied {dst} (checksum ok)")
    if eject:
        cmd = ["diskutil", "eject", dest] if sys.platform == "darwin" else ["udisksctl", "unmount", "-p", dest]
        r = subprocess.run(cmd, capture_output=True, text=True)
        print((r.stdout + r.stderr).strip() or f"ejected {dest}")


# --- share page -----------------------------------------------------------------------------------
def page(path, out, sub="", notes_html=""):
    """One self-contained HTML page: the part drawn from the DXF itself (so it shows what will cut), straight
    edges >= 3/4" labelled, overall size, and a download button carrying the DXF as a data: URI (Simple Sites
    serves one HTML document, no attachments). notes_html: optional fragment (table, notes) put under the drawing."""
    import base64, html
    _, ents = read_dxf(path)
    shp, _ = shapes(ents)
    xs = [p[0] for s in shp for p in s[0]]
    ys = [p[1] for s in shp for p in s[0]]
    x0, y0, w, h = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
    P = lambda x, y: "%.3f,%.3f" % (x - x0, h - (y - y0))
    fs = max(w, h) / 55                                    # label size: part is fit to width or 85vh, whichever binds
    d = " ".join("M" + " L".join(P(*q) for q in pts) + (" Z" if closed else "") for pts, closed, _ in shp)
    placed, labels = [], ""
    for _, _, edges in shp:
        for a, b in edges:
            L, mx, my = math.hypot(b[0] - a[0], b[1] - a[1]), (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            if L >= 0.75 and all(math.hypot(mx - px, my - py) > 2.5 * fs for px, py in placed):
                placed.append((mx, my))                    # skip labels that would land on top of another
                labels += '<text x="%s" y="%s">%s</text>' % (*P(mx, my).split(","), html.escape(frac(L)))
    m = 5 * fs
    svg = (f'<svg viewBox="{-m:.3f} {-m:.3f} {w + 2 * m:.3f} {h + 2 * m:.3f}" xmlns="http://www.w3.org/2000/svg">'
           f'<path d="{d}" fill-rule="evenodd" class="metal" stroke-width="{fs / 10:.3f}"/>'
           f'<g class="lbl" font-size="{fs:.3f}">{labels}</g>'
           f'<g class="dim" font-size="{fs * 1.2:.3f}"><text x="{w / 2:.3f}" y="{-3 * fs:.3f}">{html.escape(frac(w))}</text>'
           f'<text x="{-3 * fs:.3f}" y="{h / 2:.3f}" transform="rotate(-90 {-3 * fs:.3f} {h / 2:.3f})">{html.escape(frac(h))}</text></g></svg>')
    name = os.path.basename(path)
    title = html.escape(name[:-4])
    b64 = base64.b64encode(open(path, "rb").read()).decode()
    doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>{title}</title><style>
:root{{--bg:#f6f5f2;--fg:#1c1c1c;--mut:#666;--card:#fff;--metal:#b9bec4;--edge:#333;--acc:#c0392b}}
@media(prefers-color-scheme:dark){{:root{{--bg:#141414;--fg:#eee;--mut:#9a9a9a;--card:#1f1f1f;--metal:#4a5058;--edge:#ccc;--acc:#ff7a6b}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:16px/1.5 -apple-system,system-ui,Segoe UI,sans-serif}}
main{{max-width:1100px;margin:auto;padding:24px 16px}}h1{{margin:0 0 4px;font-size:1.7rem}}.sub{{color:var(--mut);margin:0 0 16px}}
.card{{background:var(--card);border-radius:12px;padding:16px;margin:16px 0;box-shadow:0 1px 3px #0002}}
.dl{{display:inline-block;background:var(--acc);color:#fff;text-decoration:none;font-weight:600;padding:10px 18px;border-radius:8px}}
svg{{width:100%;height:auto;max-height:85vh;display:block}}.metal{{fill:var(--metal);stroke:var(--edge)}}
.lbl text{{fill:#2a4db0;text-anchor:middle;dominant-baseline:middle;paint-order:stroke;stroke:var(--card);stroke-width:.25em;stroke-linejoin:round}}.dim text{{fill:var(--acc);text-anchor:middle}}
@media(prefers-color-scheme:dark){{.lbl text{{fill:#8fb0ff}}}}
table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid #8884}}th{{font-size:.85rem;color:var(--mut)}}
.tw{{overflow-x:auto}}ul{{padding-left:20px}}footer{{color:var(--mut);font-size:.8rem;margin-top:28px}}
@media print{{body{{background:#fff}}.card{{box-shadow:none;border:1px solid #ccc}}.dl{{display:none}}}}
</style></head><body><main>
<h1>{title}</h1><p class="sub">{html.escape(sub) or "Plasma cut on the Tormach 1300PL"} · {html.escape(frac(w))} × {html.escape(frac(h))}</p>
<a class="dl" href="data:application/dxf;base64,{b64}" download="{html.escape(name)}">⬇ Download DXF ({html.escape(name)})</a>
<div class="card">{svg}</div>
{notes_html}
<footer>Drawn from the DXF itself: blue = straight-edge lengths. Load at scale 1.0. Unlisted page: anyone with the link can view it.</footer>
</main></body></html>"""
    open(out, "w").write(doc)
    print("page:", out)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["check"]:
        sys.exit(0 if check(a[1], a[2] if len(a) > 2 else None) else 1)
    elif a[:1] == ["usb"]:
        print("\n".join(usb_drives()))
    elif a[:1] == ["deliver"]:
        deliver(a[1], a[2], "--eject" in a)
    elif a[:1] == ["page"]:
        opt = lambda k: a[a.index(k) + 1] if k in a else ""
        page(a[1], a[2], opt("--sub"), open(opt("--notes")).read() if opt("--notes") else "")
    else:
        print(__doc__)
