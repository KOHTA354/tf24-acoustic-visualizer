"""Static checks for the TouchDesigner assets in td/ (no TouchDesigner needed)."""

import importlib.util
import math
import py_compile
import re
from pathlib import Path

import pytest

TD = Path(__file__).resolve().parents[1] / "td"


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_network", TD / "build_network.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # td is not importable here, so build() does not run
    return mod


BN = _load_builder()


def _uniforms(glsl: str) -> dict[str, str]:
    return {m[2]: m[1] for m in re.finditer(r"^\s*uniform\s+(\w+)\s+(\w+)\s*;", glsl, re.M)}


def test_all_linked_files_exist():
    for rel in list(BN.SCRIPT_FILES.values()) + list(BN.SHADER_FILES.values()):
        assert (TD / rel).is_file(), rel


@pytest.mark.parametrize("path", sorted(TD.rglob("*.py")), ids=lambda p: str(p.relative_to(TD)))
def test_python_compiles(path):
    py_compile.compile(str(path), doraise=True)


@pytest.mark.parametrize("path", sorted((TD / "shaders").glob("*.glsl")), ids=lambda p: p.name)
def test_glsl_conventions(path):
    src = path.read_text(encoding="utf-8")
    assert not re.search(r"^\s*#version", src, re.M)  # TouchDesigner injects it (Vulkan / MoltenVK)
    assert "void main()" in src
    assert src.count("{") == src.count("}")
    if path.name.endswith("_pixel.glsl"):
        assert "TDOutputSwizzle" in src
        assert "TD_NUM_COLOR_BUFFERS" in src


def test_sim_uniforms_match_shader():
    declared = _uniforms((TD / "shaders" / "sim_pixel.glsl").read_text(encoding="utf-8"))
    built = dict(BN.SIM_UNIFORMS)
    assert set(built) == set(declared)
    width = {"float": 1, "vec2": 2, "vec3": 3, "vec4": 4}
    for name, exprs in built.items():
        assert len(exprs) == width[declared[name]], name


def test_material_uniforms_match_shaders():
    fog = {n for n, _ in BN.FOG_UNIFORMS}
    expected = {  # shader -> samplers + uniforms the builder provides (Samplers / Vectors pages)
        "points_vertex": {"sCol", "uFlow"} | fog,
        "streaks_vertex": {"sCol", "sStreak", "uFlow"} | fog,
        "hits_vertex": {"sHit", "uHitA", "uStroke", "uHall", "uCeil"} | fog,
        "lines_vertex": {"uLine"} | fog,
    }
    for shader, names in expected.items():
        assert set(_uniforms((TD / "shaders" / f"{shader}.glsl").read_text(encoding="utf-8"))) == names, shader
    src = (TD / "build_network.py").read_text(encoding="utf-8")
    assert '("uHitA", [f"parent().par.Wallglow * ({WALLS})"])' in src and '"lines_vertex"' in src
    for shader in expected:  # every fog user computes the same depth fade
        text = (TD / "shaders" / f"{shader}.glsl").read_text(encoding="utf-8")
        assert "float fogFactor(vec4 worldPos)" in text
        assert "TDWorldToCam" not in text  # not provided by TD 2025 (compile error); use uTDMats[].camInverse


def test_minimal_look_parameters():
    rp = {p[2]: p for p in BN.ROOT_PARS}
    assert 0.05 <= rp["Hallbase"][4] <= 0.10  # architecture lines stay near-invisible
    assert 0.0 < rp["Fog"][4] <= 1.0 and 0.0 < rp["Wallglow"][4] <= 1.0 and rp["Wallhold"][4] > 0.0
    assert rp["Hud"][1] == "toggle" and rp["Hud"][4] is True
    alphas = {g: a for g, _, a, _ in BN.LINE_GEOS}
    assert alphas["geo_room"] == f"parent().par.Hallbase * ({BN.WALLS})"
    assert "KICK" in alphas["geo_tf24"] and "** 2" in alphas["geo_tf24"]  # sharp flash on the direct sound
    assert 0.5 <= rp["Sourceglow"][4] <= 1.5 and rp["Sourceglow"][0] == "Look"
    src = alphas["geo_src"]  # source pulses with the dry audio (LOUD) and attacks (KICK), scaled by Sourceglow
    assert "par.Sourceglow" in src and "op('LOUD')['loud']" in src and "KICK" in src and "par.Markers" in src
    assert set(BN.HUD_CORNERS) == {"hud_tl", "hud_tr", "hud_bl", "hud_br"}
    assert set(BN.HUD_CORNERS) == set(_load_script("hud").CORNERS)


def test_wall_strokes_have_their_own_longer_afterglow():
    rp = {p[2]: p[4] for p in BN.ROOT_PARS}
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    # the long afterglow is in world space (Wallhold, sim hit energy): strokes stay put on the walls while the
    # camera orbits; the screen-space feedback stays short so it cannot smear them into blobs
    assert rp["Wallhold"] >= 1.0 and rp["Wallafterglow"] <= sp["Traildecay"]
    assert 0.0 <= rp["Wallafterglow"] < 1.0 and 0.2 <= rp["Wallstroke"] <= 1.5
    src = (TD / "build_network.py").read_text(encoding="utf-8")
    assert '"render_hits", hit_geos' in src and '(hit_geos if gname == "geo_hits" else geos)' in src
    assert 'expr="parent().par.Wallafterglow"' in src and 'menu=("Add", "add")' in src
    shader = (TD / "shaders" / "hits_vertex.glsl").read_text(encoding="utf-8")
    assert "vec4 surfaceTangent(vec3 p)" in shader and "tng = vec3(-n.y, 0.0, n.x)" in shader  # along the wall
    assert "mix(uStroke.y, 1.0, st.w)" in shader and 0.0 <= rp["Floorglow"] < 1.0  # walls brighter than floor
    assert "flat" not in shader.replace("// ", "")  # GLSL keyword: must not be used as a name
    sim = (TD / "shaders" / "sim_pixel.glsl").read_text(encoding="utf-8")
    normals = re.findall(r"if \(i == \d\) return (vec2\([^)]*\));", sim)
    assert normals == re.findall(r"if \(i == \d\) return (vec2\([^)]*\));", shader)  # same wall order as the sim


