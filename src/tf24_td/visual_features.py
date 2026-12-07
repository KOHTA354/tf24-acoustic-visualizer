"""帯域別ビジュアル特徴量と TouchDesigner 用タイムライン CSV.

処理順（tf24_physics.md）: 帯域ビン積分 → ベクトル成分の指数平滑化 → 単位方向ベクトル。
角度の平均は行わない。

表現（td_output_spec.md）:
- emission: 強弱 (magnitude_visual^γ) と立ち上がり (onset) でビートに連動
- curl_strength: 方向変化 + 残響（減衰区間）を 0〜1 に引き伸ばす
- dir: 平均方向からのずれを k 倍に誇張し、回転速度制限付き slerp で補間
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
    exaggeration: float  # 方向の揺らぎ誇張倍率 k


BANDS: tuple[Band, ...] = (
    Band("1k", 937.5, 1078.125, smoothing=0.92, alpha=9.0, gain=0.70, exaggeration=3.0),
    Band("2k", 1828.125, 2203.125, smoothing=0.86, alpha=12.0, gain=1.00, exaggeration=4.0),
    Band("4k", 3609.375, 4453.125, smoothing=0.76, alpha=16.0, gain=0.65, exaggeration=3.0),
)

INITIAL_DIRECTION = np.array([-1.0, 0.0, 0.0])
REF_PERCENTILE = 99.0
_EPS = 1e-30

# ソフトゲート（99パーセンタイル基準の相対レベル）
GATE_THRESHOLD_DB = -30.0
GATE_WIDTH_DB = 6.0

# emission = gain * gate * clip(W_MAG * mv^GAMMA + W_ONSET * onset, 0, 1)
EMISSION_GAMMA = 1.5
EMISSION_W_MAG = 0.6
EMISSION_W_ONSET = 0.9
ONSET_FAST_LAMBDA = 0.5
ONSET_SLOW_LAMBDA = 0.9
ONSET_REF_PERCENTILE = 99.0
ONSET_DECAY_S = 0.15

# curl = clip(EMA_λ(gate * (W_DC*dc_n + W_REV*rev)) / p98, 0, 1) ^ CURL_EXPONENT
CURL_W_DC = 0.5
CURL_W_REV = 0.5
CURL_DC_REF_PERCENTILE = 95.0
CURL_REV_REF_PERCENTILE = 95.0
CURL_REF_PERCENTILE = 98.0
CURL_EXPONENT = 1.3
CURL_ACTIVE_GATE = 0.5

# 方向: 平均方向 EMA と回転速度制限付き slerp
DIR_MEAN_LAMBDA = 0.995
DIR_SLERP_RATE = 0.4
DIR_MAX_STEP_DEG = 6.0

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


def _ema1(x: np.ndarray, lam: float) -> np.ndarray:
    return exp_smooth(x[:, None], lam)[:, 0]


def _percentile_ref(x: np.ndarray, q: float) -> float:
    """正の参照値（パーセンタイル）。無効・ゼロなら 1.0."""
    if x.size == 0:
        return 1.0
    r = float(np.percentile(x, q))
    return r if np.isfinite(r) and r > _EPS else 1.0


def log_compress(rel: np.ndarray, alpha: float) -> np.ndarray:
    """log1p(α·rel)/log1p(α) を 0..1 に clip."""
    return np.clip(np.log1p(alpha * rel) / np.log1p(alpha), 0.0, 1.0)


def soft_gate(level_db: np.ndarray) -> np.ndarray:
    """-30dB ± 6dB の smoothstep ソフトゲート (0..1)."""
    t = np.clip((level_db - (GATE_THRESHOLD_DB - GATE_WIDTH_DB)) / (2.0 * GATE_WIDTH_DB), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def peak_hold_decay(x: np.ndarray, decay: float) -> np.ndarray:
    """y[t] = max(x[t], y[t-1]*decay)（立ち上がりの尾を作る）."""
    y = np.empty_like(x)
    prev = 0.0
    for t in range(x.shape[0]):
        prev = max(float(x[t]), prev * decay)
        y[t] = prev
    return y


def onset_envelope(raw_vec: np.ndarray, alpha: float, fps: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """平滑化前の帯域ベクトルから立ち上がり onset と、速い／遅い対数レベルを返す."""
    rmag = np.linalg.norm(raw_vec, axis=1)
    level = log_compress(rmag / _percentile_ref(rmag, REF_PERCENTILE), alpha)
    fast = _ema1(level, ONSET_FAST_LAMBDA)
    slow = _ema1(level, ONSET_SLOW_LAMBDA)
    flux = np.maximum(fast - slow, 0.0)
    flux = np.clip(flux / _percentile_ref(flux, ONSET_REF_PERCENTILE), 0.0, 1.0)
    onset = peak_hold_decay(flux, float(np.exp(-1.0 / (fps * ONSET_DECAY_S))))
    return onset, fast, slow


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


def exaggerate_deviation(u: np.ndarray, k: float, mean_lambda: float = DIR_MEAN_LAMBDA) -> np.ndarray:
    """平均方向 m（u の EMA）からのずれ成分を k 倍して正規化し直す.

    u' = normalize((u·m)m + k(u − (u·m)m))。平均方向側の成分は保つため、
    m から 90° 以内の方向は誇張後も 90° 以内に留まり、伝搬方向は反転しない。
    """
    m = exp_smooth(u, mean_lambda)
    m_norm = np.linalg.norm(m, axis=1, keepdims=True)
    m = np.where(m_norm > _EPS, m / np.maximum(m_norm, _EPS), u)
    par = np.sum(u * m, axis=1, keepdims=True)
    out = par * m + k * (u - par * m)
    n = np.linalg.norm(out, axis=1, keepdims=True)
    return np.where(n > _EPS, out / np.maximum(n, _EPS), u)


def _rotate_towards(cur: np.ndarray, target: np.ndarray, step: float) -> np.ndarray:
    """単位ベクトル cur を target へ大円上で step [rad] 回転."""
    perp = target - float(cur @ target) * cur
    pn = np.linalg.norm(perp)
    if pn < 1e-12:  # 同方向 or 真逆: 任意の直交軸を選ぶ
        ref = np.array([0.0, 0.0, 1.0]) if abs(cur[2]) < 0.9 else np.array([0.0, 1.0, 0.0])
        perp = ref - float(cur @ ref) * cur
        pn = np.linalg.norm(perp)
    perp /= pn
    out = np.cos(step) * cur + np.sin(step) * perp
    return out / np.linalg.norm(out)


def slerp_follow(
    target: np.ndarray,
    active: np.ndarray,
    rate: float = DIR_SLERP_RATE,
    max_step_deg: float = DIR_MAX_STEP_DEG,
    initial: np.ndarray = INITIAL_DIRECTION,
) -> np.ndarray:
    """target へ毎フレーム min(rate·θ, max_step) だけ回転して追従（非アクティブ時は保持）."""
    max_step = np.radians(max_step_deg)
    cur = initial / np.linalg.norm(initial)
    out = np.empty_like(target)
    for t in range(target.shape[0]):
        if active[t]:
            theta = float(np.arccos(np.clip(cur @ target[t], -1.0, 1.0)))
            if theta > 1e-12:
                cur = _rotate_towards(cur, target[t], min(rate * theta, max_step))
        out[t] = cur
    return out


def direction_change(dirs: np.ndarray, full_scale_deg: float = DIR_MAX_STEP_DEG) -> np.ndarray:
    """前フレームとの角度差 / full_scale_deg（既定 6° = 1フレーム最大回転、0..1 clip）。先頭フレームは 0."""
    dc = np.zeros(dirs.shape[0])
    if dirs.shape[0] > 1:
        dots = np.clip(np.sum(dirs[1:] * dirs[:-1], axis=1), -1.0, 1.0)
        dc[1:] = np.degrees(np.arccos(dots)) / full_scale_deg
    return np.clip(dc, 0.0, 1.0)


def curl_strength(
    dchange: np.ndarray, gate: np.ndarray, fast: np.ndarray, slow: np.ndarray, smoothing: float
) -> np.ndarray:
    """方向変化と残響（減衰区間 slow − fast）から乱流強度 0..1 を算出."""
    active = gate > CURL_ACTIVE_GATE
    dc_ref = _percentile_ref(dchange[active] if active.any() else dchange, CURL_DC_REF_PERCENTILE)
    dc_n = np.clip(dchange / dc_ref, 0.0, 1.0)
    decay = np.maximum(slow - fast, 0.0)
    rev = np.clip(decay / _percentile_ref(decay, CURL_REV_REF_PERCENTILE), 0.0, 1.0)
    raw = _ema1(gate * (CURL_W_DC * dc_n + CURL_W_REV * rev), smoothing)
    raw = np.clip(raw / _percentile_ref(raw, CURL_REF_PERCENTILE), 0.0, 1.0)
    return raw**CURL_EXPONENT


def band_features(I_xyz: np.ndarray, freqs: np.ndarray, band: Band, fps: int = 60) -> dict[str, np.ndarray]:
    raw = integrate_band(I_xyz, freqs, band)
    vec = exp_smooth(raw, band.smoothing)
    mag = np.linalg.norm(vec, axis=1)
    rel = mag / _percentile_ref(mag, REF_PERCENTILE)

    magnitude_visual = log_compress(rel, band.alpha)
    level_db = 10.0 * np.log10(np.maximum(rel, _EPS))  # インテンシティはパワー量
    gate = soft_gate(level_db)
    active = gate > 0.0

    onset, fast, slow = onset_envelope(raw, band.alpha, fps)
    drive = np.clip(EMISSION_W_MAG * magnitude_visual**EMISSION_GAMMA + EMISSION_W_ONSET * onset, 0.0, 1.0)
    emission = np.clip(band.gain * gate * drive, 0.0, 1.0)

    # 単位方向は平滑化後のベクトル成分から算出 → 揺らぎ誇張 → slerp 補間
    u = unit_directions(vec, active)
    dirs = slerp_follow(exaggerate_deviation(u, band.exaggeration), active)
    dchange = direction_change(dirs)
    curl = curl_strength(dchange, gate, fast, slow, band.smoothing)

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
        feats = band_features(I_xyz, freqs, b, fps)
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
