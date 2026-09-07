from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


def test_remote_booster_shell_syntax() -> None:
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash indisponible")
    root = Path(__file__).resolve().parents[2]
    script = root / "ops" / "booster" / "bootstrap.sh"
    result = subprocess.run(
        [bash, "-n", str(script)],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