class _Num(float):
    """A TD numeric parameter stand-in: usable in arithmetic and as par.eval()."""

    def eval(self):
        return float(self)


class _Menu(str):
    def eval(self):
        return str(self)


def _eval_td(expr, t, rp, end_frame):
    """Evaluate one of our camera TD expressions with stand-ins for parent().par and me.time."""
    import math
    import types

    par = types.SimpleNamespace(
        **{k: _Menu(v[0]) if isinstance(v, tuple) else _Num(v) for k, v in rp.items() if k.startswith("Orbit")}
    )
    time = types.SimpleNamespace(seconds=t, start=1, end=end_frame, rate=60)
    env = {"math": math, "parent": lambda: types.SimpleNamespace(par=par), "me": types.SimpleNamespace(time=time)}
    return eval(expr, env)  # noqa: S307 - our own expression text


def test_camera_expressions_match_orbit_pose():
    """The TD expressions (pivot angle, height, radius, drift) give exactly the pose the framing tests check."""
    import math

    import numpy as np

    rp = {p[2]: p[4] for p in BN.ROOT_PARS}
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    mic = sp["Mic"]
    for end_frame in (2037, 60 * 180):
        track_s = end_frame / 60
        for t in (0.0, 5.3, 17.0, 33.9, 101.2):
            ang = math.radians(_eval_td(BN.ORBIT_A, t, rp, end_frame))
            local = np.array(
                [
                    _eval_td(BN.drift_expr("x"), t, rp, end_frame),
                    _eval_td(f"{BN.ORBIT_Y} + {BN.drift_expr('y')}", t, rp, end_frame),
                    _eval_td(f"{BN.ORBIT_R} + {BN.drift_expr('z')}", t, rp, end_frame),
                ]
            )
            eye = (
                mic[0] + local[0] * math.cos(ang) + local[2] * math.sin(ang),
                local[1],
                mic[2] - local[0] * math.sin(ang) + local[2] * math.cos(ang),
            )
            want = BN.orbit_pose(t, rp, mic, sp["Src"], track_s)[0]
            assert eye == pytest.approx(want, abs=1e-9), (end_frame, t)


def test_height_cycle_fits_the_track():
    rp = {p[2]: p[4] for p in BN.ROOT_PARS}
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    assert rp["Orbitfit"][0] == "fit"
    assert BN.height_period(rp, 33.95) == pytest.approx(33.95)  # short track: one full low <-> high cycle
    assert BN.height_period(rp, 180.0) == pytest.approx(180.0 / 4)  # whole cycles close to Orbitperiod (40 s)
    assert BN.height_period(dict(rp, Orbitfit=("free", "fit")), 33.95) == rp["Orbitperiod"]
    for track_s in (33.95, 180.0):
        top = rp["Orbitheight"] + rp["Orbitbob"]
        still = dict(rp, Orbitdrift=0.0)
        start = BN.orbit_pose(0.0, still, sp["Mic"], sp["Src"], track_s)[0][1]
        end = BN.orbit_pose(track_s, still, sp["Mic"], sp["Src"], track_s)[0][1]
        assert start == pytest.approx(top) and end == pytest.approx(top)  # opens and ends on the overview
    still = dict(rp, Orbitdrift=0.0)
    low = BN.orbit_pose(33.95 / 2, still, sp["Mic"], sp["Src"], 33.95)[0][1]
    assert low == pytest.approx(rp["Orbitheight"] - rp["Orbitbob"])  # the low oblique view half way


def test_playback_opens_on_a_warm_hall():
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    assert sp["Prewarm"] == 1.0
    warm = dict(BN.SIM_UNIFORMS)["uWarm"]
    assert "Prewarm" in warm[0] and "me.time.frame < 1.5" in warm[0]  # first timeline frame only (start and loops)
    # the first CSV rows have ~0 emission (the smoothing starts from 0): warm up to the track's mean instead
    assert [w.count("emission_" + b) for w, b in zip(warm[1:], ("1k", "2k", "4k"), strict=True)] == [2, 2, 2]
    assert all("numSamples" in w and "me.time.frame < 1.5" in w for w in warm[1:])
    sim = (TD / "shaders" / "sim_pixel.glsl").read_text(encoding="utf-8")
    assert "uniform vec4  uWarm;" in sim and "pick(uWarm.yzw, band) * uSpawn.x * life" in sim
    assert "qL / (1.0 + qL)" in sim  # steady-state share of live particles
    assert "age = rnd(seed + 67u) * life * 0.95;" in sim and "(1.0 - exp(-dragK * age)) / dragK" in sim


def test_post_keeps_strokes_crisp_and_the_source_marker_readable():
    rp = {p[2]: p[4] for p in BN.ROOT_PARS}
    src = (TD / "build_network.py").read_text(encoding="utf-8")
    assert '"bloom_plus_hits"' in src and "trail_plus_hits" not in src  # strokes join after the bloom
    assert BN.MARK_GEOS == ("geo_src",) and '"render_marks", mark_geos' in src
    assert 'menu=("Subtract", "subtract")' in src and 0.0 < rp["Markeroutline"] <= 1.0
    assert '_top_format(b, cut, "8-bit fixed (RGBA)")' in src  # clamp at 0 so the marker shows on its dark ring
    hits = (TD / "shaders" / "hits_vertex.glsl").read_text(encoding="utf-8")
    assert "uniform vec3  uStroke;" in hits and "smoothstep(0.25 * uStroke.z, uStroke.z, facing)" in hits
    assert 0.1 <= rp["Grazefade"] <= 0.6


