# Interior view: poses inside the octagonal hall and the exterior <-> interior switch
# (Text DAT module, File = scripts/view_cam.py, Sync to File = On).
#
# Viewmode = exterior : weight 0, the render keeps using the Cammode cameras (nothing here touches them)
#            interior : weight 1, cam_interior stands inside the hall (Interiorpose)
#            auto     : weight 0 -> 1 -> 0 along the track; cam_interior flies from the live exterior camera into the
#                       hall and back out, so there is no cut
# update() runs once per frame (cook_driver) and writes cam_interior and the VIEW channel (`view_state`, 0..1) that
# the render camera switch, the near fade and the interior fog use. The pose functions are pure (tests).

import math

HALL_MARGIN = 0.6  # the eye never gets closer than this to a wall / the floor / the ceiling [m]
MAX_FOV = 120.0


def _smooth(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3.0 - 2.0 * x)


def _mix(a, b, k):
    return tuple(x + (y - x) * k for x, y in zip(a, b, strict=True))


def wall_gap(p, hall):
    """Distance [m] from p to the nearest wall / floor / ceiling (> 0 inside). hall = (cx, cz, r, a, ceiling)."""
    cx, cz, r, a, ceil = hall
    u, w = abs(p[0] - cx), abs(p[2] - cz)
    return min(r - u, r - w, (r + a - u - w) / math.sqrt(2.0), p[1], ceil - p[1])


def keep_inside(p, hall, margin=HALL_MARGIN):
    """p, pulled toward the vertical axis of the hall until it is at least `margin` from every surface."""
    cx, cz, r, a, ceil = hall
    y = min(ceil - margin, max(margin, p[1]))
    u, w = p[0] - cx, p[2] - cz
    need = max(abs(u) / (r - margin), abs(w) / (r - margin), (abs(u) + abs(w)) / (r + a - margin * math.sqrt(2.0)))
    k = 1.0 / need if need > 1.0 else 1.0
    return (cx + u * k, y, cz + w * k)


def interior_pose(pose, t, mic, src, hall, drift=1.0):
    """(eye, target) inside the hall at t [s].

    Offsets are given in the source -> TF24 frame: `back` = away from the source behind the TF24, `side` = to the
    right of someone at the TF24 facing the source."""
    dx, dz = mic[0] - src[0], mic[2] - src[2]
    n = math.hypot(dx, dz) or 1.0
    bx, bz = dx / n, dz / n  # back
    sx, sz = bz, -bx  # side

    def at(back, side, y):
        return (mic[0] + back * bx + side * sx, y, mic[2] + back * bz + side * sz)

    def s(period, phase=0.0):
        return drift * math.sin(2.0 * math.pi * t / period + phase)

    if pose == "corner":  # low, near a diagonal wall: source and TF24 both in view, the fan crosses the frame
        eye = at(4.6 + 0.12 * s(23.0), 8.2 + 0.12 * s(19.0, 1.0), 1.4 + 0.10 * s(17.0, 2.0))
        target = at(-3.8, 0.0, 2.2)
    elif pose == "drift":  # floats across the rear half of the hall while the gaze pans between the walls
        eye = at(5.6 + 1.6 * s(37.0, 0.5), 4.2 * s(48.0), 2.9 + 1.0 * s(31.0, 1.0))
        target = at(-5.0, -2.5 * s(41.0, 0.8), 2.6 + 0.5 * s(29.0, 2.0))
    else:  # "tf24": just behind the TF24, a little to its side, so the marker never covers the source
        eye = at(4.2 + 0.15 * s(23.0), 1.6 + 0.15 * s(19.0, 1.0), 2.2 + 0.10 * s(17.0, 2.0))
        target = at(-8.0, -0.4, 2.7)
    return keep_inside(eye, hall), target


def auto_weight(t, track_s, start, end, fade):
    """Interior weight for Viewmode = auto: flies in from start (fraction of the track), is out again at end."""
    t0, t1 = start * track_s, end * track_s
    if t1 <= t0:
        return 0.0
    f = max(1e-3, min(fade, (t1 - t0) / 2.0))
    return min(_smooth((t - t0) / f), _smooth((t1 - t) / f))


def look_rotation(eye, target):
    """(rx, ry) in degrees so a camera (looking down -Z, rotate order XYZ) at eye faces target."""
    dx, dy, dz = (b - a for a, b in zip(eye, target, strict=True))
    return math.degrees(math.atan2(dy, math.hypot(dx, dz))), math.degrees(math.atan2(-dx, -dz))


def blend(outside, inside, w):
    """Mix two (eye, target, fov) camera states."""
    return _mix(outside[0], inside[0], w), _mix(outside[1], inside[1], w), outside[2] + (inside[2] - outside[2]) * w


# ---------------------------------------------------------------------------- TouchDesigner side


def _exterior_state(root):
    """(eye, target, fov) of the Cammode camera on this frame."""
    mode = str(root.par.Cammode.eval())
    cam = root.op({"orbit": "cam_orbit", "manual": "cam_manual"}.get(mode, "cam"))
    m = cam.worldTransform
    eye = tuple(m[i, 3] for i in range(3))
    look = root.op({"orbit": "orbit_target", "preset": "target"}.get(mode, ""))
    if look is not None:
        target = tuple(look.worldTransform[i, 3] for i in range(3))
    else:  # manual: 30 m along the view axis
        target = tuple(m[i, 3] - 30.0 * m[i, 2] for i in range(3))
    return eye, target, cam.par.fov.eval()


def update(root):
    cam, state = root.op("cam_interior"), root.op("view_state")
    if cam is None or state is None:
        return
    p, sc, time = root.par, root.op("scene").par, root.time
    mode = str(p.Viewmode.eval())
    w = {"exterior": 0.0, "interior": 1.0}.get(mode)
    if w is None:
        track_s = (time.end - time.start + 1) / time.rate
        w = auto_weight(time.seconds, track_s, p.Autoin.eval(), p.Autoout.eval(), p.Autofade.eval())
    const = getattr(state.par, "const0value", None)
    if const is None:
        const = state.par.value0
    const.val = w
    if w <= 0.0:
        return
    t = time.seconds if str(p.Orbitclock.eval()) == "timeline" else absTime.seconds
    mic, src = (tuple(getattr(sc, n + c).eval() for c in "xyz") for n in ("Mic", "Src"))
    hall = tuple(getattr(sc, n).eval() for n in ("Hallcx", "Hallcz", "Hallr", "Halla", "Ceiling"))
    eye, target = interior_pose(str(p.Interiorpose.eval()), t, mic, src, hall, p.Interiordrift.eval())
    now = (eye, target, min(MAX_FOV, p.Interiorfov.eval()))
    if w < 1.0:
        now = blend(_exterior_state(root), now, w)
    eye, target, fov = now
    cam.par.tx, cam.par.ty, cam.par.tz = eye
    cam.par.rx, cam.par.ry = look_rotation(eye, target)
    cam.par.fov = fov
