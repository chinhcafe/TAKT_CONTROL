import tomllib
from pathlib import Path

import tactmon


def test_package_version_matches_pyproject():
    project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    assert tactmon.__version__ == project["project"]["version"]
