import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import assemble_final as A  # noqa: E402
from preview_mono import mono  # noqa: E402


def test_grade_is_the_v04_grade():
    x = np.random.default_rng(1).random((40, 50, 3), "f4") ** 3
    old = mono(x, (A.BLACK, A.GAMMA), A.GAIN)
    assert np.abs(A.grade(x, A.GAIN) * 255 - old).max() <= 0.51


def test_frames_change_over_after_the_branch_and_the_wall_gain_moves_late():
    assert A.source_frame(2881, 2881, "x").parent.name == "v04_full"
    assert A.source_frame(2882, 2881, "x").name == "tf24_x.2882.exr"
    assert A.map_gain(3138, 3137, 0.18) == A.GAIN[1] and A.map_gain(3400, 3137, 0.18) == pytest.approx(0.18)
