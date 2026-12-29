import chess
import cv2
import numpy as np
import pytest
from PyQt6.QtGui import QImage

from core.external import verified, page_type, notation, replay, explorer_moves, position
from core.vision import Recognizer, FrameTracker, transition, transition_any, detect_orientation, Uncertain
from ui.board import Board, square_at


@pytest.mark.parametrize("exe,url,title,labels", [
    ("chrome.exe","https://www.chess.com/play/online","Play Computer - Chess.com",["Resign","bot"]),
    ("other.exe","https://www.chess.com/play/computer","Play Computer - Chess.com",["Resign","bot"]),
    ("msedge.exe","https://www.chess.com.evil/play/computer","Play Computer - Chess.com",["Resign","bot"]),
    ("msedge.exe","https://www.chess.com/play/computer","Play Computer - Chess.com",["bot"]),
    ("msedge.exe","https://www.chess.com/play/computer","Play Computer - Chess.com",["Resign","bot","Rated"]),
    ("msedge.exe","https://www.chess.com/play/computer","Play Computer - Chess.com",["Resign","bot","Tournament"]),
    ("chrome.exe","https://www.chess.com/play/computer","Play Computer - Chess.com",["Resign","bot","Game over"]),
    ("chrome.exe","https://www.chess.com/play/computer","Live Chess - Chess.com",["Resign","bot"])
])
def test_unsupported(exe,url,title,labels):
    assert not verified(exe,url,title,labels)


def test_supported_metadata():
    assert verified("chrome.exe","https://www.chess.com/play/computer","Play Computer - Chess.com",["Resign","bot"])
    assert page_type("chrome.exe","https://www.chess.com/classroom/room1","Classroom - Chess.com")=="classroom"
    assert page_type("chrome.exe","https://www.chess.com/play/online","Play Chess - Chess.com")=="online"
    assert page_type("msedge.exe","https://www.chess.com/play","Play Chess Online for FREE - 2 Player Chess - Chess.com")=="online"
    assert page_type("msedge.exe","https://www.chess.com/game/live/123456789","Play Chess Online for FREE - 2 Player Chess - Chess.com")=="online"
    assert page_type("msedge.exe","https://www.chess.com/game/123456789","Play Chess Online for FREE - 2 Player Chess - Chess.com")=="online"
    assert notation(["1.","d4","Nf6","2.","Nf3","d5"])==["d4","Nf6","Nf3","d5"]
    assert notation(["1.","e4","b6","2.","♘c3","♗","b7","3.","\ue001Nf3","e6","Share"])==["e4","b6","Nc3","Bb7","Nf3","e6"]
    assert notation(["1.","e4","e5","0.4s","2.","\ue002f3","0.2s","\ue002c6","0.8s","3.","\ue003c4","Richieclimber (614) vs. mmn017 (610)"])==["e4","e5","f3","c6","c4"]
    assert notation(["1.","e4","e5","2. ♘f3","Knight","c6","3.","♗ c4"])==["e4","e5","Nf3","Nc6","Bc4"]
    assert notation(["1.","c4","e5","2.","White Knight c3","Knight f6"])==["c4","e5","Nc3","Nf6"]
    assert replay(["d4","Nf6","Nf3","d5"]).fullmove_number==3
    assert replay(["e4","d5","exd5","xd5"]).peek().uci()=="d8d5"


