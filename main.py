import logging
import sys
import time
import traceback

from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import QTimer
from core.config import DATA, ROOT, settings, binary
from core.launcher import browser, open_practice, open_web_panel, snap_side_by_side
from ui.board import icon
from ui.controller import Controller


def _work_area(dpi_aware=False):
    class Area:
        def __init__(self, l, t, r, b):
            self._l, self._t, self._r, self._b = l, t, r, b
        def x(self): return self._l
        def y(self): return self._t
        def width(self): return self._r - self._l
        def height(self): return self._b - self._t
        def right(self): return self._r - 1
    try:
        import ctypes
        from ctypes import wintypes
        if dpi_aware:
            ctypes.windll.user32.SetProcessDPIAware()
        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
            return Area(rect.left, rect.top, rect.right, rect.bottom)
    except Exception:
        pass
    return Area(0, 0, 1536, 912)


def _server_running(port):
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/state", timeout=0.6) as resp:
            return resp.status == 200
    except Exception:
        return False


def _launch_windows(url, mode):
    from core.launcher import _dpi_scale
    area = _work_area(dpi_aware=True)
    scale = _dpi_scale()
    logical_w = area.width() / scale
    panel_w = round(min(446, max(400, round(logical_w * 0.29))) * scale)
    panel_x = area.x() + area.width() - panel_w
    want_chess = mode in ("desktop", "web", "classroom", "online")
    try:
        open_web_panel(url, area, panel_w, x=panel_x)
        if want_chess:
            open_practice(mode, area, panel_x)
        snap_side_by_side(area, panel_x, panel_w, snap_chess=want_chess)
    except Exception as exc:
        logging.warning("Could not open browser window automatically: %s", exc)


def _run_web(mode, headless=False):
    from services.web_server import start_server
    cfg = settings()
    initial_mode = "local" if mode == "local" else "live"
    port = 18765
    for idx, arg in enumerate(sys.argv):
        if arg.startswith("--port="):
            port = int(arg.split("=", 1)[1])
        elif arg == "--port" and idx + 1 < len(sys.argv):
            port = int(sys.argv[idx + 1])
    if not headless and _server_running(port):
        _launch_windows(f"http://127.0.0.1:{port}/", mode)
        return 0
    server, service, actual_port = start_server(port=port, mode=initial_mode, cfg=cfg, start_monitor=(initial_mode == "live"))
    url = f"http://127.0.0.1:{actual_port}/"
    print(f"ChessMind Web UI running at {url}", flush=True)
    if not headless:
        _launch_windows(url, mode)
    try:
        while not service._closed:
            time.sleep(0.3)
    except KeyboardInterrupt:
        pass
    finally:
        service.shutdown()
        server.shutdown()
    return 0


def main():
    logging.basicConfig(filename=DATA / "application.log", level=logging.WARNING, format="%(asctime)s %(message)s")
    if "--check" in sys.argv:
        import cv2, mss, numpy, uiautomation
        engine = binary(settings())
        if not engine.is_file():
            raise FileNotFoundError(engine)
        print("Stockfish found at", engine)
        try:
            print("Chess.com browser", browser())
        except FileNotFoundError as error:
            print(error)
        return 0

    mode = next((item for item in ("local", "attach", "web", "desktop", "classroom", "online")
                 if "--" + item in sys.argv), "attach")
    smoke = "--smoke" in sys.argv
    if "--server" in sys.argv:
        return _run_web(mode, headless=True)
    if not smoke and "--qt" not in sys.argv:
        return _run_web(mode, headless=False)

    qt = QApplication(sys.argv)
    qt.setApplicationName("ChessMind AI")
    ico_path = ROOT / "icon.ico"
    qt.setWindowIcon(QIcon(str(ico_path)) if ico_path.is_file() else icon("n", True))

    def failure(kind, error, tb):
        logging.error("".join(traceback.format_exception(kind, error, tb)))
        if smoke:
            qt.exit(3)
            return
        QMessageBox.critical(None, "ChessMind AI", f"{error}\nSee {DATA / 'application.log'}")
    sys.excepthook = failure
    cfg = settings()
    if smoke:
        cfg.update(sound=False, voice=False, animations=False)
    controller = Controller(cfg, shortcuts=not smoke, launch="local" if smoke else mode)
    if smoke:
        def verify():
            if controller.current:
                b = controller.game.board
                assert all(line.pv[0] in b.legal_moves for line in controller.current)
                (DATA / "smoke.txt").write_text(
                    controller.panel.engine.text() + "\n" + controller.panel.instruction.text() + "\n" + controller.panel.info.text(),
                    encoding="utf-8",
                )
                for window, name in [(controller.panel, "assistant"), (controller.practice, "practice")]:
                    window.grab().save(str(DATA / (name + ".png")))
                qt.quit()
            else:
                QTimer.singleShot(150, verify)
        QTimer.singleShot(150, verify)
        QTimer.singleShot(30000, lambda: qt.exit(2))
    return qt.exec()


if __name__ == "__main__":
    sys.exit(main())
