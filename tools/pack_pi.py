r"""Đóng gói triển khai Pi: mã + file cấu hình chuyền + thư viện Python cho Pi thành một file tar.gz.

Chạy bằng menu:  pack_pi.bat
Chạy không tương tác:
  pack_pi.bat pack [FILE.xlsx] [--force]   đóng gói vào dist\TACK_CONTROL-pi-v<VERSION>.tar.gz
  pack_pi.bat check [GÓI.tar.gz]           kiểm tra gói (mặc định: gói mới nhất trong dist\)
  pack_pi.bat list                         các gói đã có

Gói giải nén ra ~/TAKT_CONTROL trên Pi; cài bằng: bash ~/TAKT_CONTROL/cai_dat.sh [MÃ_TRẠM]
(tools/pi_package/: cai_dat.sh và HUONG_DAN.txt chỉ nằm trong gói).
Gói kèm Python riêng (runtime/: CPython 3.11 aarch64 của python-build-standalone, không phụ thuộc Python của hệ
điều hành) và thư viện đã cài sẵn vào runtime/ (ghim đúng phiên bản trong .venv của PC, các phiên bản đã chạy test;
thêm gpiozero, lgpio). Trên Pi không tạo .venv, không chạy pip, không cần Internet, không cần root: chạy được trên
Pi OS Bookworm lẫn Ubuntu 22.04 (glibc >= 2.17), bất kể bản Python của máy.
File cấu hình chuyền chứa tên công nhân: gói nằm trong dist\ (không commit), nhật ký chỉ ghi tên file.
"""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import datetime
from importlib import metadata
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
FILES = Path(__file__).resolve().parent / "pi_package"
TOOL = "pack_pi"
TOP = "TAKT_CONTROL"  # folder created on the Pi (deploy_to_pi.bat uses the same name)
# line_configs/ goes in only as the chosen line file (the tracked sample MAU.xlsx would otherwise ride along twice)
SKIP = ("deploy/windows/", "docs/screenshots/", "graphify-out/", "line_configs/")
PREFIX = "TACK_CONTROL-pi-v"
# runtime + test libraries of pyproject [web,dev] (gpiozero/lgpio/evdev come from apt on the Pi)
PI_LIBS = ["PyYAML", "openpyxl", "et_xmlfile", "fastapi", "starlette", "pydantic", "pydantic_core", "anyio",
           "uvicorn", "h11", "click", "websockets", "pytest", "httpx", "tzdata"]
# not pinned (not installed on the PC): the bundled Python has no apt packages, so GPIO comes from PyPI
PI_EXTRA = ["gpiozero>=2.0,<3", "lgpio>=0.2"]
PI_PYTHON = "3.11"
# wheel platforms the oldest target accepts (Ubuntu 22.04 glibc 2.35; Pi OS Bookworm has 2.36)
PI_PLATFORMS = ["manylinux_2_35_aarch64", "manylinux_2_34_aarch64", "manylinux_2_28_aarch64", "manylinux_2_17_aarch64",
                "manylinux2014_aarch64", "linux_aarch64", "any"]
# The bundled interpreter: python-build-standalone, pinned by URL and SHA-256 (checked against the release's SHA256SUMS).
# To move to a newer build, change both lines and run  pack_pi.bat pack  (the download is checked against the hash).
RUNTIME_URL = ("https://github.com/astral-sh/python-build-standalone/releases/download/20261215/"
               "cpython-3.11.18%2B20261215-aarch64-unknown-linux-gnu-install_only_stripped.tar.gz")
RUNTIME_SHA256 = "d7724ebe89a9e37ebd1e973f618c691dc434dd588994b41847215689a2e3bba0"
RUNTIME_DIR = "runtime"  # takt.sh uses runtime/bin/python3 when it exists, instead of .venv
RUNTIME_SITE = f"{RUNTIME_DIR}/lib/python{PI_PYTHON}/site-packages"
# a .pth line is relative to site-packages: runtime/lib/python3.11/site-packages -> src (like pip install -e)
RUNTIME_PTH = ("tactmon.pth", "../../../../src\n")
# what inspect_package expects to find in runtime site-packages (folder or module file name)
RUNTIME_MODULES = ("fastapi", "starlette", "uvicorn", "websockets", "pydantic", "pydantic_core", "yaml", "openpyxl",
                   "gpiozero", "lgpio", "pytest", "httpx", "tzdata")
