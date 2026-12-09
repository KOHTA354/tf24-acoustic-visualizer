# Script SOP callbacks: source / TF24 markers and acoustic paths.
#
# Loaded by a Text DAT with File = scripts/markers_sop.py and Sync to File = On.
# The same callbacks drive several Script SOPs; the SOP name selects what is drawn (minimal, hairline):
#   "paths"   -> direct path (Src -> Mic) and floor reflection path (Src -> Q -> Mic)
#   "src"     -> the source: tiny cross + a thin horizontal ring + a smaller ring facing the TF24 (radiation
#                direction); it pulses with the dry audio / attack through its lines MAT alpha (Sourceglow)
#   "tf24"    -> a tiny point marker at the TF24 (its brightness flashes on the direct-sound arrival: lines MAT)
#   "reticle" -> a hairline from the TF24 toward the strongest measured intensity direction, with a small tick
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


BANDS = ("1k", "2k", "4k")
MARK = 0.06  # half size of the point markers [m]


def _cross(scriptOp, c, h=MARK):
    x, y, z = c
    _polyline(scriptOp, [(x - h, y, z), (x + h, y, z)])
    _polyline(scriptOp, [(x, y - h, z), (x, y + h, z)])
    _polyline(scriptOp, [(x, y, z - h), (x, y, z + h)])


SRC_RING = 0.22  # horizontal ring around the source [m]
SRC_FACE = 0.13  # ring facing the TF24 [m]
SRC_FACE_OFFSET = 0.10  # how far that ring sits in front of the source, toward the TF24 [m]


def _unit(v, fallback=(0.0, 0.0, -1.0)):
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v) if n > 1e-9 else fallback


def facing_ring(center, normal, radius, segments=40):
    """Closed circle (as a point list) of `radius` around `center`, in the plane perpendicular to `normal`."""
    n = _unit(normal)
    up = (0.0, 1.0, 0.0) if abs(n[1]) < 0.95 else (1.0, 0.0, 0.0)
    a = _unit((up[1] * n[2] - up[2] * n[1], up[2] * n[0] - up[0] * n[2], up[0] * n[1] - up[1] * n[0]))
    b = (n[1] * a[2] - n[2] * a[1], n[2] * a[0] - n[0] * a[2], n[0] * a[1] - n[1] * a[0])
    pts = []
    for k in range(segments + 1):
        t = 2.0 * math.pi * k / segments
        c, si = math.cos(t), math.sin(t)
        pts.append(tuple(center[i] + radius * (c * a[i] + si * b[i]) for i in range(3)))
    return pts


def source_marker(src, mic):
    """Polylines of the source marker: horizontal ring + a smaller ring facing the TF24 (radiation direction)."""
    toward = _unit(tuple(m - s for m, s in zip(mic, src, strict=True)))
    face_c = tuple(s + SRC_FACE_OFFSET * d for s, d in zip(src, toward, strict=True))
    return [facing_ring(src, (0.0, 1.0, 0.0), SRC_RING, 48), facing_ring(face_c, toward, SRC_FACE, 32)]


def strongest_band(mags):
    """Band with the largest magnitude_visual (ties -> the lead band 2k)."""
    best = max(mags.values())
    return "2k" if mags.get("2k", -1.0) == best else max(mags, key=mags.get)


def reticle(mic, d, mag):
    """Hairline from the TF24 along unit direction d; length grows with the level. Returns (line, tick)."""
    n = math.sqrt(sum(c * c for c in d)) or 1.0
    d = tuple(c / n for c in d)
    length = 0.8 + 2.4 * max(0.0, min(1.0, mag))
    end = tuple(m + length * c for m, c in zip(mic, d, strict=True))
    # small tick across the end, perpendicular to d and horizontal when possible
    up = (0.0, 1.0, 0.0) if abs(d[1]) < 0.95 else (1.0, 0.0, 0.0)
    side = (d[1] * up[2] - d[2] * up[1], d[2] * up[0] - d[0] * up[2], d[0] * up[1] - d[1] * up[0])
    sn = math.sqrt(sum(c * c for c in side)) or 1.0
    t = 0.08
    tick = [
        tuple(e - t * s / sn for e, s in zip(end, side, strict=True)),
        tuple(e + t * s / sn for e, s in zip(end, side, strict=True)),
    ]
    return [mic, end], tick


def onCook(scriptOp):
    scriptOp.clear()
    root = _root(scriptOp)
    if root is None:
        return
    scene = root.op("scene")
    src = _xyz(scene, "Src")
    mic = _xyz(scene, "Mic")
    name = scriptOp.name

    if "paths" in name:
        _polyline(scriptOp, [src, mic])
        _polyline(scriptOp, [src, floor_reflection_point(src, mic), mic])
    elif "src" in name:
        _cross(scriptOp, src)
        for ring in source_marker(src, mic):
            _polyline(scriptOp, ring)
    elif "tf24" in name:
        _cross(scriptOp, mic)
        _ring(scriptOp, mic, MARK * 1.6, "xz", segments=24)
    elif "reticle" in name:
        mags = {b: _ctrl(root, "mag" + b) for b in BANDS}
        b = strongest_band(mags)
        d = (_ctrl(root, f"dir{b}_x"), _ctrl(root, f"dir{b}_y"), _ctrl(root, f"dir{b}_z", -1.0))
        line, tick = reticle(mic, d, mags[b])
        _polyline(scriptOp, line)
        _polyline(scriptOp, tick)
    return
