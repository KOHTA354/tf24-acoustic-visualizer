"""Join the v04 frames with a pull-out, grade them, add marker + outline + fade + sound. The EXRs are only read.

    uv run python houdini_scan/scripts/assemble_final.py --marker s3 --out renders/v04_final/tf24_v04_final_s3.mov

Frames up to branch_frame come from renders/v04_full, the later ones from --tail. The master is ProRes 422 HQ (10 bit)
with PCM sound. --marker none | m1 | s1 | s3 swaps the marker without rendering anything again;
--tail-map-gain lowers the wall layer smoothly after the camera has left through the ceiling (0.25 = unchanged).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import camera_path as C  # noqa: E402
import marker_overlay as M  # noqa: E402
from preview_mono import KNEE, RENDERS, H, W, decode, fade_out, ordered  # noqa: E402

GAIN, BLACK, GAMMA, FADE_S = (1.25, 0.25, 1.6), 0.005, 1.3, (61.6, 64.0)
ROOT = RENDERS.parent


def grade(image, gain):
    """The v04 grade of preview_mono.mono() as float 0..1, for a 10 bit master."""
    x = np.maximum(np.maximum(image, 0) @ np.array(gain, "f4") - BLACK, 0)
    return np.where(x > KNEE, KNEE + (1 - KNEE) * (1 - np.exp(-(x - KNEE) / (1 - KNEE))), x) ** (1 / GAMMA)


def source_frame(f, branch, tail):
    folder = "v04_full" if f <= branch else tail
    return RENDERS / folder / f"tf24_{folder}.{f:04d}.exr"


def map_gain(frame, ceiling, tail_gain):
    """Wall layer: the v04 value until 0.5 s after the ceiling, tail_gain from 2.5 s after it."""
    return GAIN[1] + (tail_gain - GAIN[1]) * float(C.smooth(ceiling + 30, ceiling + 150, frame))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--view", default="v04_pullout_e1_d2", help="camera file without camera_ and .json")
    ap.add_argument("--tail", default="v04_pullout_e1_d2_blur", help="folder in renders/ with the later frames")
    ap.add_argument("--marker", choices=("none", "m1", "s1", "s3"), default="s3")
    ap.add_argument("--no-outline", action="store_true")
    ap.add_argument("--tail-map-gain", type=float, default=GAIN[1])
    ap.add_argument("--csv", type=Path, default=ROOT.parent / "output/td_timeline/forever_v04_td_60fps.csv")
    ap.add_argument("--wav", type=Path, default=ROOT / "audio/forever_v04_final.wav")
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--end", type=int)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    take = C.load_take(C.SPECS / f"camera_{a.view}.json")
    branch, frames = take["pullout"]["branch_frame"], np.arange(a.start, (a.end or take["end_frame"]) + 1)
    missing = [int(f) for f in frames if not source_frame(f, branch, a.tail).exists()]
    if missing:
        sys.exit(f"{len(missing)} frames are missing, the first is {missing[0]}")
    if a.out.exists():
        sys.exit(f"{a.out} exists already")
    track = M.view_track(a.view, frames)
    ceiling = int(np.argmax(C.evaluate_take(take, np.arange(1, take["end_frame"] + 1))[0][:, 1] > C.HALL["ceiling_y"]))
    outline = M.outline_level(a.view, frames) * (not a.no_outline)
    pulse = M.pulse_track(a.marker, a.csv, a.wav) if a.marker in M.PULSE else None
    names = () if a.marker == "none" else ("source_pos",)

    def work(i):
        f = int(frames[i])
        x = grade(decode(source_frame(f, branch, a.tail)), (GAIN[0], map_gain(f, ceiling, a.tail_map_gain), GAIN[2]))
        x = x + M.overlay(track, i, names, True, float(outline[i]), None if pulse is None else pulse[f - 1])
        return (np.clip(x, 0, 1) * fade_out((f - 1) / C.FPS, FADE_S) * 65535 + 0.5).astype("<u2").tobytes()

    a.out.parent.mkdir(parents=True, exist_ok=True)
    raw = ["-f", "rawvideo", "-pix_fmt", "gray16le", "-s", f"{W}x{H}", "-r", str(C.FPS), "-i", "-"]
    sound = ["-ss", str((a.start - 1) / C.FPS), "-t", str(len(frames) / C.FPS), "-i", str(a.wav)]
    tags = "format=yuv422p10le,setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
    codec = ["-vf", tags, "-c:v", "prores_ks", "-profile:v", "3", "-vendor", "apl0"]
    cmd = ["ffmpeg", "-v", "error", *raw, *sound, "-map", "0:v", "-map", "1:a", *codec, "-c:a", "pcm_s24le"]
    movie = subprocess.Popen([*cmd, str(a.out)], stdin=subprocess.PIPE)
    for data in ordered(work, range(len(frames))):
        movie.stdin.write(data)
    movie.stdin.close()
    if movie.wait():
        sys.exit("ffmpeg could not write the movie")
    print(f"{len(frames)} frames, marker {a.marker}, wall gain after the ceiling {a.tail_map_gain:g}\n{a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