ELF_AARCH64 = 183  # e_machine of an aarch64 ELF file
INTERACTIVE = False


# ── logic (pure where possible: tested in tests/test_pack_pi.py) ─────────────────────────────────────────────────
def project_version(project: Path) -> str:
    return (project / "VERSION").read_text(encoding="utf-8").strip()


def package_path(project: Path) -> Path:
    return project / "dist" / f"{PREFIX}{project_version(project)}.tar.gz"


def packages(project: Path) -> list[Path]:
    """Packages in dist\\, newest first (by file time)."""
    found = (project / "dist").glob(f"{PREFIX}*.tar.gz")
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)


def line_files(project: Path) -> list[Path]:
    """Line configuration files that may be packed: not the backups, not Excel's ~$ lock files."""
    folder = project / "line_configs"
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.glob("*.xlsx")
                  if not p.name.startswith("~$") and not p.name.lower().endswith(".backup.xlsx"))


def code_files(project: Path) -> list[str]:
    """Files under version control (so never data, configs with site values or .xlsx), minus PC-only folders."""
    out = subprocess.run(["git", "ls-files"], cwd=project, capture_output=True, text=True, encoding="utf-8",
                         check=True).stdout.splitlines()
    return [f for f in out if f and not f.startswith(SKIP)]


def git_dirty(project: Path) -> bool:
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=project,
                         capture_output=True, text=True, encoding="utf-8").stdout
    return bool(out.strip())


def pinned_requirements(names: list[str]) -> list[str]:
    """name==version as installed in the running interpreter (the PC .venv, where the tests pass)."""
    reqs = []
    for name in names:
        try:
            reqs.append(f"{name}=={metadata.version(name)}")
        except metadata.PackageNotFoundError as exc:
            raise SystemExit(f"Thư viện {name} chưa cài trong .venv: chạy  .venv\\Scripts\\python -m pip install "
                             f"-e .[web,dev]") from exc
    return reqs


def pip_platform_args() -> list[str]:
    args = ["--only-binary=:all:", "--python-version", PI_PYTHON, "--implementation", "cp",
            "--abi", "cp" + PI_PYTHON.replace(".", "")]
    for tag in PI_PLATFORMS:
        args += ["--platform", tag]
    return args


def download_wheels(dest: Path) -> list[Path]:
    if dest.exists():
        shutil.rmtree(dest)  # a cache only: old versions must not ride along
    dest.mkdir(parents=True)
    cmd = [sys.executable, "-m", "pip", "download", "-q", "-d", str(dest), *pip_platform_args(),
           *pinned_requirements(PI_LIBS), *PI_EXTRA]
    if subprocess.run(cmd).returncode != 0:
        raise SystemExit("Tải thư viện cho Pi lỗi (máy này cần Internet). Chưa tạo gói.")
    return sorted(dest.glob("*.whl"))


def install_libs(wheels: Path, dest: Path) -> Path:
    """Install the downloaded aarch64 wheels into a folder that becomes runtime site-packages (pip --target)."""
    if dest.exists():
        shutil.rmtree(dest)
    cmd = [sys.executable, "-m", "pip", "install", "-q", "--no-index", "--find-links", str(wheels), "--no-compile",
           "--no-warn-script-location", *pip_platform_args(), "--target", str(dest), *PI_LIBS, *PI_EXTRA]
    if subprocess.run(cmd).returncode != 0:
        raise SystemExit("Cài thư viện cho Pi vào runtime lỗi. Chưa tạo gói.")
    shutil.rmtree(dest / "bin", ignore_errors=True)  # console-script launchers made for Windows: useless on the Pi
    return dest


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch_runtime(cache: Path, url: str = RUNTIME_URL, sha: str = RUNTIME_SHA256) -> Path:
    """The pinned Python build, downloaded once into cache/ and checked against its SHA-256."""
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / urllib.parse.unquote(url.rsplit("/", 1)[1])
    if path.is_file() and file_sha256(path) == sha:
        return path
    part = path.with_name(path.name + ".part")
    try:
        with urllib.request.urlopen(url, timeout=60) as resp, part.open("wb") as fh:
            shutil.copyfileobj(resp, fh, 1 << 20)
    except OSError as exc:
        part.unlink(missing_ok=True)
        raise SystemExit(f"Tải Python cho Pi lỗi ({exc}). Máy này cần Internet. Chưa tạo gói.") from exc
    got = file_sha256(part)
    if got != sha:
        part.unlink(missing_ok=True)
        raise SystemExit(f"Python tải về sai SHA-256 ({got}), không dùng. Chưa tạo gói.")
    os.replace(part, path)
    return path


