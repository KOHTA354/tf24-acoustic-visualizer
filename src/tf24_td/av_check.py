"""`uv run tf24-av-check <movie>`: 録画した映像の「メリハリ」と「音への追従性」を数値で評価する.

TouchDesigner から書き出した動画（音声付き）を ffmpeg でデコードし、フレームごとに次を測る:

- lit      … 発光率: 輝度 > LIT_THRESHOLD の画素の割合 [%]（古い粒子が画面を埋めていないか）
- luma     … 平均輝度 [0-255]
- clip     … 白飛び率: 輝度 >= 250 の画素の割合 [%]
- audio_db … 同じフレーム区間の音声 RMS [dBFS]

集計指標（`evaluate`）と合格基準（`TARGETS`）:

- lit_median_pct      発光率の中央値（低いほど「無音の黒」が見える）
- contrast_ratio      大音量 20% のフレームの平均輝度 ÷ 小音量 20% のフレームの平均輝度
- loudness_corr       音量 [dB] と平均輝度の相関（遅延 ±MAX_LAG_S の最大値）
- onset_corr          音量の立ち上がりと輝度の立ち上がりの相関（同上）
- clip_p95_pct        白飛び率の 95 パーセンタイル
- flicker_p99         1/30 秒あたりの平均輝度の上昇倍率 (L[t]+1)/(L[t-k]+1) の 99 パーセンタイル
                      （画面全体が一斉に光るストロボ感。粒子が音源から湧き出すだけなら小さい）

ffmpeg が必要（macOS: `brew install ffmpeg`）。
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ANALYSIS_SIZE = (320, 180)  # 解析用に縮小する解像度（指標は解像度にほぼ依存しない）
AUDIO_FS = 48000
LIT_THRESHOLD = 20  # 0-255
CLIP_THRESHOLD = 250
MAX_LAG_S = 0.25  # 音と映像の相関を探す遅延範囲（映像が遅れる方向が正）
LOUD_QUIET_FRACTION = 0.2

# (指標, 比較, 目標値)。"<=" は上限、">=" は下限
FLICKER_LIMIT = 2.5  # p99 brightness rise within 1/30 s (movieout.2: whole hall strobing ~5x)
FLICKER_WINDOW_S = 1.0 / 30.0
TARGETS = {
    "lit_median_pct": ("<=", 25.0),
    "contrast_ratio": (">=", 2.0),
    "loudness_corr": (">=", 0.5),
    "onset_corr": (">=", 0.2),
    "clip_p95_pct": ("<=", 2.0),
    "flicker_p99": ("<=", FLICKER_LIMIT),
}


@dataclass(frozen=True)
class FrameStats:
    fps: float
    lit_pct: np.ndarray
    luma: np.ndarray
    clip_pct: np.ndarray
    audio_db: np.ndarray


# ---------------------------------------------------------------------------
# 指標（純粋関数: テスト対象）
# ---------------------------------------------------------------------------


def frame_stats(gray: np.ndarray, audio: np.ndarray, fps: float, fs: int = AUDIO_FS) -> FrameStats:
    """gray: (frames, H, W) uint8 輝度、audio: mono float。フレームごとの指標を返す（長さは短い方に揃える）."""
    hop = fs / fps
    n = min(gray.shape[0], int(audio.size // hop))
    g = gray[:n].astype(np.float64)
    lit = (g > LIT_THRESHOLD).mean(axis=(1, 2)) * 100.0
    clip = (g >= CLIP_THRESHOLD).mean(axis=(1, 2)) * 100.0
    luma = g.mean(axis=(1, 2))
    edges = np.round(np.arange(n + 1) * hop).astype(int)
    rms = np.array([np.sqrt(np.mean(audio[edges[i] : edges[i + 1]] ** 2)) for i in range(n)])
    audio_db = 20.0 * np.log10(np.maximum(rms, 1e-5))
    return FrameStats(fps, lit, luma, clip, audio_db)


def flicker(luma: np.ndarray, fps: float) -> np.ndarray:
    """Brightness rise over ~1/30 s per frame: (L[t] + 1) / (L[t-k] + 1), k = round(fps / 30) (>= 1)."""
    k = max(1, int(round(FLICKER_WINDOW_S * fps)))
    if luma.size <= k:
        return np.ones(0)
    return (luma[k:] + 1.0) / (luma[:-k] + 1.0)


def _corr(x: np.ndarray, y: np.ndarray) -> float:
    if x.size < 3 or np.std(x) < 1e-12 or np.std(y) < 1e-12:
        return 0.0
    return float(np.corrcoef(x, y)[0, 1])


def lagged_corr(audio: np.ndarray, video: np.ndarray, max_lag: int) -> tuple[float, int]:
    """corr(audio[t], video[t + lag]) の最大値と、その lag [frames]（正 = 映像が遅れる）."""
    best = (-1.0, 0)
    n = min(audio.size, video.size)
    for lag in range(-max_lag, max_lag + 1):
        a = audio[max(0, -lag) : n - max(0, lag)]
        v = video[max(0, lag) : n - max(0, -lag)]
        c = _corr(a, v)
        if c > best[0]:
            best = (c, lag)
    return best


def evaluate(s: FrameStats) -> dict[str, float]:
    max_lag = max(1, int(round(MAX_LAG_S * s.fps)))
    loud_c, loud_lag = lagged_corr(s.audio_db, s.luma, max_lag)
    a_on = np.maximum(np.diff(s.audio_db, prepend=s.audio_db[:1]), 0.0)
    v_on = np.maximum(np.diff(s.luma, prepend=s.luma[:1]), 0.0)
    on_c, on_lag = lagged_corr(a_on, v_on, max_lag)
    order = np.argsort(s.audio_db)
    k = max(1, int(len(order) * LOUD_QUIET_FRACTION))
    quiet, loud = s.luma[order[:k]].mean(), s.luma[order[-k:]].mean()
    fl = flicker(s.luma, s.fps)
    return {
        "frames": float(s.luma.size),
        "fps": float(s.fps),
        "lit_median_pct": float(np.median(s.lit_pct)),
        "lit_quiet_pct": float(s.lit_pct[order[:k]].mean()),
        "lit_loud_pct": float(s.lit_pct[order[-k:]].mean()),
        "luma_median": float(np.median(s.luma)),
        "contrast_ratio": float(loud / max(quiet, 1e-3)),
        "loudness_corr": loud_c,
        "loudness_lag_ms": loud_lag / s.fps * 1000.0,
        "onset_corr": on_c,
        "onset_lag_ms": on_lag / s.fps * 1000.0,
        "clip_p95_pct": float(np.percentile(s.clip_pct, 95)),
        "flicker_p99": float(np.percentile(fl, 99)) if fl.size else 1.0,
    }


def judge(metrics: dict[str, float], targets: dict = TARGETS) -> dict[str, bool]:
    out = {}
    for key, (op, limit) in targets.items():
        v = metrics[key]
        out[key] = v <= limit if op == "<=" else v >= limit
    return out


# ---------------------------------------------------------------------------
# ffmpeg I/O
# ---------------------------------------------------------------------------


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe is None:
        raise RuntimeError("ffmpeg が見つかりません（macOS: brew install ffmpeg）")
    return exe


def probe_fps(movie: Path) -> float:
    exe = shutil.which("ffprobe")
    if exe is None:
        raise RuntimeError("ffprobe が見つかりません（ffmpeg に同梱）")
    out = subprocess.run(
        [exe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate", "-of", "csv=p=0", movie],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    num, _, den = out.partition("/")
    return float(num) / float(den or 1)


def decode(movie: Path, size: tuple[int, int] = ANALYSIS_SIZE) -> tuple[np.ndarray, np.ndarray, float]:
    """(gray frames uint8 (N, H, W), mono audio float32 @ 48 kHz, fps)."""
    exe = _ffmpeg()
    fps = probe_fps(movie)
    w, h = size
    vid = subprocess.run(
        [exe, "-v", "error", "-i", str(movie), "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "-"],
        check=True,
        capture_output=True,
    ).stdout
    aud = subprocess.run(
        [exe, "-v", "error", "-i", str(movie), "-vn", "-ac", "1", "-ar", str(AUDIO_FS), "-f", "f32le", "-"],
        check=True,
        capture_output=True,
    ).stdout
    gray = np.frombuffer(vid, np.uint8).reshape(-1, h, w)
    audio = np.frombuffer(aud, np.float32)
    if audio.size == 0:
        raise RuntimeError(f"音声トラックがありません: {movie}（Movie File Out の Audio CHOP を設定して録画する）")
    return gray, audio, fps


def check_movie(movie: Path) -> dict[str, float]:
    gray, audio, fps = decode(movie)
    return evaluate(frame_stats(gray, audio, fps))


def format_report(name: str, metrics: dict[str, float], ok: dict[str, bool]) -> str:
    lines = [f"[tf24-av-check] {name}  ({metrics['frames']:.0f} frames @ {metrics['fps']:g} fps)"]
    labels = {
        "lit_median_pct": ("発光率 (中央値)", "%"),
        "contrast_ratio": ("明暗比 (大音量/小音量)", "x"),
        "loudness_corr": ("音量追従 (相関)", ""),
        "onset_corr": ("アタック追従 (相関)", ""),
        "clip_p95_pct": ("白飛び (p95)", "%"),
        "flicker_p99": ("ストロボ感 (p99 上昇倍率)", "x"),
    }
    for key, (label, unit) in labels.items():
        op, limit = TARGETS[key]
        extra = ""
        if key == "loudness_corr":
            extra = f"  lag {metrics['loudness_lag_ms']:+.0f} ms"
        elif key == "onset_corr":
            extra = f"  lag {metrics['onset_lag_ms']:+.0f} ms"
        elif key == "lit_median_pct":
            extra = f"  (小音量 {metrics['lit_quiet_pct']:.1f}% / 大音量 {metrics['lit_loud_pct']:.1f}%)"
        mark = "OK " if ok[key] else "NG "
        lines.append(f"  {mark} {label:<22} {metrics[key]:7.3f}{unit}  (目標 {op} {limit:g}){extra}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="tf24-av-check", description=__doc__.splitlines()[0])
    p.add_argument("movies", nargs="+", type=Path, help="TouchDesigner で書き出した音声付き動画（.mov / .mp4）")
    p.add_argument("--json", type=Path, help="指標を JSON で保存するパス")
    args = p.parse_args(argv)

    results, all_ok = {}, True
    for movie in args.movies:
        if not movie.is_file():
            print(f"error: not found: {movie}", file=sys.stderr)
            return 2
        try:
            m = check_movie(movie)
        except (RuntimeError, subprocess.CalledProcessError) as e:
            print(f"error: {movie}: {e}", file=sys.stderr)
            return 2
        ok = judge(m)
        all_ok &= all(ok.values())
        results[str(movie)] = {"metrics": m, "pass": ok}
        print(format_report(movie.name, m, ok))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
