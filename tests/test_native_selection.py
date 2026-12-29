import os
import shutil
import subprocess
from pathlib import Path

import pytest

TESTS = Path(__file__).parent


@pytest.mark.parametrize(
    "suite",
    sorted(path.stem.removeprefix("native_") for path in TESTS.glob("native_*.cpp")),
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
            *os.environ.get("CXXFLAGS", "").split(),
            "-I",
            str(root / "native"),
            str(root / "tests" / f"native_{suite}.cpp"),
            "-o",
            str(executable),
        ],
        check=True,
    )
    subprocess.run([str(executable)], check=True)
