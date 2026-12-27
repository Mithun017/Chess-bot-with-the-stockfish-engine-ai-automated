from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QLabel, QPushButton, QFrame, QVBoxLayout, QHBoxLayout,
                              QScrollArea, QWidget, QSizePolicy)


def theme(light):
    bg,card,field,fg,muted,edge,accent,cyan = (
        ("#edf3f4","#ffffff","#e2ecee","#132730","#496475","#cfdee5","#007959","#066c98")
        if light else
        ("#0e151b","#162129","#20313b","#f1f8fa","#a2b7c4","#2a3b45","#49e4b0","#73d6ff"))
    return f"""
    QWidget {{color:{fg}; background:{bg}; font: 14px "Segoe UI";}}
    QFrame#card {{background:{card};border:1px solid {edge};border-radius:15px;}}
    QLabel,QCheckBox {{background:transparent;border:none;}}
    QLabel#kicker {{font-size:11px;font-weight:700;letter-spacing:1px;color:{muted};}}
    QLabel#quiet {{color:{muted};font-size:13px;}}
    QLabel#brand {{font-weight:700;font-size:21px;}}
    QLabel#title {{font-weight:600;font-size:17px;}}
    QLabel#big {{font-size:32px;font-weight:700;color:{accent};}}
    QLabel#square {{font-size:22px;font-weight:600;}}
    QLabel#score {{font-size:18px;font-weight:650;color:{cyan};}}
    QLabel#green {{font-size:13px;color:{accent};font-weight:600;}}
    QPushButton, QComboBox,QLineEdit,QPlainTextEdit,QSpinBox,QTableWidget {{
        background:{field};border:1px solid {edge};border-radius:8px;padding:7px 10px;}}
    QPushButton {{font-weight:600;min-height:18px;}}
    QPushButton:hover, QPushButton:checked {{border-color:{accent};color:{accent};}}
    QPushButton#primary {{background:#45dfab;color:#08261e;border:none;padding:9px 14px;}}
    QPushButton#primary:hover {{background:#75efc6;}}
    QPushButton:disabled {{color:{muted};background:{bg};}}
    QToolTip {{color:{fg};background:{card};border:1px solid {edge};padding:5px;}}
    QComboBox QAbstractItemView, QTableWidget {{selection-background-color:#186351;selection-color:white;}}
    QScrollArea {{border:none;}}
    QScrollBar:vertical {{width:6px;background:{bg};}}
    QScrollBar::handle:vertical {{background:{edge};border-radius:3px;min-height:20px;}}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0px;}}
    QHeaderView::section {{background:{field};padding:5px;border:none;}}
    QProgressBar {{background:{edge};border:none;border-radius:3px;}}
    QProgressBar::chunk {{background:{accent};border-radius:3px;}}
    """


def label(text="", role="", wrap=False):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setObjectName(role)
    w.setWordWrap(wrap)
    if wrap:
        w.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
    return w


def button(text, fn, primary=False):
    w = QPushButton(text)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    w.clicked.connect(lambda checked=False: fn())
    if primary:
        w.setObjectName("primary")
    w.setAutoDefault(False)
    return w


def row(layout, *items):
    r = QHBoxLayout()
    r.setSpacing(8)
    for w in items:
        if w is None:
            r.addStretch()
        else:
            r.addWidget(w)
    layout.addLayout(r)
    return r


def card(layout):
    frame = QFrame()
    frame.setObjectName("card")
    stack = QVBoxLayout(frame)
    stack.setContentsMargins(14,12,14,12)
    stack.setSpacing(7)
    layout.addWidget(frame)
    return stack


def scroll(layout):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    body = QWidget()
    stack = QVBoxLayout(body)
    stack.setContentsMargins(0,0,0,0)
    stack.setSpacing(10)
    area.setWidget(body)
    layout.addWidget(area,1)
    return stack
