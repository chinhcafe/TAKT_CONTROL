"""Set or reset the admin password from the machine itself (Pi shell, PC prompt). No UI needed.

    python -m tactmon.admin_tool set   [--config config/demo.yaml] [--db data/demo.db] [--hub]
    python -m tactmon.admin_tool reset [--config ...] [--db ...] [--hub]

`set` asks for the current password (the first-run password is admin) and the new one twice.
`reset` is for a forgotten password: the admin account goes back to admin and must change it at the next login.
--hub acts on the admin account of the line hub (hub_users) instead of the station's own admin.
The running station reads the password from the database at each login; sessions already open expire on their own.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from .config import load_settings
from .core.clock import SystemClock
from .hub.store import DEFAULT_ADMIN, DEFAULT_PASSWORD, HubStore
from .service.auth import (
    AuthError,
    InvalidPassword,
    MIN_PASSWORD_LEN,
    WeakPassword,
    reset_station_password,
    set_station_password,
    verify_password,
)
from .storage.repository import Repository


def set_hub_password(store: HubStore, old: str, new: str) -> None:
    store.ensure_default_admin()
    user = store.get_user(DEFAULT_ADMIN)
    if user is None or not verify_password(old, user["password_hash"]):
        raise InvalidPassword(0)
    if len(new) < MIN_PASSWORD_LEN or new == DEFAULT_PASSWORD or new == old:
        raise WeakPassword("weak")
    store.create_user(DEFAULT_ADMIN, new, "admin", "Quản trị", must_change=False)


def reset_hub_password(store: HubStore) -> None:
    store.ensure_default_admin()
    store.create_user(DEFAULT_ADMIN, DEFAULT_PASSWORD, "admin", "Quản trị", must_change=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tactmon.admin_tool", description="Đặt hoặc đặt lại mật khẩu quản trị trên chính máy.")
    ap.add_argument("action", choices=["set", "reset"])
    ap.add_argument("--config", default="config/demo.yaml")
    ap.add_argument("--db", help="đường dẫn cơ sở dữ liệu (mặc định lấy từ cấu hình)")
    ap.add_argument("--hub", action="store_true", help="tài khoản admin của hub dây chuyền thay vì của trạm")
    args = ap.parse_args(argv)

    settings = load_settings(args.config)
    if args.db:
        settings.db_path = args.db
    repo = Repository(settings.db_path)
    target = "hub" if args.hub else "trạm"
    store = HubStore(repo, SystemClock()) if args.hub else None
    try:
        if args.action == "reset":
            if store:
                reset_hub_password(store)
            else:
                reset_station_password(repo)
            print(f"Đã đặt lại mật khẩu admin của {target}: admin. Lần đăng nhập tới phải đổi mật khẩu.")
            return 0
        old = getpass.getpass("Mật khẩu hiện tại (lần đầu là admin): ")
        new = getpass.getpass(f"Mật khẩu mới (ít nhất {MIN_PASSWORD_LEN} ký tự, khác admin): ")
        if new != getpass.getpass("Nhập lại mật khẩu mới: "):
            print("Hai lần nhập không khớp. Chưa đổi gì.")
            return 1
        if store:
            set_hub_password(store, old, new)
        else:
            set_station_password(repo, old, new)
        print(f"Đã đổi mật khẩu admin của {target}.")
        return 0
    except InvalidPassword:
        print("Mật khẩu hiện tại không đúng. Chưa đổi gì.")
    except WeakPassword:
        print(f"Mật khẩu mới phải có ít nhất {MIN_PASSWORD_LEN} ký tự và khác admin. Chưa đổi gì.")
    except AuthError as exc:
        print(f"Không đổi được: {exc}")
    finally:
        if store:
            store.close()
        repo.close()
    return 1


if __name__ == "__main__":
    sys.exit(main())
