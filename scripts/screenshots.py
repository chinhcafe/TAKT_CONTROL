"""Capture the reference screenshots (docs/screenshots/*.png) from the real app.

Safety: the app is started with a throw-away database and config in a temp folder, so this
script can never touch real settings or data.

Needs:  pip install playwright   (uses the Microsoft Edge that ships with Windows - no browser download)
Run:    .venv\\Scripts\\python scripts\\screenshots.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
OUT = ROOT / "docs" / "screenshots"
PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
PW_NEW = "matkhau-moi-123"
COMPACT = (820, 560)  # a realistic compact window: two positions stacked
DIALOG = (1366, 768)


def start_server(db: Path, speed: float, start: str, extra: list[str] | None = None) -> subprocess.Popen:
    cmd = [sys.executable, "-m", "tactmon", "--config", str(ROOT / "config" / "demo.yaml"), "--db", str(db),
           "--port", str(PORT), "--sim-speed", str(speed), "--sim-start", start, "--seed", "11"] + (extra or [])
    log = open(db.parent / f"server_{db.stem}.log", "ab")
    proc = subprocess.Popen(cmd, cwd=ROOT, stdout=log, stderr=log)
    for _ in range(60):
        try:
            if httpx.get(BASE + "/api/v1/config", timeout=1).status_code == 200:
                return proc
        except httpx.HTTPError:
            time.sleep(0.25)
    proc.kill()
    raise RuntimeError("server did not start")


def state() -> dict:
    return httpx.get(BASE + "/api/v1/state", timeout=3).json()


def wait_for(pred, timeout: float, what: str):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            s = state()
            if pred(s):
                return s
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise TimeoutError(what)


def shot(page: Page, name: str, size: tuple[int, int] | None = None) -> None:
    if size:
        page.set_viewport_size({"width": size[0], "height": size[1]})
        time.sleep(0.6)
    try:  # a toast from the previous step would sit on top of the picture
        page.locator(".toast").first.wait_for(state="detached", timeout=6000)
    except Exception:
        pass
    # rendering artefacts that must never reach a user: DOM append(null) prints "null", missing strings print "undefined"
    text = page.inner_text("body")
    for bad in ("undefined", "null", "NaN", "[object"):
        if bad in text:
            raise AssertionError(f"{name}: page text contains {bad!r}")
    vp = page.viewport_size
    path = OUT / f"{name}_{vp['width']}x{vp['height']}.png"
    page.screenshot(path=str(path))
    print("saved", path.name)


def ui_mode(page: Page) -> str:
    return page.evaluate("document.body.dataset.ui")


def set_ui(page: Page, mode: str) -> None:
    if ui_mode(page) != mode:
        page.click("#btn-ui")
        time.sleep(0.5)
    assert ui_mode(page) == mode, f"ui mode {ui_mode(page)} != {mode}"


def start_shift_ui(page: Page, take_shots: bool = True) -> None:
    page.click("#btn-startshift")
    page.wait_for_selector(".dlg .choice")
    if take_shots:
        shot(page, "02_start_shift_workers_empty")
    for sel in page.locator(".dlg select").all():  # every position: the worker picks their own name
        sel.select_option(index=1)
    if take_shots:
        shot(page, "03_start_shift_workers_picked")
    page.click(".dlg .btn.primary")
    page.wait_for_selector(".panel")


def pick_product_ui(page: Page, pid: str, index: int, take_shot: str | None = None) -> None:
    page.click(f'.panel[data-pid="{pid}"] .btn.primary')
    page.wait_for_selector(".dlg .choice")
    page.locator(".dlg .choice").nth(index).click()
    if take_shot:
        shot(page, take_shot)
    page.click(".dlg .btn.primary")
    page.wait_for_selector(".dlg", state="detached")


def change_product_ui(page: Page, pid: str, index: int) -> None:
    """The worker of ONE position changes product; the other positions are not touched."""
    page.click(f'.panel[data-pid="{pid}"] .btn.stop')
    page.click(".dlg .btn.blue")
    page.wait_for_selector(".dlg .choice")
    page.locator(".dlg .choice").nth(index).click()
    page.click(".dlg .btn.primary")
    page.wait_for_selector(".dlg", state="detached")


def scene_main(pw) -> None:
    """Two positions, workers, compact default, random worker, breaks, hold, settings, summary, history."""
    tmp = Path(tempfile.mkdtemp(prefix="tactmon_shots_"))
    proc = start_server(tmp / "main.db", speed=30, start="11:44")
    browser = pw.chromium.launch(channel="msedge")
    try:
        page = browser.new_page(viewport={"width": DIALOG[0], "height": DIALOG[1]})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(BASE)
        page.wait_for_selector("#btn-startshift")
        shot(page, "01_no_shift")
        start_shift_ui(page)
        assert ui_mode(page) == "compact", "the app must open in compact mode"
        pick_product_ui(page, "p1", 0, take_shot="04_pick_product")
        pick_product_ui(page, "p2", 1)
        httpx.post(BASE + "/api/dev/sim", json={"action": "start"})
        time.sleep(1.0)
        wait_for(lambda s: any(p["on_break"] for p in s["positions"]), 20, "break")
        shot(page, "05_break_compact", COMPACT)

        wait_for(lambda s: s["positions"][0]["actual_qty"] >= 50 and not s["positions"][0]["on_break"], 150, "cycles")
        wait_for(lambda s: s["positions"][0]["noise_count"] > 0 and s["positions"][0]["abnormal_count"] > 0, 60, "noise")
        shot(page, "06_main_compact")  # the default operating screen
        shot(page, "07_main_compact", DIALOG)  # same compact UI in a large window
        shot(page, "08_main_compact_narrow", (560, 720))
        set_ui(page, "full")
        shot(page, "09_main_full", DIALOG)
        shot(page, "10_main_full", (1920, 1080))
        set_ui(page, "compact")
        page.set_viewport_size({"width": COMPACT[0], "height": COMPACT[1]})
        time.sleep(0.5)

        # two stations change product at DIFFERENT moments: p1 is in changeover while p2 keeps running
        page.click('.panel[data-pid="p1"] .btn.stop')
        page.wait_for_selector(".dlg")
        shot(page, "11_change_product_confirm")
        page.click(".dlg .btn.blue")
        page.wait_for_selector(".dlg .choice")
        shot(page, "12_change_product_pick")
        page.keyboard.press("Escape")  # leave p1 in changeover on purpose
        page.wait_for_selector(".dlg", state="detached")
        wait_for(lambda s: s["positions"][0]["state"] == "idle" and s["positions"][1]["state"] == "running", 5, "changeover")
        time.sleep(2.0)
        shot(page, "13_changeover_p1_while_p2_runs", COMPACT)
        pick_product_ui(page, "p1", 2)  # p1 starts its new product (a third product)
        time.sleep(1.0)

        # hold on position 2, then end it with a cause
        page.set_viewport_size({"width": DIALOG[0], "height": DIALOG[1]})
        page.click('.panel[data-pid="p2"] .btn.hold')
        wait_for(lambda s: s["positions"][1]["state"] == "hold", 5, "hold")
        time.sleep(1.5)
        shot(page, "14_hold_active", COMPACT)
        page.set_viewport_size({"width": DIALOG[0], "height": DIALOG[1]})
        page.click('.panel[data-pid="p2"] .btn.hold-end')
        page.wait_for_selector(".dlg .choice")
        page.locator(".dlg .choice").nth(0).click()
        shot(page, "15_hold_end_dialog")
        page.click(".dlg .btn.hold-end")
        page.wait_for_selector(".dlg", state="detached")
        time.sleep(1.2)

        # leader settings: login -> forced password change -> tabs
        page.click('button[aria-label="Cài đặt"]')
        page.wait_for_selector('input[type="password"]')
        shot(page, "16_settings_login")
        page.fill('input[type="password"]', "admin")
        page.keyboard.press("Enter")
        page.wait_for_selector("text=Bắt buộc đổi mật khẩu mặc định")
        shot(page, "17_settings_change_password")
        pws = page.locator('.dlg input[type="password"]')
        pws.nth(0).fill("admin")
        pws.nth(1).fill(PW_NEW)
        pws.nth(2).fill(PW_NEW)
        page.click(".dlg .btn.blue:has-text('Lưu')")
        page.wait_for_selector(".tab")
        page.click(".tab:has-text('Công nhân')")
        page.wait_for_selector("text=Thêm công nhân")
        page.locator(".dlg input").nth(0).fill("NV105")
        page.locator(".dlg input").nth(1).fill("Hoàng Minh Tuấn")
        page.click(".dlg .btn.blue:has-text('Thêm')")
        page.wait_for_selector("text=Hoàng Minh Tuấn")
        shot(page, "18_settings_workers")
        page.click(".tab:has-text('Hệ thống')")
        page.wait_for_selector("text=Tên dây chuyền")
        shot(page, "19_settings_line_station_system")
        page.click(".tab:has-text('Cảnh báo')")
        page.wait_for_selector("text=Sàn cycle")
        shot(page, "20_settings_alerts_limits")
        page.click(".dlg > div > .row .btn.blue")  # close
        page.wait_for_selector(".dlg", state="detached")

        # end of shift -> summary
        page.click("#btn-endshift")
        page.click(".dlg .btn.danger")
        page.wait_for_selector(".sum-msg")
        time.sleep(0.4)
        shot(page, "21_summary_top")
        page.evaluate("document.querySelector('.dlg').scrollTop = 560")
        time.sleep(0.3)
        shot(page, "22_summary_bottom")
        page.set_viewport_size({"width": 1920, "height": 1080})
        page.evaluate("[...document.querySelectorAll('.dlg')].pop().scrollTop = 0")
        shot(page, "23_summary")
        page.set_viewport_size({"width": DIALOG[0], "height": DIALOG[1]})
        page.click(".dlg .btn.blue:has-text('Đóng')")
        page.wait_for_selector(".dlg", state="detached")

        # history
        page.click('button[aria-label="Cài đặt"]')
        page.wait_for_selector('input[type="password"], .tab')  # still unlocked within the 2-minute idle window
        if page.locator('input[type="password"]').count():
            page.fill('input[type="password"]', PW_NEW)
            page.keyboard.press("Enter")
        page.wait_for_selector(".tab")
        page.click(".tab:has-text('Lịch sử')")
        page.wait_for_selector("text=CSV (cycle)")
        shot(page, "24_settings_history")
        if errors:
            print("BROWSER ERRORS:", errors[:5])
            raise SystemExit(1)
    finally:
        browser.close()
        proc.kill()


def scene_alerts(pw) -> None:
    """Real-time speed: orange -> red -> overdue bar, then a power cut and the recovery dialog."""
    tmp = Path(tempfile.mkdtemp(prefix="tactmon_shots_"))
    db = tmp / "alerts.db"
    proc = start_server(db, speed=1, start="10:00")
    browser = pw.chromium.launch(channel="msedge")
    try:
        page = browser.new_page(viewport={"width": DIALOG[0], "height": DIALOG[1]})
        page.goto(BASE)
        page.wait_for_selector("#btn-startshift")
        start_shift_ui(page, take_shots=False)
        pick_product_ui(page, "p1", 0)  # SP-A: tact 30 s
        wait_for(lambda s: s["positions"][0]["target_tact_s"] == 30, 5, "started")
        page.set_viewport_size({"width": COMPACT[0], "height": COMPACT[1]})
        wait_for(lambda s: s["positions"][0]["cycle_elapsed_s"] >= 19, 40, "orange")
        shot(page, "25_alert_orange_compact")
        wait_for(lambda s: s["positions"][0]["cycle_elapsed_s"] >= 26.5, 20, "red")
        shot(page, "26_alert_red_compact")
        wait_for(lambda s: s["positions"][0]["cycle_elapsed_s"] >= 37, 20, "overdue")
        shot(page, "27_alert_overdue_compact")
        set_ui(page, "full")
        shot(page, "28_alert_overdue_full", DIALOG)
        set_ui(page, "compact")
        # power cut: kill the process, restart on the same database
        time.sleep(6)  # let a heartbeat checkpoint land
        proc.kill()
        proc.wait()
        proc = start_server(db, speed=1, start="10:02")  # clock a bit ahead of the last checkpoint, like a normal reboot
        page.reload()
        page.wait_for_selector(".dlg")
        time.sleep(0.5)
        shot(page, "29_recovery_dialog", DIALOG)
        page.click(".dlg .btn.primary")
        page.wait_for_selector(".dlg", state="detached")
        time.sleep(1.0)
        shot(page, "30_after_resume_compact", COMPACT)
    finally:
        browser.close()
        proc.kill()


def scene_line(pw) -> None:
    """A real line: hub + 3 stations as separate processes, paired over HTTP, producing; then the leader screens."""
    from line_demo import HUB_PW, ST_PW, LineDemo, call

    tmp = Path(tempfile.mkdtemp(prefix="tactmon_line_"))
    demo = LineDemo(tmp, 3, base_port=8800, speed=30)
    browser = pw.chromium.launch(channel="msedge")
    try:
        demo.up()
        demo.setup()
        demo.start_shifts()
        demo.run_sims()
        t0 = time.time()
        while time.time() - t0 < 120:  # about 45 simulated minutes of production
            st, rep = demo.hub_call("GET", "/lines/lap_a/report")
            if st == 200 and rep["output"] >= 30 and rep["wip"] and rep["wip"][0]["max"] >= 1:
                break
            time.sleep(2)
        call(demo.station_urls[1], "POST", "/api/v1/positions/p1/worker", {"worker_code": "NV004"})  # a hand-over on station 2
        time.sleep(8)

        page = browser.new_page(viewport={"width": COMPACT[0], "height": 300})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(demo.station_urls[0])
        page.wait_for_selector(".panel")
        page.set_viewport_size({"width": 900, "height": 330})
        shot(page, "31_line_station_compact")
        page.click(".worker-btn")
        page.wait_for_selector(".dlg .choice")
        page.set_viewport_size({"width": DIALOG[0], "height": DIALOG[1]})
        shot(page, "32_handover_dialog")
        page.keyboard.press("Escape")

        # station settings: the line tab, and a tab that the line now owns (read-only)
        page.click('button[aria-label="Cài đặt"]')
        page.wait_for_selector('input[type="password"]')
        page.fill('input[type="password"]', ST_PW)
        page.keyboard.press("Enter")
        page.wait_for_selector(".tab")
        page.click(".tab:has-text('Dây chuyền')")
        page.wait_for_selector("text=Kết nối dây chuyền")
        shot(page, "33_station_line_tab")
        page.click(".tab:has-text('Sản phẩm')")
        page.wait_for_selector("text=chỉ xem")
        shot(page, "34_products_read_only")
        page.click(".tab:has-text('Dây chuyền')")
        page.wait_for_selector("text=Mở quản lý dây chuyền")
        page.click("button:has-text('Mở quản lý dây chuyền')")

        # the hub (leader) screens
        page.wait_for_selector("text=Đăng nhập bằng tài khoản leader")
        page.locator(".dlg input").nth(0).fill("admin")
        page.locator(".dlg input").nth(1).fill(HUB_PW)
        page.keyboard.press("Enter")
        page.wait_for_selector("text=Chuyền nối tiếp đang chạy")
        time.sleep(1.5)
        shot(page, "35_hub_overview")
        page.click('.tabs[role="tablist"] .tab:text-is("Cấu hình chuyền")')
        page.wait_for_selector("text=Danh mục sản phẩm và tact")
        shot(page, "36_hub_line_config")
        page.click('.tabs[role="tablist"] .tab:text-is("Trạm")')
        page.wait_for_selector("text=Ghép trạm mới")
        page.click("button:has-text('Tạo mã ghép')")
        page.wait_for_selector(".pair-code")
        shot(page, "37_hub_stations_pairing")
        page.click('.tabs[role="tablist"] .tab:text-is("Báo cáo")')
        page.wait_for_selector(".kpis")
        time.sleep(1.0)
        page.set_viewport_size({"width": 1920, "height": 1080})
        page.evaluate("[...document.querySelectorAll('.dlg')].pop().scrollTop = 0")
        shot(page, "38_hub_report")
        page.evaluate("[...document.querySelectorAll('.dlg')].pop().scrollTop = 900")
        time.sleep(0.3)
        shot(page, "39_hub_report_wip_pareto")
        page.set_viewport_size({"width": DIALOG[0], "height": DIALOG[1]})
        page.click('.tabs[role="tablist"] .tab:text-is("Tài khoản")')
        page.wait_for_selector("text=Thêm / sửa tài khoản")
        page.locator(".dlg input[aria-label='Tên đăng nhập']").fill("leader1")
        page.locator(".dlg input[aria-label='Mật khẩu']").fill("leader-pass-1")
        page.locator(".dlg input[aria-label='Tên hiển thị']").fill("Nguyễn Minh Tâm")
        page.locator(".dlg input[type=checkbox]").nth(0).check()
        page.locator('.dlg button:text-is("Thêm")').last.click()  # the user form's button (the first one adds a line)
        page.wait_for_selector("text=Nguyễn Minh Tâm")
        shot(page, "40_hub_users")
        if errors:
            print("BROWSER ERRORS:", errors[:5])
            raise SystemExit(1)
    finally:
        browser.close()
        demo.down()


def scene_about(pw) -> None:
    """The About dialog from the top bar, at the smallest supported size and at the standard sizes."""
    tmp = Path(tempfile.mkdtemp(prefix="tactmon_shots_"))
    proc = start_server(tmp / "about.db", speed=1, start="10:00")
    browser = pw.chromium.launch(channel="msedge")
    try:
        page = browser.new_page(viewport={"width": 1000, "height": 640})
        page.goto(BASE)
        page.wait_for_selector("#tb-clock")
        page.click('button[aria-label="Giới thiệu"]')
        page.wait_for_selector(".dlg")
        shot(page, "41_about_dialog", (1000, 640))
        shot(page, "42_about_dialog", (1366, 768))
        shot(page, "43_about_dialog", (1920, 1080))
        page.click(".dlg .btn.blue")
        page.wait_for_selector(".dlg", state="detached")
    finally:
        browser.close()
        proc.kill()


def scene_signals(pw) -> None:
    """Settings -> Tín hiệu: the signal source tab at the smallest supported size and at the standard size."""
    tmp = Path(tempfile.mkdtemp(prefix="tactmon_shots_"))
    proc = start_server(tmp / "signals.db", speed=1, start="10:00")
    browser = pw.chromium.launch(channel="msedge")
    try:
        page = browser.new_page(viewport={"width": 1000, "height": 640})
        page.goto(BASE)
        page.wait_for_selector("#tb-clock")
        page.click('button[aria-label="Cài đặt"]')
        page.wait_for_selector('input[type="password"]')
        page.fill('input[type="password"]', "admin")
        page.keyboard.press("Enter")
        page.wait_for_selector("text=Bắt buộc đổi mật khẩu mặc định")
        pws = page.locator('.dlg input[type="password"]')
        pws.nth(0).fill("admin")
        pws.nth(1).fill(PW_NEW)
        pws.nth(2).fill(PW_NEW)
        page.click(".dlg .btn.blue:has-text('Lưu')")
        page.wait_for_selector(".tab")
        # two positions: the signals tab must then list two channels
        page.click(".tab:has-text('Hệ thống')")
        page.wait_for_selector("text=Số vị trí trên trạm")
        page.locator('.dlg input[type="number"][max="4"]').fill("2")
        page.keyboard.press("Tab")
        page.click(".dlg .btn.blue:has-text('Lưu')")
        time.sleep(0.8)
        page.click(".tab:has-text('Tín hiệu')")
        page.wait_for_selector("text=Tín hiệu hoàn thành sản phẩm")
        page.wait_for_selector("td:has-text('ch2')")
        time.sleep(0.8)  # a few live refreshes of the wiring state
        shot(page, "44_signals_tab", (1000, 640))
        shot(page, "45_signals_tab", (1366, 768))
        page.click(".dlg .btn.blue:has-text('Bắt đầu kiểm tra')")
        page.wait_for_selector("text=Dừng kiểm tra")
        shot(page, "46_signals_test", (1366, 768))
        # closing the settings window locks them: reopening asks for the password again
        page.click(".dlg .btn.blue:has-text('Đóng')")
        page.wait_for_selector(".dlg", state="detached")
        page.click('button[aria-label="Cài đặt"]')
        page.wait_for_selector('input[type="password"]')
        assert page.locator('input[type="password"]').count() == 1
    finally:
        browser.close()
        proc.kill()


def scene_dialogs(pw) -> None:
    """The small window (820x560) and the 1000x640 window: every dialog that opens over the operating screen."""
    tmp = Path(tempfile.mkdtemp(prefix="tactmon_shots_"))
    proc = start_server(tmp / "dialogs.db", speed=1, start="10:00")
    browser = pw.chromium.launch(channel="msedge")
    try:
        for size in ((820, 560), (1000, 640)):
            tag = f"{size[0]}x{size[1]}"
            page = browser.new_page(viewport={"width": size[0], "height": size[1]})
            page.goto(BASE)
            page.wait_for_selector("#btn-startshift")
            page.click("#btn-startshift")
            page.wait_for_selector(".dlg .choice")
            shot(page, "47_dlg_start_shift")
            page.click(".dlg .btn.ghost")
            page.wait_for_selector(".dlg", state="detached")
            page.click('button[aria-label="Cài đặt"]')
            page.wait_for_selector('input[type="password"]')
            shot(page, "48_dlg_login")
            if size == (820, 560):  # first run on this database: the forced password change
                page.fill('input[type="password"]', "admin")
                page.keyboard.press("Enter")
                page.wait_for_selector("text=Bắt buộc đổi mật khẩu mặc định")
                shot(page, "49_dlg_change_password")
                pws = page.locator('.dlg input[type="password"]')
                pws.nth(0).fill("admin"); pws.nth(1).fill(PW_NEW); pws.nth(2).fill(PW_NEW)
                page.click(".dlg .btn.blue:has-text('Lưu')")
            else:
                page.fill('input[type="password"]', PW_NEW)
                page.keyboard.press("Enter")
            page.wait_for_selector(".tab")
            page.click(".tab:has-text('Tín hiệu')")
            page.wait_for_selector("text=Tín hiệu hoàn thành sản phẩm")
            shot(page, "50_dlg_settings_signals")
            page.click(".dlg .btn.blue:has-text('Đóng')")
            page.wait_for_selector(".dlg", state="detached")
            page.close()
    finally:
        browser.close()
        proc.kill()


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    which = sys.argv[1:] or ["main", "alerts", "line", "about", "signals", "dialogs"]
    with sync_playwright() as pw:
        if "main" in which:
            scene_main(pw)
        if "alerts" in which:
            scene_alerts(pw)
        if "line" in which:
            scene_line(pw)
        if "about" in which:
            scene_about(pw)
        if "signals" in which:
            scene_signals(pw)
        if "dialogs" in which:
            scene_dialogs(pw)
    return 0


if __name__ == "__main__":
    sys.exit(main())