def check_line_file(path: Path) -> tuple[bool, str, int]:
    """(valid, station summary line, number of warnings) from  python -m tactmon.linefile check."""
    res = subprocess.run([sys.executable, "-m", "tactmon.linefile", "check", str(path)], cwd=PROJECT,
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = [ln for ln in (res.stdout + res.stderr).splitlines() if ln.strip()]
    warnings = sum(1 for ln in lines if ln.startswith("chú ý"))
    summary = lines[-1] if lines else ""
    if res.returncode != 0:
        print("\n".join(lines))
    return res.returncode == 0, summary, warnings


def _add(tar: tarfile.TarFile, arcname: str, data: bytes, mtime: float) -> None:
    exe = arcname.endswith(".sh")
    if exe:
        data = data.replace(b"\r\n", b"\n")  # a CRLF shebang makes bash fail with "bad interpreter"
    info = tarfile.TarInfo(f"{TOP}/{arcname}")
    info.size, info.mtime, info.mode = len(data), mtime, 0o755 if exe else 0o644
    tar.addfile(info, io.BytesIO(data))


def _add_runtime(tar: tarfile.TarFile, runtime: Path) -> int:
    """Copy python-build-standalone's python/ tree to runtime/, keeping modes and (relative) symlinks."""
    count = 0
    with tarfile.open(runtime, "r:gz") as src:
        for member in src:
            if member.name != "python" and not member.name.startswith("python/"):
                continue
            if (member.issym() or member.islnk()) and (member.linkname.startswith("/") or member.islnk()):
                continue  # nothing like this in the build; never let a link point outside the package
            info = tarfile.TarInfo(f"{TOP}/{RUNTIME_DIR}{member.name[len('python'):]}")
            info.type, info.mode, info.mtime, info.linkname = member.type, member.mode, member.mtime, member.linkname
            if member.isfile():
                info.size = member.size
                tar.addfile(info, src.extractfile(member))
                count += 1
            else:
                tar.addfile(info)
    return count


def _add_site(tar: tarfile.TarFile, site: Path, mtime: float) -> int:
    count = 0
    for path in sorted(site.rglob("*")):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        data = path.read_bytes()
        info = tarfile.TarInfo(f"{TOP}/{RUNTIME_SITE}/{path.relative_to(site).as_posix()}")
        info.size, info.mtime, info.mode = len(data), mtime, 0o755 if path.suffix == ".so" else 0o644
        tar.addfile(info, io.BytesIO(data))
        count += 1
    name, line = RUNTIME_PTH
    info = tarfile.TarInfo(f"{TOP}/{RUNTIME_SITE}/{name}")
    info.size, info.mtime, info.mode = len(line), mtime, 0o644
    tar.addfile(info, io.BytesIO(line.encode()))
    return count


def readme_text(template: str, version: str, archive: str, line_file: Path | None, stations: str) -> str:
    line = f"line_configs/{line_file.name}" if line_file else "(không có file cấu hình chuyền)"
    return (template.replace("@VERSION@", version).replace("@ARCHIVE@", archive)
            .replace("@LINEFILE@", line).replace("@STATIONS@", stations))


def build_package(project: Path, out: Path, line_file: Path | None, runtime: Path | None, site: Path | None,
                  stations: str = "", files_dir: Path = FILES) -> int:
    """Write the package to out.part, then rename: a broken run never leaves a file under the real name."""
    names = code_files(project)
    now = time.time()
    part = out.with_name(out.name + ".part")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(part, "w:gz") as tar:
        for name in names:
            _add(tar, name, (project / name).read_bytes(), now)
        if line_file:
            _add(tar, f"line_configs/{line_file.name}", line_file.read_bytes(), now)
        if runtime:
            _add_runtime(tar, runtime)
        if site:
            _add_site(tar, site, now)
        _add(tar, "cai_dat.sh", (files_dir / "cai_dat.sh").read_bytes(), now)
        template = (files_dir / "HUONG_DAN.txt").read_text(encoding="utf-8")
        text = readme_text(template, project_version(project), out.name, line_file, stations)
        _add(tar, "HUONG_DAN.txt", text.encode("utf-8"), now)
    os.replace(part, out)
    return len(names)


def retire(path: Path) -> Path:
    """Move an existing package to dist\\OLD\\ (never deleted)."""
    old = path.parent / "OLD"
    old.mkdir(exist_ok=True)
    target = old / f"{path.name[:-len('.tar.gz')]}.{datetime.fromtimestamp(path.stat().st_mtime):%Y%m%d-%H%M%S}.tar.gz"
    shutil.move(str(path), target)
    return target


def inspect_package(path: Path) -> list[str]:
    """Problems found in a package (empty list = good). Reads the archive only."""
    problems: list[str] = []
    with tarfile.open(path, "r:gz") as tar:
        everything = tar.getmembers()
        members = {m.name: m for m in everything if m.isfile()}
        names = {m.name for m in everything}
        for need in ("cai_dat.sh", "HUONG_DAN.txt", "pyproject.toml", "VERSION", "deploy/pi/takt.sh",
                     "src/tactmon/__init__.py"):
            if f"{TOP}/{need}" not in members:
                problems.append(f"thiếu {need}")
        outside = [n for n in members if not n.startswith(f"{TOP}/")]
        if outside:
            problems.append(f"{len(outside)} file nằm ngoài thư mục {TOP}/")
        xlsx = [n for n in members if n.startswith(f"{TOP}/line_configs/") and n.endswith(".xlsx")]
        if len(xlsx) > 1:
            problems.append(f"line_configs/ có {len(xlsx)} file .xlsx (cai_dat.sh cần tối đa 1)")
        problems += _runtime_problems(members, names)
        runtime_prefix = f"{TOP}/{RUNTIME_DIR}/"
        for name, member in members.items():
            if name.endswith(".sh") and not name.startswith(runtime_prefix):
                if member.mode & 0o111 == 0:
                    problems.append(f"{name}: không có quyền chạy")
                if b"\r" in tar.extractfile(member).read():
                    problems.append(f"{name}: có CRLF")
    return problems


def _runtime_problems(members: dict[str, tarfile.TarInfo], names: set[str]) -> list[str]:
    py = f"{TOP}/{RUNTIME_DIR}/bin/python{PI_PYTHON}"
    if py not in members:
        return [f"thiếu {RUNTIME_DIR}/ (Python kèm gói)"]
    problems = []
    if members[py].mode & 0o111 == 0:
        problems.append(f"{RUNTIME_DIR}/bin/python{PI_PYTHON}: không có quyền chạy")
    if f"{TOP}/{RUNTIME_DIR}/bin/python3" not in names:
        problems.append(f"thiếu {RUNTIME_DIR}/bin/python3")
    site = f"{TOP}/{RUNTIME_SITE}/"
    if f"{site}{RUNTIME_PTH[0]}" not in members:
        problems.append(f"thiếu {RUNTIME_PTH[0]} (Python không thấy src/)")
    for mod in RUNTIME_MODULES:
        if not any(n.startswith((f"{site}{mod}/", f"{site}{mod}.py")) for n in members):
            problems.append(f"runtime thiếu thư viện {mod}")
    abi = f"cpython-{PI_PYTHON.replace('.', '')}-aarch64-linux-gnu"
    wrong = [n.rsplit("/", 1)[1] for n in members
             if n.startswith(site) and n.endswith(".so") and ".cpython-" in n and abi not in n]
    if wrong:
        problems.append(f"{len(wrong)} thư viện biên dịch không dành cho Python {PI_PYTHON} aarch64 (vd {wrong[0]})")
    return problems


def elf_machine(path: Path) -> int | None:
    """e_machine of an ELF file (183 = aarch64), None when it is not ELF."""
    head = path.read_bytes()[:20] if path.is_file() else b""
    return int.from_bytes(head[18:20], "little") if head[:4] == b"\x7fELF" and len(head) == 20 else None


def _extract(path: Path, dest: Path) -> Path:
    with tarfile.open(path, "r:gz") as tar:
        if hasattr(tarfile, "data_filter"):
            tar.extractall(dest, filter="data")
        else:  # pragma: no cover - Python without extraction filters
            tar.extractall(dest)
    return dest / TOP


def deep_check(path: Path) -> list[str]:
    """Unpack to a temp folder: the line file is valid, the bundled Python is aarch64 and finds src/."""
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="pack_pi_") as tmp:
        root = _extract(path, Path(tmp) / "x")
        for xlsx in sorted((root / "line_configs").glob("*.xlsx")):
            ok, summary, _ = check_line_file(xlsx)
            print(f"  {xlsx.name}: {summary}")
            if not ok:
                problems.append(f"{xlsx.name} không hợp lệ")
        if elf_machine(root / RUNTIME_DIR / "bin" / f"python{PI_PYTHON}") != ELF_AARCH64:
            problems.append(f"{RUNTIME_DIR}/bin/python{PI_PYTHON} không phải chương trình aarch64")
        site = root / RUNTIME_SITE
        line = (site / RUNTIME_PTH[0]).read_text(encoding="utf-8").strip() if (site / RUNTIME_PTH[0]).is_file() else ""
        if not line or not (site / line / "tactmon" / "__init__.py").resolve().is_file():
            problems.append(f"{RUNTIME_PTH[0]} không trỏ tới src/tactmon")
        for so in site.rglob("*.so"):
            if elf_machine(so) != ELF_AARCH64:
                problems.append(f"{so.name} không phải aarch64")
    return problems


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# ── console helpers ──────────────────────────────────────────────────────────────────────────────────────────────
def log(message: str) -> None:
    """Ghi một dòng nhật ký vào history\\ (không commit). Chỉ tên file, không ghi nội dung file cấu hình."""
    logs = PROJECT / "history"
    logs.mkdir(exist_ok=True)
    with open(logs / f"{TOOL}.log", "a", encoding="utf-8") as handle:
        handle.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")


