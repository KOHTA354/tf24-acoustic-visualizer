"""Checks of the Houdini pipeline that need no Houdini:  uv run pytest houdini_scan/tests"""

import csv
import json
import math
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]

import build_houdini_scene as B  # noqa: E402
import camera_path as C  # noqa: E402
import check_exr  # noqa: E402
import load_tf24_csv as L  # noqa: E402
import vex_check as V  # noqa: E402
from fake_hou import FakeHou  # noqa: E402

STEMS = {p.stem for p in V.files()}


@pytest.fixture(scope="module")
def timeline(tmp_path_factory):
    """180 rows: silence, then an attack at row 90 that decays."""
    path = tmp_path_factory.mktemp("csv") / "t.csv"
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(L.COLUMNS)
        for i in range(180):
            e = math.exp(-(i - 90) / 30) if i >= 90 else 0.05
            band = [-0.8, 0.0, 0.6, 0.8 * e, e, 0.1, 0.5]
            w.writerow([i, i / 60, *band * 3, e, e, 0.5])
    return path


# ---------------------------------------------------------------- hall / spec


def test_hall_params_match_the_touchdesigner_scene():
    text = (ROOT.parent / "td" / "build_network.py").read_text(encoding="utf-8")

    def par(name):
        return float(re.search(rf'"{name}", "[^"]+", (-?[\d.]+)\)', text)[1])

    h = B.HALL
    assert (h["hall_center_x"], h["hall_center_z"]) == (par("Hallcx"), par("Hallcz"))
    assert (h["wall_apothem"], h["ceiling_y"], h["floor_y"]) == (par("Hallr"), par("Ceiling"), 0.0)
    assert h["wall_straight_half_length"] == par("Halla")
    assert h["wall_apothem_diag"] == pytest.approx((par("Hallr") + par("Halla")) / math.sqrt(2), abs=1e-9)
    for key, name in (("source_pos", "Src"), ("tf24_pos", "Mic")):
        xyz = re.search(rf'"xyz", "{name}", "\w+", \(([^)]*)\)', text)[1]
        assert h[key] == [float(v) for v in xyz.split(",")]


def test_hall_lines_lie_on_the_walls():
    h = B.HALL
    ring = L.hall_lines(h)[0]
    for x, _, z in ring:
        u, w = abs(x - h["hall_center_x"]), abs(z - h["hall_center_z"])
        assert max(u, w) == pytest.approx(h["wall_apothem"])
        assert (u + w) / math.sqrt(2) == pytest.approx(h["wall_apothem_diag"])


# ---------------------------------------------------------------- CSV loader


def test_control_table(timeline):
    cols, means, info = L.control_table(timeline)
    assert info == {"rows": 180, "fps": 60.0, "loud_source": "global_activity"}
    assert cols["dir_2k"][0] == (0.0, 0.6, 0.8)  # front -0.8 -> +Z: moving away from the source, sign kept
    assert max(range(180), key=cols["kick_2k"].__getitem__) in (90, 91)
    assert means["mean_emission_1k"] == pytest.approx(sum(cols["emission_1k"]) / 180)


def test_flow_exposure_rises_softer_and_falls_faster():
    rms = [0.0] * 30 + [1.0] * 60 + [0.0] * 60
    wall, flow = L.loudness(rms, 60.0), L.loudness(rms, 60.0, L.FLOW_RISE_S, L.FLOW_FALL_S)
    assert all(f <= w + 1e-9 for f, w in zip(flow, wall, strict=True))
    assert flow[29 + 12] == pytest.approx(0.9) and flow[89 + 7] < 0.12 < 0.4 < wall[89 + 7]  # times to 90 %


def test_loader_rejects_bad_files(timeline, tmp_path):
    lines = timeline.read_text().splitlines()
    bad = tmp_path / "bad.csv"
    for text in ("frame,time_s\n0,0\n", "\n".join([lines[0], *lines[2:]]), lines[0]):
        bad.write_text(text)
        with pytest.raises(ValueError):
            L.load_csv(bad)


# ---------------------------------------------------------------- VEX


