---
name: plasma-dxf
description: "Turn photos of a part or cardboard template (handwritten dimensions) plus a short project summary into a DXF that loads and cuts on a Tormach plasma table (PathPilot Conversational, DXF tab), flat patterns for bent parts included. Reads every number from the photos, asks one question at a time to close every gap, draws the DXF in a known-good Fusion 360 R14 format, verifies it, saves it locally and to a USB stick (checksummed, ejected), and builds a share page with the drawing and a DXF download button. Use when the user says plasma, plasma cutter, DXF for the cutter, cut this out, draw this part, or sends template photos for a metal part."
---

# Plasma DXF

Shop parts (guards, brackets, plugs, plates) often start as a cardboard mock-up on the machine with dimensions written on it, then a few phone photos. This skill turns those photos into a DXF the plasma table accepts: read every number, ask about what the photos can't answer, draw the flat pattern with `plasma_dxf.py`, prove the file is right, then put it where the user can walk it to the cutter.

It was built for a Tormach 1300PL running PathPilot. Other tables that take R14 DXFs with closed polylines usually work too; the format notes are under "If the cutter won't load it".

The cutter is picky and the failure modes are invisible, so two rules are fixed: **every DXF is written by `write_dxf()`** (it clones the header of a Fusion 360 export that is known to cut), and **every USB copy goes through `deliver`** (checksum + eject — an unejected stick once left the "DXF" as 4 KB of Mac metadata).

`$SKILL` below is this skill's folder. Helper: `$SKILL/plasma_dxf.py` (stdlib Python 3.9+; Pillow optional, for the preview PNG). Worked example: `$SKILL/examples/conveyor_guard.py` — a bent 14 ga stainless guard with notches, a pin slot, bend marks and the fold-back check.

## 1. Ask for photos and a summary

If the invocation didn't already include them, ask for:
- photos — straight-on shots of each face, a shot of the template laid flat, close-ups of holes/pins/slots and of any number that might be hard to read; a tape measure in the shot settles lengths the template doesn't carry;
- a general summary — what the part is, what it mounts to, what it must clear.

Then **stop and wait**. Photos usually land in `~/Downloads` (Pixel shots are `PXL_*.jpg`). If the session runs on a different computer from the one the user works at, look there over SSH; the machine the photos came from is **the user's machine** for step 5.

## 2. Read the photos before asking anything

Work in a job folder in a scratch directory.
- Overview: downscale copies (`sips -Z 1600 in.jpg --out small.jpg` on macOS, or Pillow) and look at every one.
- Read each handwritten number from a full-resolution crop (Pillow `crop`, `rotate` for sideways text). When a digit is ambiguous (1⅛ vs 1½, 3⅛ vs 3⅜), measure it in pixels against a known dimension on the same face — the photo usually settles it. With a tape in the shot, read differences between tape marks, not from the hook.
- Build a dimension table per face/edge and check sums: widths along an edge must add up to the overall width; flange depths + top must add up to the blank length. Every mismatch becomes a question.
- Work out orientation explicitly: which face is which, and where each feature lands in the flat view. In the flat view (outside face up), a feature on the right of the far flange appears on the **left** when you stand outside that flange — check every face against its own photo.

## 3. Ask, one question at a time

First post a short readback: the blank size and, per face, the features with their dimensions as you read them. Then ask questions **one per message** (in Claude Code, AskUserQuestion: one question, 2–4 options, your recommendation first marked "(Recommended)", one line of why). Wait for each answer before the next; let an answer reshape the remaining questions. Don't ask what the photos or earlier answers already settle. Stop when no branch is open.

