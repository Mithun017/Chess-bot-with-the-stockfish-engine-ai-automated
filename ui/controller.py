import os
import subprocess
import sys
import time
from pathlib import Path
import chess
import win32gui
from PyQt6.QtCore import Qt, QTimer, QObject
from PyQt6.QtWidgets import QApplication, QMessageBox

from core import config
from core.ai import Advisor
from core.engine import Engine
from core.coach import grade, describe, side, evaluation
from core.game import Game, MODES, SELF, VERSUS, REVIEW, EDIT, BOT, read_pgn
from core.external import Monitor
from core.launcher import open_practice
from services.windows import Alerts, Hotkeys
from services.history import History
from ui.widgets import theme
from ui.windows import Practice, Panel
from ui.dialogs import Session, Dashboard, Settings, export


class Controller(QObject):
    def __init__(self, cfg, history=None, shortcuts=True, launch="local"):
        super().__init__()
        self.cfg = cfg
        self.qt = QApplication.instance()
        self.db = history or History()
        self.alerts = Alerts()
        self.monitor = Monitor()
        self.monitor.update.connect(self.external)
        self.last_frame = 0
        self.watching = False
        self.verified = False
        self.hwnd = None
        self.paused = False
        self.pending = self.cached = None
        self.current = []
        self.source = "bot"
        self.panel, self.practice = Panel(self), Practice(self)
        self.engine = Engine(cfg)
        self.advisor = Advisor(cfg)
        self.advisor.ready.connect(self.advice)
        self.engine.status.connect(self.panel.engine.setText)
        self.engine.error.connect(self.error)
        self.engine.result.connect(self.result)
        self.engine.compared.connect(self.compared)
        self.hotkeys = Hotkeys([self.resume,self.pause,self.reanalyze,self.voice,self.hide_panel,self.calibrate])
        self.shortcuts = shortcuts
        self.qt.installNativeEventFilter(self.hotkeys)
        self.closed = False
        self.qt.aboutToQuit.connect(self.shutdown)
        self.style()
        area = self.qt.primaryScreen().availableGeometry()
        panel_w = min(410, max(365, area.width() // 4))
        self.panel.resize(panel_w, area.height())
        self.panel.move(area.x(), area.y())
        h = min(860, area.height() - 58)
        w = min(h - 111, area.width() - panel_w - 40)
        self.practice.resize(w, h)
        self.practice.move(area.x() + panel_w + 16, area.y() + 10)
        if launch=="local":
            self.start(Game())
        else:
            self.start(Game(BOT))
            if launch in ("desktop","web","classroom","online"):
                self.open_chess(launch)
            elif shortcuts:
                self.resume()
        self.watch = QTimer(self)
        self.watch.timeout.connect(self.check_focus)
        self.watch.start(120)
        if shortcuts and not getattr(sys, "frozen", False):
            self._watch_files = self._scan_files()
            self.reloader = QTimer(self)
            self.reloader.timeout.connect(self._check_reload)
            self.reloader.start(1500)
        else:
            self.reloader = None

    @staticmethod
    def _scan_files():
        root = Path(__file__).resolve().parents[1]
        paths = [root / "main.py", root / "config.json"]
        for folder in ("core", "services", "ui"):
            paths.extend((root / folder).glob("*.py"))
        return {p: p.stat().st_mtime_ns for p in paths if p.exists()}

    def _check_reload(self):
        if self.closed:
            return
        current = self._scan_files()
        if current == self._watch_files:
            return
        for path in current:
            if path.suffix == ".py":
                try:
                    compile(path.read_text(encoding="utf-8"), str(path), "exec")
                except SyntaxError:
                    return
        self._watch_files = current
        self.shutdown()
        root = Path(__file__).resolve().parents[1]
        args = [sys.executable, str(root / "main.py"), "--attach"]
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(args, cwd=str(root), creationflags=flags)
        self.qt.quit()

    def open_chess(self, mode):
        self.source = mode if mode in ("classroom","online") else "bot"
        self.start(Game(BOT,self.white))
        try:
            screen = self.panel.screen().availableGeometry()
            open_practice(mode,screen,self.panel.frameGeometry().right() + 8)
            self.resume()
        except OSError as exc:
            self.panel.instruction.setText(str(exc))

    def select_side(self, index):
        if self.game.mode==BOT and self.white != (index==0):
            reconnect = self.watching
            self.start(Game(BOT,index==0))
            if reconnect:
                self.resume()

    def style(self):
        self.qt.setStyleSheet(theme(self.cfg["light"]))
        self.panel.setWindowOpacity(self.cfg["opacity"]/100)
        self.panel.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint,self.cfg["top"])
        if self.shortcuts:
            self.hotkeys.register(self.cfg["keys"])

    def start(self, game):
        self.monitor.stop()
        self.watching = False
        self.pending = self.cached = None
        self.hwnd = None
        self.paused = game.mode == BOT
        self.verified = False
        self.game, self.white = game, game.color
        self.panel.setWindowTitle("Stockfish  ·  Chess.com bridge" if game.mode==BOT else "ChessMind AI")
        self.panel.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, game.mode==BOT or self.cfg["top"])
        if not self.engine.engine:
            self.panel.engine.setText("Stockfish on standby" if game.mode==BOT else "Starting Stockfish…")
        self.alerts.last = None
        self.practice.setVisible(game.mode != BOT)
        self.show_panel()
        self.refresh(initial=True)

    def reset(self):
        self.engine.cancel()
        self.advisor.cancel()
        self.current = []
        self.alerts.silence()
        self.panel.reset(self.game,self.white,self.paused)
        if self.game.mode==BOT:
            source_label = {"classroom":"Classroom","online":"Play Online"}.get(self.source,"Play Bots")
            self.panel.session.setText(source_label+"   ·   Playing "+side(self.white))
        if self.verified:
            self.panel.session.setText(self.panel.session.text()+f"   ·   Move {self.game.board.fullmove_number}")

    def refresh(self,initial=False):
        self.reset()
        g,p = self.game,self.panel
        b = g.board
        outcome = b.outcome()
        if outcome or g.result:
            if outcome:
                g.result = outcome.result()
            reason = outcome.termination.name.replace("_"," ").title() if outcome else ("Claimed draw" if g.result=="1/2-1/2" else "Resignation")
            title = f"{reason}   ·   {g.result}"
            self.finish()
            p.state(title,"purple" if b.is_checkmate() else "blue")
            p.instruction.setText("Game complete" if g.mode in (VERSUS,SELF,BOT) else "End of position")
        elif self.paused:
            title = "Analysis paused"
            p.state(title)
            if g.mode == BOT:
                p.state("Waiting for Chess.com")
                p.instruction.setText("Open Chess.com in Chrome or Edge.")
                p.why.setText("Keep the game board visible to sync automatically.")
        elif g.opponent:
            title = "Stockfish is thinking…" if g.mode==VERSUS else "Waiting for "+side(b.turn)
            p.state(title,"blue")
            if g.mode == VERSUS or self.pending:
                self.engine.submit(b,self.cfg["mode"],compare=False)
            elif g.mode == BOT:
                self.engine.submit(b,"Fast",compare=False)
        else:
            title = side(b.turn)+" to move"
            p.state("King in check  ·  Analyzing…" if b.is_check() else "Analyzing position…","red" if b.is_check() else "yellow")
            mode = "Fast" if initial and not b.move_stack and b.fen()==chess.STARTING_FEN and self.cfg["mode"]=="Balanced" else self.cfg["mode"]
            self.engine.submit(b,mode,compare=False)
        self.practice.refresh(g,self.white,not (g.result or g.opponent or g.mode in (REVIEW,BOT)),title)

    def result(self, token, lines, duration):
        g = self.game
        if token != self.engine.generation or self.paused or self.closed or g.result:
            return
        if g.mode == BOT and not self.fresh():
            self.check_focus()
            return
        self.assess(-lines[0].cp)
        if g.opponent:
            sign = 1 if g.pov == g.board.turn else -1
            b0 = lines[0]
            self.panel.update_outlook(g.board, g.pov, b0.cp * sign,
                                      b0.mate * sign if b0.mate is not None else None,
                                      b0.wdl, g.pov == g.board.turn)
            if g.mode == VERSUS:
                g.board.push(lines[0].pv[0])
                self.refresh()
            return
        self.current = lines
        if g.mode == BOT:
            self.cached = lines
        key = (len(g.board.move_stack),g.board.fen())
        sentence = self.panel.present(g,self.white,lines,duration,self.cfg['animations'] and key!=self.alerts.last)
        if not g.opponent:
            self.advisor.submit(token,g.board,lines[0])
        try:
            self.alerts.notify(key,sentence,self.cfg)
        except RuntimeError as error:
            self.panel.info.setText(str(error))

    def advice(self, token, text):
        if token!=self.engine.generation or self.paused or self.closed or self.game.result or not self.current:
            return
        if self.game.mode==BOT and not self.fresh():
            return
        self.panel.why.setText(text)

    def compared(self,token,normal,bad):
        if token!=self.engine.generation or self.closed or self.paused or not self.current:
            return
        if self.game.mode==BOT and not self.fresh():
            return
        self.panel.compare(self.game,normal,bad)

    def error(self, token, message):
        if token == self.engine.generation:
            self.pause()
            self.panel.instruction.setText(message)

    def assess(self,after):
        if self.pending:
            b,m,line = self.pending
            mark = grade(b,m,line,after)
            self.game.grades.append(mark)
            self.panel.show_grade(mark)
            self.pending = None

    def play(self,move):
        g = self.game
        if g.mode in (BOT,REVIEW) or g.result or g.opponent or move not in g.board.legal_moves:
            return
        self.advance(move,self.current)

    def advance(self,move,lines):
        g = self.game
        if lines and not g.opponent:
            self.pending = g.board.copy(),move,lines[0]
        else:
            self.pending = None
        g.board.push(move)
        if g.board.is_game_over():
            self.assess(100000 if g.board.is_checkmate() else 0)
        self.refresh()

    def finish(self):
        g = self.game
        if g.mode == BOT:
            self.monitor.stop()
            self.watching = False
            self.verified = False
            if self.source=="classroom":
                return
        if not g.saved and g.mode in (VERSUS,SELF,BOT):
            self.db.record(MODES[g.mode],side(g.color),g.result,g.grades,g.pgn())
            g.saved = True

    def resign(self):
        if QMessageBox.question(self.practice,"Resign",f"Resign for {side(self.game.board.turn)} and save this game?") == QMessageBox.StandardButton.Yes:
            self.game.result = "0-1" if self.game.board.turn else "1-0"
            self.refresh()

    def claim(self):
        if self.game.board.can_claim_draw():
            self.game.result = "1/2-1/2"
            self.refresh()

    def undo(self):
        self.pending = None
        self.game.undo()
        if not self.game.saved:
            self.game.result = None
        self.refresh()

    def step(self,n):
        self.game.go(len(self.game.board.move_stack)+n)
        self.game.result = None
        self.refresh()

    def branch(self):
        self.start(Game(EDIT,self.game.color,self.game.board))

    def flip(self):
        self.white = not self.white
        self.practice.board.white = self.panel.mini.white = self.white
        self.panel.mini.update()
        self.practice.refresh(self.game,self.white,self.practice.board.interactive,self.practice.turn.text())

    def toggle(self):
        self.resume() if self.paused and not self.watching else self.pause()

    def pause(self):
        if self.paused and self.game.mode!=BOT:
            return
        self.monitor.stop()
        self.watching = False
        self.verified = False
        self.paused = True
        self.refresh()

    def resume(self):
        if not self.paused:
            return
        if self.game.mode == BOT:
            self.watching = True
            self.monitor.start(None, self.white)
            self.panel.state("Checking Chess.com…","yellow")
            self.panel.instruction.setText("Focus the game window. Moves sync automatically.")
            return
        self.paused = False
        self.refresh()

    def reanalyze(self):
        if self.paused:
            self.resume()
        elif not self.game.result:
            self.refresh()

    def calibrate(self):
        if self.game.mode!=BOT:
            self.panel.info.setText("Connect from the Chess.com practice panel.")
            return
        self.pause()
        self.resume()

    def force_refresh(self):
        from core.access import clear_board_cache
        clear_board_cache()
        self.engine.cancel()
        self.advisor.cancel()
        self.hwnd = None
        self.last_frame = 0
        if self.game.mode == BOT:
            self.verified = False
            self.paused = True
            self.resume()
        else:
            self.reanalyze()

    def fresh(self):
        return (self.verified and self.hwnd and win32gui.IsWindow(self.hwnd)
                and not win32gui.IsIconic(self.hwnd)
                and time.monotonic()-self.last_frame<8.0)

    def check_focus(self):
        if not self.closed and getattr(self, "verified", False) and not self.fresh():
            self.calibrate()

    def external(self,version,event,data):
        if version!=self.monitor.version or self.closed or not self.watching or self.game.mode!=BOT:
            return
        if event=="heartbeat":
            self.last_frame = data
            return
        if event=="source":
            if data in ("bot","classroom","online"):
                self.source = data
            return
        if event=="side":
            if data in (True,False) and self.white != data:
                self.white = data
                self.game.color = data
                self.practice.board.white = self.panel.mini.white = data
                if self.verified:
                    self.refresh()
                else:
                    self.reset()
            return
        self.verified = False
        self.paused = True
        if event=="error":
            self.reset()
            self.panel.state("Game finished" if data.startswith("Game finished") else "Waiting for Chess.com")
            self.panel.instruction.setText(data)
            self.panel.why.setText("Keep the practice page in front. The panel will reconnect automatically.")
        elif event=="changing":
            self.reset()
            self.panel.state("Checking move history...","yellow")
        elif event=="stable":
            board,hwnd,stamp = data
            if time.monotonic()-stamp>3.0 or not win32gui.IsWindow(hwnd) or win32gui.IsIconic(hwnd):
                self.calibrate()
                return
            self.paused,self.verified = False,True
            self.last_frame = stamp
            old = self.game.board.move_stack
            moves = board.move_stack
            same = self.hwnd==hwnd and moves[:len(old)]==old and (
                len(old) > 0 or len(moves) > 0 or self.game.board.board_fen() == board.board_fen()
            )
            self.hwnd = hwnd
            if same and len(moves)==len(old)+1:
                self.advance(moves[-1],self.cached)
            else:
                if not same:
                    self.game = Game(BOT,self.white)
                    self.alerts.last = None
                self.pending = None
                self.game.board = board
                self.refresh()
            self.cached = None

    def profile(self, mode):
        self.cfg["mode"] = mode
        config.save(self.cfg)
        if not self.paused:
            self.reanalyze()

    def voice(self):
        self.cfg["voice"] = not self.cfg["voice"]
        self.alerts.silence()
        config.save(self.cfg)
        self.panel.info.setText("Voice on" if self.cfg["voice"] else "Voice off")

    def settings(self):
        dialog = Settings(self.panel,self.cfg)
        if dialog.exec():
            old = self.cfg["depth"]
            self.cfg.update(dialog.changes)
            config.save(self.cfg)
            self.style()
            self.show_panel()
            if not self.cfg["voice"]:
                self.alerts.silence()
            if old!=self.cfg["depth"] and not self.paused:
                self.reanalyze()

    def lines(self):
        b = self.game.board
        if not self.current or self.game.mode == BOT:
            return
        text = "\n\n".join(f"{describe(b,line.pv[0])}\n{b.variation_san(line.pv[:8])}" for line in self.current)
        QMessageBox.information(self.panel,"Stockfish continuations",text)

    def show_panel(self):
        self.panel.showNormal()
        self.panel.raise_()

    def hide_panel(self):
        if self.panel.isVisible() and not self.panel.isMinimized():
            if self.game.mode == BOT:
                self.panel.showMinimized()
            else:
                self.panel.hide()
        else:
            self.show_panel()

    def new(self):
        dialog = Session(self.panel,self.game.board)
        if dialog.exec():
            self.source = "bot"
            self.start(dialog.game)
            if dialog.game.mode==BOT:
                self.resume()

    def local(self):
        self.start(Game())

    def history(self):
        dialog = Dashboard(self.practice,self.db)
        if dialog.exec():
            data = dialog.rows[dialog.table.currentRow()]
            self.start(Game(REVIEW,data[2]=="White",review=read_pgn(data[5])))

    def export(self):
        export(self.practice,self.game.pgn())

    def shutdown(self):
        if self.closed:
            return
        self.closed = True
        self.watch.stop()
        if self.reloader:
            self.reloader.stop()
        self.monitor.stop()
        self.qt.removeNativeEventFilter(self.hotkeys)
        self.hotkeys.clear()
        self.alerts.silence()
        self.advisor.shutdown()
        self.engine.shutdown()
        self.db.db.close()
