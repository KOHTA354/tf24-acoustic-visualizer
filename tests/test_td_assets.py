"""Static checks for the TouchDesigner assets in td/ (no TouchDesigner needed)."""

import importlib.util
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


def test_material_samplers_match_shaders():
    pts = _uniforms((TD / "shaders" / "points_vertex.glsl").read_text(encoding="utf-8"))
    stk = _uniforms((TD / "shaders" / "streaks_vertex.glsl").read_text(encoding="utf-8"))
    assert pts == {"sCol": "sampler2D"}
    assert stk == {"sCol": "sampler2D", "sStreak": "sampler2D"}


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
    for required in ("Hallcx", "Hallcz", "Hallr", "Halla", "Ceiling", "Avoffset", "Trackname", "Src", "Mic"):
        assert required in names
    for name in names:  # TouchDesigner custom parameter names: capitalised, then lowercase/digits only
        assert re.fullmatch(r"[A-Z][a-z0-9]*", name), name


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