def menu(title: str, options: list[tuple[str, str]]) -> str:
    print()
    print("=" * 62)
    print(f"  {title}")
    print("=" * 62)
    for key, label in options:
        print(f"  {key}. {label}")
    print("  0. Thoát")
    valid = {key for key, _ in options} | {"0"}
    while True:
        choice = input("\nChọn số: ").strip()
        if choice in valid:
            return choice
        print("  Không có lựa chọn này, nhập một số trong danh sách.")


def confirm(prompt: str, word: str = "y") -> bool:
    """Xác nhận bằng một từ cụ thể, không phải Enter, để tránh bấm nhầm."""
    return input(f"{prompt}\n  Gõ '{word}' để xác nhận, Enter để bỏ qua: ").strip().lower() == word.lower()


def pause() -> None:
    if not os.environ.get("NOPAUSE"):
        input("\nNhấn Enter để quay lại menu...")


def _size(path: Path) -> str:
    return f"{path.stat().st_size / 1e6:.1f} MB"


def _choose_line_file(given: str | None) -> Path | None | bool:
    """The line file to pack; None = pack without one; False = stop."""
    if given:
        path = Path(given)
        if not path.is_file():  # the .bat runs in tools\: a path relative to the project works too
            path = PROJECT / given
        if not path.is_file():
            print(f"Không thấy file {given}.")
            return False
        return path.resolve()
    found = line_files(PROJECT)
    if len(found) == 1:
        return found[0]
    if not found:
        print("line_configs\\ không có file .xlsx: gói sẽ không có cấu hình chuyền.")
        return None
    if not INTERACTIVE:
        print("line_configs\\ có nhiều file, ghi rõ file:  pack_pi.bat pack line_configs\\TEN.xlsx")
        for path in found:
            print(f"  {path.name}")
        return False
    choice = menu("Chọn file cấu hình chuyền", [(str(i), p.name) for i, p in enumerate(found, 1)])
    return False if choice == "0" else found[int(choice) - 1]


