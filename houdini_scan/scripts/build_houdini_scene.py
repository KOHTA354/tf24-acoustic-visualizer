"""Build the TF24 hybrid scene (particles, flow curves, LiDAR wall map, wall strokes, camera, Karma) from scratch.

    hython scripts/build_houdini_scene.py                     # build, check the VEX, save hip/tf24_hybrid_v02.hipnc
    hython scripts/build_houdini_scene.py --cache             # ... and write the four geometry caches
    hython scripts/build_houdini_scene.py --cache --render 5  # ... and time 5 test EXRs spread over the range

The whole track, in its own scene, cache and render folders, with the fixed-lens one take:

    hython scripts/build_houdini_scene.py --name v03 --start 1 --end 2037 --preroll 390 \\
        --camera specs/camera_one_take.json --cache

Or everything from one file (track, range, camera, exposure):

    hython scripts/build_houdini_scene.py --spec specs/scene_v04.json --cache

or in the Houdini Python Shell (Windows > Python Shell):

    import sys; sys.path.insert(0, "<repo>/houdini_scan/scripts")
    import build_houdini_scene as b; b.build()

No VEX is stored in the scene: every wrangle reads ../vex/*.vfl through a Python expression (b.reload_vex() after an
edit). Parameter names change between Houdini versions, so ``Report.set`` tries internal names first and then the label
printed in the official docs; what it cannot set is listed at the end and in hip/build_report.txt as a manual step.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent  # houdini_scan/
REPO = ROOT.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

HALL = json.loads((ROOT / "specs" / "hall_params.json").read_text(encoding="utf-8"))
FPS = 60
TRACK = "forever_test"
NAME = "v02"  # hip/tf24_hybrid_<name>, cache/<name>/, renders/<name>/ (v01 = first PoC: cache/, renders/poc/)
# quiet gap (CSV rows 1262-1275, emission down to 0.11), then a full attack at row 1276: 4 s from 0.5 s before it
POC_START, POC_END = 1247, 1486
# frames simulated before the range: 15 s. The particles need 6.4 s (longest life, 7 x 0.7 x 1.3) to settle, the rest
# fills the resident wall map
PREROLL = 900
POOL_POINTS = 400_000
RES = (1280, 720)
CAM_FOV = 85.0
OBJ = "/obj/tf24"
CAM = "/obj/cam_poc"
CTRL_REF = f"op:{OBJ}/CTRL"
# settings of one track: on CTRL (loader) and on fade_flow (06). flow_range_db and the intro can be tuned after caching
LOOK = {"loud_ref_db": 0.0, "flow_range_db": 18.0, "intro_floor": 0.02, "intro_end_s": 0.0, "intro_fade_s": 0.4}

_HALL_WALLS = {k: HALL[k] for k in ("wall_apothem", "wall_apothem_diag", "hall_center_x", "hall_center_z")}
_PHASE = {"wall_phase_rad": HALL["wall_phase_rad"]}
_FLOW = {"fps": float(FPS), "csv_offset": 0}
MAP_LAYER, FLOW_LAYER, STROKE_LAYER = 1, 0, 2
_FADE = {
    "eye": (0.0, 0.0, 0.0),  # replaced by origin() expressions
    "near_start": 0.5,
    "near_end": 1.6,
    "graze": 0.28,
    "ctrl": CTRL_REF,
    "csv_offset": 0,
    "flow_floor": 0.02,  # exposure of the flow curves in silence
    "intro_floor": 0.02,  # the same until intro_end_s (0 = no intro)
    "intro_end_s": 0.0,
    "intro_fade_s": 0.4,
    "pulse_gain": 1.0,
    "cull": 0.004,
    "point_width": 0.018,
}

# default value of every ch*() used in the VEX: file stem -> {parameter: value}. Checked by tests/test_vex.py.
VEX_PARMS = {
    "00a_emit_spawn": {
        **_FLOW,
        "pool_points": float(POOL_POINTS),
        "spawn_rate": 0.3,
        "speed": 6.5,
        "cone_deg": 65.0,
        "source_radius": 0.15,
        "omni_share": 0.15,  # visual aid, not measured data: births in all directions (0 = off)
        "life_scale": 0.7,
        "kick_speed": 0.6,
        "source_pos": tuple(HALL["source_pos"]),
        "tf24_pos": tuple(HALL["tf24_pos"]),
    },
    "00b_flow_advect": {
        "ctrl": CTRL_REF,
        "csv_offset": 0,
        "speed": 6.5,
        "drag": 0.5,
        "curl_amp": 2.5,
        "curl_freq": 0.35,
        "steer_radius": 1.2,
        "steer_strength": 1.0,
        "loud_weight": 0.95,
        "level_floor": 0.35,
        "level_gamma": 1.8,
        "flash_gain": 5.0,
        "flash_age": 0.25,
        "omni_flow_gain": 0.35,
        "omni_wall_gain": 0.6,
        "tf24_pos": tuple(HALL["tf24_pos"]),
    },
    "00c_flow_select": {"flow_fraction": 0.03},
    "00d_hits_prepare": {**_HALL_WALLS, "voxel_size": 0.06, "floor_y": HALL["floor_y"]},
    "01_octa_hit": {
        **_HALL_WALLS,
        **_PHASE,
        "floor_y": HALL["floor_y"],
        "ceiling_y": HALL["ceiling_y"],
        "restitution": 0.75,
        "diffuse": 0.35,
        "hit_hold_s": 1.2,
        "hit_energy_floor": 0.1,
    },
    "02_trail_cleanup": {
        "fps": float(FPS),
        "max_speed": 30.0,
        "trail_inc": 1.0,
        "width": 0.006,
        "tail_power": 1.3,
        "head_taper": 0.04,
        "alpha_gain": 4.0,
        "live_weight": 0.8,
    },
    "03_wall_map_update": {"fps": float(FPS), "map_decay_s": 0.0, "pulse_decay_s": 0.35, "strength_gain": 0.8},
    "04_wall_map_spawn": {"strength_gain": 0.8},
    "05_wall_strokes": {
        **_HALL_WALLS,
        **_PHASE,
        "fps": float(FPS),
        "stroke_life_s": 0.5,
        "stroke_length": 0.6,
        "width": 0.010,
        "alpha_gain": 1.5,
        "floor_weight": 0.3,
        "segments": 8,
    },
    "06_cam_safety_fade:flow": {**_FADE, "layer": FLOW_LAYER, "gain": 1.0},
    "06_cam_safety_fade:map": {**_FADE, "layer": MAP_LAYER, "gain": 1.0},
    "06_cam_safety_fade:strokes": {**_FADE, "layer": STROKE_LAYER, "gain": 1.0},
    "07_wide_view": {  # wide shots only: added in memory by render_wide.py, not part of this scene
        "eye": (0.0, 0.0, 0.0),
        "ceiling_gain": 1.0,
        "back_wall_gain": 1.0,
        "back_wall_soft": 0.0,
        "wall_graze": 0.0,
        "near_fade_m": 0.0,
        "level_gain": 1.0,
        "width_scale": 1.0,
    },
}
TRAIL_FRAMES = 60  # 1 s flow curves
# point attributes worth writing to disk (everything else is dropped before the cache: the flow curves alone would
# otherwise need ~100 MB per frame)
KEEP = {
    "cache_particles": "id bright hitP hitN hit_energy hit_surf hit_step last_hit_frame",
    "cache_flow_curves": "curveu width Alpha",
    "cache_wall_map": "map_strength pulse_val surfN",
    "cache_wall_strokes": "curveu width Alpha surfN",
}

# camera walk through the hall in the source <-> TF24 frame: (fraction of the range, eye, target)
# starts by the right rear wall, ends just behind the TF24, always looking along TF24 -> source (-Z)
CAM_KEYS = [
    (0.00, (7.2, 1.45, 5.0), (0.0, 1.5, -2.5)),
    (0.30, (5.4, 1.60, 5.2), (0.0, 1.6, -3.5)),
    (0.65, (3.0, 1.75, 4.4), (0.0, 1.8, -5.5)),
    (1.00, (1.3, 1.80, 3.0), (-0.2, 2.1, -8.0)),
]


def look_rotation(eye, target):
    """(rx, ry, rz) degrees for a camera looking down -Z (rotate order xyz)."""
    dx, dy, dz = (b - a for a, b in zip(eye, target, strict=True))
    return math.degrees(math.atan2(dy, math.hypot(dx, dz))), math.degrees(math.atan2(-dx, -dz)), 0.0


def focal_length(fov_deg, aperture=41.4214):
    return aperture / (2.0 * math.tan(math.radians(fov_deg) / 2.0))


def vex_expression(stem):
    """Python expression that reads the .vfl next to the scene ($HIP = houdini_scan/hip)."""
    return '__import__("pathlib").Path(hou.expandString("$HIP/../vex/' + stem + '.vfl")).read_text(encoding="utf-8")'


class Report:
    """Sets parameters defensively and collects everything a person has to check by hand."""

    def __init__(self, hou):
        self.hou = hou
        self.manual = []
        self.done = 0

    def note(self, where, msg):
        self.manual.append(f"{where}: {msg}")

    def _by_label(self, node, label):
        want = label.lower()
        for tup in node.parmTuples():
            if tup.parmTemplate().label().strip().lower() == want:
                return tup
        return None

    def find(self, node, names, label=None):
        for name in [names] if isinstance(names, str) else names:
            tup = node.parmTuple(name)
            if tup is not None:
                return tup
            parm = node.parm(name)
            if parm is not None:
                return [parm]  # one component (f1 of f, resolutionx ...): never the whole tuple
        return self._by_label(node, label) if label else None

    def set(self, node, names, value, label=None, menu=None, required=True):
        """names: candidates for the internal name; label: label in the docs; menu: menu label to select."""
        what = label or (names if isinstance(names, str) else names[0])
        shown = menu if menu is not None else value
        tup = self.find(node, names, label)
        if tup is None:
            if required:
                self.note(node.path(), f"set '{what}' to {shown!r} (parameter not found)")
            return False
        try:
            for parm in tup:
                parm.lock(False)  # e.g. Karma locks one axis of the resolution
            if menu is not None:
                self._select(tup[0], menu, value)
            elif isinstance(value, (tuple, list)):
                tup.set(tuple(value))
            else:
                tup[0].deleteAllKeyframes()  # some defaults are expressions
                tup[0].set(value)
        except Exception as err:  # hou raises several unrelated classes here
            self.note(node.path(), f"set '{what}' to {shown!r} ({type(err).__name__}: {err})")
            return False
        self.done += 1
        return True

    def _select(self, parm, menu, token):
        labels = [str(x).strip().lower() for x in parm.menuLabels()]
        items = list(parm.menuItems())
        for want in [menu] if isinstance(menu, str) else menu:
            for i, text in enumerate(labels):
                if text == want.lower():
                    parm.set(items[i])
                    return
        if token in items:
            parm.set(token)
            return
        raise ValueError(f"menu has {list(parm.menuLabels())}")

    def expr(self, node, names, text, label=None, python=False):
        tup = self.find(node, names, label)
        if tup is None:
            self.note(node.path(), f"expression {text} on '{label or names}' (parameter not found)")
            return
        lang = self.hou.exprLanguage.Python if python else self.hou.exprLanguage.Hscript
        try:
            tup[0].setExpression(text, lang)
            self.done += 1
        except Exception as err:
            self.note(node.path(), f"expression {text} on '{label or names}' ({err})")

    def create(self, parent, types, name):
        types = [types] if isinstance(types, str) else types
        for t in types:
            try:
                return parent.createNode(t, name)
            except self.hou.OperationFailed:
                continue
        self.note(parent.path(), f"create a '{types[0]}' node named {name} (type not available)")
        return None


def _wire(node, *inputs):
    for i, src in enumerate(inputs):
        if src is not None and node is not None:
            node.setInput(i, src)
    return node


def add_vex_parms(hou, rep, node, values):
    """Create the spare parameters that the ch*() calls read (what the wrangle's gear button does)."""
    group = node.parmTemplateGroup()
    folder = hou.FolderParmTemplate("tf24_folder", "TF24")
    for name, value in values.items():
        if isinstance(value, str):
            t = hou.StringParmTemplate(name, name, 1, default_value=(value,))
        elif isinstance(value, tuple):
            t = hou.FloatParmTemplate(name, name, len(value), default_value=value)
        elif isinstance(value, int):
            t = hou.IntParmTemplate(name, name, 1, default_value=(value,))
        else:
            top = max(1.0, abs(value) * 4.0)
            t = hou.FloatParmTemplate(name, name, 1, default_value=(value,), min=0.0, max=top)
        folder.addParmTemplate(t)
    group.append(folder)
    node.setParmTemplateGroup(group)


def vex_node(hou, rep, parent, key, name, run_over, types="attribwrangle"):
    """Wrangle whose snippet is read from vex/<stem>.vfl. key = '<stem>' or '<stem>:<variant>'."""
    node = rep.create(parent, types, name)
    if node is None:
        return None
    if run_over:
        token, label = {
            "detail": ("detail", "Detail (only once)"),
            "prim": ("primitive", "Primitives"),
            "point": ("point", "Points"),
        }[run_over]
        rep.set(node, "class", token, label="Run Over", menu=label)
    add_vex_parms(hou, rep, node, VEX_PARMS[key])
    rep.expr(node, "snippet", vex_expression(key.split(":")[0]), label="VEXpression", python=True)
    return node


def file_cache(rep, geo, src, name, first, last, folder):
    trim = _wire(rep.create(geo, "attribdelete", name.replace("cache_", "keep_")), src)
    if trim is not None:
        pattern = "* " + " ".join(f"^{a}" for a in KEEP[name].split())
        rep.set(trim, "ptdel", pattern, label="Point Attributes")
        src = trim
    node = _wire(rep.create(geo, ["filecache::2.0", "filecache"], name), src)
    if node is None:
        return src
    rep.set(node, "filemethod", "explicit", label="File Path", menu=("Explicit",))
    rep.set(node, ("file", "sopoutput"), f"$HIP/../cache/{folder}/{name}/{name}.$F4.bgeo.sc", label="Geometry File")
    rep.set(node, "trange", "normal", label="Evaluate As", menu=("Frame Range", "Save Frame Range"))
    for parm, value in (("f1", first), ("f2", last), ("f3", 1)):
        rep.set(node, parm, value)
    rep.set(node, "loadfromdisk", 0, label="Load from Disk")
    return node


def build_popnet(hou, rep, geo, emit, first):
    """What Tab > POP Network makes (a DOP Network with popobject + popsolver + popsource), plus our two wrangles.

    POP Source -> 00b_flow_advect -> 01_octa_hit -> merge -> POP Solver (which only births, ages and reaps).
    """
    net = _wire(rep.create(geo, "dopnet", "pop_tf24"), emit)
    if net is None:
        return None
    rep.set(net, "startframe", first, label="Start Frame")
    rep.set(net, "substep", 1, label="Sub Steps")
    output = net.displayNode()  # the Output DOP that every new DOP Network contains
    solver = rep.create(net, ["popsolver::2.0", "popsolver"], "popsolver")
    popobj = rep.create(net, "popobject", "popobject")
    merge = rep.create(net, "merge", "wire_pops_into_here")
    source = rep.create(net, ["popsource::2.0", "popsource"], "source_first_input")
    advect = vex_node(hou, rep, net, "00b_flow_advect", "flow_advect", None, "popwrangle")
    octa = vex_node(hou, rep, net, "01_octa_hit", "octa_hit", None, "popwrangle")
    if None in (solver, popobj, merge, source, advect, octa):
        return net
    solver.setInput(0, popobj)
    solver.setInput(2, merge)
    _wire(advect, source)
    _wire(octa, advect)
    _wire(merge, octa)
    if output is not None:
        output.setInput(0, solver)
    else:
        solver.setDisplayFlag(True)

    rep.set(source, "emittype", "allpoint", label="Emission Type", menu=("All Points",))
    rep.set(source, "usecontextgeo", "first", label="Geometry Source", menu=("Use First Context Geometry",))
    rep.set(source, ("impulseactiveate", "impulseactivate"), 1, label="Impulse Activation")  # sic: SideFX's spelling
    rep.set(source, "constantactivate", 0, label="Const. Activation")
    rep.set(source, "jitterbirthtime", "none", label="Jitter Birth Time", menu=("None",))
    rep.set(source, "life", 1000.0, label="Life Expectancy")
    rep.set(source, "inheritattrib", "*", label="Inherit Attributes")
    rep.set(source, "initvel", "use", label="Initial Velocity", menu=("Use Inherited Velocity",))
    rep.set(source, "doid", 1, label="Add ID Attributes")

    rep.set(solver, "integratevel", 0, label="Integrate Velocity")
    rep.set(solver, "integratepos", 0, label="Integrate Positions")
    rep.set(solver, "docollision", 0, label="Enable Collision Detection")
    net.layoutChildren()
    return net


def build_solver(hou, rep, geo, hits, first):
    """Solver SOP: Prev_Frame -> 03 (existing voxels) and hits -> 04 (new voxels), merged."""
    seed = rep.create(geo, "add", "empty_map")  # an Add SOP without points = empty geometry
    solver = _wire(rep.create(geo, "solver", "wall_map_solver"), seed, hits)
    if solver is None:
        return None
    rep.set(solver, "startframe", first, label="Start Frame")
    rep.set(solver, "substep", 1, label="Sub Steps", required=False)
    inner = {n.name(): n for n in solver.allSubChildren()}
    prev, hit_in = inner.get("Prev_Frame"), inner.get("Input_2")
    if prev is None or hit_in is None:
        rep.note(solver.path(), "Prev_Frame / Input_2 not found: build 03 / 04 inside the solver by hand (README)")
        return solver
    net = prev.parent()
    update = vex_node(hou, rep, net, "03_wall_map_update", "wall_map_update", "point")
    spawn = vex_node(hou, rep, net, "04_wall_map_spawn", "wall_map_spawn", "point")
    merge = rep.create(net, "merge", "map_out")
    _wire(update, prev, hit_in)
    _wire(spawn, hit_in, prev)
    _wire(merge, update, spawn)
    out = next((n for n in net.children() if n.type().name() == "output"), None)
    if out is not None:
        out.setInput(0, merge)
    else:
        merge.setDisplayFlag(True)
        merge.setRenderFlag(True)
    net.layoutChildren()
    return solver


def build_trail(rep, geo, src, name, length):
    """Trail SOP that only gathers the points of the last `length` frames.

    Its own "Connect as Polygons" joins equal POINT NUMBERS (Match by Attribute only affects velocities), which mixes
    up particles as soon as one is born or dies. connect_by_id() makes the lines instead.
    """
    node = _wire(rep.create(geo, "trail", name), src)
    if node is None:
        return None
    rep.set(node, "result", "", label="Result Type", menu="Preserve Original")
    rep.set(node, "length", length, label="Trail Length")
    rep.set(node, "inc", 1, label="Trail Increment")
    rep.set(node, "cache", length + 2, label="Cache Size", required=False)
    rep.set(node, "evalframe", 1, label="Evaluate Within Frame Range", required=False)
    return node


def connect_by_id(rep, geo, src, name):
    """Add SOP: one open polygon per particle id, in the order the trail gathered the points."""
    node = _wire(rep.create(geo, "add", name), src)
    if node is None:
        return None
    rep.set(node, "switcher1", 1, label="switcher")  # Polygons > By Group
    rep.set(node, "add", "attribute", label="Add", menu="By Attribute")
    rep.set(node, "attrname", "id", label="Attribute Name")
    rep.set(node, "closedall", 0, label="Closed")  # closed polygons would become meshes in USD
    return node


def python_sop(hou, rep, geo, name, code, parms):
    node = rep.create(geo, "python", name)
    if node is None:
        return None
    add_vex_parms(hou, rep, node, parms)
    rep.set(node, "python", code, label="Python Code")
    return node


def bake_take(hou, rep, cam, first, last, take):
    """A fixed lens and one key per frame: exactly the path camera_path.py has checked."""
    import camera_path

    rep.set(cam, "aperture", take["lens"]["aperture_mm"], label="Aperture")
    rep.set(cam, "focal", take["lens"]["focal_mm"], label="Focal Length")
    eyes, targets, _fov = camera_path.evaluate_take(take, range(first, last + 1))
    names = ("tx", "ty", "tz", "rx", "ry", "rz")
    keys, prev = {n: [] for n in names}, None
    for f, eye, target in zip(range(first, last + 1), eyes.tolist(), targets.tolist(), strict=True):
        rot = list(look_rotation(eye, target))
        if prev is not None:  # shortest way round
            rot[1] += 360.0 * round((prev - rot[1]) / 360.0)
        prev = rot[1]
        for n, v in zip(names, [*eye, *rot], strict=True):
            key = hou.Keyframe()
            key.setFrame(f)
            key.setValue(float(v))
            key.setExpression("linear()", hou.exprLanguage.Hscript)
            keys[n].append(key)
    for n in names:  # all at once: one setKeyframe() per key takes minutes for a long track
        cam.parm(n).setKeyframes(tuple(keys[n]))


def build_camera(hou, rep, first, last, take=None):
    obj = hou.node("/obj")
    cam = rep.create(obj, "cam", CAM.rsplit("/", 1)[1])
    if cam is None:
        return None
    rep.set(cam, "res", RES, label="Resolution")
    rep.set(cam, "focal", focal_length(CAM_FOV), label="Focal Length")
    rep.set(cam, "near", 0.05, label="Near Clipping")
    if take is not None:
        bake_take(hou, rep, cam, first, last, take)
        return cam
    prev = None
    for frac, eye, target in CAM_KEYS:
        rot = list(look_rotation(eye, target))
        if prev is not None:  # shortest way round
            rot[1] += 360.0 * round((prev - rot[1]) / 360.0)
        prev = rot[1]
        for names, values in ((("tx", "ty", "tz"), eye), (("rx", "ry", "rz"), rot)):
            for n, v in zip(names, values, strict=True):
                key = hou.Keyframe()
                key.setFrame(first + frac * (last - first))
                key.setValue(float(v))
                key.setExpression("spline()", hou.exprLanguage.Hscript)
                cam.parm(n).setKeyframe(key)
    return cam


def find_camera_prim(rep, node):
    """USD path of the imported camera (the import node decides where it goes)."""
    try:
        for prim in node.stage().Traverse():
            if prim.GetTypeName() == "Camera":
                return str(prim.GetPath())
    except Exception as err:
        rep.note(node.path(), f"could not read the stage ({err})")
    guess = "/" + CAM.rsplit("/", 1)[1]
    rep.note(node.path(), f"no camera on the stage: check that Karma's Camera ({guess}) exists in the Scene Graph")
    return guess


def build_stage(hou, rep, outs, first, last, picture):
    """Solaris: three SOP imports + camera + one emissive material + Karma CPU -> RGB packed EXR."""
    stage = hou.node("/stage")
    last_node, cam_prim = None, "/" + CAM.rsplit("/", 1)[1]
    for name, src in outs.items():
        node = rep.create(stage, "sopimport", name)  # prim path defaults to /$OS = /flow_curves etc.
        if node is None or src is None:
            continue
        rep.set(node, "soppath", src.path(), label="SOP Path")
        last_node = _wire(node, last_node)

    cam = rep.create(stage, ["sceneimport::2.0", "sceneimport"], "import_cam")
    if cam is not None:
        rep.set(cam, "objects", CAM, label="Objects")
        last_node = _wire(cam, last_node)
        cam_prim = find_camera_prim(rep, cam)

    lib = rep.create(stage, "materiallibrary", "emit_material")
    if lib is not None:
        last_node = _wire(lib, last_node)
        surf = rep.create(lib, "mtlxstandard_surface", "tf24_emit")
        colour = rep.create(lib, "mtlxgeompropvalue", "read_colour")
        alpha = rep.create(lib, "mtlxgeompropvalue", "read_alpha")
        grey = rep.create(lib, "mtlxcombine3", "alpha_rgb")
        if None not in (surf, colour, alpha, grey):
            # set by token: the Signature menu only lists the current type without a UI
            rep.set(colour, "signature", "color3", label="Signature")
            rep.set(colour, "geomprop", "displayColor", label="Geomprop")
            rep.set(grey, "signature", "color3", label="Signature")
            rep.set(alpha, "signature", "default", menu=("Float",), label="Signature")
            rep.set(alpha, "geomprop", "tf24_alpha", label="Geomprop")
            for parm, value in (("base", 0.0), ("specular", 0.0), ("emission", 1.0)):
                rep.set(surf, parm, value)
            try:
                surf.setNamedInput("emission_color", colour, 0)
                for i in range(3):
                    grey.setInput(i, alpha, 0)
                surf.setNamedInput("opacity", grey, 0)
                surf.setMaterialFlag(True)
            except Exception as err:
                rep.note(lib.path(), f"wire displayColor -> emission_color and tf24_alpha -> opacity ({err})")
        rep.set(lib, "materials", 1, label="Number of Materials")
        rep.set(lib, "matnode1", "tf24_emit", label="Material VOP")
        rep.set(lib, "matpath1", "/materials/tf24_emit", label="Material Path")

    assign = rep.create(stage, "assignmaterial", "assign_emit")
    if assign is not None:
        last_node = _wire(assign, last_node)
        rep.set(assign, "primpattern1", " ".join(f"/{n}" for n in outs), label="Primitives")
        rep.set(assign, "matspecpath1", "/materials/tf24_emit", label="Material Path")

    settings = rep.create(stage, ["karmarendersettings", "karmarenderproperties"], "karma_poc")
    if settings is not None:
        last_node = _wire(settings, last_node)
        rep.set(settings, "engine", "cpu", label="Engine Settings", menu=("CPU", "Karma CPU"))
        rep.set(settings, "camera", cam_prim, label="Camera")
        rep.set(settings, "picture", picture, label="Output Picture")
        rep.set(settings, "res_mode", "manual", label="Resolution Mode", menu=("Manual",), required=False)
        if not rep.set(settings, "resolution", RES, label="Resolution", required=False):
            rep.set(settings, ("resolutionx", "res_x"), RES[0], label="Resolution")
            rep.set(settings, ("resolutiony", "res_y"), RES[1], required=False)
        rep.set(settings, ("samplesperpixel", "primarysamples"), 16, label="Primary Samples")
        for label in ("Diffuse Limit", "Reflection Limit", "Refraction Limit", "Volume Limit", "SSS Limit"):
            rep.set(settings, label.lower().replace(" ", ""), 0, label=label)
        rep.set(settings, "enablemblur", 0, label="Enable Motion Blur")
        rep.set(settings, "tonemap", "off", label="Tone Map", menu=("No Tonemapping",))
        rep.set(settings, "enabledof", 0, label="Enable Depth of Field")
        rep.set(settings, "denoiser", "off", label="Denoiser", menu=("No Denoiser",))

    rop = rep.create(stage, "usdrender_rop", "render_poc")
    if rop is not None:
        _wire(rop, last_node)
        rep.set(rop, "trange", "normal", label="Valid Frame Range", menu=("Render Frame Range", "Frame Range"))
        for parm, value in (("f1", first), ("f2", last), ("f3", 1)):
            rep.set(rop, parm, value)
        rep.set(rop, "renderer", "BRAY_HdKarma", menu=("Karma CPU", "Karma"), label="Render Delegate")
    stage.layoutChildren()
    rep.note(stage.path(), "check: the EXR channels are HALF and RGB is untouched by OCIO (scripts/check_exr.py)")
    return rop


def hip_path(hou, scene=NAME):
    name = str(hou.licenseCategory()).rsplit(".", 1)[-1].lower()
    ext = {"commercial": "hip", "indie": "hiplc"}.get(name, "hipnc")
    return ROOT / "hip" / f"tf24_hybrid_{scene}.{ext}"


def check_nodes(rep, nodes):
    """Copy the errors / warnings of already cooked nodes into the report (this is the real VEX compile check)."""
    bad = 0
    for n in nodes:
        for text in n.errors():
            bad += 1
            rep.note(n.path(), f"ERROR {text.strip()}")
        for text in n.warnings():
            rep.note(n.path(), f"warning {text.strip()}")
    return bad


def vex_wrangles(hou):
    """Every wrangle of the scene that reads a .vfl, including the ones inside the POP Network and the Solver."""
    out = []
    for node in hou.node(OBJ).allSubChildren():
        parm = node.parm("snippet")
        if parm is not None and parm.keyframes() and "/vex/" in parm.expression():
            out.append(node)
    return out


def reload_vex():
    """Re-read every .vfl after editing it."""
    import hou

    for node in vex_wrangles(hou):
        parm = node.parm("snippet")
        parm.setExpression(parm.expression(), hou.exprLanguage.Python)


def build(
    track=TRACK, start=POC_START, end=POC_END, preroll=PREROLL,
    check=True, save=True, scene=NAME, camera=None, look=None,
):  # fmt: skip
    """Build in the CURRENT session (start from an empty scene). /obj/tf24 and the camera are replaced if present.

    An existing hip file is copied to backup/ first. Returns (hou, Report, nodes)."""
    import hou

    if end <= start:
        raise ValueError("end must be after start")
    look = {**LOOK, **(look or {})}
    rep = Report(hou)
    first = start - preroll
    csv_path = REPO / "output" / "td_timeline" / f"{track}_td_{FPS}fps.csv"
    wav_path = REPO / "data" / "raw" / "music" / f"{track}.wav"
    if not csv_path.is_file():
        raise FileNotFoundError(f"{csv_path} (run: uv run tf24-prepare-track)")

    for path in (OBJ, CAM):
        if hou.node(path) is not None:
            hou.node(path).destroy()
    for name in ("flow_curves", "wall_map", "wall_strokes", "import_cam", "emit_material", "assign_emit", "karma_poc",
                 "render_poc"):  # fmt: skip
        if hou.node(f"/stage/{name}") is not None:
            hou.node(f"/stage/{name}").destroy()

    hou.setFps(FPS)
    try:
        hou.playbar.setFrameRange(first, end)
        hou.playbar.setPlaybackRange(start, end)
    except Exception as err:  # may be missing without a UI
        rep.note("playbar", f"set the frame range to {first}-{end} and the playback range to {start}-{end} ({err})")
    hip = hip_path(hou, scene)
    if save:  # $HIP must point at houdini_scan/hip before the .vfl expressions are evaluated
        hip.parent.mkdir(exist_ok=True)
        if hip.exists():
            (ROOT / "backup").mkdir(exist_ok=True)
            shutil.copy2(hip, ROOT / "backup" / f"{hip.stem}_{time.strftime('%Y%m%d_%H%M%S')}{hip.suffix}")
        hou.hipFile.save(str(hip))
    hou.setFrame(first)

    take = json.loads(Path(camera).read_text(encoding="utf-8")) if camera else None
    build_camera(hou, rep, start, end, take)
    geo = hou.node("/obj").createNode("geo", OBJ.rsplit("/", 1)[1])
    for child in geo.children():
        child.destroy()

    head = "import sys, hou\np = hou.expandString('$HIP/../scripts')\nif p not in sys.path: sys.path.insert(0, p)\n"
    ctrl = python_sop(
        hou, rep, geo, "CTRL", head + "import load_tf24_csv\nload_tf24_csv.cook_python_sop(hou.pwd())\n",
        {
            "csv_path": f"$HIP/../../output/td_timeline/{csv_path.name}",
            "wav_path": f"$HIP/../../data/raw/music/{wav_path.name}",
            "flow_range_db": float(look["flow_range_db"]),
            "loud_ref_db": float(look["loud_ref_db"]),
        },
    )  # fmt: skip
    python_sop(
        hou, rep, geo, "hall_guide",
        head + "import load_tf24_csv\n"
        "load_tf24_csv.cook_hall_guide(hou.pwd(), hou.expandString('$HIP/../specs/hall_params.json'))\n",
        {},
    )  # fmt: skip

    emit = vex_node(hou, rep, geo, "00a_emit_spawn", "emit_spawn", "detail")
    emit.setInput(1, ctrl)
    sim = build_popnet(hou, rep, geo, emit, first)
    parts = file_cache(rep, geo, sim, "cache_particles", first, end, scene)
    hits = _wire(vex_node(hou, rep, geo, "00d_hits_prepare", "hits_prepare", "point"), parts)

    select = _wire(vex_node(hou, rep, geo, "00c_flow_select", "flow_select", "point"), parts)
    trail = build_trail(rep, geo, select, "trail_flow", TRAIL_FRAMES)
    lines = connect_by_id(rep, geo, trail, "lines_by_id")
    clean = _wire(vex_node(hou, rep, geo, "02_trail_cleanup", "trail_cleanup", "prim"), lines)
    c_flow = file_cache(rep, geo, clean, "cache_flow_curves", start, end, scene)

    solver = build_solver(hou, rep, geo, hits, first)
    c_map = file_cache(rep, geo, solver, "cache_wall_map", start, end, scene)  # the solver still runs from `first`

    n_stroke = int(math.ceil(VEX_PARMS["05_wall_strokes"]["stroke_life_s"] * FPS)) + 1
    gather = build_trail(rep, geo, hits, "trail_hits", n_stroke)
    strokes = _wire(vex_node(hou, rep, geo, "05_wall_strokes", "wall_strokes", "point"), gather)
    c_str = file_cache(rep, geo, strokes, "cache_wall_strokes", start, end, scene)

    outs, fades = {}, []
    branches = (("flow_curves", c_flow, "flow"), ("wall_map", c_map, "map"), ("wall_strokes", c_str, "strokes"))
    for name, src, variant in branches:
        fade = _wire(vex_node(hou, rep, geo, f"06_cam_safety_fade:{variant}", f"fade_{variant}", "point"), src)
        eye = fade.parmTuple("eye")
        for i, axis in enumerate("XYZ"):
            eye[i].setExpression(f'origin("", "{CAM}", "T{axis}")', hou.exprLanguage.Hscript)
        if variant == "flow":
            for key in ("intro_floor", "intro_end_s", "intro_fade_s"):
                rep.set(fade, key, float(look[key]))
        fades.append(fade)
        # Alpha would become displayOpacity in USD, on top of the tf24_alpha the material already reads
        outs[name] = _wire(rep.create(geo, "attribdelete", f"OUT_{name}"), fade)
        rep.set(outs[name], "ptdel", "Alpha", label="Point Attributes")
    preview = _wire(rep.create(geo, "merge", "PREVIEW"), *fades)  # viewport / flipbook only
    preview.setDisplayFlag(True)
    preview.setRenderFlag(True)
    geo.layoutChildren()

    rop = build_stage(hou, rep, outs, start, end, f"$HIP/../renders/{scene}/tf24_{scene}.$F4.exr")
    caches = [parts, c_flow, c_map, c_str]
    if check:  # 12 simulated steps are enough to run every wrangle once
        for f in range(first, first + 13):
            hou.setFrame(f)
            try:
                preview.cook()
            except hou.OperationFailed as err:
                rep.note(preview.path(), f"cook failed at frame {f}: {err}")
                break
        wrangles = vex_wrangles(hou)
        rep.note(OBJ, f"info: {len(wrangles)} wrangles read ../vex (expected {len(VEX_PARMS)})")
        check_nodes(rep, list(dict.fromkeys([*geo.children(), *wrangles, *hou.node("/stage").children()])))
        for n in outs.values():
            rep.note(n.path(), f"info: {len(n.geometry().points())} points after 12 steps")
        hou.setFrame(start)
    rep.manual = list(dict.fromkeys(rep.manual))
    if save:
        hou.hipFile.save(str(hip))
        (ROOT / "hip" / "build_report.txt").write_text(report_text(hou, rep, hip), encoding="utf-8")
    print(report_text(hou, rep, hip))
    return hou, rep, {"caches": caches, "rop": rop, "outs": outs, "range": (first, start, end)}


def report_text(hou, rep, hip):
    lines = ["=" * 78, f"TF24 hybrid scene  Houdini {hou.applicationVersionString()}  ->  {hip}"]
    lines += [f"{rep.done} parameters set. To check by hand: {len(rep.manual)}"]
    lines += [f"  [ ] {m}" for m in rep.manual]
    return "\n".join([*lines, "=" * 78]) + "\n"


def write_caches(rep, nodes):
    """Save the four caches in dependency order; each one then loads from disk."""
    for node in nodes["caches"]:
        t = time.perf_counter()
        parm = node.parm("execute")
        if parm is None:
            rep.note(node.path(), "press Save to Disk by hand")
            print(f"{node.name()}: no 'execute' button, press Save to Disk by hand")
            return False
        parm.pressButton()
        if node.errors():
            print(f"{node.name()}: {node.errors()}")
            return False
        rep.set(node, "loadfromdisk", 1, label="Load from Disk")
        print(f"{node.name()}: {time.perf_counter() - t:.1f} s")
    return True


def render_tests(nodes, count, frames=()):
    """Render `frames` (or `count` frames spread over the range); print s/frame and the estimate for the range."""
    _, start, end = nodes["range"]
    frames = sorted(frames) or sorted({round(start + (end - start) * i / max(count - 1, 1)) for i in range(count)})
    times = []
    for f in frames:
        t = time.perf_counter()
        nodes["rop"].render(frame_range=(f, f, 1))
        times.append(time.perf_counter() - t)
        print(f"frame {f}: {times[-1]:.1f} s")
    mean = sum(times) / len(times)
    print(f"mean {mean:.1f} s/frame -> {end - start + 1} frames = {mean * (end - start + 1) / 60:.1f} min")
    return mean


def load_spec(path):
    """Scene spec (specs/scene_v04.json) as defaults of the command line. The camera is looked up next to it."""
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    unknown = set(spec) - {"name", "track", "start", "end", "preroll", "camera", *LOOK}
    if unknown:
        raise ValueError(f"{path}: unknown settings {sorted(unknown)}")
    if "camera" in spec:
        spec["camera"] = Path(path).resolve().parent / spec["camera"]
    return spec


def main(argv=None):
    first = argparse.ArgumentParser(add_help=False)
    first.add_argument("--spec", type=Path, help="scene spec, e.g. specs/scene_v04.json; other options override it")
    spec = first.parse_known_args(argv)[0].spec
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], parents=[first])
    ap.add_argument(
        "--track", default=TRACK, help="output/td_timeline/<track>_td_60fps.csv, data/raw/music/<track>.wav"
    )
    ap.add_argument("--start", type=int, default=POC_START, help="first rendered frame (CSV row + 1)")
    ap.add_argument("--end", type=int, default=POC_END)
    ap.add_argument("--preroll", type=int, default=PREROLL)
    ap.add_argument("--name", default=NAME, help="scene, cache and render folder name; an existing one is replaced")
    ap.add_argument("--camera", type=Path, help="fixed-lens take (specs/camera_one_take.json); default: the PoC walk")
    for key, value in LOOK.items():
        ap.add_argument(f"--{key.replace('_', '-')}", type=float, default=value)
    ap.add_argument("--cache", action="store_true", help="write the geometry caches")
    ap.add_argument("--render", type=int, default=0, metavar="N", help="render N test frames and time them")
    ap.add_argument("--frames", type=int, nargs="+", default=[], help="render exactly these frames and time them")
    if spec:
        ap.set_defaults(**load_spec(spec))
    a = ap.parse_args(argv)
    try:
        import hou  # noqa: F401
    except ImportError:
        sys.exit("hou not found: run this with hython, or from the Houdini Python Shell")
    look = {k: getattr(a, k) for k in LOOK}
    hou_mod, rep, nodes = build(a.track, a.start, a.end, a.preroll, scene=a.name, camera=a.camera, look=look)
    if a.cache:
        ok = write_caches(rep, nodes)
        hou_mod.hipFile.save()
        if not ok:
            sys.exit("caching stopped: see the messages above")
    if a.render or a.frames:
        render_tests(nodes, a.render, a.frames)


if __name__ == "__main__":
    main()
