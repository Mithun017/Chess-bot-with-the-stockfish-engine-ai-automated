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
    assert verified("msedge.exe","https://www.chess.com/play/computer/Komodo25","Play Chess Online Against the Computer - Chess.com",["Resign","Play Bots"])
    assert page_type("msedge.exe","https://www.chess.com/play/computer/Komodo25","Play Chess Online Against the Computer - Chess.com")=="bot"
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
    # Exact Chess.com UIA pattern from live logs: lowercase white figurines, uppercase black figurines, timestamps.
    assert notation(["1.","e4","c5","2.8s","4.1s","2.","n","c3","2.8s","N","c6","3.","b","c4"])==["e4","c5","Nc3","Nc6","Bc4"]
    assert notation(["1.","e4","e5","2.","nc3","nf6","3.","bc4","bc5","4.","o-o","o-o"])==["e4","e5","Nc3","Nf6","Bc4","Bc5","O-O","O-O"]
    assert notation(["1.","a4","b5","2.","axb5","a6","3.","bxa6","Bb7","4.","a7","Qc8","5.","axb8=","q","+"])==["a4","b5","axb5","a6","bxa6","Bb7","a7","Qc8","axb8=Q+"]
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
    # Out-of-book Explorer link with mismatched ply must not block parsing the live move list.
    bad_ply_explorer_rows = [
        ("Play Bots","","",50020,False,""),
        ("Explorer","","",50005,False,"https://www.chess.com/analysis/explorer?moveList=e4+d5&ply=99"),
        ("1.","","",50020,False,""),("e4","","",50020,False,""),("d5","","",50020,False,""),
        ("2.","","",50020,False,""),("exd5","","",50020,False,""),("Q","","",50020,False,""),("xd5","","",50020,False,""),
        ("3.","","",50020,False,""),("n","","",50020,False,""),("f3","","",50020,False,""),("e5","","",50020,False,""),
        ("Resign","","",50000,False,""),
    ]
    assert len(position("msedge.exe","https://www.chess.com/play/computer","Play Computer - Chess.com",bad_ply_explorer_rows,"bot").move_stack)==6
    # Stripped-figurine backtracking across 13-move Play Bots game (6... Bd7 vs Qd7/Nd7) even without frame.
    stripped_13 = [
        "e4","d5","exd5","xd5","f3","e5","h3","c5","c3","e6","b5+","d7",
        "O-O","xb5","xb5","a6","d4","c6","g5","e7","dxc5","cxb5","b4","d8","g4","xd1",
    ]
    solved_13 = replay(stripped_13)
    assert len(solved_13.move_stack) == 26 and solved_13.peek().uci() == "d8d1"
    # Combined lowercase Bishop check 'bb5+' normalizes cleanly to 'Bb5+'.
    assert notation(["1.","e4","d5","2.","exd5","xd5","3.","nf3","e5","4.","h3","bc5","5.","nc3","qe6","6.","bb5+","bd7"])[-2:] == ["Bb5+","Bd7"]
    # Disambiguated piece moves after standalone lowercase piece icons must NOT become Bishop moves ('n' + 'bd2' -> 'Nbd2').
    assert notation(["1.","d4","N","f6","2.","c4","e6","3.","n","f3","B","b4+","4.","n","bd2","b6"]) == ["d4","Nf6","c4","e6","Nf3","Bb4+","Nbd2","b6"]
    assert notation(["1.","e4","e5","2.","n","f3","N","c6","3.","n","c3","N","f6","4.","n","d5","N","xd5","5.","exd5","N","b4","6.","n","xe5","Q","e7","7.","q","e2","N","bc2+"])[-1] == "Nbc2+"
    # Annotation badge like '(i)' or 'En passant' between White and Black moves must not stop notation.
    assert notation(["1.","a4","b5","2.","axb5","c5","3.","bxc6","(i)","Q","xc6"]) == ["a4","b5","axb5","c5","bxc6","Qxc6"]
    assert notation(["1.","a4","b5","2.","axb5","c5","3.","bxc6","En passant","Q","xc6"]) == ["a4","b5","axb5","c5","bxc6","Qxc6"]
    assert notation(["1.","e4","d5","2.","cxb6","Special note badge","Q","xd6"]) == ["e4","d5","cxb6","Qxd6"]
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
    # Highlight-invariant FrameTracker across 6 consecutive moves on a noisy/highlighted board.
    def add_noise_and_highlight(img, move=None):
        out = img.copy()
        out[::4, ::4] = 220
        if move is not None:
            h, w = out.shape[:2]
            tw, th = w / 8.0, h / 8.0
            for sq in (move.from_square, move.to_square):
                file, rank = chess.square_file(sq), chess.square_rank(sq)
                c = file if white else 7 - file
                r = 7 - rank if white else rank
                x1, x2 = int(c * tw), int((c + 1) * tw)
                y1, y2 = int(r * th), int((r + 1) * th)
                overlay = out[y1:y2, x1:x2].astype(np.float32)
                out[y1:y2, x1:x2] = np.clip(overlay * 0.65 + np.array([40, 210, 220], dtype=np.float32) * 0.35, 0, 255).astype(np.uint8)
        return out
    tb = chess.Board()
    tracker = FrameTracker(add_noise_and_highlight(render(widget, tb, white, 640)), white, tb)
    for san in ["e4", "c5", "Nc3", "Nc6", "Bc4", "e6"]:
        mv = tb.parse_san(san)
        tb.push(mv)
        f_move = add_noise_and_highlight(render(widget, tb, white, 640), mv)
        assert tracker.step(f_move) is None
        confirmed = tracker.step(f_move)
        assert [m.uci() for m in confirmed] == [mv.uci()]
    # Mid-game 24-move PGN via Chess.com UIA rows + mid-game orientation detection.
    mid = chess.Board()
    mid_rows = []
    sample_sans = [
        "e4", "e5", "Nf3", "Nc6", "Nc3", "Nf6", "Bb5", "a6", "Ba4", "b5",
        "Bb3", "Bc5", "O-O", "d6", "d3", "Bg4", "h3", "Bh5", "g4", "Bg6",
        "Nh4", "Qd7", "Nf5", "Bxf5", "gxf5", "O-O-O", "Qf3", "Nd4", "Qg3", "Nxb3",
        "axb3", "Nh5", "Qg4", "Nf4", "Bxf4", "exf4", "Qxf4", "g5", "Qg4", "h5",
        "Qf3", "g4", "hxg4", "hxg4", "Qf4", "Qe7", "Kg2", "Qh4",
    ]
    for idx, san in enumerate(sample_sans):
        if idx % 2 == 0:
            mid_rows.append((f"{idx // 2 + 1}.", "", "", 50020, idx < 10, ""))
        if san[0] in "KQRBN":
            piece_char = san[0].lower() if idx % 2 == 0 else san[0]
            mid_rows.append((piece_char, "", "", 50020, idx < 10, ""))
            mid_rows.append((san[1:], "", "", 50020, idx < 10, ""))
        else:
            mid_rows.append((san, "", "", 50020, idx < 10, ""))
        mid_rows.append(("1.4s", "", "", 50020, idx < 10, ""))
        mid.push_san(san)
    mid_rows.append(("Resign", "", "", 50000, False, ""))
    rebuilt_mid = position("msedge.exe", "https://www.chess.com/game/live/999999", "Play Chess Online - Chess.com", mid_rows, "online")
    assert rebuilt_mid.fen() == mid.fen()
    mid_shot = add_noise_and_highlight(render(widget, mid, white, 640))
    det_mid, _ = detect_orientation(mid_shot, mid)
    assert det_mid is white
    # Asymmetric endgame (move 29) orientation detection with highlights.
    for san in ["Rh1", "Qg5", "Qxg5", "Rxh1", "Rxh1", "Rg8", "Rh7", "Kd7", "Rxf7+", "Kc6"]:
        mid.push_san(san)
    end_shot = add_noise_and_highlight(render(widget, mid, white, 640), mid.peek())
    det_end, _ = detect_orientation(end_shot, mid)
    assert det_end is white
    with pytest.raises(Uncertain):
        Recognizer(np.zeros_like(shot),white)
    with pytest.raises(Uncertain):
        rec.read(shot[:200])


