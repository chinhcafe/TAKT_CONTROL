"""The Pi's station window: the browser profile must not keep the manager password, and the page must know whether a
desktop window client already sizes the window."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path

from test_hub import lan  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parent.parent


def load_profile_tool():
    spec = importlib.util.spec_from_file_location("chrome_profile", ROOT / "deploy" / "pi" / "chrome_profile.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_profile(tmp_path: Path, *, logins: int = 1) -> Path:
    default = tmp_path / "Default"
    (default / "Cache").mkdir(parents=True)
    (default / "Cache" / "old_app.js").write_text("old", encoding="utf-8")
    (default / "Code Cache").mkdir()
    db = sqlite3.connect(default / "Login Data")
    db.execute("CREATE TABLE logins (origin_url TEXT, username_value TEXT, password_value BLOB)")
    for i in range(logins):
        db.execute("INSERT INTO logins VALUES (?, '', x'00')", (f"http://127.0.0.1:{8100 + i}/",))
    db.commit()
    db.close()
    (default / "Preferences").write_text(json.dumps({"keep": {"me": 1}, "credentials_enable_service": True}), encoding="utf-8")
    return tmp_path


def test_saved_passwords_and_old_scripts_are_removed_and_other_settings_kept(tmp_path):
    tool = load_profile_tool()
    done = tool.clean(make_profile(tmp_path, logins=2))
    assert "2 saved password(s) removed from Login Data" in done and "Cache emptied" in done
    assert sqlite3.connect(tmp_path / "Default" / "Login Data").execute("SELECT COUNT(*) FROM logins").fetchone()[0] == 0
    prefs = json.loads((tmp_path / "Default" / "Preferences").read_text(encoding="utf-8"))
    assert prefs["credentials_enable_service"] is False and prefs["profile"]["password_manager_enabled"] is False
    assert prefs["keep"] == {"me": 1}
    assert not (tmp_path / "Default" / "Cache").exists()


def test_clean_up_is_harmless_when_run_again_or_on_an_empty_or_broken_profile(tmp_path):
    tool = load_profile_tool()
    tool.clean(make_profile(tmp_path))
    assert tool.clean(tmp_path) == []  # nothing left to do
    fresh = tmp_path / "new"
    assert tool.clean(fresh) == ["password manager off"]  # no profile yet: created with the setting already off
    broken = tmp_path / "broken"
    (broken / "Default").mkdir(parents=True)
    (broken / "Default" / "Preferences").write_text("{not json", encoding="utf-8")
    (broken / "Default" / "Login Data").write_bytes(b"not a database")
    assert "Login Data removed" in tool.clean(broken)


def test_the_page_is_told_when_a_window_client_exists(lan):
    assert lan.client.get("/api/v1/config").json()["window_client"] is False
    lan.client.post("/api/v1/window/client", json={"supported": False})  # the desktop client's heartbeat
    assert lan.client.get("/api/v1/config").json()["window_client"] is True
    lan.clock.advance(30)  # the client went away
    assert lan.client.get("/api/v1/config").json()["window_client"] is False


def test_static_files_are_revalidated_every_time(lan):
    for path in ("/app.js", "/index.html"):
        assert lan.client.get(path).headers["cache-control"] == "no-cache"
