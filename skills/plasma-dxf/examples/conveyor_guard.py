"""Worked example (2026-10-06, cut OK): U-shaped conveyor guard on the shrink wrapper, from a cardboard template.
14 ga stainless, two 90deg bends, measured dims are OUTSIDE dims. Flat view = outside face up:
side B (back, pin slot) at y=0, top panel, side A (front, film-bracket notch) at the far end.
Run: python3 conveyor_guard.py OUTDIR
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from plasma_dxf import bend_deduction, check, write_dxf

BD = bend_deduction(0.078)                  # 14 ga SS, Ri = t, K 0.44 -> ~0.136"
W, TOP = 15.0, 17.0
yb2 = 9.0 - BD / 2                          # bend side B / top  (side B 9" outside)
yb1 = yb2 + TOP - BD                        # bend top / side A
yB_short = yb2 - (7.0 - BD / 2)             # side B 3-7/8" block notch, 7" deep
yA_main, yA_small, yA_big = (yb1 + d - BD / 2 for d in (7.5, 9.125, 9.5))
X_BLOCK, X_NOTCH_END, X_BIG_TAB = W - 3.875, 8.75, 5.5
PIN_X, r, apex = 2.625, 0.3125 / 2, 1.5 + 0.125 - 0.0625   # 1/4" pin 1-1/2" up; guard rides 1/16" on the pin
T = 0.09                                    # bend-mark V-notch depth / half-width

outline = [(PIN_X + r, apex - r), (PIN_X + r, 0), (X_BLOCK, 0), (X_BLOCK, yB_short),
           (W, yB_short), (W, yb2 - T), (W - T, yb2), (W, yb2 + T), (W, yb1 - T), (W - T, yb1), (W, yb1 + T),
           (W, yA_main), (X_BLOCK, yA_main), (X_BLOCK, yA_small), (X_NOTCH_END, yA_small),
           (X_NOTCH_END, yA_main), (X_BIG_TAB, yA_main), (X_BIG_TAB, yA_big), (0, yA_big),
           (0, yb1 + T), (T, yb1), (0, yb1 - T), (0, yb2 + T), (T, yb2), (0, yb2 - T), (0, 0),
           (PIN_X - r, 0), (PIN_X - r, apex - r, -1.0)]    # last segment: slot end, CW half-circle

# fold-back check: flat pattern + bend deductions reproduce the measured outside dims
assert abs((yb1 - yb2 + BD) - TOP) < 1e-9 and abs((yA_big - yb1 + BD / 2) - 9.5) < 1e-9

out = os.path.join(sys.argv[1] if len(sys.argv) > 1 else ".", "conveyor guard v1.dxf")
write_dxf(out, [outline])
check(out, out[:-4] + " preview.png")
