"""診断レポート: タイムライン CSV（＋確認用ステレオ WAV）から時系列グラフと統計表を出力する.

`uv run tf24-td-report` で `output/td_timeline/*_td_*fps.csv` をすべて処理し、
`output/reports/<stem>_diagnostics.png` と `output/reports/<stem>_stats.csv` を書き出す。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import soundfile as sf  # noqa: E402

from .visual_features import BANDS  # noqa: E402

_CSV_RE = re.compile(r"^(?P<name>.+)_td_(?P<fps>\d+)fps$")
_BAND_COLORS = {"1k": "#2a6fdb", "2k": "#d9480f", "4k": "#2b8a3e"}
_AXIS_COLORS = ("#c92a2a", "#1971c2", "#5c940d")


def parse_csv_name(csv_path: Path | str) -> tuple[str, int]:
    csv_path = Path(csv_path)
    m = _CSV_RE.match(csv_path.stem)
    if not m:
        raise ValueError(f"unexpected timeline CSV name: {csv_path.name}")
    return m["name"], int(m["fps"])


def audio_envelope_db(wav_path: Path, fps: int, n_frames: int) -> np.ndarray | None:
    """ステレオ WAV のフレーム毎 RMS (dBFS)。ファイルが無ければ None."""
    if not Path(wav_path).is_file():
        return None
    x, fs = sf.read(str(wav_path), dtype="float64", always_2d=True)
    mono = x.mean(axis=1)
    hop = fs // fps
    env = np.full(n_frames, -120.0)
    for k in range(n_frames):
        seg = mono[max(0, k * hop - hop // 2) : k * hop + hop // 2]
        if seg.size:
            env[k] = 20.0 * np.log10(np.sqrt(np.mean(seg**2)) + 1e-12)
    return env


def az_el_deg(df: pd.DataFrame, band: str) -> tuple[np.ndarray, np.ndarray]:
    """azimuth（上から見て時計回り, 0°=前, 90°=右）と elevation（+上）."""
    x, y, z = (df[f"dir_{c}_{band}"].to_numpy() for c in "xyz")
    az = np.degrees(np.arctan2(y, x)) % 360.0
    el = np.degrees(np.arcsin(np.clip(z, -1.0, 1.0)))
    return az, el


def summary_stats(df: pd.DataFrame) -> pd.DataFrame:
    """帯域別の表現力指標（飽和率・レンジ・方向の揺らぎ）."""
    rows = []
    for b in BANDS:
        n = b.name
        em = df[f"emission_{n}"].to_numpy()
        mv = df[f"magnitude_visual_{n}"].to_numpy()
        dc = df[f"direction_change_{n}"].to_numpy()
        cu = df[f"curl_strength_{n}"].to_numpy()
        d = df[[f"dir_x_{n}", f"dir_y_{n}", f"dir_z_{n}"]].to_numpy()
        mean_dir = d.mean(axis=0)
        mean_dir /= max(np.linalg.norm(mean_dir), 1e-12)
        dev_deg = np.degrees(np.arccos(np.clip(d @ mean_dir, -1.0, 1.0)))
        em_max = em.max() if em.size else 0.0
        rows.append(
            {
                "band": n,
                "emission_saturated_frac": float(np.mean(em >= 0.95 * em_max)) if em_max > 0 else 0.0,
                "emission_zero_frac": float(np.mean(em <= 0.0)),
                "magnitude_visual_p50": float(np.median(mv)),
                "magnitude_visual_p90": float(np.percentile(mv, 90)),
                "direction_change_mean": float(dc.mean()),
                "direction_change_p99": float(np.percentile(dc, 99)),
                "curl_strength_max": float(cu.max()),
                "curl_strength_p90": float(np.percentile(cu, 90)),
                "mean_dir_x": float(mean_dir[0]),
                "mean_dir_y": float(mean_dir[1]),
                "mean_dir_z": float(mean_dir[2]),
                "dev_from_mean_p50_deg": float(np.median(dev_deg)),
                "dev_from_mean_p95_deg": float(np.percentile(dev_deg, 95)),
            }
        )
    return pd.DataFrame(rows)


def render_report(csv_path: Path, out_dir: Path, stereo_wav: Path | None = None) -> tuple[Path, Path]:
    csv_path = Path(csv_path)
    name, fps = parse_csv_name(csv_path)
    df = pd.read_csv(csv_path)
    t = df["time_s"].to_numpy()
    env = audio_envelope_db(stereo_wav, fps, len(df)) if stereo_wav is not None else None

    nb = len(BANDS)
    fig = plt.figure(figsize=(18, 4 + 3.2 * (nb + 1)), constrained_layout=True)
    gs = fig.add_gridspec(nb + 2, 4, width_ratios=[3, 3, 3, 1.6])
    fig.suptitle(f"{name}  ({fps} fps, {len(df)} frames, {t[-1] if len(t) else 0:.2f} s)", fontsize=14)

    # 1 行目: 音声エンベロープ + global 指標
    ax = fig.add_subplot(gs[0, :3])
    if env is not None:
        ax2 = ax.twinx()
        ax2.fill_between(t, env, -80, color="0.85", step="mid", label="stereo RMS (dBFS)")
        ax2.set_ylim(-80, 0)
        ax2.set_ylabel("RMS dBFS")
        ax.set_zorder(ax2.get_zorder() + 1)
        ax.patch.set_visible(False)
    for col, c in zip(("global_activity", "global_emission", "global_curl"), ("k", "#e8590c", "#7048e8"), strict=True):
        ax.plot(t, df[col], color=c, lw=1.0, label=col)
    ax.set_ylim(-0.02, 1.05)
    ax.set_title("global metrics (grey = audio envelope)")
    ax.legend(loc="upper right", fontsize=8, ncol=3)

    # 統計表
    stats = summary_stats(df)
    axt = fig.add_subplot(gs[0, 3])
    axt.axis("off")
    show = stats.set_index("band")[
        [
            "emission_saturated_frac",
            "magnitude_visual_p50",
            "curl_strength_max",
            "dev_from_mean_p95_deg",
        ]
    ].T
    show.index = ["emission sat.", "mag_vis p50", "curl max", "dir dev p95°"]
    tbl = axt.table(cellText=np.round(show.to_numpy(), 3), rowLabels=show.index, colLabels=show.columns, loc="center")
    tbl.scale(1, 1.6)
    axt.set_title("expressiveness")

    # 帯域別
    for i, b in enumerate(BANDS, start=1):
        n = b.name
        a1 = fig.add_subplot(gs[i, 0])
        a1.plot(t, df[f"magnitude_visual_{n}"], color=_BAND_COLORS[n], lw=1.0, label="magnitude_visual")
        a1.plot(t, df[f"emission_{n}"], color="k", lw=0.9, ls="--", label="emission")
        a1.set_ylim(-0.02, 1.05)
        a1.set_title(f"[{n}] magnitude / emission")
        a1.legend(fontsize=7, loc="upper right")

        a2 = fig.add_subplot(gs[i, 1], sharex=a1)
        for c, col in zip("xyz", _AXIS_COLORS, strict=True):
            a2.plot(t, df[f"dir_{c}_{n}"], color=col, lw=0.9, label=f"dir_{c}")
        a2.set_ylim(-1.05, 1.05)
        a2.set_title(f"[{n}] direction (x=front, y=right, z=up)")
        a2.legend(fontsize=7, loc="lower right", ncol=3)

        a3 = fig.add_subplot(gs[i, 2], sharex=a1)
        a3.plot(t, df[f"direction_change_{n}"], color="0.4", lw=0.8, label="direction_change")
        a3.plot(t, df[f"curl_strength_{n}"], color="#7048e8", lw=1.2, label="curl_strength")
        a3.set_ylim(-0.02, 1.05)
        a3.set_title(f"[{n}] direction change / curl")
        a3.legend(fontsize=7, loc="upper right")

        az, el = az_el_deg(df, n)
        a4 = fig.add_subplot(gs[i, 3])
        sc = a4.scatter(az, el, c=df[f"magnitude_visual_{n}"], s=4, cmap="viridis", vmin=0, vmax=1)
        a4.set_xlim(0, 360)
        a4.set_ylim(-90, 90)
        a4.set_xticks([0, 90, 180, 270, 360], ["F", "R", "B", "L", "F"])
        a4.set_title(f"[{n}] az / el")
        fig.colorbar(sc, ax=a4, fraction=0.05)

    # 最終行: 各帯域 magnitude_visual 重ね描き（ビート感の比較用）
    al = fig.add_subplot(gs[nb + 1, :3])
    for b in BANDS:
        al.plot(t, df[f"magnitude_visual_{b.name}"], color=_BAND_COLORS[b.name], lw=0.9, label=b.name)
    al.set_xlabel("time [s]")
    al.set_ylim(-0.02, 1.05)
    al.set_title("magnitude_visual overlay")
    al.legend(fontsize=8, loc="upper right", ncol=3)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = csv_path.stem
    png = out_dir / f"{stem}_diagnostics.png"
    stats_csv = out_dir / f"{stem}_stats.csv"
    fig.savefig(png, dpi=110)
    plt.close(fig)
    stats.to_csv(stats_csv, index=False, float_format="%.6f")
    return png, stats_csv


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tf24-td-report", description=__doc__)
    p.add_argument("csv", nargs="*", type=Path, help="タイムライン CSV（省略時は output/td_timeline/*.csv 全件）")
    p.add_argument("--project-dir", type=Path, default=Path("."), help="data/ と output/ の基準ディレクトリ")
    p.add_argument("--out-dir", type=Path, default=None, help="出力先（既定: <project-dir>/output/reports）")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    proj = args.project_dir
    out_dir = args.out_dir or proj / "output" / "reports"
    csvs = args.csv or sorted((proj / "output" / "td_timeline").glob("*_td_*fps.csv"))
    if not csvs:
        print("error: timeline CSV が見つかりません（先に uv run tf24-td を実行してください）", file=sys.stderr)
        return 2
    for csv_path in csvs:
        name, _ = parse_csv_name(csv_path)
        stereo = proj / "data" / "processed" / f"{name}_stereo.wav"
        png, stats_csv = render_report(csv_path, out_dir, stereo)
        print(f"[tf24-td-report] {png}")
        print(f"[tf24-td-report] {stats_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
