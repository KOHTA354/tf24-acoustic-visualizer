"""Check the rendered EXR sequence and make a monochrome preview movie from it. The EXRs are only read.

    uv run python houdini_scan/scripts/preview_mono.py                     # check every frame + 60 fps movie
    uv run python houdini_scan/scripts/preview_mono.py --stills 1271 1279  # PNG stills only

Layers: R flow curves = sharp white, G LiDAR map = faint grey, B scan pulse + wall dashes = bright white.
They are weighted and added in linear light, rolled off, then sRGB encoded, or with --grade BLACK GAMMA: the black
level is subtracted first and the plain gamma replaces sRGB. Needs ffmpeg.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_exr import read_header  # noqa: E402

RENDERS = Path(__file__).resolve().parents[1] / "renders"
W, H = 1280, 720
GAIN = {"flow": 1.0, "map": 0.30, "pulse": 1.6}  # linear weights of R, G, B
KNEE = 0.6  # linear below this, soft shoulder towards 1.0 above


def decode(path):
    """Every pixel of the EXR as float32 [H, W, RGB]; ValueError if ffmpeg reports any problem."""
    cmd = ["ffmpeg", "-v", "error", "-xerror", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "gbrapf32le", "-"]
    run = subprocess.run(cmd, capture_output=True)
    if run.returncode or run.stderr.strip() or len(run.stdout) != W * H * 16:
        raise ValueError(f"cannot decode: {run.stderr.decode(errors='replace').strip()[:200]}")
    g, b, r, _a = np.frombuffer(run.stdout, "<f4").reshape(4, H, W)
    return np.stack([r, g, b], -1)


def check(path):
    """Problems of one frame, as text (empty = good), and its pixels."""
    channels, attrs = read_header(path)
    bad = [f"{c} is {t}" for c, t in channels.items() if t != "HALF"]
    if not {"R", "G", "B"} <= set(channels):
        bad.append(f"channels {sorted(channels)}")
    x0, y0, x1, y1 = np.frombuffer(attrs["displayWindow"], "<i4")
    if (x1 - x0 + 1, y1 - y0 + 1) != (W, H):
        bad.append(f"size {x1 - x0 + 1}x{y1 - y0 + 1}")
    image = decode(path)
    if not np.isfinite(image).all():
        bad.append("NaN or Inf")
    if min(image[..., c].max() for c in range(3)) <= 0:
        bad.append("an empty layer")
    return bad, image


def mono(image, grade=None, gain=None):
    x = np.maximum(image, 0) @ np.array(gain or list(GAIN.values()), "f4")
    if grade:
        x = np.maximum(x - grade[0], 0)
    x = np.where(x > KNEE, KNEE + (1 - KNEE) * (1 - np.exp(-(x - KNEE) / (1 - KNEE))), x)
    if grade:
        x = x ** (1 / grade[1])
    else:
        x = np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.maximum(x, 1e-9) ** (1 / 2.4) - 0.055)
    return (x * 255 + 0.5).astype("u1")


def fade_out(t, fade):
    """Brightness 1 -> 0 between the two times of fade [s] (None = no fade)."""
    if not fade:
        return 1.0
    x = min(max((t - fade[0]) / (fade[1] - fade[0]), 0.0), 1.0)
    return 1.0 - x * x * (3 - 2 * x)


def ordered(function, items, workers=4):
    """function(item) for every item, in order, a few at a time (frames are large: never queue them all)."""
    with ThreadPoolExecutor(workers) as pool:
        queue = deque()
        for item in items:
            queue.append(pool.submit(function, item))
            if len(queue) >= 2 * workers:
                yield queue.popleft().result()
        while queue:
            yield queue.popleft().result()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--name", default="v02", help="renders/<name>/tf24_<name>.####.exr (first PoC: poc)")
    ap.add_argument("--grade", type=float, nargs=2, metavar=("BLACK", "GAMMA"))
    ap.add_argument("--gain", type=float, nargs=3, metavar=("R", "G", "B"), help="layer weights (default 1 0.3 1.6)")
    ap.add_argument("--fade", type=float, nargs=2, metavar=("FROM", "TO"), help="fade to black between these seconds")
    ap.add_argument("--audio", type=Path, help="sound of the movie, starting with its first frame (AAC)")
    ap.add_argument("--crf", type=int, default=14)
    ap.add_argument("--out", help="file name of the movie")
    ap.add_argument("--start", type=int, default=1247)
    ap.add_argument("--end", type=int, default=1486)
    ap.add_argument("--stills", type=int, nargs="+", help="write PNG stills of these frames and stop")
    a = ap.parse_args(argv)
    folder, name = RENDERS / a.name, f"tf24_{a.name}." + "{:04d}.exr"
    if a.stills:
        for f in a.stills:
            out = folder / f"preview_mono_{f}.png"
            raw = ["-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-i", "-"]
            data = mono(decode(folder / name.format(f)), a.grade, a.gain).tobytes()
            subprocess.run(["ffmpeg", "-y", "-v", "error", *raw, str(out)], input=data, check=True)
            print(out)
        return 0

    frames = range(a.start, a.end + 1)
    missing = [f for f in frames if not (folder / name.format(f)).exists()]
    if missing:
        print(f"missing frames: {missing}")
        return 1
    out = folder / (a.out or "preview_mono_60fps.mp4")
    raw = ["-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", "60", "-i", "-"]
    sound = ["-i", str(a.audio), "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "256k"] if a.audio else []
    tags = ["-color_primaries", "bt709", "-colorspace", "bt709", "-color_trc", "iec61966-2-1"]
    codec = ["-c:v", "libx264", "-crf", str(a.crf), "-pix_fmt", "yuv420p", *tags, "-movflags", "+faststart"]
    movie = subprocess.Popen(["ffmpeg", "-y", "-v", "error", *raw, *sound, *codec, str(out)], stdin=subprocess.PIPE)
    broken = {}

    def work(f):
        try:
            bad, image = check(folder / name.format(f))
        except (ValueError, KeyError, IndexError) as err:
            bad, image = [str(err)], np.zeros((H, W, 3), "f4")
        gray = mono(image, a.grade, a.gain) * fade_out((f - a.start) / 60, a.fade)
        return f, bad, (gray + 0.5).astype("u1").tobytes()

    for f, bad, data in ordered(work, frames):
        if bad:
            broken[f] = bad
        movie.stdin.write(data)
    movie.stdin.close()
    if movie.wait():
        print("ffmpeg could not write the movie")
        return 1
    print(f"{len(frames)} frames, broken: {broken or 0}\n{out}")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
