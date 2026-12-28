import logging
import sys
import traceback

from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import QTimer
from core.config import DATA, settings
from core.config import binary
from core.launcher import browser
from ui.board import icon
from ui.controller import Controller


def main():
    logging.basicConfig(filename=DATA/'application.log',level=logging.WARNING,format='%(asctime)s %(message)s')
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
    qt = QApplication(sys.argv)
    qt.setApplicationName("ChessMind AI")
    qt.setWindowIcon(icon("n", True))

    def failure(kind, error, tb):
        logging.error("".join(traceback.format_exception(kind,error,tb)))
        if '--smoke' in sys.argv:
            qt.exit(3)
            return
        QMessageBox.critical(None,"ChessMind AI",f"{error}\nSee {DATA / 'application.log'}")
    sys.excepthook = failure
    cfg = settings()
    smoke = "--smoke" in sys.argv
    if smoke:
        cfg.update(sound=False, voice=False, animations=False)
    mode = next((item for item in ("local","attach","web","desktop","classroom","online")
                 if "--"+item in sys.argv), "desktop")
    controller = Controller(cfg,shortcuts=not smoke,launch="local" if smoke else mode)
    if smoke:
        def verify():
            if controller.current:
                b = controller.game.board
                assert all(line.pv[0] in b.legal_moves for line in controller.current)
                (DATA/'smoke.txt').write_text(controller.panel.engine.text()+"\n"+controller.panel.instruction.text()+"\n"+controller.panel.info.text(),encoding='utf-8')
                for window,name in [(controller.panel,"assistant"),(controller.practice,"practice")]:
                    window.grab().save(str(DATA/(name+".png")))
                qt.quit()
            else:
                QTimer.singleShot(150,verify)
        QTimer.singleShot(150,verify)
        QTimer.singleShot(30000,lambda: qt.exit(2))
    return qt.exec()


if __name__=="__main__":
    sys.exit(main())