def test_every_vex_parameter_has_a_default_of_the_right_type():
    used = {k.split(":")[0] for k in B.VEX_PARMS}
    assert used == STEMS
    kind = {float: "f", int: "i", tuple: "v", str: "s"}
    for key, values in B.VEX_PARMS.items():
        src = (V.VEX / f"{key.split(':')[0]}.vfl").read_text(encoding="utf-8")
        assert V.channels(src) == {n: kind[type(v)] for n, v in values.items()}, key


def test_vex_attribute_types_agree_between_files():
    seen = {}
    for p in V.files():
        for name, t in V.attributes(p.read_text(encoding="utf-8")).items():
            assert seen.setdefault(name, (t, p.name))[0] == t, f"{name}: {p.name} vs {seen[name][1]}"


def test_curves_get_no_attribute_that_would_hide_or_flatten_them():
    attrs = V.attributes((V.VEX / "06_cam_safety_fade.vfl").read_text(encoding="utf-8"))
    assert not {"N", "pscale", "width"} & set(attrs)


@pytest.mark.skipif(V.CLANG is None, reason="clang++ not found")
def test_vex_pipeline_runs(timeline, tmp_path):
    """Translate every .vfl to C++, compile it with warnings on and run the whole network for 170 frames."""
    exe = tmp_path / "vex"
    assert V.compile_cpp((ROOT / "tests" / "pipeline_main.inc").read_text(encoding="utf-8"), exe) == ""
    cols, means, _ = L.control_table(timeline)
    with open(tmp_path / "ctrl.txt", "w") as f:
        f.writelines(f"d {k} {v}\n" for k, v in means.items())
        for k, v in cols.items():
            flat = [c for q in v for c in q] if k.startswith("dir_") else v
            f.write(f"{'v' if k.startswith('dir_') else 'f'} {k} {' '.join(map(str, flat))}\n")
    with open(tmp_path / "parms.txt", "w") as f:
        for key, values in B.VEX_PARMS.items():
            for n, v in values.items():
                v = 6000.0 if n == "pool_points" else v
                t = {str: "s", tuple: "v", int: "i", float: "f"}[type(v)]
                f.write(f"{key} {t} {n} {' '.join(map(str, v)) if t == 'v' else v}\n")
    keep = [f"{cache} {name}\n" for cache, names in B.KEEP.items() for name in names.split()]
    (tmp_path / "keep.txt").write_text("".join(keep))
    args = [exe, tmp_path / "ctrl.txt", tmp_path / "parms.txt", "-60", "80", "170", tmp_path / "keep.txt"]
    out = subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=120, check=True).stdout
    r = {k: float(v) for k, v in re.findall(r"(\w+)=(\S+)", out.split("RESULT")[1])}
    assert r["errors"] == 0, out
    assert r["worst"] <= 1e-4  # no particle is ever drawn outside the hall
    assert r["worst_hit"] < 5e-3 and r["bad_hit"] == 0  # hit points lie on the surface they name
    assert r["wrong_n"] == 0 and r["into_wall"] == 0  # normals point inward, nothing moves into the wall
    assert r["hits"] > 200 and r["map"] > 100 and r["strokes"] > 5 and r["pulse"] > 0.1
    assert 0.1 < r["omni"] < 0.2 and r["front"] > 0  # the visual aid reaches the wall behind the source
    assert r["dup"] == 0  # one map point per voxel although 03 and 04 run in parallel
    assert r["warp"] == 0 and r["taper_bad"] == 0  # includes one deliberately joined pair of trails
    assert r["stroke_out"] < 1e-3 and r["stroke_off"] < 0.01  # dashes stay on the surface, also at corners
    assert r["layer_bad"] == 0  # R / G / B purity, nothing visible within 0.5 m of the camera


# ---------------------------------------------------------------- scene builder


def _build(monkeypatch, tmp_path, **fake):
    hou = FakeHou(**fake)
    monkeypatch.setitem(sys.modules, "hou", hou)
    repo = tmp_path / "repo"
    (repo / "output" / "td_timeline").mkdir(parents=True)
    (repo / "output" / "td_timeline" / f"{B.TRACK}_td_60fps.csv").write_text("x")
    monkeypatch.setattr(B, "REPO", repo)
    monkeypatch.setattr(B, "ROOT", tmp_path)
    return (hou, *B.build()[1:])


