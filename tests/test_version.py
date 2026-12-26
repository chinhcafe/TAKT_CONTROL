import re
from pathlib import Path

import tactmon


def test_package_version_matches_pyproject():
    # no tomllib: it is 3.11+ and the code must also run on Python 3.10 (Ubuntu 22.04 on a Pi)
    text = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^\[project\][^\[]*?^version\s*=\s*"([^"]+)"', text, re.M | re.S).group(1)
    assert tactmon.__version__ == version
