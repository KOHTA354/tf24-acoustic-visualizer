"""`uv run tf24-td` エントリポイント: 楽曲 → 24ch 畳み込み → 3D インテンシティ → TD CSV."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import acoustics as ac
from .geometry import load_geometry
from .visual_features import build_timeline, max_band_bin, write_timeline

DUMMY_NAME = "dummy"
DUMMY_SECONDS = 10.0


@dataclass(frozen=True)
class PipelineResult:
    name: str
    wav_24ch: Path
    wav_stereo: Path
    csv: Path
    n_samples: int
    n_frames: int
    delay_samples: int = 0  # IR direct-sound delay trimmed from the convolved signal


def generate_dummy(path: Path, seconds: float = DUMMY_SECONDS, seed: int = 0) -> Path:
    """10 秒・48kHz のテスト用パルス＋ノイズ音源を生成する."""
    rng = np.random.default_rng(seed)
    n = int(round(seconds * ac.FS))
    t = np.arange(n) / ac.FS
    x = 0.05 * rng.standard_normal(n)  # 背景ノイズ
    burst_len = int(0.05 * ac.FS)
    env = np.exp(-np.arange(burst_len) / (0.01 * ac.FS))
    for k, start_s in enumerate(np.arange(0.25, seconds, 0.5)):
        s = int(start_s * ac.FS)
        e = min(s + burst_len, n)
        f0 = (1000.0, 2000.0, 4000.0)[k % 3]  # 各帯域を順に励起
        burst = 0.6 * env * (rng.standard_normal(burst_len) * 0.5 + np.sin(2 * np.pi * f0 * t[s : s + burst_len]))
        x[s:e] += burst[: e - s]
        x[s] += 0.9  # インパルス
    x /= np.max(np.abs(x)) / 0.9
    ac.write_wav(path, x[:, None])
    return path


def run_pipeline(
    input_wav: Path,
    fps: int = 60,
    ir_path: Path = Path("data/raw/IR_0mm_24ch.wav"),
    config_dir: Path = Path("config"),
    project_dir: Path = Path("."),
) -> PipelineResult:
    hop = ac.hop_length_for_fps(fps)
    input_wav = Path(input_wav)
    name = input_wav.stem
    project_dir = Path(project_dir)

    geom = load_geometry(config_dir)
    music = ac.load_music(input_wav)
    ir = ac.load_ir(ir_path)

    # 直接音の伝搬遅延を差し引き、畳み込み後の音（と CSV のフレーム 0）を原音の時刻に揃える
    delay = ac.direct_delay(ir)
    x24 = ac.compensate_delay(ac.convolve_24ch(music, ir), delay)
    wav_24ch = project_dir / "data" / "processed" / f"{name}_24ch.wav"
    wav_stereo = project_dir / "data" / "processed" / f"{name}_stereo.wav"
    ac.write_wav(wav_24ch, x24)
    ac.write_wav(wav_stereo, ac.stereo_downmix(x24, geom.channel_dirs))

    max_bin = max_band_bin(ac.FS / ac.N_FFT)
    I_xyz, freqs = ac.intensity_xyz(x24, geom, hop, max_bin=max_bin)
    df = build_timeline(I_xyz, freqs, fps)

    n_frames = ac.n_frames_for_length(x24.shape[0], hop)
    if len(df) != n_frames:
        raise RuntimeError(f"frame count mismatch: csv={len(df)} audio={n_frames}")

    csv_path = project_dir / "output" / "td_timeline" / f"{name}_td_{fps}fps.csv"
    write_timeline(df, csv_path)
    return PipelineResult(name, wav_24ch, wav_stereo, csv_path, x24.shape[0], n_frames, delay)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tf24-td", description=__doc__)
    p.add_argument("--input", type=Path, help="入力楽曲 WAV (例: data/raw/music/<name>.wav)")
    p.add_argument("--fps", type=int, choices=sorted(ac.HOP_BY_FPS), default=60)
    p.add_argument("--generate-dummy", action="store_true", help="10秒のテスト音源を生成してパイプラインを実行")
    p.add_argument("--ir", type=Path, default=Path("data/raw/IR_0mm_24ch.wav"), help="24ch IR WAV")
    p.add_argument("--config-dir", type=Path, default=Path("config"), help="tf24_*.csv のディレクトリ")
    p.add_argument("--project-dir", type=Path, default=Path("."), help="data/ と output/ の基準ディレクトリ")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.generate_dummy:
        input_wav = generate_dummy(args.project_dir / "data" / "raw" / "music" / f"{DUMMY_NAME}.wav")
        print(f"[tf24-td] generated dummy input: {input_wav}")
    elif args.input is not None:
        input_wav = args.input
    else:
        print("error: --input <wav> または --generate-dummy を指定してください", file=sys.stderr)
        return 2
    if not Path(input_wav).is_file():
        print(f"error: input not found: {input_wav}", file=sys.stderr)
        return 2
    if not args.ir.is_file():
        print(f"error: IR not found: {args.ir}", file=sys.stderr)
        return 2

    res = run_pipeline(input_wav, args.fps, args.ir, args.config_dir, args.project_dir)
    print(f"[tf24-td] 24ch WAV : {res.wav_24ch}")
    print(f"[tf24-td] stereo   : {res.wav_stereo}")
    print(f"[tf24-td] CSV      : {res.csv} ({res.n_frames} frames @ {args.fps}fps, {res.n_samples} samples)")
    print(f"[tf24-td] IR direct-sound delay compensated: {res.delay_samples} samples")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