def test_builder_wires_the_network(monkeypatch, tmp_path):
    hou, _rep, nodes = _build(monkeypatch, tmp_path)
    n = {x.name(): x for x in hou.node(B.OBJ).allSubChildren()}
    assert n["emit_spawn"].inputs == {1: n["CTRL"]}
    assert n["flow_advect"].inputs[0] is n["source_first_input"]
    assert n["octa_hit"].inputs[0] is n["flow_advect"]
    assert n["wire_pops_into_here"].inputs[0] is n["octa_hit"]
    assert n["wall_map_update"].inputs == {0: n["Prev_Frame"], 1: n["Input_2"]}
    assert n["wall_map_spawn"].inputs == {0: n["Input_2"], 1: n["Prev_Frame"]}
    assert n["map_out"].inputs == {0: n["wall_map_update"], 1: n["wall_map_spawn"]}
    assert n["trail_cleanup"].inputs[0] is n["lines_by_id"] and n["lines_by_id"].inputs[0] is n["trail_flow"]
    solver = n["popsolver"]
    assert solver.inputs == {0: n["popobject"], 2: n["wire_pops_into_here"]} and n["output"].inputs == {0: solver}
    assert solver.parms["integratepos"].value == 0
    cache = n["cache_particles"].parms
    assert [cache[f"f{i}"].value for i in (1, 2, 3)] == [B.POC_START - B.PREROLL, B.POC_END, 1]
    for name in ("particles", "flow_curves", "wall_map", "wall_strokes"):  # nothing of the first PoC is overwritten
        assert f"/cache/{B.NAME}/" in n[f"cache_{name}"].parms["file"].value
    assert f"/renders/{B.NAME}/" in hou.node("/stage/karma_poc").parms["picture"].value
    wrangles = B.vex_wrangles(hou)
    assert len(wrangles) == len(B.VEX_PARMS) - 1  # all but 07, which only render_wide.py adds
    for w in wrangles:  # no VEX in the scene: the snippet is an expression that reads an existing file
        stem = re.search(r"vex/(\w+)\.vfl", w.parm("snippet").expression())[1]
        assert stem in STEMS and w.parm("snippet").value is None
    assert nodes["range"] == (B.POC_START - B.PREROLL, B.POC_START, B.POC_END)
    assert B.write_caches(B.Report(hou), nodes)
    B.render_tests(nodes, 3)
    assert [x[1][0] for x in hou.log if x[0] == "render"] == [1247, 1366, 1486]


def test_one_take_is_safe_and_never_zooms():
    take = C.load_take()
    eye, target, fov = C.tracks()["one_take"]
    assert C.problems(C.report(eye, target, fov)) == []
    assert (take["lens"]["aperture_mm"], take["lens"]["focal_mm"]) == (36, 28) and set(fov) == {fov[0]}
    assert fov[0] == pytest.approx(65.47, abs=0.01) and len(eye) == 2037
    for f, e, t in take["keys"]:
        assert [*eye[f - 1], *target[f - 1]] == pytest.approx([*e, *t])
    speed = [math.dist(a, b) * 60 for a, b in zip(eye[:-1], eye[1:], strict=True)]
    slide, approach, push = max(speed[:360]), max(speed[492:840]), max(speed[840:1614])
    assert slide < 0.25 < approach < push and max(speed[1890:]) == 0  # held back, then the push, then still
    x, _y, _z = C.project(C.HALL["source_pos"], eye, target, fov)
    assert 0.3 < x[:1000].min() and x[:1000].max() < 0.37 and -0.37 < x[1450:].min() and x[1450:].max() < -0.3  # thirds


def test_v04_take_follows_the_sections_of_the_cut():
    eye, target, fov = C.tracks()["v04"]
    assert len(eye) == 3850 and set(fov) == {fov[0]} and fov[0] == pytest.approx(65.47, abs=0.01)
    r = C.report(eye, target, fov)
    assert C.problems(r) == [] and r["source_pos_in_frame"] == r["tf24_pos_in_frame"] == 1
    speed = [math.dist(a, b) * 60 for a, b in zip(eye[:-1], eye[1:], strict=True)]
    slide, push = speed[: 15 * 60], speed[26 * 60 : 47 * 60]
    assert max(slide) < 0.25 and 0.72 < min(push) and 0.8 < sum(push) / len(push) < 0.9 and max(push) < 0.9
    assert max(speed[60 * 60 + 18 :]) == 0  # still from 60.3 s


