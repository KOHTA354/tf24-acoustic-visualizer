"""Render the wide shots (whole octagon in view) from the finished v04 caches, in their own folder.

    hython scripts/render_wide.py --view specs/camera_v04_w1.json --frames 919 2383 3601

The v04 scene is loaded and changed in memory only: it is never saved, and nothing is cached again. The view file holds
the camera keys and the "look" of the shot (07_wide_view.vfl), which may change with the frame (look_ramp).
Output: renders/v04_<view>/tf24_v04_<view>.####.exr
--set key=value tries another look, --tag puts the result in a folder of its own.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_houdini_scene as b  # noqa: E402
import camera_path  # noqa: E402
from render_sequence import CACHES, frames_to_render, reason_to_stop  # noqa: E402

LAYERS = {"flow_curves": "flow", "wall_map": "map", "wall_strokes": "strokes"}
LOOK = {
    "ceiling_gain": 1.0,
    "back_wall_gain": 1.0,
    **{f"{x}_{n}": 1.0 for x in ("gain", "width") for n in ("flow", "map", "strokes")},
}


def view_name(path):
    return Path(path).stem.removeprefix("camera_v04_")


def wide_look(take, changes=()):
    """Look of the view file with 'key=value' changes."""
    look = {**LOOK, **take.get("look", {})}
    look.update({k: float(v) for k, v in (c.split("=") for c in changes)})
    if set(look) != set(LOOK):
        raise ValueError(f"unknown look settings: {sorted(set(look) - set(LOOK))}")
    return look


def insert_look(hou, rep):
    """07 between 06 and OUT_* of every layer. Returns {layer: node}."""
    geo, nodes = hou.node(b.OBJ), {}
    for name, short in LAYERS.items():
        node = b.vex_node(hou, rep, geo, "07_wide_view", f"wide_{short}", "point")
        node.setInput(0, geo.node(f"fade_{short}"))
        geo.node(f"OUT_{name}").setInput(0, node)
        for i, axis in enumerate("XYZ"):
            node.parmTuple("eye")[i].setExpression(f'origin("", "{b.CAM}", "T{axis}")', hou.exprLanguage.Hscript)
        nodes[short] = node
    return nodes


def camera_blur(hou):
    """Motion blur of the camera move only (180 degree shutter). The camera gets its own branch, so that the sub-frame
    samples never ask for caches between two frames; the particles themselves stay sharp."""
    stage = hou.node("/stage")
    cam, below = stage.node("import_cam"), stage.node("wall_strokes")
    after = [(c.outputNode(), c.inputIndex()) for c in cam.outputConnections()]
    blur, merge = stage.createNode("motionblur", "cam_blur"), stage.createNode("merge", "cam_merge")
    cam.setInput(0, None)
    blur.setInput(0, cam)
    merge.setInput(0, below)
    merge.setInput(1, blur)
    for node, i in after:
        node.setInput(i, merge)
    karma = stage.node("karma_poc")
    blur.parm("sample_cameraprim").set(karma.evalParm("camera"))  # its own branch has no render settings to ask
    karma.parm("enablemblur").set(1)
    return blur


def set_look(nodes, look):
    for short, node in nodes.items():
        for parm in ("ceiling_gain", "back_wall_gain", *camera_path.PLAIN):
            node.parm(parm).set(look[parm])
        node.parm("level_gain").set(look[f"gain_{short}"])
        node.parm("width_scale").set(look[f"width_{short}"])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--view", type=Path, required=True)
    ap.add_argument("--frames", type=int, nargs="+", required=True)
    ap.add_argument("--resume", action="store_true", help="skip frames whose EXR already exists")
    ap.add_argument("--set", nargs="*", default=[], metavar="KEY=VALUE")
    ap.add_argument("--blur", action="store_true", help="camera motion blur (use a --tag; only for fast moves)")
    ap.add_argument("--tag", default="")
    a = ap.parse_args(argv)
    import hou

    take = json.loads(a.view.read_text(encoding="utf-8"))
    look = wide_look(take, a.set)
    hou.hipFile.load(
        str(b.ROOT / "hip" / "tf24_hybrid_v04.hipnc"), suppress_save_prompt=True, ignore_load_warnings=True
    )
    for name in CACHES:
        if not hou.node(f"{b.OBJ}/{name}").evalParm("loadfromdisk"):
            sys.exit(f"{name} does not read its cache")
    rep, rop = b.Report(hou), hou.node("/stage/render_poc")
    b.bake_take(hou, rep, hou.node(b.CAM), 1, int(rop.evalParm("f2")), take)
    nodes = insert_look(hou, rep)
    if a.blur:
        camera_blur(hou)
    name = f"v04_{view_name(a.view)}{a.tag and '_' + a.tag}"
    picture = hou.node("/stage/karma_poc").parm("picture")
    picture.set(f"$HIP/../renders/{name}/tf24_{name}.$F4.exr")
    print(name, look, rep.manual, flush=True)
    for f in frames_to_render(a.frames, lambda f: Path(picture.evalAtFrame(f)), a.resume):
        why = reason_to_stop(b.ROOT)
        if why:
            sys.exit(f"STOP before frame {f}: {why}")
        set_look(nodes, camera_path.look_at(take, look, f))
        t = time.time()
        rop.render(frame_range=(f, f, 1))
        out = Path(picture.evalAtFrame(f))
        print(f"frame {f}: {time.time() - t:.1f} s, {out.stat().st_size / 1e6:.2f} MB", flush=True)
    for node in b.vex_wrangles(hou):
        if node.name().startswith("wide_") and node.errors():
            sys.exit(f"{node.path()}: {node.errors()}")


if __name__ == "__main__":
    main()
