"""Open the official computer-practice page in an existing browser installation."""
import os
from pathlib import Path
import subprocess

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


def open_web_panel(url, area, width=446, x=None):
    pos_x = area.x() + area.width() - width if x is None else x
    args = [f"--window-position={pos_x},{area.y()}",
            f"--window-size={width},{area.height()}",
            f"--app={url}"]
    subprocess.Popen([str(browser()), *args])