def test_builder_bakes_the_one_take(monkeypatch, tmp_path):
    hou, _rep, _nodes = _build(monkeypatch, tmp_path)
    eye, target, _ = C.tracks()["one_take"]
    B.build(start=1, end=2037, preroll=390, scene="v03", camera=ROOT / "specs" / "camera_one_take.json")
    cam = hou.node(B.CAM)
    assert (cam.parms["aperture"].value, cam.parms["focal"].value) == (36.0, 28.0)
    keys = cam.parms["tx"].keys
    assert len(keys) == 2037 and keys[1000] == (1001, pytest.approx(eye[1000][0]))
    assert "/renders/v03/tf24_v03." in hou.node("/stage/karma_poc").parms["picture"].value


def test_scene_spec_selects_track_camera_and_exposure(monkeypatch, tmp_path):
    spec = B.load_spec(ROOT / "specs" / "scene_v04.json")
    take = C.load_take(spec["camera"])
    assert spec["end"] == take["end_frame"] == json.loads((ROOT / "specs" / "edit_v04.json").read_text())["frames"]
    hou, _rep, _nodes = _build(monkeypatch, tmp_path)
    (tmp_path / "repo" / "output" / "td_timeline" / "forever_v04_td_60fps.csv").write_text("x")
    B.main(["--spec", str(ROOT / "specs" / "scene_v04.json"), "--intro-floor", "0.05"])
    n = {x.name(): x for x in hou.node(B.OBJ).allSubChildren()}
    ctrl, fade = n["CTRL"].parms, n["fade_flow"].parms
    assert "forever_v04_td_60fps.csv" in ctrl["csv_path"].value[0] and "forever_v04.wav" in ctrl["wav_path"].value[0]
    assert (ctrl["flow_range_db"].value, ctrl["loud_ref_db"].value) == ((18.0,), (-1.74,))
    assert (fade["intro_floor"].value, fade["intro_end_s"].value) == (0.05, 15.2)  # the option wins over the file
    assert "/cache/v04/" in n["cache_particles"].parms["file"].value
    bad = tmp_path / "bad.json"
    bad.write_text('{"flow_rnage_db": 14}')
    with pytest.raises(ValueError):
        B.load_spec(bad)


def test_flow_range_leaves_the_walls_alone(timeline, tmp_path):
    import numpy as np

    t = np.arange(3 * 48000) / 48000
    wav = tmp_path / "t.wav"
    with L.wave.open(str(wav), "wb") as w:
        w.setparams((1, 2, 48000, 0, "NONE", ""))
        w.writeframes((np.sin(2 * np.pi * 440 * t) * 0.28 * 32767).astype("<i2").tobytes())  # RMS -14 dBFS
    wide, tight = (L.control_table(timeline, wav, flow_range_db=r)[0] for r in (18.0, 14.0))
    assert wide["loud"] == tight["loud"] and wide["flow_loud"][-1] == pytest.approx(0.22, abs=0.02)
    assert tight["flow_loud"][-1] < 0.01
    assert wide["flow_loud"][0] < 0.1  # rises from the dark even if the track opens with a hit
    assert L.control_table(timeline, wav, 14.0, -7.0)[0]["flow_loud"][-1] == pytest.approx(0.5, abs=0.02)


def test_track_edit_keeps_the_bar_lines():
    import edit_track as E
    import numpy as np

    x = np.linspace(-0.5, 0.5, 4800)[:, None].repeat(2, 1)
    y = E.join(x, 1000, [[1.0, 2.0], [3.0, None]], 5)
    assert len(y) == 1000 + 1800 and np.array_equal(y[1000:], x[3000:]) and np.array_equal(y[10:990], x[1010:1990])
    assert E.true_peak_db(np.array([[0.0], [0.5], [0.0]])) >= -6.1