def test_ocr_helpers(qt):
    import cv2, numpy as np
    from pathlib import Path
    from core.ocr import OCRResult, board_from_ocr, step_by_ocr, read_board
    start = chess.Board()
    ocr = OCRResult(start.board_fen(), False, "w", 0.95, 0.9, (0.0, 0.0, 400.0, 400.0))
    rebuilt = board_from_ocr(ocr, fallback_white=True)
    assert rebuilt is not None and rebuilt.board_fen() == start.board_fen()
    after_e4 = start.copy()
    after_e4.push_san("e4")
    stepped = step_by_ocr(start, after_e4.board_fen())
    assert stepped is not None and [m.uci() for m in stepped] == ["e2e4"]
    model_file = Path(__file__).resolve().parents[1] / "models" / "yolo26m-finetuned.onnx"
    if model_file.exists():
        widget = Board(mini=True)
        shot = render(widget, after_e4, True, 512)
        padded = cv2.copyMakeBorder(shot, 64, 64, 64, 64, cv2.BORDER_CONSTANT, value=(24, 32, 40))
        res = read_board(padded)
        if res is not None:
            assert res.board_fen == after_e4.board_fen()


def test_ocr_lme_turn_opposite_of_moving_piece(monkeypatch):
    import numpy as np
    from core import ocr
    img = np.zeros((400, 400, 3), dtype=np.uint8)
    common = [
        {"class_id": 0, "conf": 0.99, "xyxy": (0.0, 0.0, 400.0, 400.0)},
        {"class_id": 11, "conf": 0.95, "xyxy": (200.0, 350.0, 250.0, 400.0)}, # white_king e1
        {"class_id": 5, "conf": 0.95, "xyxy": (200.0, 0.0, 250.0, 50.0)},    # black_king e8
        {"class_id": 15, "conf": 0.90, "xyxy": (200.0, 200.0, 250.0, 250.0)}, # lme e4
    ]
    # Black pawn (class 1) landed on lme e4 -> White's turn ('w')
    monkeypatch.setattr(ocr, "_infer_boxes", lambda *a, **k: common + [
        {"class_id": 1, "conf": 0.92, "xyxy": (205.0, 205.0, 245.0, 245.0)},
    ])
    assert ocr.read_board(img).turn == "w"
    # White bishop (class 9) landed on lme e4 -> Black's turn ('b')
    monkeypatch.setattr(ocr, "_infer_boxes", lambda *a, **k: common + [
        {"class_id": 9, "conf": 0.92, "xyxy": (205.0, 205.0, 245.0, 245.0)},
    ])
    assert ocr.read_board(img).turn == "b"


