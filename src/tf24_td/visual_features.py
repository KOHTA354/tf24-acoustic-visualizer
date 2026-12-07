"""帯域別ビジュアル特徴量と TouchDesigner 用タイムライン CSV.

処理順（tf24_physics.md）: 帯域ビン積分 → ベクトル成分の指数平滑化 → 単位方向ベクトル。
角度の平均は行わない。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.signal import lfilter


@dataclass(frozen=True)
class Band:
    name: str
    f_lo: float
    f_hi: float
    smoothing: float  # 指数平滑化 λ
    alpha: float  # 対数圧縮係数
    gain: float  # emission ゲイン


BANDS: tuple[Band, ...] = (
    Band("1k", 937.5, 1078.125, smoothing=0.92, alpha=9.0, gain=0.70),
    Band("2k", 1828.125, 2203.125, smoothing=0.86, alpha=12.0, gain=1.00),
    Band("4k", 3609.375, 4453.125, smoothing=0.76, alpha=16.0, gain=0.65),
)

INITIAL_DIRECTION = np.array([-1.0, 0.0, 0.0])
GATE_THRESHOLD_DB = -40.0
GATE_WIDTH_DB = 6.0
REF_PERCENTILE = 99.0
_EPS = 1e-30

FEATURE_SUFFIXES = (
    "dir_x",
    "dir_y",
    "dir_z",
    "magnitude_visual",
    "emission",
    "direction_change",
    "curl_strength",
)
GLOBAL_COLUMNS = ("global_activity", "global_emission", "global_curl")


def csv_columns(bands: tuple[Band, ...] = BANDS) -> list[str]:
    cols = ["frame", "time_s"]
    for b in bands:
        cols += [f"{s}_{b.name}" for s in FEATURE_SUFFIXES]
    return cols + list(GLOBAL_COLUMNS)


def max_band_bin(freqs_step: float, bands: tuple[Band, ...] = BANDS) -> int:
    """全帯域をカバーする最大 FFT ビン index."""
    return int(np.floor(max(b.f_hi for b in bands) / freqs_step + 1e-9))


def band_mask(freqs: np.ndarray, band: Band) -> np.ndarray:
    mask = (freqs >= band.f_lo - 1e-9) & (freqs <= band.f_hi + 1e-9)
    if not mask.any():
        raise ValueError(f"no FFT bins in band {band.name}")
    return mask


def integrate_band(I_xyz: np.ndarray, freqs: np.ndarray, band: Band) -> np.ndarray:
    """帯域内ビンでベクトル成分を周波数積分 (frames, 3)."""
    return I_xyz[:, band_mask(freqs, band), :].sum(axis=1)


def exp_smooth(v: np.ndarray, lam: float) -> np.ndarray:
    """s[t] = lam*s[t-1] + (1-lam)*v[t], s[0] = v[0]（axis=0）."""
    if v.shape[0] == 0:
        return v.copy()
    zi = lam * v[:1]
    y, _ = lfilter([1.0 - lam], [1.0, -lam], v, axis=0, zi=zi)
    return y


def soft_gate(level_db: np.ndarray) -> np.ndarray:
    """-40dB ± 6dB の smoothstep ソフトゲート (0..1)."""
    t = np.clip((level_db - (GATE_THRESHOLD_DB - GATE_WIDTH_DB)) / (2.0 * GATE_WIDTH_DB), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def unit_directions(vec: np.ndarray, active: np.ndarray, initial: np.ndarray = INITIAL_DIRECTION) -> np.ndarray:
    """単位方向ベクトル。非アクティブ／ゼロ長フレームは前フレーム方向を保持."""
    norms = np.linalg.norm(vec, axis=1)
    out = np.empty_like(vec)
    prev = initial / np.linalg.norm(initial)
    for t in range(vec.shape[0]):
        if active[t] and norms[t] > _EPS and np.isfinite(norms[t]):
            prev = vec[t] / norms[t]
        out[t] = prev
    return out


def direction_change(dirs: np.ndarray) -> np.ndarray:
    """前フレームとの角度差 / 90°（0..1 clip）。先頭フレームは 0."""
    dc = np.zeros(dirs.shape[0])
    if dirs.shape[0] > 1:
        dots = np.clip(np.sum(dirs[1:] * dirs[:-1], axis=1), -1.0, 1.0)
        dc[1:] = np.degrees(np.arccos(dots)) / 90.0
    return np.clip(dc, 0.0, 1.0)


def band_features(I_xyz: np.ndarray, freqs: np.ndarray, band: Band) -> dict[str, np.ndarray]:
    vec = exp_smooth(integrate_band(I_xyz, freqs, band), band.smoothing)
    mag = np.linalg.norm(vec, axis=1)

    ref = float(np.percentile(mag, REF_PERCENTILE)) if mag.size else 0.0
    if not np.isfinite(ref) or ref <= _EPS:
        ref = 1.0
    rel = mag / ref

    magnitude_visual = np.clip(np.log1p(band.alpha * rel) / np.log1p(band.alpha), 0.0, 1.0)
    level_db = 10.0 * np.log10(np.maximum(rel, _EPS))  # インテンシティはパワー量
    gate = soft_gate(level_db)
    emission = np.clip(gate * band.gain, 0.0, 1.0)

    dirs = unit_directions(vec, active=gate > 0.0)
    dchange = direction_change(dirs)
    # 乱流強度: ゲートで重み付けした方向変化を平滑化して持続感を与える
    curl = np.clip(np.sqrt(np.clip(exp_smooth(dchange * gate, band.smoothing), 0.0, None)), 0.0, 1.0)

    return {
        "dir_x": dirs[:, 0],
        "dir_y": dirs[:, 1],
        "dir_z": dirs[:, 2],
        "magnitude_visual": magnitude_visual,
        "emission": emission,
        "direction_change": dchange,
        "curl_strength": curl,
    }


def build_timeline(I_xyz: np.ndarray, freqs: np.ndarray, fps: int, bands: tuple[Band, ...] = BANDS) -> pd.DataFrame:
    """I_xyz (frames, bins, 3) から TD 用タイムライン DataFrame を作る."""
    n_frames = I_xyz.shape[0]
    data: dict[str, np.ndarray] = {
        "frame": np.arange(n_frames, dtype=np.int64),
        "time_s": np.arange(n_frames) / float(fps),
    }
    gains = np.array([b.gain for b in bands])
    mv, em, cu = [], [], []
    for b in bands:
        feats = band_features(I_xyz, freqs, b)
        for s in FEATURE_SUFFIXES:
            data[f"{s}_{b.name}"] = feats[s]
        mv.append(feats["magnitude_visual"])
        em.append(feats["emission"])
        cu.append(feats["curl_strength"])

    w = gains / gains.sum()
    data["global_activity"] = np.clip(w @ np.array(mv), 0.0, 1.0)
    data["global_emission"] = np.clip(np.max(np.array(em), axis=0), 0.0, 1.0)
    data["global_curl"] = np.clip(w @ np.array(cu), 0.0, 1.0)

    df = pd.DataFrame(data)[csv_columns(bands)]
    if not np.isfinite(df.to_numpy(dtype=np.float64)).all():
        raise RuntimeError("timeline contains NaN/Inf")
    return df


def write_timeline(df: pd.DataFrame, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, float_format="%.8f")
