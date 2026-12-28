import chess
from PyQt6.QtCore import Qt, QPropertyAnimation
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QProgressBar, QComboBox,
                              QGraphicsOpacityEffect, QApplication)

from core.coach import describe, evaluation, side, insight, position
from core.game import MODES, REVIEW, BOT, VERSUS, SELF
from ui.board import Board, icon
from ui.widgets import label, button, row, card, scroll


class Window(QWidget):
    def closeEvent(self, event):
        QApplication.quit()


class Practice(Window):
    def __init__(self, app):
        super().__init__()
        self.setWindowTitle("ChessMind AI  ·  Practice")
        self.setMinimumSize(550,590)
        v = QVBoxLayout(self)
        v.setContentsMargins(18,12,18,14)
        v.setSpacing(10)
        self.heading = label("", "brand")
        row(v,self.heading,None,button("History",app.history),button("New session",app.new,True))
        self.top, self.bottom = label("", "title"), label("", "title")
        self.turn = label("", "green")
        row(v,self.top,None,self.turn)
        self.board = Board()
        self.board.moved.connect(app.play)
        v.addWidget(self.board,1)
        self.moves = label("", "quiet")
        row(v,self.bottom,None,self.moves)
        self.undo = button("Undo",app.undo)
        self.finish = button("Resign",app.resign)
        self.prev = button("‹  Back",lambda: app.step(-1))
        self.next = button("Next  ›",lambda: app.step(1))
        self.branch = button("Explore",app.branch)
        self.claim = button("Claim draw",app.claim)
        row(v,self.undo,self.finish,self.claim,self.prev,self.next,self.branch,
            None,button("Flip",app.flip),button("Export PGN",app.export),button("Panel",app.show_panel))

    def refresh(self, game, white, enabled, text):
        b, mode = game.board, game.mode
        self.heading.setText(MODES[mode])
        self.turn.setText(text)
        def player(color):
            who = ""
            if mode == VERSUS:
                who = "   ·   You" if game.color == color else "   ·   Stockfish"
            return ("○  " if color else "●  ") + side(color) + who
        self.top.setText(player(not white))
        self.bottom.setText(player(white))
        self.board.display(b,white,enabled)
        reviewing = mode == REVIEW
        i = len(b.move_stack)
        self.prev.setVisible(reviewing)
        self.prev.setEnabled(i > 0)
        self.next.setVisible(reviewing)
        self.next.setEnabled(i < len(game.moves))
        self.branch.setVisible(reviewing)
        self.finish.setVisible(mode in (SELF,VERSUS) and not game.result)
        self.finish.setEnabled(not game.opponent)
        self.claim.setVisible(mode in (SELF,VERSUS) and not game.result and not game.opponent and b.can_claim_draw())
        self.undo.setVisible(not reviewing)
        self.undo.setEnabled(i > 0 and not game.saved and not (mode == VERSUS and not game.color and i == 1))
        tmp = b.copy()
        tail = [tmp.san(tmp.pop()) for _ in range(min(5,i))]
        self.moves.setText(("   ".join(reversed(tail)) + f"     {i} / {len(game.moves)}") if reviewing else
                           "   ".join(reversed(tail)) or "Select a piece, then its destination")