def test_replay_keeps_pawn_b5_over_bishop_bb5_with_future_rook(qt):
    # Reproduces 36. Bf2 b5 followed by 39. Rb6 where b6 later holds a high-contrast White Rook.
    tokens = [
        "Nf3", "Nf6", "d4", "g6", "c4", "Bg7", "Nc3", "O-O", "e4", "d6",
        "Be2", "c5", "d5", "e6", "Be3", "exd5", "cxd5", "Ng4", "Bf4", "f5",
        "exf5", "Rxf5", "Qd2", "Na6", "O-O", "Qf8", "Bg3", "Bxc3", "bxc3", "Nf6",
        "Bd3", "Rxd5", "Bc4", "Nc7", "Bxd5+", "Ncxd5", "Rfe1", "Bf5", "h3", "c4",
        "Qd4", "Rc8", "Nd2", "b6", "Nxc4", "Rc6", "Nxd6", "Rxd6", "c4", "Rd8",
        "cxd5", "Rxd5", "Qa4", "Ra5", "Qc4+", "Qf7", "Qxf7+", "Kxf7", "Rac1", "Nd5",
        "Re5", "Bd7", "f4", "Nb4", "Rc7", "Rxe5", "fxe5", "Ke6", "Rxa7", "h5",
        "Bf2", "b5", "a3", "Nc6", "Ra6", "Kxe5", "Rb6", "Ne7", "Bc5", "Nd5",
    ]
    solved = replay(tokens)
    assert solved.board_fen() == "8/3b4/1R4p1/1pBnk2p/8/P6P/6P1/6K1"
    assert solved.piece_at(chess.B5) == chess.Piece(chess.PAWN, chess.BLACK)
    assert solved.piece_at(chess.D7) == chess.Piece(chess.BISHOP, chess.BLACK)
    shot = render(Board(mini=True), solved, True, 480)
    solved_with_frame = replay(tokens, frame_fn=lambda: shot, white=True)
    assert solved_with_frame.board_fen() == solved.board_fen()


