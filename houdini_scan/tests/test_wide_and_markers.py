"""Wide views and markers: camera limits, look settings, marker positions. No Houdini needed."""

import math
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import camera_path as C  # noqa: E402
import load_tf24_csv as L  # noqa: E402
import marker_overlay as M  # noqa: E402
import render_marker  # noqa: E402
import render_wide as R  # noqa: E402


def test_wide_views_are_safe_and_w1_shows_the_whole_octagon():
    for name in ("v04_w1", "v04_w2"):
        eye, target, fov = C.tracks()[name]
        r = C.report(eye, target, fov)
        assert len(eye) == 3850 and C.problems(r, name in C.OUTSIDE) == []
        assert r["source_pos_in_frame"] == r["tf24_pos_in_frame"] == 1 and r["speed"] < 0.25
    eye, target, fov = C.tracks()["v04_w1"]
    for line in L.hall_lines(C.HALL):
        for p in line:
            x, y, z = C.project(p, eye, target, fov)
            assert np.abs(x).max() < 1 and np.abs(y).max() < 1 and z.min() > 0
    for i in range(8):  # never in the plane of a wall: it would become one bright line
        a, apothem = i * math.pi / 4, C.HALL["wall_apothem_diag" if i % 2 else "wall_apothem"]
        gap = (eye[:, 0] - C.HALL["hall_center_x"]) * math.sin(a) + eye[:, 2] * math.cos(a) - apothem
        assert np.abs(gap).min() > 1


def test_wide_look():
    look = R.wide_look(C.load_take(C.SPECS / "camera_v04_w1.json"), ["gain_map=2"])
    assert look["ceiling_gain"] == 0 and look["gain_map"] == 2 and look["gain_flow"] == 1
    with pytest.raises(ValueError):
        R.wide_look({}, ["gian_map=2"])


def test_marker_sits_on_the_projected_source_and_fades_at_the_border():
    track = M.view_track("v04", np.array([919, 2461]))
    image = M.overlay(track, 0, label=False)
    ys, xs = np.nonzero(image > 0.1)
    x, y, _ = M.screen(C.HALL["source_pos"], track)
    assert (xs.mean(), ys.mean()) == pytest.approx((x, y), abs=1) and 0.4 < image.max() <= 0.61
    assert (image > 0).mean() < 0.001  # discreet
    assert M.edge_fade(640, 360, 5) == 1 and M.edge_fade(1270, 360, 5) == 0 and M.edge_fade(640, 360, -1) == 0
    assert 0 < M.edge_fade(*M.screen(C.HALL["tf24_pos"], track, 1)) < 1  # 41 s: close to the right border


def test_ring_follows_the_music_and_returns_to_rest():
    rms = np.concatenate([np.zeros(60), np.full(60, 0.45), np.zeros(120)])
    e = M.envelope(rms)
    assert e[59] == 0 and e[75] > 0.9 and e[119] > 0.99 and 0.2 < e[130] < 0.9 and e[-1] < 0.01
    assert np.abs(np.diff(e)).max() < 0.35 and np.diff(e[119:]).max() <= 0  # quick rise, smooth fall
    kick = np.zeros((1, 6000))
    kick[0, [100, 150, 300, 3700]] = 0.95, 1.0, 0.95, 1.0
    assert M.strong_attacks(kick) == [150, 300]  # 100 is too close to a stronger one, 3700 is after the last beat


def test_only_the_ring_moves():
    track = M.view_track("v04", np.array([919]))
    x, y, _ = M.screen(C.HALL["source_pos"], track)
    yy, xx = np.mgrid[: M.H, : M.W] + 0.5
    d = np.hypot(xx - x, yy - y)
    small, big = (M.overlay(track, pulse=(r, 1, 0, 0)) for r in (8.0, 12.8))
    assert d[small != big].max() < 14.5 and np.array_equal(small[d < 6], big[d < 6]) and small[d < 1].max() > 0.3
    wave = M.overlay(track, pulse=(8.0, 1, 24.0, 0.3))
    assert 0 < wave[(d > 23) & (d < 25)].max() and wave.max() <= 0.61


def test_box_faces_the_tf24():
    *_, front = render_marker.box_lines()
    assert front[1][2] > front[0][2] > C.HALL["source_pos"][2]