def test_replay_disambiguates_figurines_with_board_frame(qt):
    board = chess.Board()
    for san in ["e4","d5","exd5","Qxd5","Nf3","e5","h3","Bc5","Nc3","Qe6","Bb5+"]:
        board.push_san(san)
    prev = board.copy()
    board.push_san("Bd7")
    shot = render(Board(mini=True), board, True, 480)
    rebuilt = replay(["e4","d5","exd5","xd5","f3","e5","h3","c5","c3","e6","b5+","d7"],
                     frame_fn=lambda: shot, white=True, prev=prev)
    assert rebuilt.fen() == board.fen()
    assert explorer_moves("https://www.chess.com/analysis/explorer?moveList=d4+Nf6&ply=2")==["d4","Nf6"]
    bot_rows = [
        ("Play Bots","","",50020,False,""),
        ("1.","","",50020,False,""),("d4","","",50020,False,""),("Nf6","","",50020,False,""),
        ("Resign","","",50000,False,""),
    ]
    assert len(position("chrome.exe","https://www.chess.com/play/computer","Play Computer - Chess.com",bot_rows,"bot").move_stack)==2
    bot_explorer_rows = [
        ("Play Bots","","",50020,False,""),
        ("Explorer","","",50005,False,"https://www.chess.com/analysis/explorer?moveList=e4+b6+Nc3+Bb7+Nf3+e6&ply=6"),
        ("1.","","",50020,False,""),("e4","","",50020,False,""),("b6","","",50020,False,""),("...","","",50020,False,""),
        ("Resign","","",50000,False,""),
    ]
    assert len(position("msedge.exe","https://www.chess.com/play/computer","Play Computer - Chess.com",bot_explorer_rows,"bot").move_stack)==6
    stale_explorer_rows = [
        ("Play Bots","","",50020,False,""),
        ("Explorer","","",50005,False,"https://www.chess.com/analysis/explorer?moveList=e4+b6&ply=2"),
        ("1.","","",50020,False,""),("e4","","",50020,False,""),("b6","","",50020,False,""),
        ("2.","","",50020,False,""),("♘c3","","",50020,False,""),("♗b7","","",50020,False,""),
        ("Resign","","",50000,False,""),
    ]
    assert len(position("msedge.exe","https://www.chess.com/play/computer","Play Computer - Chess.com",stale_explorer_rows,"bot").move_stack)==4
    cls_rows = [
        ("Analysis","","",50000,False,""),("Participants","","",50000,False,""),
        ("1.","","",50020,False,""),("e4","","",50020,False,""),("e5","","",50020,False,""),
    ]
    assert len(position("msedge.exe","https://www.chess.com/classroom/abc","Chess Classroom - Chess.com",cls_rows,"classroom").move_stack)==2
    online_start_rows = [
        ("New Game","","",50020,False,""),
        ("Abort","","",50000,False,""),
    ]
    assert len(position("chrome.exe","https://www.chess.com/play/online","Play Chess - Chess.com",online_start_rows,"online").move_stack)==0
    online_ply1_rows = [
        ("1.","","",50020,False,""),("e4","","",50020,False,""),
        ("Abort","","",50000,False,""),
    ]
    assert len(position("chrome.exe","https://www.chess.com/play/online","Play Chess - Chess.com",online_ply1_rows,"online").move_stack)==1
    online_rows = [
        ("Rated","","",50020,False,""),
        ("1.","","",50020,False,""),("e4","","",50020,False,""),("c5","","",50020,False,""),
        ("Resign","","",50000,False,""),
    ]
    assert len(position("msedge.exe","https://www.chess.com/play/online","Live Chess - Chess.com",online_rows,"online").move_stack)==2
    with pytest.raises(ValueError):
        position("chrome.exe","https://www.chess.com/play/online","Play Chess - Chess.com",[("Play","","",50000,False,"")],"online")


def render(widget,board,white,n):
    widget.resize(n,n)
    widget.display(board,white)
    image = widget.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    p = image.constBits()
    p.setsize(image.sizeInBytes())
    return cv2.cvtColor(np.frombuffer(p,np.uint8).reshape(image.height(),image.width(),4),cv2.COLOR_RGBA2BGR)


@pytest.mark.parametrize("white",[True,False])
def test_controlled_capture(qt,white):
    assert square_at(0,0,white)==(chess.A8 if white else chess.H1)
    b = chess.Board()
    widget = Board(mini=True)
    shot = render(widget,b,white,640)
    detected_w, _ = detect_orientation(shot)
    assert detected_w is white
    # Textured background that defeats strict template area check still detects orientation.
    noisy = shot.copy()
    noisy[::4, ::4] = 220
    detected_noisy, _ = detect_orientation(noisy, b)
    assert detected_noisy is white
    rec = Recognizer(shot,white)
    with pytest.raises(Uncertain):
        Recognizer(shot,not white)
    for uci,scale in zip(["e2e4","d7d5","e4d5","g8f6"],[1.25,1.5,1,.75]):
        moved = b.copy()
        moved.push_uci(uci)
        frame = render(widget,moved,white,int(640*scale))
        pieces = rec.read(frame)
        assert transition(b,pieces).uci()==uci
        b = moved
    two_ply = b.copy()
    two_ply.push_uci("b1c3")
    two_ply.push_uci("b8c6")
    two_frame = render(widget, two_ply, white, 640)
    assert [m.uci() for m in transition_any(b, rec.read(two_frame))] == ["b1c3", "b8c6"]
    # FrameTracker tracks moves (including knight jumps) even on noisy/textured boards.
    def add_noise(img):
        out = img.copy()
        out[::4, ::4] = 220
        return out
    tb = chess.Board()
    for san in ["e4", "c5"]:
        tb.push_san(san)
    tracker = FrameTracker(add_noise(render(widget, tb, white, 640)), white, tb)
    tb.push_san("Nf3")
    f_nf3 = add_noise(render(widget, tb, white, 640))
    assert tracker.step(f_nf3) is None  # first frame stages candidate
    assert [m.uci() for m in tracker.step(f_nf3)] == ["g1f3"]  # second frame confirms
    with pytest.raises(Uncertain):
        Recognizer(np.zeros_like(shot),white)
    with pytest.raises(Uncertain):
        rec.read(shot[:200])