def test_live_opponent_sync_does_not_get_clobbered_by_stale_ocr(qt, monkeypatch):
    from core import access, external, ocr

    # Reproduce exact game from live screenshot: 1. c4 e5 2. Nc3 Nf6 3. g3 c6 4. Bg2 d5 5. Nf3 d4 6. Na4 e4 7. Ng5 b5
    b = chess.Board()
    sans = ["c4", "e5", "Nc3", "Nf6", "g3", "c6", "Bg2", "d5", "Nf3", "d4", "Na4", "e4", "Ng5"]
    for s in sans:
        b.push_san(s)

    def make_rows(move_list):
        rows = [("Play Bots", "", "", 50020, False, "")]
        for i, m in enumerate(move_list):
            if i % 2 == 0:
                rows.append((f"{i // 2 + 1}.", "", "", 50020, False, ""))
            if m[0] in "KQRBN":
                pc = m[0].lower() if i % 2 == 0 else m[0]
                rows.append((pc, "", "", 50020, False, ""))
                rows.append((m[1:], "", "", 50020, False, ""))
            else:
                rows.append((m, "", "", 50020, False, ""))
        rows.append(("Resign", "", "", 50000, False, ""))
        return rows

    widget = Board(mini=True)
    shot_13 = render(widget, b, True, 480)
    b14 = b.copy()
    b14.push_san("b5")
    shot_14 = render(widget, b14, True, 480)

    state = {"rows": make_rows(sans), "frame": shot_13, "ocr_fen": b.board_fen()}

    class _FakeDoc:
        CurrentIsOffscreen = False
        CurrentName = "Play Chess Online Against the Computer - Chess.com"
        def GetCurrentPropertyValue(self, _pid):
            return "https://www.chess.com/play/computer"

    monkeypatch.setattr(access, "browser_document", lambda _hwnd: (None, _FakeDoc(), "msedge.exe", "https://www.chess.com/play/computer", "Play Chess Online Against the Computer - Chess.com"))
    monkeypatch.setattr(access, "read_nodes", lambda _c, _d: (state["rows"], (0, 0, 480, 480)))
    monkeypatch.setattr(external, "_grab_board", lambda _rect: state["frame"])
    monkeypatch.setattr(external, "_grab_ocr_crop", lambda _hwnd, _rect: state["frame"])
    monkeypatch.setattr(external.win32gui, "GetWindowText", lambda _hwnd: "Play Chess Online Against the Computer - Chess.com")
    monkeypatch.setattr(access.win32gui, "GetWindowText", lambda _hwnd: "Play Chess Online Against the Computer - Chess.com")
    monkeypatch.setattr(access.win32gui, "GetWindowRect", lambda _hwnd: (0, 0, 800, 800))
    monkeypatch.setattr(ocr, "read_board", lambda _img: ocr.OCRResult(state["ocr_fen"], False, "w", 0.95, 0.9, (0.0, 0.0, 480.0, 480.0)))

    # Initial sync at 7. Ng5 (13 plies)
    board1, det1, w1, rec1, trk1 = external._poll_snapshot(1, None, True, None, None, None, True)
    assert len(board1.move_stack) == 13 and board1.turn == chess.BLACK

    # Opponent plays 7... b5 while OCR momentarily returns the stale pre-b5 FEN: UIA must keep 14 plies & turn == WHITE!
    state["rows"] = make_rows(sans + ["b5"])
    state["frame"] = shot_14
    board2, _, w2, rec2, trk2 = external._poll_snapshot(1, det1, w1, board1, rec1, trk1, True)
    assert len(board2.move_stack) == 14 and board2.peek().uci() == "b7b5"
    assert board2.turn == chess.WHITE and board2.fullmove_number == 8

    # Next: even when UIA lags behind on 8. Nxe4, visual FrameTracker catches the 2-frame step in <0.1s!
    b15 = b14.copy()
    b15.push_san("Nxe4")
    state["frame"] = render(widget, b15, True, 480)
    b3_pending, _, _, _, trk3 = external._poll_snapshot(1, det1, w2, board2, rec2, trk2, False)
    assert len(b3_pending.move_stack) == 14
    board3, _, _, _, _ = external._poll_snapshot(1, det1, w2, b3_pending, rec2, trk3, False)
    assert len(board3.move_stack) == 15 and board3.peek().uci() == "g5e4" and board3.turn == chess.BLACK


