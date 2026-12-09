"""`uv run tf24-prepare-track <audio> --out-name <name>`: 任意の音源 → TouchDesigner 用「音声＋TF24 CSV」ペア.

WAV / MP3 / FLAC / AIFF / OGG など soundfile (libsndfile) が読める形式を受け付ける。
入力は畳み込み前の原音として ``data/raw/music/<name>.wav``（48 kHz・ステレオ）に保存し、通常パイプライン
（``tf24-td``）と同じ処理で TF24 の IR を畳み込んで CSV を作る:

- ``data/raw/music/<name>.wav``             … TouchDesigner の ``Audiofile``（スピーカーで鳴らす残響なしの原音）
- ``output/td_timeline/<name>_td_60fps.csv`` … TouchDesigner の ``Csvfile``（畳み込み後の音で算出。粒子を動かす）
- ``data/processed/<name>_stereo.wav``      … 畳み込み後の確認用ステレオ（ホール残響入り）
- ``data/processed/<name>_24ch.wav``        … 24ch 畳み込み結果（検証用）
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

from . import acoustics as ac
from .cli import PipelineResult, run_pipeline


@dataclass(frozen=True)
class PreparedTrack(PipelineResult):
    music: Path = Path()  # dry source played by TouchDesigner


NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
TD_DIR_NAME = "td"  # TouchDesigner の .toe を置くフォルダ（相対パスの基準）


def default_name(path: Path) -> str:
    """ファイル名から出力名を作る（英数字・`_`・`-` 以外は `_` に置換）."""
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(path).stem).strip("_-")
    return name or "track"


def validate_name(name: str) -> str:
    if not NAME_RE.match(name):
        raise ValueError(f"--out-name には英数字・'_'・'-' のみ使えます（先頭は英数字）: {name!r}")
    return name


def import_audio(src: Path, dst: Path) -> float:
    """任意形式の音源を再生用の原音 WAV（48 kHz・2ch 以上）として ``dst`` に保存し、長さ [s] を返す.

    チャンネル構成は保持する（モノラルは両スピーカーで鳴るよう 2ch に複製）。``src`` がすでに ``dst`` の
    ステレオ WAV なら書き換えない（ユーザーが置いた原音を再エンコードしない）。CSV 側は常に mono 化して解析する。
    """
    src, dst = Path(src), Path(dst)
    try:
        x, fs = sf.read(str(src), dtype="float64", always_2d=True)
    except sf.LibsndfileError as e:
        raise ValueError(f"音声ファイルを読めません（対応形式: WAV / MP3 / FLAC / AIFF / OGG）: {src}: {e}") from e
    if x.shape[0] == 0:
        raise ValueError(f"音声が空です: {src}")
    same = dst.exists() and src.resolve() == dst.resolve()
    if same and x.shape[1] >= 2:
        return x.shape[0] / fs
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    if not same:
        x, fs = ac.to_48k(x, fs), ac.FS
    peak = float(np.max(np.abs(x)))
    if peak > 1.0:  # MP3 デコード等でのオーバーを防ぐ（PCM_24 書き出し時のクリップ回避）
        x = x / peak
    ac.write_wav(dst, x, fs)
    return x.shape[0] / fs


def td_relative(path: Path, project_dir: Path) -> str:
    """``td/tf24_viewer.toe`` から見た相対パス（TouchDesigner の File パラメータにそのまま入れられる形）."""
    rel = Path(path).resolve().relative_to(Path(project_dir).resolve())
    return "../" + rel.as_posix()


def prepare_track(
    input_path: Path,
    out_name: str | None = None,
    fps: int = 60,
    ir_path: Path = Path("data/raw/IR_0mm_24ch.wav"),
    config_dir: Path = Path("config"),
    project_dir: Path = Path("."),
) -> PreparedTrack:
    input_path = Path(input_path)
    name = validate_name(out_name or default_name(input_path))
    music_wav = Path(project_dir) / "data" / "raw" / "music" / f"{name}.wav"
    import_audio(input_path, music_wav)
    res = run_pipeline(music_wav, fps, ir_path, config_dir, project_dir)
    assert res.name == name
    return PreparedTrack(music=music_wav, **vars(res))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tf24-prepare-track", description=__doc__.splitlines()[0])
    p.add_argument("input", type=Path, help="入力音源（WAV / MP3 / FLAC / AIFF / OGG）")
    p.add_argument("--out-name", help="出力名 <name>（既定: 入力ファイル名。英数字・'_'・'-'）")
    p.add_argument("--fps", type=int, choices=sorted(ac.HOP_BY_FPS), default=60)
    p.add_argument("--ir", type=Path, default=Path("data/raw/IR_0mm_24ch.wav"), help="24ch IR WAV")
    p.add_argument("--config-dir", type=Path, default=Path("config"), help="tf24_*.csv のディレクトリ")
    p.add_argument("--project-dir", type=Path, default=Path("."), help="data/ と output/ の基準ディレクトリ")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.input.is_file():
        print(f"error: input not found: {args.input}", file=sys.stderr)
        return 2
    if not args.ir.is_file():
        print(f"error: IR not found: {args.ir}", file=sys.stderr)
        return 2
    try:
        res = prepare_track(args.input, args.out_name, args.fps, args.ir, args.config_dir, args.project_dir)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    seconds = res.n_samples / ac.FS
    print(f"[tf24-prepare-track] {args.input} -> {res.name} ({seconds:.3f} s, {res.n_frames} frames @ {args.fps}fps)")
    delay_ms = res.delay_samples / ac.FS * 1000
    print(f"  IR delay   : {res.delay_samples} samples ({delay_ms:.1f} ms) trimmed -> frame 0 = source time 0")
    print(f"  dry source : {res.music}")
    print(f"  CSV        : {res.csv}")
    print(f"  convolved  : {res.wav_stereo} (hall reverb, for checking) / {res.wav_24ch}")
    print("TouchDesigner (/project1/tf24):")
    print(f"  Audiofile = {td_relative(res.music, args.project_dir)}   (dry source -> speakers)")
    print(f"  Csvfile   = {td_relative(res.csv, args.project_dir)}   (convolved -> particles)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
