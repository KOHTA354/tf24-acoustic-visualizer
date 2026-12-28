"""Camera paths for the whole track: evaluate and check them without Houdini. The builder uses the same functions.

    uv run python houdini_scan/scripts/camera_path.py

- specs/camera_v04_one_take.json (64 s, chosen) and specs/camera_one_take.json (34 s, v03). Fixed lens;
  C2 cubic splines (no jump in acceleration), at rest at the first and the last key, standing still after the last key
- specs/camera_v04_w1.json, camera_v04_w2.json: wide views of v04 (whole octagon), rendered by render_wide.py
- specs/camera_v04_pullout_w1.json: the v04 take until 48 s, then up through the (removed) ceiling to the W1 view
- specs/camera_v04_pullout_e1.json (chosen): a brisk exit onto the centre axis (x = 0), a slow drift, at rest at 60.3 s
  (_d1, _d2: the same with a stronger drift)
- specs/camera_v04_launch_p1.json, _p2, _p3: the same exit as a fast launch (hold back, burst through the ceiling on a
  beat, long soft landing)
- specs/camera_full.json: drafts A and B. Cubic Hermite curves with the slopes of the neighbouring keys, zooming
Limits: see LIMITS.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

SPECS = Path(__file__).resolve().parents[1] / "specs"
HALL = json.loads((SPECS / "hall_params.json").read_text(encoding="utf-8"))
FPS = 60
# metres, m/s, degrees/s. The near fade of 06 ends at 1.6 m, so the source and the TF24 stay clear of it
LIMITS = {"wall": 0.8, "tf24": 2.0, "source": 2.5, "speed": 1.6, "turn": 14.0}


TAKES = {
    "one_take": "camera_one_take.json",
    "v04": "camera_v04_one_take.json",
    "v04_w1": "camera_v04_w1.json",
    "v04_w2": "camera_v04_w2.json",
    "v04_pullout_w1": "camera_v04_pullout_w1.json",
    "v04_pullout_e1": "camera_v04_pullout_e1.json",
    "v04_pullout_e1_d1": "camera_v04_pullout_e1_d1.json",
    "v04_pullout_e1_d2": "camera_v04_pullout_e1_d2.json",
    "v04_launch_p1": "camera_v04_launch_p1.json",
    "v04_launch_p2": "camera_v04_launch_p2.json",
    "v04_launch_p3": "camera_v04_launch_p3.json",
}
OUTSIDE = {
    "v04_w1",
    *(n for n in TAKES if "pullout" in n or "launch" in n),
}  # above the hall: no wall limit (the pull-out inside the hall: see the tests)
# m/s: the slow pull-out is fastest far above the hall, the launches while passing the ceiling
SPEED = {
    "v04_pullout_w1": 6.0,
    **dict.fromkeys(("v04_pullout_e1", "v04_pullout_e1_d1", "v04_pullout_e1_d2"), 10.5),
    "v04_launch_p1": 13.0,
    "v04_launch_p2": 16.5,
    "v04_launch_p3": 10.5,
}


def plans():
    return json.loads((SPECS / "camera_full.json").read_text(encoding="utf-8"))["plans"]


def _hermite(t, v, m, x):
    """Cubic through the values v with the slopes m at the times t; constant outside."""
    f = np.clip(x, t[0], t[-1])
    i = np.clip(np.searchsorted(t, f, side="right") - 1, 0, len(t) - 2)
    h = (t[i + 1] - t[i])[:, None]
    s = (f - t[i])[:, None] / h
    out = (2 * s**3 - 3 * s**2 + 1) * v[i] + (s**3 - 2 * s**2 + s) * h * m[i]
    out += (3 * s**2 - 2 * s**3) * v[i + 1] + (s**3 - s**2) * h * m[i + 1]
    return out


def load_take(path=SPECS / "camera_one_take.json"):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def horizontal_fov(take, focal=None):
    lens = take["lens"]
    return 2 * math.degrees(math.atan(lens["aperture_mm"] / 2 / (focal or lens["focal_mm"])))


def _to_polar(eye, target):
    """[log distance, azimuth, elevation, target xyz] of the eye seen from the target."""
    r = eye - target
    d = np.linalg.norm(r, axis=1)
    return np.column_stack([np.log(d), np.arctan2(r[:, 0], r[:, 2]), np.arcsin(r[:, 1] / d), target])


def _from_polar(q):
    d, az, el = np.exp(q[:, :1]), q[:, 1], q[:, 2]
    way = np.column_stack([np.sin(az) * np.cos(el), np.sin(el), np.cos(az) * np.cos(el)])
    return q[:, 3:] + d * way, q[:, 3:]


def _clamped_knots(inner, first, last, degree=5):
    return np.array([first] * (degree + 1) + list(inner) + [last] * (degree + 1), float)


def _basis(knots, x, degree=5):
    """B-spline basis [n, controls] (Cox-de Boor)."""
    x = np.clip(np.asarray(x, float), knots[0], knots[-1])[:, None]
    n = np.where((x >= knots[:-1]) & (x < knots[1:]), 1.0, 0.0)
    n[x[:, 0] == knots[-1], len(knots) - degree - 2] = 1.0
    for k in range(1, degree + 1):
        lo, hi = knots[: -k - 1], knots[k + 1 :]
        wide_l, wide_r = knots[k:-1] - lo, hi - knots[1:-k]
        with np.errstate(divide="ignore", invalid="ignore"):
            left = np.where(wide_l > 0, (x - lo) / wide_l, 0.0)
            right = np.where(wide_r > 0, (hi - x) / wide_r, 0.0)
        n = left * n[:, :-1] + right * n[:, 1:]
    return n


def _gaze(eye, target):
    """[eye xyz, yaw, pitch] in metres and degrees; yaw 0 looks along -Z, + turns to +X."""
    d = target - eye
    d = d / np.linalg.norm(d, axis=1, keepdims=True)
    return np.column_stack([eye, np.degrees(np.arctan2(d[:, 0], -d[:, 2])), np.degrees(np.arcsin(d[:, 1]))])


def launch_controls(take, free):
    """(knots, controls) of a launch: the first three controls continue the base take (position, speed and
    acceleration), the last three stand still at the landing view."""
    out = take["pullout"]
    b, h = out["branch_frame"], 0.5
    q = _gaze(*evaluate_take(load_take(SPECS / take["base"]), [b - h, b, b + h])[:2])
    v, a = (q[2] - q[0]) / (2 * h), (q[2] - 2 * q[1] + q[0]) / h**2
    u = _clamped_knots(out["knot_frames"], b, out["land_frame"])
    p1 = q[1] + v * (u[6] - u[1]) / 5
    p2 = p1 + (v + a * (u[6] - u[2]) / 4) * (u[7] - u[2]) / 5
    end = _gaze(np.array([out["land_eye"]]), np.array([out["land_target"]]))[0]
    return u, np.vstack([q[1], p1, p2, np.reshape(free, (-1, 5)), end, end, end])


def evaluate_launch(take, frames):
    """The base take up to branch_frame, then a quintic B-spline of [eye xyz, yaw, pitch] (C2 at the branch)."""
    out, frames = take["pullout"], np.asarray(frames, float)
    eye, target, _fov = evaluate_take(load_take(SPECS / take["base"]), frames)
    after = frames > out["branch_frame"]
    u, controls = launch_controls(take, out["controls"])
    q = _basis(u, frames[after]) @ controls
    yaw, pitch = np.radians(q[:, 3]), np.radians(q[:, 4])
    way = np.column_stack([np.sin(yaw) * np.cos(pitch), np.sin(pitch), -np.cos(yaw) * np.cos(pitch)])
    eye[after], target[after] = q[:, :3], q[:, :3] + 10 * way
    return eye, target


def evaluate_pullout(take, frames):
    """The base take up to branch_frame, then one move that starts with its position, speed and acceleration."""
    if "controls" in take["pullout"]:
        return evaluate_launch(take, frames)
    base, out, frames = load_take(SPECS / take["base"]), take["pullout"], np.asarray(frames, float)
    b, land = out["branch_frame"], out["land_frame"]
    h = 0.5  # frames, for the derivatives at the branch
    q = _to_polar(*evaluate_take(base, [b - h, b, b + h])[:2])
    span = land - b
    v, a = (q[2] - q[0]) / (2 * h) * span, (q[2] - 2 * q[1] + q[0]) / h**2 * span**2 / 2
    end = _to_polar(np.array([out["land_eye"]]), np.array([out["land_target"]]))[0]
    s = np.clip((frames - b) / span, 0, 1)[:, None]
    # quintic: value, slope and curvature of the base at s = 0, at rest at s = 1
    gap, slope, curve = end - q[1] - v - a, -v - 2 * a, -2 * a
    move = q[1] + v * s + a * s**2 + (10 * gap - 4 * slope + curve / 2) * s**3
    move += (-15 * gap + 7 * slope - curve) * s**4 + (6 * gap - 3 * slope + curve / 2) * s**5
    even, odd = np.array(out["shape"], float)
    move += 64 * (s * (1 - s)) ** 3 * (even + odd * (2 * s - 1))  # changes neither end up to the second derivative
    eye, target, _fov = evaluate_take(base, frames)
    after = frames > b
    eye[after], target[after] = (x[after] for x in _from_polar(move))
    return eye, target


def evaluate_take(take, frames, focal=None):
    """(eye [n, 3], target [n, 3], fov [n]) of a fixed-lens take."""
    if "pullout" in take:
        return *evaluate_pullout(take, frames), np.full(len(frames), horizontal_fov(take, focal))
    t = np.array([k[0] for k in take["keys"]], float) / FPS
    v = np.array([[*k[1], *k[2]] for k in take["keys"]], float)
    n, h = len(t), np.diff(t)
    # slopes of the clamped C2 spline: a tridiagonal system
    a, b = np.eye(n), np.zeros_like(v)
    for i in range(1, n - 1):
        a[i, i - 1 : i + 2] = 1 / h[i - 1], 2 * (1 / h[i - 1] + 1 / h[i]), 1 / h[i]
        b[i] = 3 * ((v[i] - v[i - 1]) / h[i - 1] ** 2 + (v[i + 1] - v[i]) / h[i] ** 2)
    out = _hermite(t, v, np.linalg.solve(a, b), np.asarray(frames, float) / FPS)
    return out[:, :3], out[:, 3:], np.full(len(out), horizontal_fov(take, focal))


def evaluate(keys, frames):
    """(eye [n, 3], target [n, 3], fov [n]) at the given frames."""
    t = np.array([k[0] for k in keys], float)
    v = np.array([[*k[1], *k[2], k[3]] for k in keys], float)
    m = np.zeros_like(v)
    m[1:-1] = (v[2:] - v[:-2]) / (t[2:] - t[:-2])[:, None]
    out = _hermite(t, v, m, np.asarray(frames, float))
    return out[:, :3], out[:, 3:6], out[:, 6]


def wall_gap(p):
    """Distance to the nearest wall, floor or ceiling (negative = outside)."""
    u, w = np.abs(p[:, 0] - HALL["hall_center_x"]), np.abs(p[:, 2] - HALL["hall_center_z"])
    gaps = [HALL["wall_apothem"] - np.maximum(u, w), HALL["wall_apothem_diag"] - (u + w) / math.sqrt(2)]
    return np.min([*gaps, p[:, 1] - HALL["floor_y"], HALL["ceiling_y"] - p[:, 1]], axis=0)


def smooth(a, b, x):
    s = np.clip((np.asarray(x, float) - a) / (b - a), 0, 1)
    return s * s * (3 - 2 * s)


PLAIN = {"back_wall_soft": 0.0, "wall_graze": 0.0, "near_fade_m": 0.0}  # 07 settings that only the pull-outs use


def key_value(keys, frame):
    """Smoothstep between [frame, value] keys, constant outside."""
    for (f0, v0), (f1, v1) in zip(keys[:-1], keys[1:], strict=True):
        if frame < f1:
            return float(v0 + (v1 - v0) * smooth(f0, f1, frame))
    return float(keys[-1][1])


def look_at(take, look, frame):
    """The look of one frame: constant, or following look_keys (launches) or look_ramp (the slow pull-out).
    Both start as the plain v04 look."""
    if "look_keys" in take:
        if frame <= take["pullout"]["branch_frame"]:
            return {**dict.fromkeys(look, 1.0), **PLAIN}
        keys = {k: key_value(v, frame) for k, v in take["look_keys"].items() if k not in ("note", "outline")}
        return {**look, **PLAIN, **keys}
    ramp = take.get("look_ramp")
    if not ramp:
        return {**look, **PLAIN}
    s = float(smooth(take["pullout"]["branch_frame"], take["pullout"]["land_frame"], frame))
    y = evaluate_take(take, [frame])[0][0, 1]
    out = {k: v**s if v > 0 else 1 + (v - 1) * s for k, v in look.items()}  # widths grow evenly in the logarithm
    out["ceiling_gain"] = 1 + (look["ceiling_gain"] - 1) * float(smooth(*ramp["ceiling_fade_y"], y))
    if frame <= take["pullout"]["branch_frame"]:
        out = dict.fromkeys(out, 1.0)
    return {**out, **PLAIN, "back_wall_soft": ramp["back_wall_soft"]}


def view(eye, target):
    """Rows right, up, forward for every frame."""
    f = target - eye
    f /= np.linalg.norm(f, axis=1, keepdims=True)
    r = np.cross(f, [0.0, 1.0, 0.0])
    r /= np.linalg.norm(r, axis=1, keepdims=True)
    return np.stack([r, np.cross(r, f), f], 1)


def project(point, eye, target, fov):
    """Screen position (-1..1 in both directions = in frame) and depth of one point for every frame, 16:9."""
    c = np.einsum("nij,nj->ni", view(eye, target), np.asarray(point, float) - eye)
    k = np.tan(np.radians(fov) / 2)
    with np.errstate(divide="ignore", invalid="ignore"):
        return c[:, 0] / (c[:, 2] * k), c[:, 1] / (c[:, 2] * k * 9 / 16), c[:, 2]


def report(eye, target, fov):
    fwd = view(eye, target)[:, 2]
    turn = np.degrees(np.arccos(np.clip((fwd[1:] * fwd[:-1]).sum(1), -1, 1))) * FPS
    out = {
        "wall": wall_gap(eye).min(),
        "tf24": np.linalg.norm(eye - HALL["tf24_pos"], axis=1).min(),
        "source": np.linalg.norm(eye - HALL["source_pos"], axis=1).min(),
        "speed": (np.linalg.norm(np.diff(eye, axis=0), axis=1) * FPS).max(),
        "turn": turn.max(),
    }
    for name in ("source_pos", "tf24_pos"):
        x, y, z = project(HALL[name], eye, target, fov)
        out[f"{name}_in_frame"] = float(((abs(x) < 1) & (abs(y) < 1) & (z > 0)).mean())
    return out


def problems(r, outside=False, speed=LIMITS["speed"]):
    low = [k for k in ("wall", "tf24", "source") if r[k] < LIMITS[k] and not (outside and k == "wall")]
    return low + [k for k, top in (("speed", speed), ("turn", LIMITS["turn"])) if r[k] > top]


def tracks():
    """{name: (eye, target, fov)} for every frame of the one takes and the drafts."""
    out = {}
    for name, file in TAKES.items():
        take = load_take(SPECS / file)
        out[name] = evaluate_take(take, np.arange(1, take["end_frame"] + 1))
    for name, keys in plans().items():
        out[name] = evaluate(keys, np.arange(keys[0][0], keys[-1][0] + 1))
    return out


def main():
    bad = False
    for name, track in tracks().items():
        r = report(*track)
        found = problems(r, name in OUTSIDE, SPEED.get(name, LIMITS["speed"]))
        bad |= bool(found)
        print(name, "  ".join(f"{k} {v:.2f}" for k, v in r.items()), found or "OK")
    return int(bad)


if __name__ == "__main__":
    sys.exit(main())
