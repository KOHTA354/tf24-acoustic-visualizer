"""音響処理: RIR 畳み込み、フレーム同期 STFT、C-C 法 3D インテンシティ.

物理規約（.claude/rules/tf24_physics.md）:
- p = Y+ + Y-,  u = -(Y+ - Y-) / (rho c)
- I_pair = 0.5 * Re(p * conj(u))
- I_xyz = (R.T / 4) @ I_pair   （伝搬方向が正。符号反転しない）
"""

from __future__ import annotations

from math import gcd
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import fftconvolve, get_window, resample_poly

from .geometry import N_CHANNELS, ArrayGeometry

FS = 48000
N_FFT = 2048
WIN_LENGTH = 2048
HOP_BY_FPS = {60: 800, 30: 1600}

RHO = 1.21  # kg/m^3
C = 343.0  # m/s
RHO_C = RHO * C  # 415.03

PEAK_TARGET = 0.99


def hop_length_for_fps(fps: int) -> int:
    if fps not in HOP_BY_FPS:
        raise ValueError(f"fps must be one of {sorted(HOP_BY_FPS)}, got {fps}")
    return HOP_BY_FPS[fps]


def n_frames_for_length(n_samples: int, hop_length: int) -> int:
    """音声長に対応するフレーム数（フレーム k は時刻 k*hop/fs に中心を持つ）."""
    return int(np.ceil(n_samples / hop_length))


# ---------------------------------------------------------------------------
# WAV I/O
# ---------------------------------------------------------------------------


def to_48k(x: np.ndarray, fs: int) -> np.ndarray:
    if fs == FS:
        return x
    g = gcd(FS, fs)
    return resample_poly(x, FS // g, fs // g, axis=0)


def load_music(path: Path) -> np.ndarray:
    """楽曲 WAV を mono float64 / 48kHz で読み込む（異なる fs はリサンプル）."""
    x, fs = sf.read(str(path), dtype="float64", always_2d=True)
    mono = x.mean(axis=1)
    return to_48k(mono, fs)


def load_ir(path: Path) -> np.ndarray:
    """24ch IR を読み込み、各チャンネルの DC を除去して返す (L, 24)."""
    ir, fs = sf.read(str(path), dtype="float64", always_2d=True)
    if ir.shape[1] != N_CHANNELS:
        raise ValueError(f"IR must have {N_CHANNELS} channels, got {ir.shape[1]}")
    ir = to_48k(ir, fs)
    return ir - ir.mean(axis=0, keepdims=True)


def write_wav(path: Path, data: np.ndarray, fs: int = FS) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), data.astype(np.float32), fs, subtype="PCM_24")


# ---------------------------------------------------------------------------
# 畳み込み
# ---------------------------------------------------------------------------


def peak_normalize(x: np.ndarray, target: float = PEAK_TARGET) -> np.ndarray:
    """全チャンネル共通ゲインでピーク正規化（チャンネル間比率は保持）."""
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    if peak <= 0.0 or not np.isfinite(peak):
        return x.copy()
    return x * (target / peak)


def convolve_24ch(music: np.ndarray, ir: np.ndarray) -> np.ndarray:
    """mono 楽曲に 24ch IR を畳み込み (N+L-1, 24) をピーク正規化して返す."""
    if music.ndim != 1:
        raise ValueError("music must be mono (1-D)")
    out = np.empty((music.shape[0] + ir.shape[0] - 1, ir.shape[1]), dtype=np.float64)
    for ch in range(ir.shape[1]):  # チャンネル毎に処理してメモリを抑える
        out[:, ch] = fftconvolve(music, ir[:, ch])
    return peak_normalize(out)


def direct_delay(ir: np.ndarray) -> int:
    """IR の直接音到達遅延 [samples]: 全チャンネルのエネルギー和 sum_ch ir^2 が最大になるサンプル位置.

    TF24 の実測 IR では約 960 samples（20 ms ≒ 音源〜TF24 の伝搬時間）。
    """
    if ir.ndim == 1:
        ir = ir[:, None]
    return int(np.argmax(np.sum(ir * ir, axis=1)))


def compensate_delay(x: np.ndarray, delay: int) -> np.ndarray:
    """畳み込み結果の先頭 `delay` サンプルを捨て、直接音を原音と同じ時刻に揃える.

    原音のサンプル n の直接音は畳み込み後 n + delay に現れるため、トリミング後はサンプル n（フレーム n/hop）に来る。
    """
    if delay < 0:
        raise ValueError(f"delay must be >= 0, got {delay}")
    return x[delay:]