def test_hud_and_flash_are_toned_down():
    rp = {p[2]: p[4] for p in BN.ROOT_PARS}
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    assert 0.15 <= rp["Hudbright"] <= 0.25  # ~40-60 / 255: quieter than the scene, still readable
    assert 3.5 <= sp["Flashgain"] <= 5.0  # newborn particles only (strobe is checked by tf24-av-check)
    # the whole-hall exposure eases in over ~0.15 s (kick drums no longer strobe the hall); the flow particles are
    # lifted to keep the overall brightness
    assert sp["Loudrise"] >= 0.12 and rp["Flowgain"] >= 2.0


def test_height_fog_darkens_toward_the_floor():
    rp = {p[2]: p[4] for p in BN.ROOT_PARS}
    assert 0.0 < rp["Heightfog"] <= 0.5 and rp["Heightfogh"] > 1.2  # the source / TF24 height stays partly lit
    outside = BN.by_view("parent().par.Heightfog", "0.4 * parent().par.Heightfog")  # weaker inside the hall
    assert dict(BN.FOG_UNIFORMS)["uFogH"] == [outside, "parent().par.Heightfogh"]
    for shader in ("points_vertex", "streaks_vertex", "hits_vertex", "lines_vertex"):
        text = (TD / "shaders" / f"{shader}.glsl").read_text(encoding="utf-8")
        assert "1.0 - uFogH.x * (1.0 - smoothstep(0.0, max(uFogH.y, 1e-3), worldPos.y))" in text, shader
        assert "return depth * height * mix(1.0, near, uNear.y);" in text, shader


def test_flow_gain_brightens_only_the_flow_particles():
    rp = {p[2]: p[4] for p in BN.ROOT_PARS}
    assert 1.0 < rp["Flowgain"] <= 3.0
    inside = "parent().par.Flowgain * parent().par.Interiorgain"
    assert BN.FLOW_UNIFORM == ("uFlow", [BN.by_view("parent().par.Flowgain", inside)])
    for shader in ("points_vertex", "streaks_vertex"):
        assert "c.a * uFlow" in (TD / "shaders" / f"{shader}.glsl").read_text(encoding="utf-8"), shader
    hits = (TD / "shaders" / "hits_vertex.glsl").read_text(encoding="utf-8")
    assert "uFlow" not in hits  # wall strokes keep their own brightness (Wallglow)
    # the wall stroke look approved in edaa67f stays as it was
    assert (rp["Wallglow"], rp["Floorglow"]) == (0.6, 0.3)


def test_base_level_is_lifted():
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    assert 0.3 <= sp["Levelfloor"] <= 0.45  # quiet passages stay readable (contrast is checked by tf24-av-check)
    assert sp["Openfloor"] > sp["Levelfloor"] and 1.5 <= sp["Opengain"] <= 3.0
    assert 0.0 < sp["Wallfloor"] <= 0.3


def test_opening_lift_holds_then_eases_out():
    """The opening lift (uOpen.x) is 1 for Openhold s, then smoothstep-eases to 0 over Openfade s (no jump)."""
    import types

    import numpy as np

    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    scene = types.SimpleNamespace(par=types.SimpleNamespace(**{k: sp[k] for k in ("Openhold", "Openfade")}))

    def lift(t):
        me = types.SimpleNamespace(time=types.SimpleNamespace(seconds=t))
        return eval(BN.OPEN_LIFT, {"op": lambda _name: scene, "me": me})  # noqa: S307 - our own expression

    hold, fade = sp["Openhold"], sp["Openfade"]
    assert lift(0.0) == 1.0 and lift(hold) == 1.0 and lift(hold + fade) == 0.0 and lift(60.0) == 0.0
    v = np.array([lift(t) for t in np.arange(0.0, hold + fade + 1.0, 1 / 60)])
    assert (np.diff(v) <= 1e-12).all() and np.abs(np.diff(v)).max() < 1.6 / (fade * 60)  # smooth, monotone
    names = dict(BN.SIM_UNIFORMS)["uOpen"]
    assert names[0] == BN.OPEN_LIFT and names[1:] == [BN.S + n for n in ("Openfloor", "Opengain", "Wallfloor")]
    src = (TD / "shaders" / "sim_pixel.glsl").read_text(encoding="utf-8")
    assert "max(uDyn.y, uOpen.x * uOpen.y)" in src and "mix(1.0, uOpen.z, uOpen.x)" in src and "uOpen.w)" in src


def test_hud_azimuth_elevation_follow_tf24_convention():
    hud = _load_script("hud")
    assert hud.az_el(1, 0, 0) == pytest.approx((0.0, 0.0))  # front
    assert hud.az_el(0, 1, 0) == pytest.approx((90.0, 0.0))  # right = clockwise from above
    assert hud.az_el(-1, 0, 0) == pytest.approx((180.0, 0.0))
    assert hud.az_el(0, -1, 0) == pytest.approx((270.0, 0.0))  # left
    assert hud.az_el(0, 0, 2)[1] == pytest.approx(90.0)  # up
    assert hud.strongest({"1k": 0.2, "2k": 0.5, "4k": 0.9}) == "4k"
    assert hud.strongest({"1k": 0.5, "2k": 0.5, "4k": 0.1}) == "2k"
    text = hud.lines("forever_test", 1234.5, 75, 2037, "2k", 123.45, -12.3, 0.5, 12345)
    assert text["hud_tr"].startswith("T 0001234.5 MS") and "AZ 123.5" in text["hud_bl"] and "EL -12.3" in text["hud_bl"]
    assert text["hud_br"].endswith("0012345") and "FOREVER_TEST" in text["hud_tl"]


def test_source_marker_rings_face_the_tf24():
    mk = _load_script("markers_sop")
    src, mic = (0.0, 1.2, -8.0), (0.0, 1.2, 0.0)
    flat, face = mk.source_marker(src, mic)
    assert all(abs(p[1] - 1.2) < 1e-9 for p in flat)  # horizontal ring around the source
    assert all(abs(math.dist(p, src) - mk.SRC_RING) < 1e-9 for p in flat)
    centre = (0.0, 1.2, -8.0 + mk.SRC_FACE_OFFSET)  # in front of the source, toward the TF24
    assert all(abs(math.dist(p, centre) - mk.SRC_FACE) < 1e-9 for p in face)
    assert all(abs(p[2] - centre[2]) < 1e-9 for p in face)  # plane perpendicular to src -> mic
    assert flat[0] == pytest.approx(flat[-1]) and face[0] == pytest.approx(face[-1])  # closed