def test_builder_reports_what_it_cannot_set(monkeypatch, tmp_path):
    missing = ("mtlxcombine3", "karmarendersettings", "sceneimport::2.0")
    _, rep, _ = _build(monkeypatch, tmp_path, known=False, missing=missing)
    text = "\n".join(rep.manual)
    for word in ("Start Frame", "Integrate Positions", "Trail Length", "Output Picture", "alpha_rgb"):
        assert word in text


def test_rebuild_keeps_a_backup(monkeypatch, tmp_path):
    (tmp_path / "hip").mkdir()
    (tmp_path / "hip" / f"tf24_hybrid_{B.NAME}.hipnc").write_text("edited by hand")
    _build(monkeypatch, tmp_path)
    assert [p.read_text() for p in (tmp_path / "backup").iterdir()] == ["edited by hand"]


def test_the_visual_aid_stays_behind_the_measured_flow():
    p, q = B.VEX_PARMS["00a_emit_spawn"], B.VEX_PARMS["00b_flow_advect"]
    assert 0 <= p["omni_share"] <= 0.2
    assert 0 <= q["omni_flow_gain"] < 1 and 0 <= q["omni_wall_gain"] < 1


def test_poc_range_and_preroll():
    assert 3 * B.FPS <= B.POC_END - B.POC_START + 1 <= 5 * B.FPS
    p = B.VEX_PARMS["00a_emit_spawn"]
    assert 7.0 * p["life_scale"] * 1.3 * B.FPS < B.PREROLL


def test_camera_path_stays_inside():
    h, n = B.HALL, len(B.CAM_KEYS)
    for i in range(n - 1):  # Catmull-Rom, what spline() keys draw
        t0, t1 = B.CAM_KEYS[i][0], B.CAM_KEYS[i + 1][0]
        for s in (k / 20 for k in range(21)):
            pos = []
            for c in range(3):
                v = [B.CAM_KEYS[min(max(j, 0), n - 1)][1][c] for j in range(i - 1, i + 3)]
                t = [B.CAM_KEYS[min(max(j, 0), n - 1)][0] for j in range(i - 1, i + 3)]
                m0 = (v[2] - v[0]) / (t[2] - t[0]) * (t1 - t0)
                m1 = (v[3] - v[1]) / (t[3] - t[1]) * (t1 - t0)
                a, b = v[1], v[2]
                pos.append(
                    (2 * s**3 - 3 * s**2 + 1) * a + (s**3 - 2 * s**2 + s) * m0
                    + (3 * s**2 - 2 * s**3) * b + (s**3 - s**2) * m1
                )  # fmt: skip
            u, w = abs(pos[0] - h["hall_center_x"]), abs(pos[2] - h["hall_center_z"])
            gap = min(h["wall_apothem"] - max(u, w), h["wall_apothem_diag"] - (u + w) / math.sqrt(2), pos[1])
            assert gap > 0.6
            assert math.dist(pos, h["tf24_pos"]) > 1.6  # the TF24 never enters the near fade


@pytest.mark.parametrize("name", list(C.plans()))
def test_full_track_camera_drafts_are_safe(name):
    keys = C.plans()[name]
    assert (keys[0][0], keys[-1][0]) == (1, 2037)
    assert C.problems(C.report(*C.tracks()[name])) == []
    eye, target, fov = C.evaluate(keys, [k[0] for k in keys])
    for k, e, t, a in zip(keys, eye, target, fov, strict=True):  # the curve goes through its keys
        assert [*e, *t, a] == pytest.approx([*k[1], *k[2], k[3]])


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not found")
@pytest.mark.parametrize(("fmt", "code"), [("half", 0), ("float", 1)])
def test_check_exr(tmp_path, fmt, code):
    exr = tmp_path / "a.exr"
    cmd = ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=red:s=64x36", "-frames:v", "1", "-format", fmt]
    subprocess.run([*cmd, str(exr)], check=True)
    assert check_exr.main([str(exr)]) == code


def test_heavy_files_are_ignored():
    text = (ROOT / ".gitignore").read_text()
    for pattern in ("cache/", "renders/", "*.bgeo.sc", "*.exr", "*.mov", "*.wav", "backup/"):
        assert pattern in text.splitlines()
    assert json.loads((ROOT / "specs" / "hall_params.json").read_text())["units"]