class Panel(Window):
    def __init__(self, app):
        super().__init__()
        self.setWindowTitle("ChessMind AI")
        self.setMinimumSize(355,520)
        v = QVBoxLayout(self)
        v.setSpacing(10)
        v.setContentsMargins(14,13,14,12)
        mark = label()
        mark.setPixmap(icon('n',True).pixmap(34,34))
        self.brand = label("ChessMind AI","brand")
        row(v, mark, self.brand,None,button("Session",app.new))
        self.engine = label("Starting Stockfish…","green")
        self.profile = QComboBox()
        self.profile.addItems(["Fast","Balanced","Deep"])
        self.profile.setCurrentText(app.cfg["mode"])
        self.profile.currentTextChanged.connect(app.profile)
        row(v,self.engine,None,self.profile)
        self.status = label("","title",True)
        v.addWidget(self.status)
        area = scroll(v)
        self.session = label("", "quiet",True)
        area.addWidget(self.session)
        self.best = card(area)
        self.san, self.piece = label("","big"), label()
        self.squares = label("", "square")
        self.mini = Board(True)
        self.mini.setFixedSize(128,128)
        top = row(self.best,self.mini)
        detail = QVBoxLayout()
        detail.setSpacing(2)
        top.addLayout(detail,1)
        detail.addWidget(label("BEST MOVE","kicker"))
        row(detail,self.piece,self.san,None)
        detail.addWidget(self.squares)
        self.score = label("","score")
        detail.addWidget(self.score)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(5)
        self.best.addWidget(self.bar)
        self.instruction = label("", "",True)
        self.instruction.setStyleSheet("font-size:16px;font-weight:600;")
        self.best.addWidget(self.instruction)
        self.why = label("","quiet",True)
        self.best.addWidget(self.why)
        self.alts = card(area)
        self.lines_button = button("Lines",app.lines)
        row(self.alts,label("COMPARE MOVES","kicker"),None,self.lines_button)
        self.alt = [label("","",True) for _ in range(2)]
        for w in self.alt:
            self.alts.addWidget(w)
        last = card(area)
        self.last_title = label("LAST MOVE","kicker")
        self.last = label("","",True)
        last.addWidget(self.last_title)
        last.addWidget(self.last)
        self.grade = label("","quiet",True)
        last.addWidget(self.grade)
        self.bridge = card(area)
        self.side = QComboBox()
        self.side.addItems(["White","Black"])
        self.side.currentIndexChanged.connect(app.select_side)
        row(self.bridge,label("YOUR SIDE","kicker"),None,self.side)
        self.calibrate = button("Sync moves",app.calibrate,True)
        self.bridge.addWidget(self.calibrate)
        row(self.bridge,button("Classroom  ·  Two devices",lambda: app.open_chess("classroom")),
            button("Play Online",lambda: app.open_chess("online")))
        row(self.bridge,button("Desktop web app",lambda: app.open_chess("desktop")),
            button("Browser",lambda: app.open_chess("web")))
        self.local = button("Switch to local practice",app.local)
        area.addWidget(self.local)
        area.addStretch()
        self.info = label("","quiet",True)
        v.addWidget(self.info)
        self.pause = button("Pause",app.toggle)
        row(v,self.pause,button("Reanalyze",app.reanalyze),button("Settings",app.settings))
        self.effect = QGraphicsOpacityEffect(self.san)
        self.effect.setOpacity(1)
        self.san.setGraphicsEffect(self.effect)
        self.animation = QPropertyAnimation(self.effect,b"opacity",self)
        self.animation.setDuration(370)
        self.animation.setStartValue(.15)
        self.animation.setEndValue(1.)

    def state(self, text, color="gray"):
        dark = {"green":"#48e5ae","blue":"#72cfff","yellow":"#ffda72","orange":"#ffa963",
                "red":"#ff7886","purple":"#cf9bff","gray":"#acbec9"}
        light = {"green":"#007550","blue":"#006eaa","yellow":"#936600","orange":"#ad4d00",
                 "red":"#ba2040","purple":"#8030a8","gray":"#496475"}
        palette = light if self.palette().window().color().lightness() > 140 else dark
        self.status.setStyleSheet(f"color:{palette[color]};")
        self.status.setText("●  " + text)

    def reset(self, game, white, paused):
        b = game.board
        self.pause.setText("Resume" if paused else "Pause")
        self.session.setText(f"{MODES[game.mode]}   /   {side(game.pov)} perspective   /   Move {b.fullmove_number}")
        self.mini.display(b,white)
        self.san.setText("—")
        self.squares.setText("From → To")
        self.score.clear()
        self.piece.clear()
        self.bar.hide()
        self.instruction.clear()
        self.why.clear()
        self.alts.parentWidget().hide()
        self.lines_button.setVisible(game.mode != BOT)
        self.info.clear()
        self.grade.hide()
        self.last_title.setText("LAST MOVE")
        self.brand.setText("Stockfish bridge" if game.mode==BOT else "ChessMind AI")
        self.bridge.parentWidget().setVisible(game.mode==BOT and paused)
        self.local.setVisible(game.mode == BOT and paused)
        self.calibrate.setText("Sync moves")
        if b.move_stack:
            temp = b.copy()
            m = temp.pop()
            self.last.setText(describe(temp,m,True))
            if temp.turn != game.pov:
                self.last_title.setText("OPPONENT’S LAST MOVE")
        else:
            self.last.setText("No moves yet.")
        if game.grades:
            self.show_grade(game.grades[-1])

    def show_grade(self, g):
        self.grade.show()
        self.grade.setText(f"ChessMind estimate  ·  {g['quality']}\nPlayed {g['played']}   /   Best {g['best']}   /   "
                           f"{evaluation(g['before'])} → {evaluation(g['after'])}\n{g['tip']}")

    def present(self, game, white, lines, duration, animate):
        b, best = game.board, lines[0]
        m = best.pv[0]
        self.mini.display(b,white,arrow=m)
        self.piece.setPixmap(icon(b.piece_at(m.from_square).symbol()).pixmap(32,32))
        self.piece.setStyleSheet("background:#a1c7bc;border-radius:7px;")
        self.san.setText(b.san(m))
        self.squares.setText(f"{chess.square_name(m.from_square).upper()} → {chess.square_name(m.to_square).upper()}")
        sign = 1 if game.pov == b.turn else -1
        cp = best.cp*sign
        mate = best.mate*sign if best.mate is not None else None
        self.score.setText(evaluation(cp,mate))
        self.bar.setValue(int(50 + 50*cp/(abs(cp)+230)))
        self.bar.show()
        sentence = describe(b,m)
        self.instruction.setText(sentence)
        tag,why = insight(b,best.pv)
        self.why.setText(why)
        self.info.setText(f"Depth {best.depth}   ·   {duration:.2f} s   ·   {position(cp)}")
        self.alts.parentWidget().show()
        self.alt[0].setText("Normal   ·   Comparing moves…")
        self.alt[1].setText("Blunder   ·   Checking possible mistakes…")
        if mate:
            self.state(evaluation(cp,mate) + ("  ·  In check" if b.is_check() else ""), "purple")
        elif b.is_check():
            self.state(f"{side(b.turn)} in check", "red")
        elif tag in ("Fork","Pin","Loose piece"):
            self.state(tag + " available", "orange")
        else:
            self.state(("Your turn" if game.mode in (BOT,VERSUS) else side(b.turn)+" to move") + "   ·   Best move ready", "green")
        if animate:
            self.animation.start()
        return sentence

    def compare(self,game,normal,bad):
        b = game.board
        sign = 1 if game.pov==b.turn else -1
        for w,line,title in zip(self.alt,(normal,bad),("Normal","Avoid · Blunder")):
            if line is None:
                w.setText("Normal   ·   No close alternative found" if w is self.alt[0]
                          else "Blunder   ·   None confirmed in this search")
                continue
            m = line.pv[0]
            score = evaluation(line.cp*sign,None if line.mate is None else line.mate*sign)
            sentence = describe(b,m) if line is normal else "Avoid: " + describe(b,m)
            if line is bad and len(line.pv)>1:
                reply = b.copy()
                reply.push(m)
                sentence += " Opponent reply: " + describe(reply,line.pv[1],past=True)
            w.setText(f"{title}    ·    {b.san(m)}    ·    {score}\n{sentence}")
