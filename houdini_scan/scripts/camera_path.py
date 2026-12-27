"""Camera paths for the whole track: evaluate and check them without Houdini. The builder uses the same functions.

    uv run python houdini_scan/scripts/camera_path.py

- specs/camera_v04_one_take.json (64 s, chosen) and specs/camera_one_take.json (34 s, v03). Fixed lens;
  C2 cubic splines (no jump in acceleration), at rest at the first and the last key, standing still after the last key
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


TAKES = {"one_take": "camera_one_take.json", "v04": "camera_v04_one_take.json"}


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


def evaluate_take(take, frames, focal=None):
    """(eye [n, 3], target [n, 3], fov [n]) of a fixed-lens take."""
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


def problems(r):
    low = [k for k in ("wall", "tf24", "source") if r[k] < LIMITS[k]]
    return low + [k for k in ("speed", "turn") if r[k] > LIMITS[k]]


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
        bad |= bool(problems(r))
        print(name, "  ".join(f"{k} {v:.2f}" for k, v in r.items()), "OK" if not problems(r) else problems(r))
    return int(bad)


if __name__ == "__main__":
    sys.exit(main())