Cover, in roughly this order, only what is still unknown:
1. **Material and thickness** (sets bend deduction, hole limits). Gauges: 10 ga steel .135, 11 ga .120, 12 ga .105, 14 ga steel .075 / SS .078, 16 ga steel .060 / SS .063, 18 ga steel .048 / SS .050, ⅛ Al .125.
2. **Bends**: are the written dims outside dims (a cardboard mock-up's are)? Press brake? Inside radius (default = t; Al ≈ 1.5t). Bend marks: recommend 0.09" V-notches at both ends of each bend line — never draw bend lines (PathPilot cuts every line in the file).
3. **Every number conflict** from the sum checks — offer the concrete fixes (shrink the notch, trim a tab, grow the blank).
4. **Holes, pins, slots**: fastener/pin size → hole = bolt + 1/16" clearance, pin slot = pin + 1/16", round slot ends. Holes under ~1.5× thickness cut poorly on plasma — suggest drilling. What should bear the load (e.g. the guard rides 1/16" on the pin, not on the frame)?
5. **Positions you estimated** from photos: say so, give the estimate, and ask the user to measure or accept.
6. **Layout** of repeated features on a plate: spacing, margins kept clear for welding or mounting, corner radii.
7. Anything about fit or clearance the summary raises (corners near brackets, edges near belts, sharp edges by hands).
8. File name — default `<part name> v1.dxf`.

## 4. Draw

Write `<part-slug>.py` in the job folder, modelled on `examples/conveyor_guard.py`:
- `sys.path.insert(0, "<$SKILL>")`, then `from plasma_dxf import bend_deduction, check, write_dxf`.
- Inches, origin bottom-left, outside face up, **finished size** (PathPilot applies kerf compensation at the cutter).
- One closed loop per outline/internal cutout, as `(x, y)` or `(x, y, bulge)` vertices; bulge = tan(arc/4) on the vertex that starts the arc, + = CCW, so `±1` is a 180° slot end and `tan(π/8)` a 90° corner. Round holes go in `circles` as `(cx, cy, r)`.
- Bent parts: flat = outside dims − `bend_deduction(t, ri)` per 90° bend; bend lines sit at `outside_flange − BD/2` from the free edge. Add an `assert` that folds the flat pattern back to the measured outside dims.
- Nothing else in the file: no bend lines, dimensions, text, engraving or construction geometry.

## 5. Verify, then deliver

1. Run the part script, which calls `check(dxf, preview_png)`. It must report units inches, the expected size, and no `PROBLEM:` lines. Look at the preview PNG and compare every edge label with the handwritten numbers.
2. **Local copy** on the user's machine: `~/Downloads/plasma/<part-slug>/` gets the DXF, the preview PNG and the part script. Folder slugs have no spaces; for scp, quote the local path and never backslash-escape the remote one (`scp "part v1.dxf" "host:Downloads/plasma/slug/"`).
3. **USB**: list drives on the user's machine — local `python3 $SKILL/plasma_dxf.py usb`, remote `ssh HOST python3 - usb < $SKILL/plasma_dxf.py`. The list is every external drive, so an external SSD the computer depends on shows up too: never deliver to or eject a drive that isn't the user's stick. One stick → deliver to it; several → ask which; none → local only, and say so.
   - local: `python3 $SKILL/plasma_dxf.py deliver "<dxf>" /Volumes/NAME --eject`
   - remote: `ssh HOST "python3 - deliver '<remote dxf path>' '/Volumes/NAME' --eject" < $SKILL/plasma_dxf.py`
   `deliver` copies data only (no `._` files), checksums the copy, and ejects so the stick can be pulled.
4. **Share page**: `python3 $SKILL/plasma_dxf.py page "<dxf>" <job>/page.html --sub "<material · one-line summary>" [--notes <job>/notes.html]`. It draws the part from the DXF itself (so it shows exactly what will cut), labels the overall size and straight edges, and builds the DXF into a ⬇ Download button as a `data:` URI, so the page is one self-contained file. The optional notes fragment is part-specific HTML: a `<div class="card tw"><table>…</table></div>` of features and dimensions, a `<div class="card">` of estimates and fit notes. Check it at 1280 and 390 px wide (serve it with `python3 -m http.server`; some headless browsers render `file://` blank). Publish it on any static host — the `webpage` skill in this repo puts it on Simple Sites (`simplesite.py publish`, and `update <id>` on a re-cut instead of a second page).
5. Report: the page link, where the files are, which values are estimates the user must measure, and how to load it — PathPilot → Conversational → DXF tab → File → pick the DXF, Scale 1.0, the same compensation as for their Fusion files.

## If the cutter won't load it

1. Run `plasma_dxf.py check` on the copy **on the stick** — a corrupted copy shows up as "not a DXF".
2. Ask for the exact message on the PathPilot screen (or "blank preview").
3. Compare against a file that cuts: Fusion 360 exports are R14, layer 0, one closed LWPOLYLINE per outline, CIRCLE for holes, CRLF. Fallback that always works: Fusion 360 → Insert DXF into a sketch → export DXF as usual.

PathPilot's DXF tab is built on dxf2gcode: it re-orients closed shapes itself and cuts open lines as lines. To test an import offline, clone `github.com/cnc-club/dxf2gcode` and run `source/dxfimport/importer.py` with PyQt5 stubbed.
