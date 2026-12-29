import chess
from PyQt6.QtCore import Qt, QPropertyAnimation
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QProgressBar,
                              QGraphicsOpacityEffect, QApplication)

from core.coach import (describe, evaluation, side, insight, position,
                        win_probs, win_score, outlook_label, material_summary,
                        game_phase, king_status, position_tip)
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
        self.setObjectName("BridgePanel")
        self.setWindowTitle("ChessMind AI")
        self.setMinimumSize(355,400)
        v = QVBoxLayout(self)
        v.setSpacing(10)
        v.setContentsMargins(14,13,14,12)
        mark = label()
        mark.setPixmap(icon('n',True).pixmap(34,34))
        self.brand = label("ChessMind AI","brand")
        self.refresh_btn = button("Refresh", app.force_refresh)
        self.refresh_btn.setFixedHeight(28)
        row(v, mark, self.brand, None, self.refresh_btn)
        self.engine = label("Starting Stockfish…","green")
        v.addWidget(self.engine)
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
        last = card(area)
        self.last_title = label("LAST MOVE","kicker")
        self.last = label("","",True)
        last.addWidget(self.last_title)
        last.addWidget(self.last)
        self.grade = label("","quiet",True)
        last.addWidget(self.grade)
        outlook = card(area)
        outlook.addWidget(label("GAME OUTLOOK","kicker"))
        self.win_pct = label("","score",True)
        outlook.addWidget(self.win_pct)
        self.win_split = label("","quiet",True)
        outlook.addWidget(self.win_split)
        self.outlook_material = label("","",True)
        outlook.addWidget(self.outlook_material)
        self.outlook_safety = label("","quiet",True)
        outlook.addWidget(self.outlook_safety)
        self.outlook_tip = label("","quiet",True)
        outlook.addWidget(self.outlook_tip)
        area.addStretch()
        self.info = label("","quiet",True)
        v.addWidget(self.info)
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
        self.session.setText(f"{MODES[game.mode]}   /   {side(game.pov)} perspective   /   Move {b.fullmove_number}")
        self.mini.display(b,white)
        self.san.setText("—")
        self.squares.setText("From → To")
        self.score.clear()
        self.piece.clear()
        self.bar.hide()
        self.instruction.clear()
        self.why.clear()
        self.info.clear()
        self.grade.hide()
        self.last_title.setText("LAST MOVE")
        self.brand.setText("Stockfish bridge" if game.mode==BOT else "ChessMind AI")
        if b.move_stack:
            temp = b.copy()
            m = temp.pop()
            self.last.setText(describe(temp,m,True))
            if temp.turn != game.pov:
                self.last_title.setText("OPPONENT’S LAST MOVE")
        else:
            self.last.setText("No moves yet.")
        self.outlook_material.setText(material_summary(b, game.pov))
        self.outlook_safety.setText(f"{game_phase(b)}   ·   {king_status(b, game.pov)}")
        if paused:
            self.win_pct.setText("Win odds: —")
            self.win_split.setText("Waiting for live board")
            self.outlook_tip.setText("Keep Chess.com visible to see live win odds and simple tips.")
        else:
            self.win_pct.setText("Win odds: Calculating…")
            self.win_split.setText("Checking Stockfish odds…")
            self.outlook_tip.setText("Reading board position and king safety…")
        if game.grades:
            self.show_grade(game.grades[-1])

    def update_outlook(self, board, pov, cp, mate=None, wdl=None, same_pov=True, tip=""):
        wp, dp, lp = win_probs(cp, mate, wdl, same_pov)
        odds = win_score(wp, dp)
        self.win_pct.setText(f"Win odds: {odds}%   ·   {outlook_label(odds, lp)}")
        self.win_split.setText(f"Exact: Win {wp}%   ·   Draw {dp}%   ·   Loss {lp}%")
        self.outlook_material.setText(material_summary(board, pov))
        self.outlook_safety.setText(f"{game_phase(board)}   ·   {king_status(board, pov)}")
        self.outlook_tip.setText(tip or position_tip(board, pov, cp, mate))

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
        self.update_outlook(b, game.pov, cp, mate, best.wdl, game.pov == b.turn)
        self.info.setText(f"Depth {best.depth}   ·   {duration:.2f} s   ·   {position(cp)}")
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
        pass