# ── actions ──────────────────────────────────────────────────────────────────────────────────────────────────────
def action_pack(args: list[str] | None = None) -> int:
    """Đóng gói mới vào dist\\."""
    args = args or []
    force = "--force" in args
    given = next((a for a in args if not a.startswith("--")), None)

    line_file = _choose_line_file(given)
    if line_file is False:
        return 1
    stations = ""
    if line_file:
        print(f"Kiểm tra {line_file.name} ...")
        ok, summary, warnings = check_line_file(line_file)
        if not ok:
            print("File cấu hình chuyền có lỗi (ở trên). Chưa tạo gói.")
            return 1
        stations = summary
        print(f"  {summary}")
        if warnings:
            print(f"  {warnings} chú ý (chạy  python -m tactmon.linefile check {line_file.name}  để xem).")

    out = package_path(PROJECT)
    if out.exists():
        if not force and not (INTERACTIVE and confirm(f"{out.name} đã có. Chuyển bản cũ vào dist\\OLD\\ và tạo lại?")):
            print(f"{out.name} đã có. Chưa làm gì. Tạo lại:  pack_pi.bat pack --force  (bản cũ vào dist\\OLD\\)")
            return 1
        print(f"Bản cũ chuyển sang {retire(out)}")
    if git_dirty(PROJECT):
        print(f"CHÚ Ý: có thay đổi chưa commit, gói mang số v{project_version(PROJECT)} nhưng chứa cả thay đổi đó.")

    print(f"Python cho Pi (CPython {PI_PYTHON} aarch64, python-build-standalone) ...")
    runtime = fetch_runtime(PROJECT / "build" / "pi_runtime")
    print(f"  {runtime.name} (SHA-256 đúng)")
    print(f"Tải thư viện cho Pi (aarch64, Python {PI_PYTHON}) và cài vào runtime ...")
    wheels = download_wheels(PROJECT / "build" / "pi_wheels")
    site = install_libs(PROJECT / "build" / "pi_wheels", PROJECT / "build" / "pi_site")
    print(f"  {len(wheels)} gói thư viện")
    count = build_package(PROJECT, out, line_file, runtime, site, stations)
    problems = inspect_package(out)
    print(f"\nĐã tạo: {out}\n  {_size(out)}, {count} file mã, SHA-256 {sha256(out)}")
    log(f"pack {out.name} line={line_file.name if line_file else '-'} wheels={len(wheels)} problems={len(problems)}")
    for problem in problems:
        print(f"  LỖI: {problem}")
    if problems:
        return 1
    print("Kiểm tra kỹ hơn (giải nén, Python aarch64, src/):  pack_pi.bat check")
    print("Gói chứa tên công nhân: không chia sẻ ra ngoài. Cách cài: HUONG_DAN.txt trong gói.")
    return 0


