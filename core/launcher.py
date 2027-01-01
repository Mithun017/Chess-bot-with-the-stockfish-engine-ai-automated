"""Open the official computer-practice page in an existing browser installation."""
import ctypes
import os
from pathlib import Path
import subprocess
import time

from core.config import DATA

URL = "https://www.chess.com/play/computer"


def browser():
    roots = ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")
    for path in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
        for key in roots:
            if os.environ.get(key):
                exe = Path(os.environ[key]) / path
                if exe.is_file():
                    return exe
    raise FileNotFoundError("Open Chess.com in Chrome or Edge, then use Attach.")


def browser_args(mode, area, panel_x):
    if mode not in ("desktop", "web", "classroom", "online"):
        raise ValueError("Choose desktop, web, classroom, or online.")
    if panel_x < area.x() + area.width() // 2:
        x = panel_x
        width = max(640, area.right() - panel_x + 1)
    else:
        x = area.x()
        width = max(640, panel_x - area.x() - 12)
    target = {"classroom": "https://www.chess.com/classroom", "online": "https://www.chess.com/play/online"}.get(mode, URL)
    return [f"--window-position={x},{area.y()}", f"--window-size={width},{area.height()}",
            *([f"--app={target}"] if mode in ("desktop", "online") else ["--new-window", target])]


def open_practice(mode, area, panel_x):
    # No remote debugging, profile modifications or access to browser storage.
    subprocess.Popen([str(browser()), *browser_args(mode, area, panel_x)])


def _dpi_scale(hwnd=None):
    try:
        user32 = ctypes.windll.user32
        dpi = user32.GetDpiForWindow(hwnd) if hwnd else user32.GetDpiForSystem()
        return max(1.0, (dpi or 96) / 96.0)
    except Exception:
        return 1.0


def _apply_panel_icon(hwnd):
    """Apply icon.ico cleanly to both titlebar (small) and taskbar (big) icons."""
    try:
        import ctypes, win32con, win32gui
        user32 = ctypes.windll.user32
        scale = _dpi_scale(hwnd)
        ico_file = Path(__file__).resolve().parents[1] / "icon.ico"
        if not ico_file.is_file():
            return
        for idx, px in ((0, round(16 * scale)), (1, round(48 * scale))):
            hicon = user32.LoadImageW(None, str(ico_file), 1, px, px, 0x00000010)
            if hicon:
                win32gui.SendMessage(hwnd, win32con.WM_SETICON, idx, hicon)
    except Exception:
        pass


def _bust_stale_panel_icons(profile: Path):
    """Clear Edge's cached app favicon when icon.ico changes so Image 2 titlebar updates."""
    ico_file = Path(__file__).resolve().parents[1] / "icon.ico"
    if not ico_file.is_file():
        return
    stamp = str(ico_file.stat().st_mtime_ns)
    stamp_file = profile / ".icon_stamp"
    try:
        if stamp_file.is_file() and stamp_file.read_text(encoding="utf-8").strip() == stamp:
            return
    except Exception:
        pass
    for name in ("Favicons", "Favicons-journal", "HubApps Icons", "HubApps Icons-journal"):
        p = profile / "Default" / name
        if p.is_file():
            try:
                p.unlink()
            except Exception:
                pass
    try:
        stamp_file.write_text(stamp, encoding="utf-8")
    except Exception:
        pass


def open_web_panel(url, area, width=446, x=None):
    scale = _dpi_scale()
    pos_x = area.x() + area.width() - width if x is None else x
    lx, ly = round(pos_x / scale), round(area.y() / scale)
    lw, lh = round(width / scale), round(area.height() / scale)
    profile = DATA / "panel_profile"
    profile.mkdir(parents=True, exist_ok=True)
    _bust_stale_panel_icons(profile)
    args = [f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--new-window",
            f"--window-position={lx},{ly}",
            f"--window-size={lw},{lh}",
            f"--app={url}"]
    subprocess.Popen([str(browser()), *args])


def snap_side_by_side(area, panel_x, panel_w, snap_chess=False, timeout=4.0):
    """Snap right-side CheckPoint 64 panel cleanly with native titlebar & icon, plus Chess.com left."""
    try:
        import threading
        import win32con
        import win32gui
    except Exception:
        return

    user32 = ctypes.windll.user32
    deadline = time.monotonic() + timeout
    snapped_panel = False
    snapped_chess = not snap_chess
    left_w = max(640, panel_x - area.x())

    while time.monotonic() < deadline and not (snapped_panel and snapped_chess):
        matches = []
        def _collect(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return True
            try:
                if not win32gui.IsIconic(hwnd):
                    l, t, r, b = win32gui.GetWindowRect(hwnd)
                    if (r - l) < 300 or (b - t) < 300:
                        return True
            except Exception:
                return True
            title = (win32gui.GetWindowText(hwnd) or "").lower()
            if "checkpoint 64" in title or "chessmind ai" in title:
                matches.append(("panel", hwnd))
            elif snap_chess and "chess.com" in title:
                matches.append(("chess", hwnd))
            return True
        try:
            win32gui.EnumWindows(_collect, None)
        except Exception:
            break

        for kind, hwnd in matches:
            try:
                if win32gui.IsIconic(hwnd) or user32.IsZoomed(hwnd):
                    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                if kind == "panel" and not snapped_panel:
                    _apply_panel_icon(hwnd)
                    win32gui.SetWindowPos(
                        hwnd, win32con.HWND_TOP,
                        panel_x, area.y(), panel_w, area.height(),
                        win32con.SWP_FRAMECHANGED | win32con.SWP_SHOWWINDOW,
                    )
                    try:
                        win32gui.SetForegroundWindow(hwnd)
                    except Exception:
                        pass
                    def _reapply_icon(target_hwnd=hwnd):
                        for delay in (0.4, 1.1):
                            time.sleep(delay)
                            if win32gui.IsWindow(target_hwnd):
                                _apply_panel_icon(target_hwnd)
                    threading.Thread(target=_reapply_icon, daemon=True).start()
                    snapped_panel = True
                elif kind == "chess" and not snapped_chess:
                    win32gui.MoveWindow(hwnd, area.x(), area.y(), left_w, area.height(), True)
                    snapped_chess = True
            except Exception:
                pass
        if snapped_panel and snapped_chess:
            break
        time.sleep(0.15)