def stereo_downmix(x24: np.ndarray, channel_dirs: np.ndarray, front_weight: float = 0.25) -> np.ndarray:
    """24ch を確認用ステレオへダウンミックス.

    各マイクの向き y_right で等パワーパン、x_front で前方を少し強調する。
    """
    y = np.clip(channel_dirs[:, 1], -1.0, 1.0)
    theta = (y + 1.0) * np.pi / 4.0  # -1 -> 0 (L), +1 -> pi/2 (R)
    front = 1.0 + front_weight * channel_dirs[:, 0]
    gains = np.stack([np.cos(theta) * front, np.sin(theta) * front], axis=1)  # (24, 2)
    return peak_normalize(x24 @ gains)


# ---------------------------------------------------------------------------
# STFT とインテンシティ
# ---------------------------------------------------------------------------


def stft_frames(
    x: np.ndarray,
    hop_length: int,
    n_fft: int = N_FFT,
    win_length: int = WIN_LENGTH,
    max_bin: int | None = None,
    start: int = 0,
    stop: int | None = None,
) -> np.ndarray:
    """フレーム同期 STFT (Hann 窓, center=True).

    x: (N, C)。戻り値: (frames, bins, C) complex。
    フレーム k の中心は sample k*hop_length（時刻 k/fps）に一致する。
    `start`/`stop` でフレーム範囲を、`max_bin` で上限ビン（含む）を絞れる。
    """
    if x.ndim == 1:
        x = x[:, None]
    n_frames = n_frames_for_length(x.shape[0], hop_length)
    stop = n_frames if stop is None else min(stop, n_frames)
    n_bins = n_fft // 2 + 1 if max_bin is None else max_bin + 1

    win = get_window("hann", win_length, fftbins=True)
    if win_length < n_fft:
        pad_l = (n_fft - win_length) // 2
        win = np.pad(win, (pad_l, n_fft - win_length - pad_l))

    half = n_fft // 2
    idx = np.arange(start, stop)[:, None] * hop_length - half + np.arange(n_fft)[None, :]  # (F, n_fft)
    valid = (idx >= 0) & (idx < x.shape[0])
    frames = np.where(valid[..., None], x[np.clip(idx, 0, x.shape[0] - 1)], 0.0)  # (F, n_fft, C)
    frames *= win[None, :, None]
    spec = np.fft.rfft(frames, n=n_fft, axis=1)
    return spec[:, :n_bins, :]


def pair_intensity(Y: np.ndarray, geom: ArrayGeometry) -> np.ndarray:
    """C-C 法による 12 ペア軸方向インテンシティ (..., 12)."""
    y_pos = Y[..., geom.pos_idx]
    y_neg = Y[..., geom.neg_idx]
    p = y_pos + y_neg
    u = -(y_pos - y_neg) / RHO_C
    return 0.5 * np.real(p * np.conj(u))


def intensity_xyz(
    x24: np.ndarray,
    geom: ArrayGeometry,
    hop_length: int,
    n_fft: int = N_FFT,
    win_length: int = WIN_LENGTH,
    max_bin: int | None = None,
    chunk_frames: int = 256,
) -> tuple[np.ndarray, np.ndarray]:
    """24ch 音声から 3D インテンシティ I_xyz (frames, bins, 3) と周波数軸を返す.

    メモリ節約のためフレームをチャンク単位で処理する。
    """
    if x24.ndim != 2 or x24.shape[1] != N_CHANNELS:
        raise ValueError(f"x24 must be (N, {N_CHANNELS})")
    n_frames = n_frames_for_length(x24.shape[0], hop_length)
    n_bins = n_fft // 2 + 1 if max_bin is None else max_bin + 1
    freqs = np.arange(n_bins) * FS / n_fft
    out = np.empty((n_frames, n_bins, 3), dtype=np.float64)
    for s in range(0, n_frames, chunk_frames):
        e = min(s + chunk_frames, n_frames)
        Y = stft_frames(x24, hop_length, n_fft, win_length, max_bin, start=s, stop=e)
        i_pair = pair_intensity(Y, geom)  # (F, B, 12)
        out[s:e] = i_pair @ geom.R_pinv.T  # == (R.T/4) @ I_pair
    return out, freqs