def action_check(args: list[str] | None = None) -> int:
    """Kiểm tra gói: cấu trúc, quyền chạy, cấu hình chuyền, Python kèm gói."""
    args = args or []
    if args:
        path = Path(args[0])
        if not path.is_file():
            print(f"Không thấy {args[0]}.")
            return 1
    else:
        found = packages(PROJECT)
        if not found:
            print("dist\\ chưa có gói. Tạo bằng:  pack_pi.bat pack")
            return 1
        path = found[0]
    print(f"Kiểm tra {path.name} ({_size(path)}) ...")
    problems = inspect_package(path)
    if not problems:
        problems = deep_check(path)
    log(f"check {path.name} problems={len(problems)}")
    for problem in problems:
        print(f"  LỖI: {problem}")
    print("Gói tốt." if not problems else "Gói có lỗi.")
    return 0 if not problems else 1


def action_list(args: list[str] | None = None) -> int:
    """Danh sách gói đã có trong dist\\."""
    found = packages(PROJECT)
    if not found:
        print("dist\\ chưa có gói. Tạo bằng:  pack_pi.bat pack")
        return 0
    for path in found:
        print(f"  {path.name:40} {_size(path):>8}  {datetime.fromtimestamp(path.stat().st_mtime):%Y-%m-%d %H:%M}")
    print(f"Thư mục: {PROJECT / 'dist'}")
    return 0


MENU = [
    ("1", "Đóng gói mới"),
    ("2", "Kiểm tra gói mới nhất"),
    ("3", "Danh sách gói đã có"),
]
ACTIONS = {"pack": action_pack, "check": action_check, "list": action_list}
MENU_KEYS = {"1": "pack", "2": "check", "3": "list"}


def main(argv: list[str] | None = None) -> int:
    global INTERACTIVE
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    args = sys.argv[1:] if argv is None else argv
    if args:
        if args[0] not in ACTIONS:
            print(f"Không có lệnh '{args[0]}'. Có: {', '.join(ACTIONS)}")
            return 2
        return ACTIONS[args[0]](args[1:]) or 0
    INTERACTIVE = True
    while True:
        choice = menu("Đóng gói triển khai Pi", MENU)
        if choice == "0":
            return 0
        try:
            ACTIONS[MENU_KEYS[choice]]([])
        except SystemExit as exc:  # a failed step reports and returns to the menu
            print(exc)
        pause()


if __name__ == "__main__":
    sys.exit(main())
