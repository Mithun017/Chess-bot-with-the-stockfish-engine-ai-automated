import time
import chess
import psutil
from PyQt6.QtCore import Qt,QPoint
from PyQt6.QtTest import QTest

from core.config import settings
from core.game import Game, BOT, SELF, VERSUS, REVIEW, read_pgn
from services.history import History
from ui.controller import Controller
from ui.dialogs import Session, Settings, Dashboard


def wait(qt,fn):
    end = time.monotonic()+25
    while not fn() and time.monotonic()<end:
        qt.processEvents()
        QTest.qWait(15)
    assert fn()


def test_ui_pipeline(qt,tmp_path):
    cfg = settings()
    cfg.update(sound=False,voice=False,animations=False,mode="Fast")
    for run in range(2):
        app = Controller(cfg,History(tmp_path/"history.sqlite"),shortcuts=False)
        try:
            wait(qt,lambda: app.current)
            pid = app.engine.engine.transport.get_pid()
            assert app.panel.san.text()==app.game.board.san(app.current[0].pv[0])
            assert app.panel.mini.arrow==app.current[0].pv[0]
            if run:
                assert len(app.db.rows())==1
                continue
            lines = app.current
            token = app.engine.generation
            widget = app.practice.board
            x,y,s = widget.layout_info()
            for r in [6,4]:
                QTest.mouseClick(widget,Qt.MouseButton.LeftButton,pos=QPoint(int(x+4.5*s),int(y+(r+.5)*s)))
            assert app.game.board.peek().uci()=="e2e4"
            app.result(token,lines,1)
            assert not app.current and app.panel.mini.arrow is None
            wait(qt,lambda: len(app.game.board.move_stack)==2 and app.current)
            assert app.game.grades[-1]['played']=='e4'
            app.undo()
            assert not app.game.board.move_stack
            app.pause()
            assert not app.current
            app.flip()
            assert not widget.white
            app.start(Game(VERSUS,False))
            wait(qt,lambda: app.current)
            assert not app.game.board.turn and len(app.game.board.move_stack)==1
            app.start(Game(BOT))
            assert app.paused and not app.current and not app.verified
            app.start(Game(REVIEW,review=read_pgn("1. e4 e5 *")))
            app.step(1)
            assert app.game.board.peek().uci()=="e2e4"
            app.start(Game(SELF))
            for san in ["f3","e5","g4","Qh4#"]:
                app.play(app.game.board.parse_san(san))
            assert app.game.saved and len(app.db.rows())==1
            dialog = Session(app.panel,chess.Board())
            for i in range(6):
                dialog.mode.setCurrentIndex(i)
            assert dialog.editor.position()==chess.Board()
            assert Settings(app.panel,cfg).depth.value()==18
            assert Dashboard(app.panel,app.db).table.rowCount()==1
        finally:
            app.shutdown()
            app.panel.hide()
            app.practice.hide()
        assert not psutil.pid_exists(pid)
        assert not app.engine.worker.is_alive()
