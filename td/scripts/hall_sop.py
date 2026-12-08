# Script SOP callbacks: octagonal hall wireframe (floor + ceiling outlines + 8 vertical edges).
#
# Loaded by a Text DAT with File = scripts/hall_sop.py and Sync to File = On (see build_network.py).
# Every primitive is an open polyline so it renders as lines, not filled faces.
# Hall geometry comes from the `scene` Base COMP custom parameters (Hallcx, Hallcz, Hallr, Halla, Ceiling).


def _scene(o):
    p = o.parent()
    while p is not None:
        s = p.op("scene")
        if s is not None:
            return s
        p = p.parent()
    return None


def octagon(scene):
    """8 corner points (x, z) of the hall, counter-clockwise starting at the front-left corner."""
    cx, cz = scene.par.Hallcx.eval(), scene.par.Hallcz.eval()
    r, a = scene.par.Hallr.eval(), scene.par.Halla.eval()
    uv = [(-a, -r), (a, -r), (r, -a), (r, a), (a, r), (-a, r), (-r, a), (-r, -a)]
    return [(cx + u, cz + w) for u, w in uv]


def _polyline(scriptOp, pts):
    poly = scriptOp.appendPoly(len(pts), closed=False, addPoints=True)
    for i, p in enumerate(pts):
        poly[i].point.P = p


def onSetupParameters(scriptOp):
    return


def onCook(scriptOp):
    scriptOp.clear()
    scene = _scene(scriptOp)
    if scene is None:
        return
    h = scene.par.Ceiling.eval()
    ring = octagon(scene)
    ring_closed = ring + ring[:1]
    _polyline(scriptOp, [(x, 0.0, z) for x, z in ring_closed])  # floor outline
    _polyline(scriptOp, [(x, h, z) for x, z in ring_closed])  # ceiling outline
    for x, z in ring:  # vertical edges
        _polyline(scriptOp, [(x, 0.0, z), (x, h, z)])
    return
