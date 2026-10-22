import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "suite", ["selection", "program", "target_point", "input_sources", "observation_queue",
     "game_mode", "programs", "combat_state", "text_markup", "pod_beam", "frame_budget",
     "projectiles", "enemy_intel", "location", "speakers", "game_ray",
     "navigation", "moments"]
)
def test_native_algorithms(tmp_path: Path, suite: str):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("host C++ compiler unavailable")
    root = Path(__file__).resolve().parents[1]
    executable = tmp_path / f"native_{suite}"
    subprocess.run(
        [
            compiler,
            "-std=c++20",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            str(root / "native"),
            str(root / "tests" / f"native_{suite}.cpp"),
            "-o",
            str(executable),
        ],
        check=True,
    )
    subprocess.run([str(executable)], check=True)
