import subprocess
from pathlib import Path

from PyQt6.QtCore import QRect
from core.launcher import URL, browser, browser_args
from core.config import settings
from core.game import BOT
from services.history import History
from ui.controller import Controller


def test_browser_prefers_edge(monkeypatch, tmp_path):
    edge = tmp_path / "Microsoft/Edge/Application/msedge.exe"
    chrome = tmp_path / "Google/Chrome/Application/chrome.exe"
    for exe in (edge, chrome):
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    assert browser() == edge


def test_browser_startup_modes():
    area = QRect(0, 0, 1536, 912)
    desktop = browser_args("desktop", area, 1150)
    left_dock = browser_args("desktop", area, 408)
    web = browser_args("web", area, 1150)
    classroom = browser_args("classroom", area, 1150)
    online = browser_args("online", area, 1150)
    assert desktop[-1] == "--app=" + URL
    assert web[-2:] == ["--new-window", URL]
    assert classroom[-2:] == ["--new-window", "https://www.chess.com/classroom"]
    assert online[-1] == "--app=https://www.chess.com/play/online"
    assert "--window-size=1138,912" in desktop
    assert "--window-position=408,0" in left_dock
    assert "--window-size=1128,912" in left_dock


def test_attach_opens_only_the_paused_bridge(qt, tmp_path):
    app = Controller(settings(), History(tmp_path / "bridge.sqlite"),
                     shortcuts=False, launch="attach")
    try:
        assert app.game.mode == BOT and app.paused
        assert app.panel.isVisible() and not app.practice.isVisible()
        assert not app.current and app.engine.engine is None
        app.select_side(1)
        assert not app.white and not app.game.color
        assert app.paused and not app.verified and not app.current
        app.local()
        app.pause()
        assert app.practice.isVisible()
    finally:
        app.shutdown()
        app.practice.hide()
        app.panel.hide()


def test_launcher_check_from_other_folder(tmp_path):
    bat = Path(__file__).resolve().parents[1] / "run_project.bat"
    result = subprocess.run(["cmd.exe", "/d", "/c", "call", str(bat), "check"],
                            cwd=tmp_path, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert b"Stockfish found" in result.stdout
