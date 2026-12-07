import numpy as np
import pandas as pd
import pytest

from tf24_td.report import az_el_deg, main, parse_csv_name, summary_stats
from tf24_td.visual_features import BANDS, csv_columns


def _synthetic_timeline(n: int = 240, fps: int = 60) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    data = {"frame": np.arange(n), "time_s": np.arange(n) / fps}
    for b in BANDS:
        d = np.tile([-1.0, 0.0, 0.0], (n, 1)) + 0.1 * rng.standard_normal((n, 3))
        d /= np.linalg.norm(d, axis=1, keepdims=True)
        for i, c in enumerate("xyz"):
            data[f"dir_{c}_{b.name}"] = d[:, i]
        for s in ("magnitude_visual", "emission", "direction_change", "curl_strength"):
            data[f"{s}_{b.name}"] = rng.uniform(0, 1, n)
    for g in ("global_activity", "global_emission", "global_curl"):
        data[g] = rng.uniform(0, 1, n)
    return pd.DataFrame(data)[csv_columns()]


def test_parse_csv_name():
    assert parse_csv_name("output/td_timeline/my_song_td_60fps.csv") == ("my_song", 60)
    with pytest.raises(ValueError):
        parse_csv_name("foo.csv")


def test_az_el_convention():
    df = pd.DataFrame({"dir_x_1k": [1.0, 0.0, -1.0, 0.0], "dir_y_1k": [0.0, 1.0, 0.0, -1.0], "dir_z_1k": [0.0] * 4})
    az, el = az_el_deg(df, "1k")
    np.testing.assert_allclose(az, [0, 90, 180, 270])  # 0=前, 90=右, 180=後, 270=左
    np.testing.assert_allclose(el, 0)


def test_report_end_to_end(tmp_path):
    csv_dir = tmp_path / "output" / "td_timeline"
    csv_dir.mkdir(parents=True)
    csv = csv_dir / "synthetic_td_60fps.csv"
    _synthetic_timeline().to_csv(csv, index=False)

    assert main(["--project-dir", str(tmp_path)]) == 0
    png = tmp_path / "output" / "reports" / "synthetic_td_60fps_diagnostics.png"
    stats = tmp_path / "output" / "reports" / "synthetic_td_60fps_stats.csv"
    assert png.is_file() and png.stat().st_size > 10_000
    s = pd.read_csv(stats)
    assert list(s["band"]) == [b.name for b in BANDS]
    assert np.isfinite(s.drop(columns="band").to_numpy()).all()
    assert summary_stats(pd.read_csv(csv)).shape[0] == len(BANDS)
