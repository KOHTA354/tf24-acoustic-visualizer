"""Render the whole frame range of the saved scene, without rebuilding, recaching or saving it.

    caffeinate -i hython scripts/render_sequence.py            # all frames
    caffeinate -i hython scripts/render_sequence.py --resume   # only the frames that are missing

Every frame is logged with its time. A failed frame is tried once more, then listed at the end (exit code 1).
It stops by itself (exit code 3) when the disk is nearly full or the Mac runs on a low battery; go on with --resume.
--limit N ends after N frames (exit code 4 = frames are left), so that a long job can restart Houdini now and then.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHES = ("cache_particles", "cache_flow_curves", "cache_wall_map", "cache_wall_strokes")
MIN_FREE_GB, MIN_BATTERY = 8.0, 20


def frames_to_render(frames, path, resume):
    """All frames, or with resume the missing ones plus the newest file, which a killed render may have cut short."""
    frames = list(frames)
    if not resume:
        return frames
    done = [f for f in frames if path(f).exists()]
    newest = max(done, key=lambda f: path(f).stat().st_mtime, default=None)
    return [f for f in frames if f == newest or not path(f).exists()]


def reason_to_stop(folder):
    """Why the job should pause now, or None."""
    free = shutil.disk_usage(folder).free / 1e9
    if free < MIN_FREE_GB:
        return f"only {free:.1f} GB free"
    if sys.platform == "darwin":
        text = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout
        level = re.search(r"(\d+)%", text)
        if "Battery Power" in text and level and int(level[1]) < MIN_BATTERY:
            return f"on battery, {level[1]} % left"
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--name", default="v02", help="scene to render: hip/tf24_hybrid_<name>.hipnc")
    ap.add_argument("--resume", action="store_true", help="skip frames whose EXR already exists")
    ap.add_argument("--frames", type=int, nargs="+", help="only these frames")
    ap.add_argument("--limit", type=int, default=0, help="stop after this many frames (0 = no limit)")
    ap.add_argument("--check", action="store_true", help="print the settings and stop")
    a = ap.parse_args(argv)
    import hou

    hou.hipFile.load(
        str(ROOT / "hip" / f"tf24_hybrid_{a.name}.hipnc"), suppress_save_prompt=True, ignore_load_warnings=True
    )
    rop = hou.node("/stage/render_poc")
    start, end = (int(rop.parm(p).eval()) for p in ("f1", "f2"))
    for node in hou.node("/obj/tf24").allSubChildren():
        for name in ("omni_share", "omni_flow_gain", "omni_wall_gain"):
            if node.parm(name):
                print(f"{node.path()}/{name} = {node.parm(name).eval():g}")
    for name in CACHES:
        node = hou.node(f"/obj/tf24/{name}")
        loads = node.parm("loadfromdisk").eval()
        missing = [f for f in range(start, end + 1) if not os.path.exists(node.parm("sopoutput").evalAtFrame(f))]
        print(f"{name}: load from disk = {loads}, missing frames = {len(missing)}")
        if not loads or missing:
            sys.exit(f"{name} is not ready")
    picture = hou.node("/stage/karma_poc").parm("picture")
    print(f"frames {start}-{end} -> {picture.evalAtFrame(start)}", flush=True)
    if a.check:
        return

    todo = frames_to_render(a.frames or range(start, end + 1), lambda f: Path(picture.evalAtFrame(f)), a.resume)
    left = len(todo) - a.limit if a.limit else 0
    failed, t0 = [], time.time()
    for f in todo[: a.limit or None]:
        why = reason_to_stop(ROOT)
        if why:
            print(f"STOP before frame {f}: {why}", flush=True)
            sys.exit(3)
        out = Path(picture.evalAtFrame(f))
        for _attempt in range(2):
            t = time.time()
            try:
                rop.render(frame_range=(f, f, 1))
            except hou.Error as err:
                print(f"frame {f}: {err}", flush=True)
            if out.exists() and out.stat().st_mtime >= t - 1:
                print(f"frame {f}: {time.time() - t:.2f} s", flush=True)
                break
        else:
            failed.append(f)
    print(f"total {time.time() - t0:.1f} s, failed frames: {failed or 'none'}, left: {max(left, 0)}", flush=True)
    sys.exit(1 if failed else 4 if left > 0 else 0)


if __name__ == "__main__":
    main()
