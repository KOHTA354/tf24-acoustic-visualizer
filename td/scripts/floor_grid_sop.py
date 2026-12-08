# Script SOP callbacks: 1 m floor grid clipped to the octagonal hall.
#
# Loaded by a Text DAT with File = scripts/floor_grid_sop.py and Sync to File = On.
# In hall-local coordinates (u, w) the inside of the octagon is
#   |u| <= R, |w| <= R, |u| + |w| <= R + a


def _scene(o):
    p = o.parent()
    while p is not None:
        s = p.op("scene")
        if s is not None:
            return s
        p = p.parent()
    return None


def onSetupParameters(scriptOp):
    return


def onCook(scriptOp):
    scriptOp.clear()
    scene = _scene(scriptOp)
    if scene is None:
        return
    cx, cz = scene.par.Hallcx.eval(), scene.par.Hallcz.eval()
    r, a = scene.par.Hallr.eval(), scene.par.Halla.eval()
    g = -int(r)
    while g <= int(r):
        half = min(r, r + a - abs(g))
        for p0, p1 in (
            ((cx + g, 0.0, cz - half), (cx + g, 0.0, cz + half)),
            ((cx - half, 0.0, cz + g), (cx + half, 0.0, cz + g)),
        ):
            poly = scriptOp.appendPoly(2, closed=False, addPoints=True)
            poly[0].point.P = p0
            poly[1].point.P = p1
        g += 1
    return
