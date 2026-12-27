import json
from pathlib import Path

import chess
from PyQt6.QtCore import QSize
from PyQt6.QtWidgets import (QApplication, QDialog, QVBoxLayout, QComboBox, QCheckBox, QSlider,
    QPlainTextEdit, QFileDialog, QMessageBox, QLineEdit, QGridLayout, QTableWidget, QTableWidgetItem,
    QAbstractItemView, QButtonGroup, QSpinBox, QFormLayout, QWidget, QStackedWidget)
from PyQt6.QtCore import Qt
from core.game import MODES, VERSUS, SELF, EDIT, REVIEW, BOT, FEN, Game, parse_fen, read_pgn
from services.windows import ACTIONS
from ui.widgets import label, button, row
from ui.board import Board, icon


def export(parent, pgn):
    path, _ = QFileDialog.getSaveFileName(parent,"Export game","ChessMind.pgn","PGN (*.pgn)")
    if path:
        try:
            Path(path).write_text(pgn+"\n", encoding="utf-8")
        except OSError as e:
            QMessageBox.warning(parent,"Cannot export",str(e))


def combo(items):
    w = QComboBox()
    w.addItems(items)
    return w


def spin(a,b,n):
    w = QSpinBox()
    w.setRange(a,b)
    w.setValue(n)
    return w


