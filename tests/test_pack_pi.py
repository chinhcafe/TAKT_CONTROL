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


ELF_AARCH64 = b"\x7fELF" + bytes(14) + (183).to_bytes(2, "little") + bytes(40)


def _runtime(tmp_path: Path) -> Path:
    """A stand-in for the python-build-standalone archive: python/bin/python3.11 and a relative symlink."""
    path = tmp_path / "cpython-test-aarch64.tar.gz"
    with tarfile.open(path, "w:gz") as tar:
        info = tarfile.TarInfo("python/bin/python3.11")
        info.size, info.mode = len(ELF_AARCH64), 0o775
        tar.addfile(info, io.BytesIO(ELF_AARCH64))
        link = tarfile.TarInfo("python/bin/python3")
        link.type, link.linkname = tarfile.SYMTYPE, "python3.11"
        tar.addfile(link)
        info = tarfile.TarInfo("python/lib/python3.11/os.py")
        info.size = 2
        tar.addfile(info, io.BytesIO(b"#\n"))
    return path


def _site(tmp_path: Path) -> Path:
    """What install_libs leaves behind: one entry per library inspect_package looks for."""
    site = tmp_path / "site"
    for mod in pack_pi.RUNTIME_MODULES:
        if mod == "lgpio":
            (site / "lgpio.py").parent.mkdir(parents=True, exist_ok=True)
            (site / "lgpio.py").write_text("")
            (site / "_lgpio.cpython-311-aarch64-linux-gnu.so").write_bytes(ELF_AARCH64)
        else:
            (site / mod).mkdir(parents=True, exist_ok=True)
            (site / mod / "__init__.py").write_text("")
    (site / "yaml" / "__pycache__").mkdir()
    (site / "yaml" / "__pycache__" / "x.pyc").write_bytes(b"pyc")
    return site


def _build(project: Path, tmp_path: Path) -> Path:
    out = pack_pi.package_path(project)
    pack_pi.build_package(project, out, project / "line_configs" / "JAT1.xlsx", _runtime(tmp_path), _site(tmp_path),
                          "File hợp lệ. Trạm: FA1")
    return out


def test_line_files_skip_backups_and_excel_lock_files(project: Path) -> None:
    assert [p.name for p in pack_pi.line_files(project)] == ["JAT1.xlsx"]


def test_package_has_code_line_file_runtime_and_installer_but_no_pc_only_files(project: Path, tmp_path: Path) -> None:
    out = _build(project, tmp_path)
    assert out.name == "TACK_CONTROL-pi-v9.9.9.tar.gz"
    with tarfile.open(out) as tar:
        names = set(tar.getnames())
    top = pack_pi.TOP
    site = pack_pi.RUNTIME_SITE
    for need in ("deploy/pi/takt.sh", "line_configs/JAT1.xlsx", "runtime/bin/python3.11", "runtime/bin/python3",
                 f"{site}/fastapi/__init__.py", f"{site}/tactmon.pth", "cai_dat.sh", "HUONG_DAN.txt", "VERSION"):
        assert f"{top}/{need}" in names
    assert not any("deploy/windows" in n or "screenshots" in n or "backup" in n or "__pycache__" in n for n in names)
    assert not out.with_name(out.name + ".part").exists()
    assert pack_pi.inspect_package(out) == []


def test_a_tracked_sample_line_file_is_packed_once(project: Path, tmp_path: Path) -> None:
    (project / "line_configs" / "MAU.xlsx").write_bytes(b"xlsx")
    subprocess.run(["git", "add", "-f", "line_configs/MAU.xlsx"], cwd=project, check=True)
    out = pack_pi.package_path(project)
    pack_pi.build_package(project, out, project / "line_configs" / "MAU.xlsx", _runtime(tmp_path), _site(tmp_path))
    with tarfile.open(out) as tar:
        names = tar.getnames()
    assert names.count(f"{pack_pi.TOP}/line_configs/MAU.xlsx") == 1
    assert not any(n.endswith("JAT1.xlsx") for n in names)
    assert pack_pi.inspect_package(out) == []


def test_runtime_keeps_modes_and_symlinks_and_pth_points_at_src(project: Path, tmp_path: Path) -> None:
    out = _build(project, tmp_path)
    top = pack_pi.TOP
    with tarfile.open(out) as tar:
        assert tar.getmember(f"{top}/runtime/bin/python3.11").mode & 0o111
        link = tar.getmember(f"{top}/runtime/bin/python3")
        assert link.issym() and link.linkname == "python3.11"
        pth = tar.extractfile(f"{top}/{pack_pi.RUNTIME_SITE}/tactmon.pth").read().decode().strip()
    # relative to site-packages, like a .pth line is read by Python
    resolved = Path("/x", top, pack_pi.RUNTIME_SITE, pth).resolve().as_posix()
    assert resolved.endswith(f"{top}/src")


def test_deep_check_accepts_an_aarch64_runtime_that_finds_src(project: Path, tmp_path: Path, monkeypatch) -> None:
    out = _build(project, tmp_path)
    monkeypatch.setattr(pack_pi, "check_line_file", lambda path: (True, "ok", 0))  # the .xlsx here is a stand-in
    assert pack_pi.deep_check(out) == []


def test_runtime_problems_catch_a_missing_library_and_a_wrong_abi(project: Path, tmp_path: Path) -> None:
    site = _site(tmp_path)
    (site / "pytest" / "__init__.py").unlink()
    (site / "pytest").rmdir()
    (site / "yaml" / "_yaml.cpython-310-aarch64-linux-gnu.so").write_bytes(ELF_AARCH64)
    out = pack_pi.package_path(project)
    pack_pi.build_package(project, out, None, _runtime(tmp_path), site)
    problems = pack_pi.inspect_package(out)
    assert any("thiếu thư viện pytest" in p for p in problems)
    assert any("_yaml.cpython-310" in p for p in problems)


def test_fetch_runtime_reuses_a_good_cache_and_refuses_a_wrong_hash(tmp_path: Path, monkeypatch) -> None:
    url = "https://example.invalid/cpython-3.11.18%2B20261215-aarch64.tar.gz"
    cached = tmp_path / "cpython-3.11.18+20261215-aarch64.tar.gz"
    cached.write_bytes(b"python")
    good = pack_pi.file_sha256(cached)
    monkeypatch.setattr(pack_pi.urllib.request, "urlopen", lambda *a, **k: pytest.fail("must use the cache"))
    assert pack_pi.fetch_runtime(tmp_path, url, good) == cached
    monkeypatch.setattr(pack_pi.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"tampered"))
    with pytest.raises(SystemExit, match="SHA-256"):
        pack_pi.fetch_runtime(tmp_path, url, "0" * 64)
    assert not list(tmp_path.glob("*.part"))


def test_shell_scripts_get_lf_and_execute_permission(project: Path, tmp_path: Path) -> None:
    out = _build(project, tmp_path)
    with tarfile.open(out) as tar:
        member = tar.getmember(f"{pack_pi.TOP}/deploy/pi/takt.sh")
        assert member.mode == 0o755
        assert b"\r" not in tar.extractfile(member).read()
        readme = tar.extractfile(f"{pack_pi.TOP}/HUONG_DAN.txt").read().decode("utf-8")
    assert "v9.9.9" in readme and "line_configs/JAT1.xlsx" in readme and "@" not in readme


def test_inspect_reports_crlf_missing_runtime_and_two_line_files(tmp_path: Path) -> None:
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
    assert any("thiếu runtime/" in p for p in problems)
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
