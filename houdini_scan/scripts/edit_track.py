"""Cut the audio of a render from a longer master, with headroom, and build the reference track of the final video.

    uv run python houdini_scan/scripts/edit_track.py cut     # houdini_scan/audio/<name>.wav (dry, 48 kHz / 24 bit)
    uv run tf24-prepare-track houdini_scan/audio/<name>.wav --out-name <name>
    uv run python houdini_scan/scripts/edit_track.py final   # houdini_scan/audio/<name>_final.wav (dry + reverb tail)

Settings: specs/edit_v04.json. The source is only read. An existing output is kept unless --force is given.
The whole source is resampled first, then one constant gain brings the true peak of the cut to the target: no limiter,
no clipping, so the dynamics stay the same. Put the printed gain into loud_ref_db of the scene spec.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
FS = 48000
FPS = 60


def true_peak_db(x):
    """Peak of the 8x oversampled signal in dB."""
    return 20 * np.log10(max(np.abs(resample_poly(x, 8, 1, axis=0)).max(), 1e-9))


def join(x, fs, parts, fade_ms):
    """Butt the parts together; the material before each later part fades in over the last fade_ms of the one before.

    The bar lines keep their exact places and the first attack after the join is untouched."""
    n = int(fs * fade_ms / 1000)
    ramp = np.linspace(0.0, 1.0, n)[:, None]
    out = []
    for start, stop in parts:
        a = round(start * fs)
        piece = x[a : None if stop is None else round(stop * fs)].copy()
        if out:
            out[-1][-n:] = out[-1][-n:] * (1 - ramp) + x[a - n : a] * ramp
        else:
            piece[: fs // 500] *= np.linspace(0.0, 1.0, fs // 500)[:, None]
        out.append(piece)
    return np.concatenate(out)


def cut(spec, source, out):
    x, fs = sf.read(source, dtype="float64", always_2d=True)
    if fs != FS:
        g = np.gcd(FS, fs)
        x = resample_poly(x, FS // g, fs // g, axis=0)
    y = join(x, FS, spec["parts"], spec["join_fade_ms"])
    peak = true_peak_db(y)
    gain = min(0.0, spec["true_peak_dbtp"] - peak)
    y *= 10 ** (gain / 20)
    write(out, y)
    print(f"{out}: {len(y) / FS:.3f} s, true peak {peak:+.2f} dBTP -> {true_peak_db(y):+.2f}, gain {gain:+.2f} dB")
    return gain


def final(spec, dry_path, wet_path, out):
    dry, fs_d = sf.read(dry_path, dtype="float64", always_2d=True)
    wet, fs_w = sf.read(wet_path, dtype="float64", always_2d=True)
    if (fs_d, fs_w) != (FS, FS):
        raise ValueError("both files must be 48 kHz")
    n = spec["frames"] * FS // FPS
    dry, wet = (np.pad(v[:n], ((0, max(0, n - len(v))), (0, 0))) for v in (dry, wet))
    a, b = spec["tail_fade_s"]
    w = np.clip((np.arange(n) / FS - a) / (b - a), 0.0, 1.0)[:, None]
    w = w * w * (3 - 2 * w)
    y = dry * (1 - w) + wet * w
    write(out, y)
    print(f"{out}: {n / FS:.3f} s, true peak {true_peak_db(y):+.2f} dBTP, reverb from {a} to {b} s")


def write(path, y):
    if np.abs(y).max() >= 1.0:
        raise ValueError(f"{path}: would clip")
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, y, FS, subtype="PCM_24")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=("cut", "final"))
    ap.add_argument("--spec", type=Path, default=ROOT / "specs" / "edit_v04.json")
    ap.add_argument("--force", action="store_true", help="replace an existing output")
    a = ap.parse_args(argv)
    spec = json.loads(a.spec.read_text(encoding="utf-8"))
    name = spec["name"]
    out = ROOT / "audio" / (f"{name}.wav" if a.step == "cut" else f"{name}_final.wav")
    if out.exists() and not a.force:
        sys.exit(f"{out} exists (use --force to replace it)")
    if a.step == "cut":
        cut(spec, REPO / spec["source"], out)
    else:
        data = REPO / "data"
        final(spec, data / "raw" / "music" / f"{name}.wav", data / "processed" / f"{name}_stereo.wav", out)


if __name__ == "__main__":
    main()
