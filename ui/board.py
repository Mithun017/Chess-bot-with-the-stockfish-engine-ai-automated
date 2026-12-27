"""Board rendering and input in logical Qt pixels."""
import math
from functools import lru_cache

import chess
from PyQt6.QtCore import Qt, QRectF, QPointF, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QPolygonF, QFont, QPixmap, QIcon
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QWidget, QInputDialog

# Original silhouettes in a common 48-unit coordinate system.
SHAPES = {
'p': 'M12 38 Q12 29 19 26 Q14 24 16 18 Q17 15 20 14 A6 6 0 1 1 28 14 Q32 16 32 21 Q32 24 29 26 Q36 29 36 38Z',
'n': 'M10 38 Q11 32 21 25 L23 20 L13 26 Q9 30 6 23 L13 13 L18 11 L17 5 L23 8 L27 4 L29 9 Q41 13 38 38 Z',
'b': 'M11 38 Q18 32 17 29 Q5 21 22 10 A3.5 3.5 0 1 1 26 10 Q43 21 31 29 Q30 32 37 38Z',
'r': 'M11 38 L15 32 L15 20 L10 16 V7 H17 V12 H21 V7 H27 V12 H31 V7 H38 V16 L33 20 V32 L37 38Z',
'q': 'M11 38 L14 32 L6 13 L17 23 L15 9 L22 21 L24 6 L27 21 L34 9 L31 23 L42 13 L34 32 L37 38Z',
'k': 'M12 38 L14 31 C-1 16 12 11 21 19 L19 13 L24 9 L29 13 L27 19 C36 11 49 16 34 31 L36 38Z'
}
DETAILS = {'r':'M15 20 H33 M15 31 H33', 'b':'M17 29 H31 M29 14 L22 22',
           'n':'M16 16 l1 -0.5 M25 10 Q36 18 34 30', 'k':'M14 31 Q24 27 34 31 M21 19 L24 26 L27 19',
           'q':'M14 32 Q24 28 34 32', 'p':''}


@lru_cache(None)
def art(symbol):
    shape = symbol.lower()
    ink = '#15212a'
    fill, line = ('#fcfaf1', ink) if symbol.isupper() else (ink, '#adc6c6')
    extra = ''
    if shape == 'q':
        extra = ''.join(f'<circle cx="{x}" cy="{y}" r="2.2"/>' for x,y in [(6,13),(15,9),(24,6),(34,9),(42,13)])
    if shape == 'k':
        extra = f'<path d="M24 3 V10 M20 6 H28" stroke="{ink}" stroke-width="3"/>'
    return QSvgRenderer(f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">
    <g fill="{fill}" stroke="{ink}" stroke-linejoin="round" stroke-linecap="round" stroke-width="1.9">
    <path d="{SHAPES[shape]}"/>{extra}
    <path fill="none" d="{DETAILS[shape]}" stroke="{line}" stroke-width="1.6"/>
    <path d="M11 37 H37 L40 42 H8Z"/>
    <path d="M13 37 H35" stroke="{line}" stroke-width="1.3"/>
    </g></svg>""".encode())


def icon(symbol='N', logo=False, size=64):
    pm = QPixmap(size,size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    rect = QRectF(0,0,size,size)
    if logo:
        p.setBrush(QColor("#43deb1"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(rect, size*.24,size*.24)
        rect = rect.adjusted(size*.06,size*.06,-size*.06,-size*.06)
    art(symbol).render(p,rect)
    p.end()
    return QIcon(pm)


def square_at(row, col, white):
    return chess.square(col,7-row) if white else chess.square(7-col,row)


class Board(QWidget):
    moved = pyqtSignal(object)
    edited = pyqtSignal(int)

    def __init__(self, mini=False, editor=False):
        super().__init__()
        self.mini, self.editor = mini, editor
        self.board, self.white = chess.Board(), True
        self.selected = self.arrow = None
        self.interactive = False
        self.setMinimumSize(*( (100,100) if mini else (280,280) ))

    def display(self, board, white, enabled=False, arrow=None):
        self.board, self.white = board.copy(), white
        self.selected, self.interactive, self.arrow = None, enabled, arrow
        self.setCursor(Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ArrowCursor)
        self.update()

    def layout_info(self):
        d = min(self.width(),self.height())
        return (self.width()-d)/2, (self.height()-d)/2, d/8

    def mousePressEvent(self, event):
        if not self.interactive:
            return
        x,y,s = self.layout_info()
        r,c = int((event.position().y()-y)//s), int((event.position().x()-x)//s)
        if not (0 <= r < 8 and 0 <= c < 8):
            return
        sq = square_at(r,c,self.white)
        if self.editor:
            self.edited.emit(sq)
            return
        moves = [m for m in self.board.legal_moves if m.from_square == self.selected and m.to_square == sq]
        if moves:
            if len(moves) > 1:
                names = [chess.piece_name(m.promotion).title() for m in moves]
                choice, ok = QInputDialog.getItem(self, "Promotion", "Promote to", names, 0, False)
                if not ok:
                    return
                moves = [moves[names.index(choice)]]
            self.selected = None
            self.moved.emit(moves[0])
        else:
            self.selected = sq if self.board.color_at(sq) == self.board.turn and sq != self.selected else None
        self.update()

    def paintEvent(self, event):
        x,y,s = self.layout_info()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont("Segoe UI", weight=600)
        font.setPixelSize(max(8,int(s*.16)))
        p.setFont(font)
        centers = {}
        moves = {m.to_square for m in self.board.legal_moves if m.from_square == self.selected}
        prev = self.board.peek() if self.board.move_stack else None
        for r in range(8):
            for c in range(8):
                sq = square_at(r,c,self.white)
                tile = QRectF(x+c*s, y+r*s,s,s)
                centers[sq] = center = tile.center()
                dark = (r+c)%2
                color = '#60958b' if dark else '#dfede0'
                if prev and sq in (prev.from_square,prev.to_square):
                    color = '#99bd66' if dark else '#d4ed91'
                if sq == self.selected:
                    color = '#f4cf69'
                if self.board.is_check() and sq == self.board.king(self.board.turn):
                    color = '#f57978'
                p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                p.fillRect(tile,QColor(color))
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                if not self.mini:
                    p.setPen(QColor('#edf8e9' if dark else '#457a72'))
                    if not c:
                        p.drawText(tile.adjusted(3,1,0,0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, chess.square_name(sq)[1])
                    if r==7:
                        p.drawText(tile.adjusted(0,0,-3,-1), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom, chess.square_name(sq)[0])
                piece = self.board.piece_at(sq)
                if piece:
                    art(piece.symbol()).render(p,tile)
                if sq in moves:
                    p.setBrush(QColor(8,55,47,100) if not piece else Qt.BrushStyle.NoBrush)
                    p.setPen(QPen(QColor(8,55,47,130), s*.075) if piece else Qt.PenStyle.NoPen)
                    rad = s*(.44 if piece else .135)
                    p.drawEllipse(center,rad,rad)
        if self.arrow:
            a,b = centers[self.arrow.from_square],centers[self.arrow.to_square]
            angle = math.atan2(b.y()-a.y(),b.x()-a.x())
            p.translate(b)
            p.rotate(math.degrees(angle))
            color = QColor('#0c60e6')
            p.setPen(QPen(color,s*.19))
            p.drawLine(QPointF(-math.hypot(b.x()-a.x(),b.y()-a.y()),0),QPointF(-s*.35,0))
            p.setBrush(color)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawPolygon(QPolygonF([QPointF(s*.12,0),QPointF(-s*.5,s*.33),QPointF(-s*.5,-s*.33)]))
        p.end()
