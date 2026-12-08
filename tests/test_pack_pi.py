"""tools/pack_pi.py: the Pi deployment package (structure, line endings, no overwrite). No network, temp folders."""

from __future__ import annotations

import io
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import pack_pi  # noqa: E402


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    """A tiny git project with the files a package needs."""
    root = tmp_path / "proj"
    files = {
        "VERSION": "9.9.9\n",
        "pyproject.toml": "[project]\nname='x'\n",
        "src/tactmon/__init__.py": "",
        "deploy/pi/takt.sh": "#!/usr/bin/env bash\r\necho hi\r\n",
        "deploy/windows/run_dev.bat": "@echo off\r\n",
        "docs/screenshots/a.png": "png",
    }
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    (root / "line_configs").mkdir()
    for name in ("JAT1.xlsx", "JAT1.backup.xlsx", "~$JAT1.xlsx"):
        (root / "line_configs" / name).write_bytes(b"xlsx")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A", "--", ".", ":!line_configs"], cwd=root, check=True)
    return root


def _wheel(tmp_path: Path, name: str) -> Path:
    path = tmp_path / name
    path.write_bytes(b"whl")
    return path


def _build(project: Path, tmp_path: Path) -> Path:
    out = pack_pi.package_path(project)
    wheels = [_wheel(tmp_path, "setuptools-80.0-py3-none-any.whl")]
    pack_pi.build_package(project, out, project / "line_configs" / "JAT1.xlsx", wheels, "File hợp lệ. Trạm: FA1")
    return out


def test_line_files_skip_backups_and_excel_lock_files(project: Path) -> None:
    assert [p.name for p in pack_pi.line_files(project)] == ["JAT1.xlsx"]


def test_package_has_code_line_file_wheels_and_installer_but_no_pc_only_files(project: Path, tmp_path: Path) -> None:
    out = _build(project, tmp_path)
    assert out.name == "TACK_CONTROL-pi-v9.9.9.tar.gz"
    with tarfile.open(out) as tar:
        names = set(tar.getnames())
    top = pack_pi.TOP
    for need in ("deploy/pi/takt.sh", "line_configs/JAT1.xlsx", "wheels/setuptools-80.0-py3-none-any.whl",
                 "cai_dat.sh", "HUONG_DAN.txt", "VERSION"):
        assert f"{top}/{need}" in names
    assert not any("deploy/windows" in n or "screenshots" in n or "backup" in n for n in names)
    assert not out.with_name(out.name + ".part").exists()
    assert pack_pi.inspect_package(out) == []


def test_shell_scripts_get_lf_and_execute_permission(project: Path, tmp_path: Path) -> None:
    out = _build(project, tmp_path)
    with tarfile.open(out) as tar:
        member = tar.getmember(f"{pack_pi.TOP}/deploy/pi/takt.sh")
        assert member.mode == 0o755
        assert b"\r" not in tar.extractfile(member).read()
        readme = tar.extractfile(f"{pack_pi.TOP}/HUONG_DAN.txt").read().decode("utf-8")
    assert "v9.9.9" in readme and "line_configs/JAT1.xlsx" in readme and "@" not in readme


def test_inspect_reports_crlf_missing_wheels_and_two_line_files(tmp_path: Path) -> None:
    bad = tmp_path / "bad.tar.gz"
    with tarfile.open(bad, "w:gz") as tar:
        for name, data, mode in (("cai_dat.sh", b"a\r\n", 0o644), ("line_configs/a.xlsx", b"x", 0o644),
                                 ("line_configs/b.xlsx", b"x", 0o644)):
            pack_pi._add(tar, name, data, 0)
            tar.getmember(f"{pack_pi.TOP}/{name}").mode = mode
        info = tarfile.TarInfo(f"{pack_pi.TOP}/deploy/pi/raw.sh")  # added without the normaliser
        info.size, info.mode = 3, 0o644
        tar.addfile(info, io.BytesIO(b"a\r\n"))
    problems = pack_pi.inspect_package(bad)
    assert any("thiếu pyproject.toml" in p for p in problems)
    assert any("2 file .xlsx" in p for p in problems)
    assert any("không có wheels" in p for p in problems)
    assert any("raw.sh: có CRLF" in p for p in problems)
    assert any("raw.sh: không có quyền chạy" in p for p in problems)


def test_existing_package_is_moved_to_old_never_overwritten(project: Path, tmp_path: Path, monkeypatch) -> None:
    out = _build(project, tmp_path)
    monkeypatch.setattr(pack_pi, "PROJECT", project)
    monkeypatch.setattr(pack_pi, "INTERACTIVE", False)
    monkeypatch.setattr(pack_pi, "check_line_file", lambda path: (True, "ok", 0))
    monkeypatch.setattr(pack_pi, "download_wheels", lambda dest: pytest.fail("must stop before downloading"))
    assert pack_pi.action_pack([]) == 1  # refused without --force
    assert out.exists()

    moved = pack_pi.retire(out)
    assert moved.parent.name == "OLD" and moved.exists() and not out.exists()


def test_unknown_command_and_menu_exit(monkeypatch) -> None:
    assert pack_pi.main(["nope"]) == 2
    monkeypatch.setattr(pack_pi, "INTERACTIVE", False)  # main() sets it; monkeypatch restores it
    monkeypatch.setattr("builtins.input", lambda prompt="": "0")
    assert pack_pi.main([]) == 0