def test_double_pawn_slide_and_auto_heal(qt, monkeypatch):
    from core import access, external, ocr

    # 1. Sliding pawn e7 -> e6 (two changing animation frames) -> settled e5 must NOT commit e7e6.
    b_start = chess.Board()
    b_start.push_san("e4")
    widget = Board(mini=True)
    f_start = render(widget, b_start, True, 480)
    tracker = FrameTracker(f_start, True, b_start)

    b_mid = b_start.copy()
    b_mid.push_uci("e7e6")
    f_mid1 = render(widget, b_mid, True, 480)
    f_mid2 = f_mid1.copy()
    # Simulate Chess.com sliding animation moving the pawn downward through e6 toward e5.
    h, w = f_mid2.shape[:2]
    tw, th = w // 8, h // 8
    y0, y1, x0, x1 = 2 * th + 2, 3 * th - 2, 4 * tw + 2, 5 * tw - 2
    f_mid2[y0:y1, x0:x1] = np.roll(f_mid1[y0:y1, x0:x1], 14, axis=0)
    assert tracker.step(f_mid1) is None
    assert tracker.step(f_mid2) is None  # animation still changing -> must NOT commit e7e6!

    b_real = b_start.copy()
    b_real.push_san("e5")
    f_real = render(widget, b_real, True, 480)
    assert tracker.step(f_real) is None
    confirmed = tracker.step(f_real)
    assert confirmed is not None and [m.uci() for m in confirmed] == ["e7e5"]

    # 2. replay() rejects stale prev tail (e7e6) when DOM move list shows 'e5'.
    fixed = replay(["e4", "e5"], prev=b_mid)
    assert fixed.peek().uci() == "e7e5" and fixed.board_fen() == b_real.board_fen()

    # 3. _poll_snapshot auto-heals stale prev (e7e6) using confirmed OCR (e7e5) even when UIA lags.
    class _FakeDoc:
        CurrentIsOffscreen = False
        CurrentName = "Play Chess Online Against the Computer - Chess.com"
        def GetCurrentPropertyValue(self, _pid):
            return "https://www.chess.com/play/computer"

    rows_no_moves = [("Play Bots", "", "", 50020, False, ""), ("Resign", "", "", 50000, False, "")]
    monkeypatch.setattr(access, "browser_document", lambda _hwnd: (None, _FakeDoc(), "msedge.exe", "https://www.chess.com/play/computer", "Play Chess Online Against the Computer - Chess.com"))
    monkeypatch.setattr(access, "read_nodes", lambda _c, _d: (rows_no_moves, (0, 0, 480, 480)))
    monkeypatch.setattr(external, "_grab_board", lambda _rect: f_real)
    monkeypatch.setattr(external, "_grab_ocr_crop", lambda _hwnd, _rect: f_real)
    monkeypatch.setattr(external.win32gui, "GetWindowText", lambda _hwnd: "Play Chess Online Against the Computer - Chess.com")
    monkeypatch.setattr(access.win32gui, "GetWindowText", lambda _hwnd: "Play Chess Online Against the Computer - Chess.com")
    monkeypatch.setattr(access.win32gui, "GetWindowRect", lambda _hwnd: (0, 0, 800, 800))
    monkeypatch.setattr(ocr, "read_board", lambda _img: ocr.OCRResult(b_real.board_fen(), False, "w", 0.94, 0.9, (0.0, 0.0, 480.0, 480.0)))

    healed, _, _, _, _ = external._poll_snapshot(1, "bot", True, b_mid, None, tracker, True)
    assert healed.board_fen() == b_real.board_fen() and healed.peek().uci() == "e7e5"
