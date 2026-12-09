# Mouse navigation for the free camera `cam_manual`
# (Text DAT module, File = scripts/manual_nav.py, Sync to File = On).
#
# A Camera COMP's own node viewer is a separate 3D viewport: dragging in it does not move the
# camera that the Render TOP uses. Instead the Container COMP `manual_view` shows OUT, and while
# its Viewer Active flag is on, drags inside it are turned into cam_manual's translate / rotate:
#   left drag   : tumble around the focus point (yaw / pitch)
#   middle drag : pan (camera and focus move together)
#   right drag  : zoom (dolly toward / away from the focus point; drag up = closer)
# cam_manual keeps plain constant parameters (no Look At, no expressions), so values can also be
# typed in. update() is called once per frame by cook_driver and only acts while Cammode = Manual.

import math

TUMBLE_DEG = (180.0, 90.0)  # degrees per full viewer width / height
PAN_SCALE = 1.0  # focus distances per full viewer width
ZOOM_RATE = 2.0  # dist *= exp(-ZOOM_RATE * dv)
PITCH_LIMIT = 89.0
DIST_RANGE = (0.5, 200.0)


def forward(rx, ry):
    """Unit view direction of a TD camera (looks down -Z, rotate order XYZ)."""
    ax, ay = math.radians(rx), math.radians(ry)
    return (-math.sin(ay) * math.cos(ax), math.sin(ax), -math.cos(ay) * math.cos(ax))


def right(ry):
    ay = math.radians(ry)
    return (math.cos(ay), 0.0, -math.sin(ay))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _add(a, b, k=1.0):
    return tuple(x + k * y for x, y in zip(a, b, strict=True))


def step(pos, rot, dist, du, dv, button):
    """One drag step. pos=(tx,ty,tz), rot=(rx,ry); du/dv = mouse delta in viewer units (0..1).

    Returns the new (pos, rot, dist). The focus point pos + forward * dist stays fixed for
    tumble and zoom, and moves with the camera for pan.
    """
    rx, ry = rot
    focus = _add(pos, forward(rx, ry), dist)
    if button == "left":
        ry = ry - du * TUMBLE_DEG[0]
        rx = max(-PITCH_LIMIT, min(PITCH_LIMIT, rx + dv * TUMBLE_DEG[1]))
    elif button == "middle":
        r = right(ry)
        u = _cross(r, forward(rx, ry))
        shift = _add(tuple(-du * PAN_SCALE * dist * c for c in r), u, -dv * PAN_SCALE * dist)
        focus = _add(focus, shift)
    elif button == "right":
        dist = max(DIST_RANGE[0], min(DIST_RANGE[1], dist * math.exp(-ZOOM_RATE * dv)))
    pos = _add(focus, forward(rx, ry), -dist)
    return pos, (rx, ry), dist


# ---------------------------------------------------------------------------- TouchDesigner side


def _button(panel):
    for name, attr in (("left", "lselect"), ("middle", "mselect"), ("right", "rselect")):
        v = getattr(panel, attr, None)
        if v is not None and float(v) > 0.5:
            return name
    return None


def update(root):
    view, cam = root.op("manual_view"), root.op("cam_manual")
    if view is None or cam is None:
        return
    if str(root.par.Cammode.eval()) != "manual":
        view.store("nav_last", None)
        return
    panel = view.panel
    btn = _button(panel)
    uv = (float(panel.u), float(panel.v))
    last = view.fetch("nav_last", None, search=False)
    view.store("nav_last", (btn, uv) if btn else None)
    if not btn or last is None or last[0] != btn:
        return
    du, dv = uv[0] - last[1][0], uv[1] - last[1][1]
    if du == 0.0 and dv == 0.0:
        return
    p = cam.par
    pos = (p.tx.eval(), p.ty.eval(), p.tz.eval())
    rot = (p.rx.eval(), p.ry.eval())
    dist = view.fetch("nav_dist", 30.0, search=False)
    pos, rot, dist = step(pos, rot, dist, du, dv, btn)
    p.tx, p.ty, p.tz = pos
    p.rx, p.ry = rot
    view.store("nav_dist", dist)
