# Script SOP callbacks: source / TF24 markers and acoustic paths.
#
# Loaded by a Text DAT with File = scripts/markers_sop.py and Sync to File = On.
# The same callbacks drive two Script SOPs; the SOP name selects what is drawn:
#   name contains "paths"  -> direct path (Src -> Mic) and floor reflection path (Src -> Q -> Mic)
#   otherwise              -> source rings (pulse with emission_2k), TF24 rings, measured direction needle
# Values come from the `scene` Base COMP and the `CTRL` CHOP (TD coordinates).

import math


def _root(o):
    p = o.parent()
    while p is not None:
        if p.op("scene") is not None:
            return p
        p = p.parent()
    return None


def _xyz(par_group_owner, name):
    return tuple(getattr(par_group_owner.par, name + c).eval() for c in "xyz")


def _ctrl(root, name, default=0.0):
    ctrl = root.op("CTRL")
    if ctrl is None:
        return default
    ch = ctrl[name]
    return ch.eval() if ch is not None else default


def _polyline(scriptOp, pts):
    poly = scriptOp.appendPoly(len(pts), closed=False, addPoints=True)
    for i, p in enumerate(pts):
        poly[i].point.P = p


def _ring(scriptOp, center, radius, plane, elevation=0.0, segments=48):
    """Circle as an open polyline. plane: 'xz' (horizontal), 'xy', 'yz'."""
    cx, cy, cz = center
    pts = []
    for k in range(segments + 1):
        t = 2.0 * math.pi * k / segments
        if plane == "xz":
            rr = radius * math.cos(elevation)
            pts.append((cx + rr * math.cos(t), cy + radius * math.sin(elevation), cz + rr * math.sin(t)))
        elif plane == "xy":
            pts.append((cx + radius * math.cos(t), cy + radius * math.sin(t), cz))
        else:
            pts.append((cx, cy + radius * math.cos(t), cz + radius * math.sin(t)))
    _polyline(scriptOp, pts)


def floor_reflection_point(src, mic):
    """Specular reflection point on the floor (Y = 0) for the path src -> floor -> mic."""
    sx, sy, sz = src
    mx, my, mz = mic
    if sy + my <= 1e-9:
        return (sx, 0.0, sz)
    t = sy / (sy + my)
    return (sx + (mx - sx) * t, 0.0, sz + (mz - sz) * t)


def onSetupParameters(scriptOp):
    return


def onCook(scriptOp):
    scriptOp.clear()
    root = _root(scriptOp)
    if root is None:
        return
    scene = root.op("scene")
    src = _xyz(scene, "Src")
    mic = _xyz(scene, "Mic")

    if "paths" in scriptOp.name:
        _polyline(scriptOp, [src, mic])
        _polyline(scriptOp, [src, floor_reflection_point(src, mic), mic])
        return

    # source: three orthogonal rings, pulsing with the lead band emission
    rs = 0.25 * (1.0 + 1.5 * _ctrl(root, "emit2k"))
    for plane in ("xz", "xy", "yz"):
        _ring(scriptOp, src, rs, plane)

    # TF24: rings at elevation -45, 0, +45 deg (the 3 x 8 capsule layout) + two meridians
    rm = 0.12
    for el in (-45.0, 0.0, 45.0):
        _ring(scriptOp, mic, rm, "xz", elevation=math.radians(el), segments=32)
    _ring(scriptOp, mic, rm, "xy", segments=32)
    _ring(scriptOp, mic, rm, "yz", segments=32)

    # measured propagation direction (2k), 1.2 m needle
    d = (_ctrl(root, "dir2k_x"), _ctrl(root, "dir2k_y"), _ctrl(root, "dir2k_z", -1.0))
    _polyline(scriptOp, [mic, tuple(m + 1.2 * c for m, c in zip(mic, d, strict=True))])
    return
