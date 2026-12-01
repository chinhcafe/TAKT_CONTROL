"""Keep the station's Chromium profile from remembering passwords, and from keeping old copies of the screen.

Run by takt.sh before the station window opens (Chromium must NOT be running with this profile: it rewrites
Preferences when it quits). The manager password must be typed every time: a saved one gets filled in by the
browser and lets anybody open Settings.

    python3 chrome_profile.py <profile-dir>
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from pathlib import Path


def clean(profile: Path) -> list[str]:
    done: list[str] = []
    default = profile / "Default"
    default.mkdir(parents=True, exist_ok=True)

    prefs_file = default / "Preferences"
    prefs: dict = {}
    if prefs_file.exists():
        try:
            prefs = json.loads(prefs_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prefs = {}  # a corrupt file after a power cut: start again, nothing in it is worth keeping
    changed = prefs.get("credentials_enable_service") is not False or prefs.get("profile", {}).get("password_manager_enabled") is not False
    prefs["credentials_enable_service"] = False  # the real switch of "Offer to save passwords"
    prefs.setdefault("profile", {})["password_manager_enabled"] = False
    prefs_file.write_text(json.dumps(prefs), encoding="utf-8")
    if changed:
        done.append("password manager off")

    for name in ("Login Data", "Login Data For Account"):  # what was saved before is forgotten
        db = default / name
        if not db.exists():
            continue
        conn = None
        try:
            conn = sqlite3.connect(db)
            count = conn.execute("SELECT COUNT(*) FROM logins").fetchone()[0]
            if count:
                conn.execute("DELETE FROM logins")
                conn.commit()
                done.append(f"{count} saved password(s) removed from {name}")
        except sqlite3.Error:
            if conn is not None:
                conn.close()
                conn = None
            db.unlink(missing_ok=True)  # unreadable: removing the file is the same as forgetting
            done.append(f"{name} removed")
        finally:
            if conn is not None:
                conn.close()
    # a script kept from before an update would run the old screen on the new program
    for cache in ("Cache", "Code Cache"):
        if (default / cache).is_dir():
            shutil.rmtree(default / cache, ignore_errors=True)
            done.append(f"{cache} emptied")
    return done


if __name__ == "__main__":
    for line in clean(Path(sys.argv[1])):
        print(line)