def test_pullout_continues_the_one_take_and_leaves_through_the_ceiling():
    take = C.load_take(C.SPECS / "camera_v04_pullout_w1.json")
    eye, target, fov = C.tracks()["v04_pullout_w1"]
    base = C.tracks()["v04"]
    b, land = take["pullout"]["branch_frame"], take["pullout"]["land_frame"]
    assert np.array_equal(eye[:b], base[0][:b]) and np.array_equal(target[:b], base[1][:b])  # the EXRs can be reused
    assert set(fov) == set(base[2])
    for p in (eye, target):  # position, speed and acceleration have no step at the branch
        acc = np.diff(p, 2, axis=0) * C.FPS**2
        assert np.abs(np.diff(acc[b - 6 : b + 4], axis=0)).max() < 0.05
    assert eye[land - 1] == pytest.approx(take["pullout"]["land_eye"]) and np.ptp(eye[land - 1 :], axis=0).max() == 0
    r = C.report(eye, target, fov)
    assert C.problems(r, True, C.SPEED["v04_pullout_w1"]) == []
    assert r["source_pos_in_frame"] == r["tf24_pos_in_frame"] == 1
    below = eye.copy()
    below[:, 1] = 4  # distance to the walls alone
    inside = eye[:, 1] < C.HALL["ceiling_y"] + 1
    assert C.wall_gap(below)[inside].min() > 0.8  # over the walls only well above the ceiling
    assert (np.diff(eye[b:land, 1]) > 0).all()


def test_pullout_look_starts_as_v04_and_ends_as_w1():
    take = C.load_take(C.SPECS / "camera_v04_pullout_w1.json")
    look, w1 = R.wide_look(take), R.wide_look(C.load_take(C.SPECS / "camera_v04_w1.json"))
    b, land = take["pullout"]["branch_frame"], take["pullout"]["land_frame"]
    assert look == w1
    first, last = C.look_at(take, look, b), C.look_at(take, look, land)
    assert all(first[k] == 1 for k in look) and all(last[k] == pytest.approx(w1[k]) for k in look)
    rows = [C.look_at(take, look, f) for f in range(b, land, 10)]
    for k in ("ceiling_gain", "width_map", "width_flow", "width_strokes", "back_wall_gain"):
        assert max(abs(p[k] - q[k]) for p, q in zip(rows[:-1], rows[1:], strict=True)) < 0.3, k
    eye = C.tracks()["v04_pullout_w1"][0]
    f = next(i + 1 for i in range(b, land) if eye[i, 1] > C.HALL["ceiling_y"] - 0.3)
    assert C.look_at(take, look, f)["ceiling_gain"] == 0  # gone before the camera passes it


LAUNCHES = {  # branch, ceiling beat [s], peak speed range, turn limit
    "v04_launch_p1": (2881, 51.80, (10, 13), 10),
    "v04_launch_p2": (3121, 53.67, (14, 16.5), 14),
    "v04_launch_p3": (2881, 52.28, (8, 10.5), 10),
}


@pytest.mark.parametrize("name", LAUNCHES)
def test_launch_bursts_through_the_ceiling_on_the_beat(name):
    branch, beat, (low, high), turn = LAUNCHES[name]
    take = C.load_take(C.SPECS / C.TAKES[name])
    eye, target, fov = C.tracks()[name]
    base, land = C.tracks()["v04"], take["pullout"]["land_frame"]
    assert take["pullout"]["branch_frame"] == branch
    assert np.array_equal(eye[:branch], base[0][:branch]) and np.array_equal(target[:branch], base[1][:branch])
    h = 0.02  # frames: position, speed and acceleration (m, degrees, s) just before and just after the branch
    q = C._gaze(*C.evaluate_take(take, branch + h * np.arange(-3, 4))[:2])
    v, a = np.diff(q, axis=0) * C.FPS / h, np.diff(q, 2, axis=0) * (C.FPS / h) ** 2
    assert np.abs(v[3] - v[2]).max() < 0.01 and np.abs(a[4] - a[0]).max() < 0.4
    speed = np.linalg.norm(np.diff(eye, axis=0), axis=1) * C.FPS
    out = int(np.argmax(eye[:, 1] > C.HALL["ceiling_y"]))
    assert out / C.FPS == pytest.approx(beat, abs=0.03) and low < speed.max() < high
    assert abs(speed.argmax() - out) <= 6  # fastest at the ceiling
    rise, fall = out - np.argmax(speed > speed.max() / 2), np.nonzero(speed > speed.max() / 2)[0][-1] - out
    assert fall > 2 * rise  # quick start, long landing
    r = C.report(eye, target, fov)
    assert C.problems(r, True, C.SPEED[name]) == [] and r["turn"] < turn
    assert r["source_pos_in_frame"] == r["tf24_pos_in_frame"] == 1
    flat = eye.copy()
    flat[:, 1] = 4
    assert C.wall_gap(flat)[eye[:, 1] < 9].min() > 0.8 and (np.diff(eye[branch:land, 1]) > 0).all()
    w1 = C.tracks()["v04_pullout_w1"]
    assert eye[land - 1] == pytest.approx(w1[0][-1]) and np.ptp(eye[land - 1 :], axis=0).max() == 0