class Editor(QWidget):
    def __init__(self, initial):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0,0,0,0)
        self.board = Board(editor=True)
        self.board.setFixedSize(360,360)
        self.board.display(initial,True,True)
        self.board.edited.connect(self.edit)
        self.group = QButtonGroup(self)
        self.symbols = "KQRBNPkqrbnp"
        tools = QVBoxLayout()
        grid = QGridLayout()
        for i,s in enumerate(self.symbols):
            w = button("",lambda: None)
            w.setIcon(icon(s))
            w.setIconSize(QSize(30,30))
            w.setCheckable(True)
            w.setToolTip(chess.piece_name(chess.Piece.from_symbol(s).piece_type))
            self.group.addButton(w,i)
            grid.addWidget(w,i%6,i//6)
        tools.addLayout(grid)
        erase = button("Erase",lambda: None)
        erase.setCheckable(True)
        self.group.addButton(erase,12)
        erase.setChecked(True)
        tools.addWidget(erase)
        tools.addWidget(button("Clear board",self.clear))
        row(v,self.board).addLayout(tools)
        self.turn = combo(["White moves","Black moves"])
        self.turn.setCurrentIndex(int(not initial.turn))
        self.rights = QLineEdit(initial.castling_xfen())
        self.ep = QLineEdit(chess.square_name(initial.ep_square) if initial.ep_square is not None else '-')
        self.half = spin(0,9999,initial.halfmove_clock)
        self.full = spin(1,99999,initial.fullmove_number)
        row(v,self.turn,label("Castling"),self.rights,label("En passant"),self.ep)
        row(v,label("Halfmove clock"),self.half,None,label("Move number"),self.full)
        v.addWidget(label("Editing resets special rights. Enter known values or use – for none.".replace("–","-"),"quiet"))

    def clear(self):
        self.board.display(chess.Board(None),True,True)
        self.reset()

    def reset(self):
        self.rights.setText("-")
        self.ep.setText("-")
        self.half.setValue(0)
        self.full.setValue(1)

    def edit(self,sq):
        i = self.group.checkedId()
        piece = chess.Piece.from_symbol(self.symbols[i]) if i < 12 else None
        self.board.board.set_piece_at(sq,piece)
        self.reset()
        self.board.update()

    def position(self):
        return parse_fen(" ".join([self.board.board.board_fen(), "wb"[self.turn.currentIndex()],
                                   self.rights.text(),self.ep.text(),self.half.text(),self.full.text()]))


class Session(QDialog):
    def __init__(self, parent, current):
        super().__init__(parent)
        self.setWindowTitle("New session")
        self.setMinimumWidth(555)
        v = QVBoxLayout(self)
        v.setSpacing(12)
        self.mode = combo(MODES)
        self.color = combo(["White","Black"])
        row(v,label("Training","brand"),None,self.mode,label("Side"),self.color)
        self.pages = QStackedWidget()
        v.addWidget(self.pages)
        self.editor = Editor(current)
        self.pgn = QPlainTextEdit()
        self.fen = QPlainTextEdit(current.fen(en_passant='fen'))
        self.pgn.setPlaceholderText("Paste a standard PGN game here or open a file.")
        self.fen.setPlaceholderText("Enter all six FEN fields.")
        for i in range(len(MODES)):
            page = QWidget()
            layout = QVBoxLayout(page)
            layout.setContentsMargins(0,0,0,0)
            if i == EDIT:
                layout.addWidget(self.editor)
            elif i == REVIEW:
                layout.addWidget(button("Open PGN file",self.load))
                layout.addWidget(self.pgn)
            elif i == FEN:
                layout.addWidget(self.fen)
            elif i == BOT:
                layout.addWidget(label("Experimental  /  Chrome or Edge", "title"))
                layout.addWidget(label("Select your color and leave it at the bottom. Start a standard game against a computer on Chess.com. The opening position must be visible before either side moves.\n\nBring the browser to the foreground, then use the calibration shortcut and confirm the opening. Only sessions with verifiable browser and board accessibility data can connect. Google Play Games is unsupported.","",True))
                layout.addWidget(button("Open Chess.com computer practice",self.open_site))
            else:
                layout.addWidget(label("Play against Stockfish. Choose your side above. Click a piece and then its destination." if i == VERSUS else
                                       "Play both sides on one computer. Advice follows the side to move. Results use the selected side.","",True))
            self.pages.addWidget(page)
        self.mode.currentIndexChanged.connect(self.switch)
        row(v,button("Cancel",self.reject),None,button("Start session",self.start,True))
        self.switch(0)

    def switch(self, index):
        self.pages.setCurrentIndex(index)
        for i in range(self.pages.count()):
            w = self.pages.widget(i)
            policy = w.sizePolicy()
            policy.setVerticalPolicy(policy.Policy.Preferred if i == index else policy.Policy.Ignored)
            w.setSizePolicy(policy)
        self.adjustSize()
        self.move(QApplication.primaryScreen().availableGeometry().center()-self.rect().center())

    def open_site(self):
        import webbrowser
        webbrowser.open("https://www.chess.com/play/computer")

    def load(self):
        path,_ = QFileDialog.getOpenFileName(self,"Open game","","PGN (*.pgn);;Text (*.txt)")
        if path:
            try:
                self.pgn.setPlainText(Path(path).read_text(encoding="utf-8-sig"))
            except (UnicodeError,OSError) as e:
                QMessageBox.warning(self,"Unable to open",str(e))

    def start(self):
        mode = self.mode.currentIndex()
        try:
            b = self.editor.position() if mode == EDIT else parse_fen(self.fen.toPlainText()) if mode == FEN else None
            review = read_pgn(self.pgn.toPlainText()) if mode == REVIEW else None
            self.game = Game(mode,not self.color.currentIndex(),b,review)
        except (ValueError,IndexError) as e:
            QMessageBox.warning(self,"Check your position",str(e))
            return
        self.accept()


class Settings(QDialog):
    def __init__(self,parent,cfg):
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        v = QVBoxLayout(self)
        v.setSpacing(12)
        v.addWidget(label("Assistant settings","brand"))
        self.options = {}
        for key,text in [("sound","Notification sound"),("voice","Windows voice instructions"),
                         ("animations","Animate new suggestions"),("top","Keep panel on top"),("light","Light theme")]:
            cb = QCheckBox(text)
            cb.setChecked(cfg[key])
            self.options[key] = cb
            v.addWidget(cb)
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(55,100)
        self.opacity.setValue(cfg["opacity"])
        self.depth = spin(1,60,cfg["depth"])
        row(v,label("Opacity"),self.opacity,label("Depth target"),self.depth)
        v.addWidget(label("GLOBAL SHORTCUTS","kicker"))
        self.keys = []
        grid = QGridLayout()
        for i,text in enumerate(ACTIONS):
            key = combo(["Off"]+[f"F{n}" for n in range(1,12)])
            key.setCurrentIndex(cfg['keys'][i])
            self.keys.append(key)
            grid.addWidget(label(text),i%3,(i//3)*2)
            grid.addWidget(key,i%3,(i//3)*2+1)
        v.addLayout(grid)
        row(v,button("Cancel",self.reject),None,button("Apply",self.apply,True))

    def apply(self):
        keys = [w.currentIndex() for w in self.keys]
        used = [k for k in keys if k]
        if len(used) != len(set(used)):
            QMessageBox.warning(self,"Shortcut conflict","Each enabled function key must be unique.")
            return
        self.changes = dict(keys=keys,opacity=self.opacity.value(),depth=self.depth.value(),
                            **{k:w.isChecked() for k,w in self.options.items()})
        self.accept()


class Dashboard(QDialog):
    def __init__(self,parent,history):
        super().__init__(parent)
        self.setWindowTitle("Training history")
        self.resize(735,500)
        self.rows = history.rows()
        n,r,c,avg,missed = history.stats()
        v = QVBoxLayout(self)
        v.addWidget(label("Training history","brand"))
        v.addWidget(label(f"{n} games     {r['Win']} wins     {r['Loss']} losses     {r['Draw']} draws","title"))
        v.addWidget(label(f"{c['Mistake']} mistakes    /    {c['Blunder']} blunders    /    Mean loss {avg:.1f} centipawns"))
        v.addWidget(label("Missed themes   ·   " + ("    ".join(f"{k} × {count}" for k,count in missed) or "None recorded"),"quiet"))
        self.table = QTableWidget(n,5)
        self.table.setHorizontalHeaderLabels(["Date","Mode","Side","Result","Graded moves"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for index,data in enumerate(self.rows):
            for j,value in enumerate([*data[:4],len(json.loads(data[4]))]):
                self.table.setItem(index,j,QTableWidgetItem(str(value)))
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)
        v.addWidget(self.table)
        if n:
            self.table.selectRow(0)
            row(v,button("Export PGN",lambda: export(self,self.rows[self.table.currentRow()][5])),None,
                button("Review game",self.accept,True))
        else:
            v.addWidget(label("Completed practice games will appear here.","quiet"))