def test_reticle_points_along_strongest_direction():
    mk = _load_script("markers_sop")
    assert mk.strongest_band({"1k": 0.1, "2k": 0.3, "4k": 0.8}) == "4k"
    line, tick = mk.reticle((0.0, 1.2, 0.0), (0.0, 0.0, -2.0), 1.0)  # unnormalised input
    assert line[0] == (0.0, 1.2, 0.0) and line[1] == pytest.approx((0.0, 1.2, -3.2))  # 0.8 + 2.4 * level
    mid = [(a + b) / 2 for a, b in zip(*tick, strict=True)]
    assert mid == pytest.approx(line[1])


def test_ctrl_channels_cover_sim_uniforms_and_use_td_axes():
    names = {n for n, _ in BN.CTRL_CHANNELS}
    for _, exprs in BN.SIM_UNIFORMS:
        for ex in exprs:
            for ch in re.findall(r"op\('CTRL'\)\['(\w+)'\]", ex):
                assert ch in names, ch
    ctrl = dict(BN.CTRL_CHANNELS)
    for b in ("1k", "2k", "4k"):  # TF24 [front, right, up] -> TD [X=right, Y=up, Z=-front]
        assert "dir_y_" + b in ctrl[f"dir{b}_x"]
        assert "dir_z_" + b in ctrl[f"dir{b}_y"]
        assert ctrl[f"dir{b}_z"].startswith("-") and "dir_x_" + b in ctrl[f"dir{b}_z"]


def test_scene_parameters():
    names = [p[2] for p in BN.SCENE_PARS]
    assert len(names) == len(set(names))
    for required in ("Hallcx", "Hallcz", "Hallr", "Halla", "Ceiling", "Src", "Mic"):
        assert required in names
    for name in names:  # TouchDesigner custom parameter names: capitalised, then lowercase/digits only
        assert re.fullmatch(r"[A-Z][a-z0-9]*", name), name


def test_root_camera_parameters():
    pars = {p[2]: p for p in BN.ROOT_PARS}
    for name in pars:
        assert re.fullmatch(r"[A-Z][a-z0-9]*", name), name
    assert not set(pars) & {p[2] for p in BN.SCENE_PARS}
    modes = pars["Cammode"][4]
    assert modes[0] == "orbit"  # default
    assert set(modes) == set(BN.CAMERA_OPS) and {"orbit", "manual"} <= set(modes)
    assert pars["Orbitspeed"][4] == 6.0
    assert pars["Orbitradius"][4] == 30.0
    assert pars["Orbitheight"][4] == 11.0
    assert pars["Camfov"][4] == 60.0
    assert pars["Orbitclock"][4][0] == "timeline"  # same framing on every playback / recording
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    rp = {p[2]: p[4] for p in BN.ROOT_PARS}
    still = dict(rp, Orbitdrift=0.0)  # the aim point without the floating drift
    assert BN.orbit_pose(0.0, still, sp["Mic"], sp["Src"])[1] == pytest.approx(BN.ORBIT_TARGET)


def test_root_track_parameters_match_prepare_track_outputs(tmp_path):
    from tf24_td.prepare_track import td_relative

    pars = {p[2]: p for p in BN.ROOT_PARS}
    assert BN.ROOT_PARS[0][0] == "Track"  # first page on /project1/tf24
    assert pars["Audiofile"][1] == "file" and pars["Csvfile"][1] == "file"
    assert {"Avoffset", "Applytimeline"} <= set(pars)
    # defaults = exactly what `tf24-prepare-track --out-name <DEFAULT_TRACK>` prints for TouchDesigner
    name = BN.DEFAULT_TRACK
    dry = tmp_path / "data" / "raw" / "music" / f"{name}.wav"  # speakers play the dry source
    csv = tmp_path / "output" / "td_timeline" / f"{name}_td_{BN.FPS}fps.csv"  # particles: convolved
    assert pars["Audiofile"][4] == td_relative(dry, tmp_path)
    assert pars["Csvfile"][4] == td_relative(csv, tmp_path)


def test_sync_operators_follow_track_parameters():
    src = (TD / "build_network.py").read_text(encoding="utf-8")
    assert "parent().par.Csvfile.eval()" in src
    assert "parent().par.Audiofile.eval()" in src
    assert "Trackname" not in src
    assert "ROOT_PARS[" not in src  # look parameters up by name: page order changes
    parexec = (TD / "scripts" / "track_parexec.py").read_text(encoding="utf-8")
    assert "apply_timeline" in parexec and "paired_csv" in parexec


