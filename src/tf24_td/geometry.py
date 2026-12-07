"""TF24 アレイ幾何: 12対向ペアの方向行列 R とタイトフレーム疑似逆行列.

座標系は `[x_front, y_right, z_up]`（+x=前, +y=右, +z=上）。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

N_CHANNELS = 24
N_PAIRS = 12
FRAME_BOUND = 4.0  # R^T R = 4 I

DEFAULT_CONFIG_DIR = Path("config")
CHANNELS_FILE = "tf24_channels.csv"
PAIRS_FILE = "tf24_pairs.csv"

_CHANNEL_COLUMNS = ["channel", "azimuth_deg", "elevation_deg", "direction_x", "direction_y", "direction_z"]
_PAIR_COLUMNS = ["pair_id", "positive_channel", "negative_channel", "axis_x", "axis_y", "axis_z"]


@dataclass(frozen=True)
class ArrayGeometry:
    """12ペアの幾何情報（チャンネル index は 0 始まり）."""

    R: np.ndarray  # (12, 3) ペア軸単位ベクトル
    R_pinv: np.ndarray  # (3, 12) = R.T / 4
    pos_idx: np.ndarray  # (12,) 正側チャンネル index (0-based)
    neg_idx: np.ndarray  # (12,) 負側チャンネル index (0-based)
    channel_dirs: np.ndarray  # (24, 3) 各マイクの向き


def _read_csv(path: Path, required: list[str]) -> pd.DataFrame:
    # CSV は BOM 付き UTF-8 のため utf-8-sig で読む
    df = pd.read_csv(path, encoding="utf-8-sig")
    df.columns = [c.strip() for c in df.columns]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"{path}: missing columns {missing} (found {list(df.columns)})")
    return df


def load_channels(path: Path) -> pd.DataFrame:
    df = _read_csv(Path(path), _CHANNEL_COLUMNS).sort_values("channel").reset_index(drop=True)
    if len(df) != N_CHANNELS or list(df["channel"]) != list(range(1, N_CHANNELS + 1)):
        raise ValueError(f"{path}: expected channels 1..{N_CHANNELS}")
    return df


def load_pairs(path: Path) -> pd.DataFrame:
    df = _read_csv(Path(path), _PAIR_COLUMNS).sort_values("pair_id").reset_index(drop=True)
    if len(df) != N_PAIRS:
        raise ValueError(f"{path}: expected {N_PAIRS} pairs, got {len(df)}")
    return df


def build_direction_matrix(pairs: pd.DataFrame) -> np.ndarray:
    """ペア CSV から方向行列 R (12x3) を構築する."""
    R = pairs[["axis_x", "axis_y", "axis_z"]].to_numpy(dtype=np.float64)
    norms = np.linalg.norm(R, axis=1)
    if not np.allclose(norms, 1.0, atol=1e-9):
        raise ValueError(f"pair axes must be unit vectors, norms={norms}")
    return R


def tight_frame_pinv(R: np.ndarray) -> np.ndarray:
    """タイトフレーム疑似逆行列 R_pinv = R.T / 4 (3x12)."""
    return R.T / FRAME_BOUND


def tight_frame_error(R: np.ndarray) -> float:
    """max |R^T R - 4 I| を返す."""
    return float(np.max(np.abs(R.T @ R - FRAME_BOUND * np.eye(R.shape[1]))))


def verify_tight_frame(R: np.ndarray, atol: float = 1e-12) -> bool:
    """R^T R が 4 I に一致するか（要素ごとの最大誤差 < atol）."""
    return tight_frame_error(R) < atol


def load_geometry(config_dir: Path = DEFAULT_CONFIG_DIR, atol: float = 1e-12) -> ArrayGeometry:
    """config/ から幾何を読み込み、整合性とタイトフレーム性を検証する."""
    config_dir = Path(config_dir)
    channels = load_channels(config_dir / CHANNELS_FILE)
    pairs = load_pairs(config_dir / PAIRS_FILE)

    channel_dirs = channels[["direction_x", "direction_y", "direction_z"]].to_numpy(dtype=np.float64)
    R = build_direction_matrix(pairs)
    pos_idx = pairs["positive_channel"].to_numpy(dtype=int) - 1
    neg_idx = pairs["negative_channel"].to_numpy(dtype=int) - 1

    if not (np.all((0 <= pos_idx) & (pos_idx < N_CHANNELS)) and np.all((0 <= neg_idx) & (neg_idx < N_CHANNELS))):
        raise ValueError("pair channel numbers out of range 1..24")
    if len(set(pos_idx) | set(neg_idx)) != N_CHANNELS:
        raise ValueError("pairs must use each of the 24 channels exactly once")
    # ペア軸は正側マイクの向き、負側マイクはその逆向きであること
    if not np.allclose(channel_dirs[pos_idx], R, atol=1e-9):
        raise ValueError("pair axis does not match positive channel direction")
    if not np.allclose(channel_dirs[neg_idx], -R, atol=1e-9):
        raise ValueError("negative channel is not opposite to pair axis")
    if not verify_tight_frame(R, atol=atol):
        raise ValueError(f"R^T R != 4I (max error {tight_frame_error(R):.3e})")

    return ArrayGeometry(
        R=R,
        R_pinv=tight_frame_pinv(R),
        pos_idx=pos_idx,
        neg_idx=neg_idx,
        channel_dirs=channel_dirs,
    )