@pytest.mark.parametrize("name", LAUNCHES)
def test_launch_look_starts_as_v04_and_clears_the_way(name):
    take = C.load_take(C.SPECS / C.TAKES[name])
    look, branch = R.wide_look(take), take["pullout"]["branch_frame"]
    rows = [C.look_at(take, look, f) for f in range(branch, 3851)]
    assert all(rows[0][k] == 1 for k in look) and all(rows[0][k] == 0 for k in C.PLAIN)
    assert all(rows[1][k] == pytest.approx(rows[0][k], abs=0.01) for k in look)
    assert all(rows[-1][k] == pytest.approx(look[k]) for k in look)
    eye = C.tracks()[name][0][branch - 1 :, 1]
    assert rows[int(np.argmax(eye > C.HALL["ceiling_y"] - 0.5))]["ceiling_gain"] == 0
    line = M.outline_level(name, np.arange(1, 3851))
    assert line[: branch + 60].max() == 0 and line[-1] == 1 and np.abs(np.diff(line)).max() < 0.05


DRIFTS = {  # length [m], speed range [m/s] while it drifts, speed at 59.5 s at least
    "v04_pullout_e1": (0.7, 1.2, 0.2, 0.4, 0.15),
    "v04_pullout_e1_d1": (2.2, 2.5, 0.7, 0.9, 0.5),
    "v04_pullout_e1_d2": (3.5, 4.0, 1.1, 1.45, 0.8),
}


@pytest.mark.parametrize("name", DRIFTS)
def test_e1_stays_on_the_centre_axis_drifts_and_stops(name):
    short, long, slow, fast, late = DRIFTS[name]
    take = C.load_take(C.SPECS / C.TAKES[name])
    out, (eye, target, fov), base = take["pullout"], C.tracks()[name], C.tracks()["v04"]
    b, axis, land = out["branch_frame"], out["axis_frame"], out["land_frame"]
    assert (b, axis, land) == (2881, 3409, 3619) and set(fov) == set(base[2])
    assert np.array_equal(eye[:b], base[0][:b]) and np.array_equal(target[:b], base[1][:b])
    h = 0.02
    q = C._gaze(*C.evaluate_take(take, b + h * np.arange(-3, 4))[:2])
    v, a = np.diff(q, axis=0) * C.FPS / h, np.diff(q, 2, axis=0) * (C.FPS / h) ** 2
    assert np.abs(v[3] - v[2]).max() < 0.01 and np.abs(a[4] - a[0]).max() < 0.4
    assert not eye[axis - 1 :, 0].any() and not target[axis - 1 :, 0].any()  # exactly x = 0
    speed = np.linalg.norm(np.diff(eye, axis=0), axis=1) * C.FPS
    peak = np.argmax(eye[:, 1] > C.HALL["ceiling_y"])
    assert 8 < speed.max() < 10 and abs(speed.argmax() - peak) < 15
    drift = eye[axis - 1 : land]
    assert short < np.linalg.norm(drift[-1] - drift[0]) < long and (np.diff(drift[:-6, 1:], axis=0) > 0).all()
    assert slow < speed[axis + 3 : land - 90].min() and speed[axis + 3 : land - 90].max() < fast
    assert speed[3570] > late  # still moving at 59.5 s
    assert speed[land - 1 :].max() == 0
    r = C.report(eye, target, fov)
    assert C.problems(r, True, C.SPEED[name]) == [] and r["source_pos_in_frame"] == r["tf24_pos_in_frame"] == 1
    look = R.wide_look(take)
    assert all(C.look_at(take, look, b)[k] == 1 for k in look)
    assert C.look_at(take, look, int(peak) - 5)["ceiling_gain"] == 0
    assert M.outline_level(name, [int(peak)])[0] == 0 and M.outline_level(name, [axis])[0] == 1


def test_spline_basis():
    u = C._clamped_knots([20, 30, 45], 10, 60)
    x = np.linspace(10, 60, 101)
    b = C._basis(u, x)
    assert b.sum(1) == pytest.approx(1) and b.min() >= 0 and b[0, 0] == b[-1, -1] == 1
    greville = np.array([u[i + 1 : i + 6].mean() for i in range(b.shape[1])])
    assert b @ greville == pytest.approx(x)