def _load_script(name):
    spec = importlib.util.spec_from_file_location(name, TD / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_paired_csv_finds_matching_timeline(tmp_path):
    ts = _load_script("timeline_sync")
    td_dir = tmp_path / "td"
    td_dir.mkdir()
    csv = tmp_path / "output" / "td_timeline" / "song_td_60fps.csv"
    csv.parent.mkdir(parents=True)
    csv.write_text("frame\n0\n")
    # relative (as stored by the builder) stays relative; absolute (file dialog) stays absolute
    rel_csv = "../output/td_timeline/song_td_60fps.csv"
    assert ts.paired_csv("../data/raw/music/song.wav", str(td_dir)) == rel_csv  # dry source (default)
    assert ts.paired_csv("../data/processed/song_stereo.wav", str(td_dir)) == rel_csv  # convolved
    absolute = (tmp_path / "data" / "raw" / "music" / "song.wav").as_posix()
    assert ts.paired_csv(absolute, str(td_dir)) == csv.as_posix()
    # no CSV yet / not a pipeline output -> leave Csvfile alone
    assert ts.paired_csv("../data/processed/other_stereo.wav", str(td_dir)) is None
    assert ts.paired_csv("../data/processed/song.wav", str(td_dir)) is None
    assert ts.paired_csv("../data/raw/song.wav", str(td_dir)) is None
    assert ts.paired_csv("/music/song_stereo.wav", str(td_dir)) is None


def _rotate_xyz(v, rx, ry):
    """Apply TD rotate order XYZ (X first, then Y) to a vector."""
    import math

    ax, ay = math.radians(rx), math.radians(ry)
    x, y, z = v
    y, z = y * math.cos(ax) - z * math.sin(ax), y * math.sin(ax) + z * math.cos(ax)
    x, z = x * math.cos(ay) + z * math.sin(ay), -x * math.sin(ay) + z * math.cos(ay)
    return x, y, z


def test_manual_camera_faces_tf24():
    eye, tgt = BN.MANUAL_CAM_POS, BN.ORBIT_TARGET
    r = BN.ROOT_PARS
    radius = next(p[4] for p in r if p[2] == "Orbitradius")
    height = next(p[4] for p in r if p[2] == "Orbitheight")
    assert eye[1] == height and (eye[0] ** 2 + eye[2] ** 2) ** 0.5 == pytest.approx(radius, abs=0.05)
    rx, ry = BN.look_rotation(eye, tgt)
    fwd = _rotate_xyz((0.0, 0.0, -1.0), rx, ry)  # TD cameras look down -Z
    d = [t - e for e, t in zip(eye, tgt, strict=True)]
    n = sum(c * c for c in d) ** 0.5
    assert fwd == pytest.approx([c / n for c in d], abs=1e-9)


def _frame_extent(eye, target, fov_deg, aspect=16 / 9):
    """Largest |NDC| coordinate of the 16 hall corners seen from `eye` looking at `target`."""
    import math

    import numpy as np

    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    cx, cz, r, a, ceil = sp["Hallcx"], sp["Hallcz"], sp["Hallr"], sp["Halla"], sp["Ceiling"]
    oct2 = [(r, a), (a, r), (-a, r), (-r, a), (-r, -a), (-a, -r), (a, -r), (r, -a)]
    pts = np.array([[cx + x, y, cz + z] for x, z in oct2 for y in (0.0, ceil)])
    eye, target = np.asarray(eye, float), np.asarray(target, float)
    f = (target - eye) / np.linalg.norm(target - eye)
    rt = np.cross(f, [0.0, 1.0, 0.0])
    rt /= np.linalg.norm(rt)
    up = np.cross(rt, f)
    d = pts - eye
    depth = d @ f
    assert (depth > 0.1).all()
    th = math.tan(math.radians(fov_deg) / 2)  # TD Camera: horizontal FOV
    tv = th / aspect
    return max(np.max(np.abs(d @ rt / depth)) / th, np.max(np.abs(d @ up / depth)) / tv)


def _ndc(eye, target, fov_deg, pts, aspect=16 / 9):
    import math

    import numpy as np

    eye, target = np.asarray(eye, float), np.asarray(target, float)
    f = (target - eye) / np.linalg.norm(target - eye)
    rt = np.cross(f, [0.0, 1.0, 0.0])
    rt /= np.linalg.norm(rt)
    up = np.cross(rt, f)
    d = np.atleast_2d(np.asarray(pts, float)) - eye
    th = math.tan(math.radians(fov_deg) / 2)
    return np.c_[d @ rt / (d @ f) / th, d @ up / (d @ f) / (th / aspect)]


def test_default_cameras_frame_hall():
    """Orbit (every angle, every drift height) and manual start frame the whole hall with >= 10 % margin,
    and keep the source and the TF24 in the middle half of the frame (no thin band at the edge)."""
    import numpy as np

    rp = {p[2]: p[4] for p in BN.ROOT_PARS}
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    for t in np.arange(0.0, 600.0, 0.25):  # 10 min: every angle x height x breathing x drift phase
        for track_s in (None, 33.95):
            eye, tgt = BN.orbit_pose(t, rp, sp["Mic"], sp["Src"], track_s)
            fov = BN.orbit_fov(t, rp, track_s)
            assert _frame_extent(eye, tgt, fov) <= 0.88, t
            assert np.abs(_ndc(eye, tgt, fov, [sp["Src"], sp["Mic"]])).max() <= 0.5, t
    assert _frame_extent(BN.MANUAL_CAM_POS, BN.ORBIT_TARGET, rp["Camfov"]) <= 0.90
    lo, hi = rp["Orbitheight"] - rp["Orbitbob"], rp["Orbitheight"] + rp["Orbitbob"]
    assert 4.5 <= lo <= 5.5 and 16.0 <= hi <= 18.0  # low oblique view (floor / ceiling reflections) <-> overview
    assert 35.0 <= rp["Orbitperiod"] <= 45.0


def test_orbit_lingers_at_quarter_views_and_moves_smoothly():
    """Faster past the front / side of the source -> TF24 axis, slower around 45 deg; no jumps or jitter."""
    import math

    import numpy as np

    rp = {p[2]: p[4] for p in BN.ROOT_PARS}
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    assert 0.2 <= rp["Orbitease"] <= 0.6 and 0.0 < rp["Orbitdrift"] <= 1.0 and 0.0 < rp["Orbitbreath"] <= 2.5
    mic = sp["Mic"]
    dt = 1 / 60
    ts = np.arange(0.0, 360.0 / rp["Orbitspeed"], dt)
    poses = [BN.orbit_pose(t, rp, mic, sp["Src"]) for t in ts]
    eyes = np.array([e for e, _ in poses])
    ang = np.unwrap(np.arctan2(eyes[:, 0] - mic[0], eyes[:, 2] - mic[2]))
    rate = np.degrees(np.diff(ang)) / dt
    deg = np.degrees(ang[:-1]) % 90.0
    on_axis = rate[(deg < 5) | (deg > 85)].mean()
    quarter = rate[np.abs(deg - 45) < 5].mean()
    assert on_axis > 1.5 * quarter  # lingers on the quarter views
    assert abs(np.degrees(ang[-1] - ang[0]) - 360.0) < 2.0  # same average turn rate as before
    # smooth: per-frame eye step < 0.15 m and the step changes by < 1 mm frame to frame (no shake)
    step = np.diff(eyes, axis=0)
    assert np.linalg.norm(step, axis=1).max() < 0.15
    assert np.linalg.norm(np.diff(step, axis=0), axis=1).max() < 1e-3
    radius = np.hypot(eyes[:, 0] - mic[0], eyes[:, 2] - mic[2])
    assert radius.max() - radius.min() > 2.0  # the radius breathes (parallax)
    assert math.isclose(BN.orbit_pose(0.0, dict(rp, Orbitdrift=0.0), mic, sp["Src"])[1][1], rp["Orbitaim"])


def test_preset_cameras_frame_hall():
    rp = {p[2]: p[4] for p in BN.ROOT_PARS}
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    for name, (eye, tgt) in BN.CAMERA_PRESETS.items():
        assert _frame_extent(eye, tgt, rp["Camfov"]) <= 0.93, name
        src, mic = _ndc(eye, tgt, rp["Camfov"], [sp["Src"], sp["Mic"]])
        assert max(abs(src).max(), abs(mic).max()) <= 0.5, name
    src, mic = _ndc(*BN.CAMERA_PRESETS["plan"], rp["Camfov"], [sp["Src"], sp["Mic"]])
    assert src[0] < mic[0]  # plan: the fan reads left (source) -> right (TF24) across the wide frame


def ORBIT_T_IN(expr):
    return BN.ORBIT_T in expr


def test_orbit_drift_expression_matches_python_mirror():
    import math

    for axis in "xyz":
        expr = BN.drift_expr(axis, 0.4, 2.0).replace(BN.ORBIT_T, "T").replace("parent().par.Orbitdrift", "D")
        for t in (0.0, 3.7, 41.0, 123.4):
            got = eval(expr, {"math": math, "T": t, "D": 0.6})  # noqa: S307 - our own expression text
            assert got == pytest.approx(0.4 * 0.6 * BN._drift_value(axis, t, 2.0))


def test_orbit_expressions_follow_the_clock_and_drift():
    src = (TD / "build_network.py").read_text(encoding="utf-8")
    assert 'b.set(piv, "ry", expr=ORBIT_A)' in src and "{ORBIT_Y} + {drift_expr('y')}" in src
    assert "{ORBIT_R} + {drift_expr('z')}" in src
    assert "Orbitease" in BN.ORBIT_A and "Orbitbreath" in BN.ORBIT_R
    assert "parent().par.Orbitdrift" in BN.drift_expr("x") and ORBIT_T_IN(BN.drift_expr("y"))
    assert "me.time.seconds" in BN.ORBIT_T and "absTime.seconds" in BN.ORBIT_T and "Orbitclock" in BN.ORBIT_T
    assert "Orbitbob" in BN.ORBIT_Y and "math.cos" in BN.ORBIT_Y and BN.ORBIT_PERIOD in BN.ORBIT_Y
    assert "parent().par.Orbitlead" in src and "parent().par.Orbitaim" in src


def _nav():
    spec = importlib.util.spec_from_file_location("manual_nav", TD / "scripts" / "manual_nav.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_manual_nav_forward_matches_look_rotation():
    nav = _nav()
    rx, ry = BN.look_rotation(BN.MANUAL_CAM_POS, BN.ORBIT_TARGET)
    assert nav.forward(rx, ry) == pytest.approx(_rotate_xyz((0.0, 0.0, -1.0), rx, ry), abs=1e-9)


def _focus(nav, pos, rot, dist):
    return [p + dist * f for p, f in zip(pos, nav.forward(*rot), strict=True)]


def test_manual_nav_tumble_and_zoom_keep_focus():
    nav = _nav()
    pos = BN.MANUAL_CAM_POS
    rot = BN.look_rotation(pos, BN.ORBIT_TARGET)
    dist = sum((a - b) ** 2 for a, b in zip(pos, BN.ORBIT_TARGET, strict=True)) ** 0.5
    assert _focus(nav, pos, rot, dist) == pytest.approx(BN.ORBIT_TARGET, abs=1e-9)

    p2, r2, d2 = nav.step(pos, rot, dist, 0.1, -0.05, "left")  # tumble: orbit around the focus
    assert d2 == dist and r2 != rot
    assert _focus(nav, p2, r2, d2) == pytest.approx(BN.ORBIT_TARGET, abs=1e-9)

    p3, r3, d3 = nav.step(pos, rot, dist, 0.0, 0.2, "right")  # drag up = zoom in
    assert d3 < dist and r3 == rot
    assert _focus(nav, p3, r3, d3) == pytest.approx(BN.ORBIT_TARGET, abs=1e-9)

    _, r4, d4 = nav.step(pos, (88.0, 0.0), dist, 0.0, 1.0, "left")  # pitch is clamped
    assert r4[0] == nav.PITCH_LIMIT and d4 == dist


def test_manual_nav_pan_moves_camera_and_focus_together():
    nav = _nav()
    pos = BN.MANUAL_CAM_POS
    rot = BN.look_rotation(pos, BN.ORBIT_TARGET)
    p2, r2, d2 = nav.step(pos, rot, 14.0, 0.1, 0.0, "middle")
    assert r2 == rot and d2 == 14.0
    shift = [b - a for a, b in zip(pos, p2, strict=True)]
    fshift = [b - a for a, b in zip(_focus(nav, pos, rot, 14.0), _focus(nav, p2, r2, d2), strict=True)]
    assert shift == pytest.approx(fshift, abs=1e-9)
    assert sum(s * f for s, f in zip(shift, nav.forward(*rot), strict=True)) == pytest.approx(0.0, abs=1e-9)


def _sop_module(name):
    spec = importlib.util.spec_from_file_location(name, TD / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Par:
    def __init__(self, v):
        self.v = v

    def eval(self):
        return self.v


class _Scene:
    class par:  # noqa: N801
        Hallcx, Hallcz, Hallr, Halla = _Par(0.5), _Par(0.0), _Par(11.5), _Par(2.59)


def test_hall_octagon_matches_shader_walls():
    ring = _sop_module("hall_sop").octagon(_Scene)
    assert len(ring) == 8
    r, a = 11.5, 2.59
    d = (r + a) / 2**0.5  # diagonal wall distance used by sim_pixel.glsl (uHall.w)
    for x, z in ring:
        u, w = x - 0.5, z - 0.0
        assert max(abs(u), abs(w)) == pytest.approx(r)  # every corner lies on an axis-aligned wall
        assert (abs(u) + abs(w)) / 2**0.5 == pytest.approx(d)  # ... and on a diagonal wall


def test_floor_reflection_point():
    q = _sop_module("markers_sop").floor_reflection_point((0.0, 1.2, -8.0), (0.0, 1.2, 0.0))
    assert q == pytest.approx((0.0, 0.0, -4.0))


def test_dynamics_parameters_and_kick_channels():
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    dyn = ("Lifescale", "Levelfloor", "Levelgamma", "Flashgain", "Kickspeed", "Kicklag", "Traildecay")
    for name in dyn + ("Loudweight", "Loudrange"):
        assert name in sp
    assert 0.0 < sp["Lifescale"] <= 1.0 and 0.0 <= sp["Levelfloor"] < 1.0 and 0.0 < sp["Traildecay"] < 1.0
    assert sp["Drag"] >= 0.5  # particles slow down and fade instead of filling the hall
    kicks = {n for n, _ in BN.KICK_CHANNELS}
    assert kicks == {"kick1k", "kick2k", "kick4k"}
    for _, exprs in BN.SIM_UNIFORMS:
        for ex in exprs:
            for ch in re.findall(r"op\('KICK'\)\['(\w+)'\]", ex):
                assert ch in kicks, ch
    for _, ex in BN.KICK_CHANNELS:  # emission minus its lagged copy, never negative, capped at 1
        assert "emit_lag" in ex and "max(0.0" in ex and ex.startswith("min(1.0")
    src = (TD / "build_network.py").read_text(encoding="utf-8")
    assert "par.Traildecay" in src and "lagCHOP" in src
    # exposure follows the audio that is actually played (audio_in -> RMS -> dB over Loudrange)
    assert "audio_mono" in BN.LOUD_EXPR and "Loudrange" in BN.LOUD_EXPR and "log10" in BN.LOUD_EXPR
    assert dict(BN.SIM_UNIFORMS)["uLoud"][0] == "float(op('LOUD')['loud'])"


def test_attack_flash_is_scoped_to_newborn_particles():
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    assert 0.1 <= sp["Flashage"] <= 0.5
    assert 0.0 < sp["Loudrise"] < sp["Loudfall"]  # exposure eases in and falls slowly: no per-beat pumping
    assert dict(BN.SIM_UNIFORMS)["uFlash"][0] == "op('scene').par.Flashage"
    shader = (TD / "shaders" / "sim_pixel.glsl").read_text(encoding="utf-8")
    assert "exp(-age / max(uFlash.x" in shader and "uDyn.w * kick * fresh" in shader
    src = (TD / "build_network.py").read_text(encoding="utf-8")
    assert 'S + "Loudrise"' in src and 'S + "Loudfall"' in src


def test_low_view_is_close_wide_and_front_oblique():
    """The low point of the height cycle: 4-6 m high, closer and wider than the overview, looking at the
    source -> TF24 pair from the front oblique (45 deg off the axis, on the TF24 side), and the camera stays low
    for a good share of the cycle."""
    import math

    import numpy as np

    rp = {p[2]: p[4] for p in BN.ROOT_PARS}
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    mic, src = sp["Mic"], sp["Src"]
    still = dict(rp, Orbitdrift=0.0)
    for track_s in (33.95, 180.0):
        per = BN.height_period(rp, track_s)
        top, _ = BN.orbit_pose(0.0, still, mic, src, track_s)
        low, _ = BN.orbit_pose(per / 2, still, mic, src, track_s)
        assert 4.0 <= low[1] <= 6.0 and top[1] >= 16.0
        r_top, r_low = math.hypot(top[0] - mic[0], top[2] - mic[2]), math.hypot(low[0] - mic[0], low[2] - mic[2])
        assert r_top - r_low >= 10.0  # pulls in as it descends: strong near / far parallax
        assert BN.orbit_fov(per / 2, rp, track_s) - BN.orbit_fov(0.0, rp, track_s) >= 15.0
        az = math.degrees(math.atan2(low[0] - mic[0], low[2] - mic[2]))  # 0 = TF24 side of the axis (+Z)
        assert az == pytest.approx(rp["Orbitlowangle"], abs=1e-6) and 30.0 <= az <= 60.0
        assert (src[2] - mic[2]) * (low[2] - mic[2]) < 0  # in front of the source (sound travels toward the eye)
    ts = np.arange(0.0, 33.95, 1 / 60)
    ys = np.array([BN.orbit_pose(t, still, mic, src, 33.95)[0][1] for t in ts])
    assert (ys <= 6.5).mean() >= 0.3  # dwells low (>= 30 % of the cycle below 6.5 m)
    assert np.abs(np.diff(ys, 2)).max() < 1e-3  # smooth height
    fovs = np.array([BN.orbit_fov(t, rp, 33.95) for t in ts])
    assert np.abs(np.diff(fovs)).max() < 0.1  # the lens eases (< 0.1 deg per frame)


# ---------------------------------------------------------------------------- interior view


def _hall():
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}
    return tuple(sp[n] for n in ("Hallcx", "Hallcz", "Hallr", "Halla", "Ceiling")), sp["Mic"], sp["Src"]


def test_view_parameters_default_to_the_exterior():
    pars = {p[2]: p for p in BN.ROOT_PARS}
    assert pars["Viewmode"][4] == ("exterior", "interior", "auto")  # first = default
    assert pars["Interiorpose"][4] == ("tf24", "corner", "drift")
    assert 80.0 <= pars["Interiorfov"][4] <= 90.0
    assert {pars[n][0] for n in ("Viewmode", "Interiorpose", "Interiorfov")} == {"Camera"}
    assert pars["Cammode"][4] == ("orbit", "manual", "preset")  # exterior cameras as before
    assert "view_cam" in BN.SCRIPT_FILES


def test_interior_settings_do_not_touch_the_exterior_picture():
    """With VIEW = 0 every view-dependent uniform equals the plain exterior parameter; with 1 the interior one."""
    import types

    rp = {p[2]: p[4] for p in BN.ROOT_PARS}
    sp = {p[2]: p[4] for p in BN.SCENE_PARS}

    def ev(expr, w):
        ops = {"VIEW": {"inside": w}, "scene": types.SimpleNamespace(par=types.SimpleNamespace(**sp))}
        parent = types.SimpleNamespace(par=types.SimpleNamespace(**rp))
        return eval(expr, {"op": ops.get, "parent": lambda: parent})  # noqa: S307 - our own expressions

    fog = dict(BN.FOG_UNIFORMS)
    exterior = {
        fog["uFog"][3]: rp["Fog"],
        fog["uFogR"][0]: sp["Hallr"],
        fog["uFogH"][0]: rp["Heightfog"],
        BN.FLOW_UNIFORM[1][0]: rp["Flowgain"],
        BN.GRAZE: rp["Grazefade"],
        fog["uNear"][1]: 0.0,
        BN.WALLS: 1.0,
        dict(BN.SIM_UNIFORMS)["uLoud"][1]: sp["Loudweight"],
        dict(BN.SIM_UNIFORMS)["uWall"][0]: rp["Wallhold"],
        BN.HUD_BRIGHT: rp["Hudbright"],
        dict((g[0], g[2]) for g in BN.LINE_GEOS)["geo_room"]: rp["Hallbase"],
        dict((g[0], g[2]) for g in BN.LINE_GEOS)["geo_floor"]: rp["Gridbase"],
    }
    for expr, want in exterior.items():
        assert ev(expr, 0.0) == want, expr
    assert ev(fog["uFog"][3], 1.0) == pytest.approx(rp["Interiorfog"]) and rp["Interiorfog"] < rp["Fog"]
    assert 0.0 < ev(BN.GRAZE, 1.0) < rp["Grazefade"]
    for shader in ("points", "streaks", "hits", "lines"):  # weight 0 -> factor exactly 1
        text = (TD / "shaders" / f"{shader}_vertex.glsl").read_text(encoding="utf-8")
        assert "mix(1.0, near, uNear.y)" in text, shader


def test_interior_poses_stay_inside_and_see_the_source():
    import numpy as np

    vc = _load_script("view_cam")
    hall, mic, src = _hall()
    fov = next(p[4] for p in BN.ROOT_PARS if p[2] == "Interiorfov")
    for pose in ("tf24", "corner", "drift"):
        prev = None
        for t in np.arange(0.0, 600.0, 0.1):
            eye, tgt = vc.interior_pose(pose, t, mic, src, hall)
            assert vc.wall_gap(eye, hall) >= vc.HALL_MARGIN - 1e-9, (pose, t)
            assert np.abs(_ndc(eye, tgt, fov, [src])).max() <= 0.9, (pose, t)  # the source is always in the frame
            assert math.dist(eye, mic) > 1.5 and math.dist(eye, src) > 4.0  # markers never fill the picture
            if pose != "drift":
                assert np.abs(_ndc(eye, tgt, fov, [mic])).max() <= 0.9, (pose, t)  # and so is the TF24
            if prev is not None:
                assert math.dist(eye, prev) < 0.15  # < 1.5 m/s
            prev = eye
    eyes = np.array([vc.interior_pose("drift", t, mic, src, hall)[0] for t in np.arange(0.0, 60.0, 0.5)])
    assert np.ptp(eyes[:, 0]) > 5.0  # drift really moves (parallax)


def test_interior_eye_is_pulled_back_inside_small_halls():
    vc = _load_script("view_cam")
    hall, mic, src = _hall()
    small = (0.0, 0.0, 5.0, 1.0, 3.0)
    for pose in ("tf24", "corner", "drift"):
        eye, _ = vc.interior_pose(pose, 12.0, mic, src, small, drift=3.0)
        assert vc.wall_gap(eye, small) >= vc.HALL_MARGIN - 1e-9
    assert vc.keep_inside((1.0, 2.0, 1.0), hall) == pytest.approx((1.0, 2.0, 1.0))
    assert vc.wall_gap((30.0, 2.0, 0.0), hall) < 0


def test_auto_view_flies_in_and_out_without_a_cut():
    import numpy as np

    vc = _load_script("view_cam")
    hall, mic, src = _hall()
    rp = {p[2]: p[4] for p in BN.ROOT_PARS}
    for track_s in (33.95, 180.0):
        ts = np.arange(0.0, track_s, 1 / 60)
        w = np.array([vc.auto_weight(t, track_s, rp["Autoin"], rp["Autoout"], rp["Autofade"]) for t in ts])
        assert w[ts < 0.3 * track_s].max() == 0.0 and w[ts > 0.95 * track_s].max() == 0.0  # opens and ends outside
        assert w.max() == pytest.approx(1.0) and np.abs(np.diff(w)).max() < 0.01
        eyes = []
        for t, k in zip(ts, w, strict=True):
            out = (*BN.orbit_pose(t, rp, mic, src, track_s), BN.orbit_fov(t, rp, track_s))
            eyes.append(vc.blend(out, (*vc.interior_pose("tf24", t, mic, src, hall), 85.0), k)[0])
        assert np.linalg.norm(np.diff(eyes, axis=0), axis=1).max() < 0.2  # < 12 m/s, no jump
    assert vc.auto_weight(10.0, 30.0, 0.8, 0.2, 5.0) == 0.0


def test_view_cam_look_rotation_matches_builder():
    vc = _load_script("view_cam")
    for eye, tgt in (((1.0, 2.0, 4.0), (0.0, 2.7, -8.0)), ((8.0, 1.4, 4.6), (0.0, 2.2, -3.8))):
        assert vc.look_rotation(eye, tgt) == pytest.approx(BN.look_rotation(eye, tgt))
