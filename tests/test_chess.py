import threading
import chess
import pytest

from core.coach import (describe, insight, grade, evaluation,
                        win_probs, win_score, outlook_label, material_summary,
                        game_phase, king_status, position_tip, tactical_badge)
from core.config import settings
from core.game import parse_fen, Game, read_pgn, REVIEW
from core.engine import connect, search, comparison
from core.vision import transition, Uncertain
from services.windows import Alerts
from services.history import History


@pytest.mark.parametrize("fen,uci,parts",[
    (chess.STARTING_FEN, "g1f3",["white knight","g1","f3"]),
    (chess.STARTING_FEN, "e2e4",["white pawn","e2","e4"]),
    ("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1","e1g1",["kingside","h1","f1"]),
    ("r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1","e8c8",["queenside","a8","d8"]),
    ("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 33","e5d6",["en passant","black pawn","d5"]),
    ("7k/4P3/8/8/8/8/8/K7 w - - 0 1","e7e8q",["promote","queen","check"]),
    ("7k/4P3/8/8/8/8/8/K7 w - - 0 1","e7e8n",["promote","knight"]),
    ("7k/4P3/8/8/8/8/8/K7 w - - 0 1","e7e8r",["promote","rook"]),
    ("7k/4P3/8/8/8/8/8/K7 w - - 0 1","e7e8b",["promote","bishop"]),
    ("4k3/8/2n5/1B6/8/8/8/4K3 w - - 0 1","b5c6",["capture","black knight","check"]),
    ("7k/8/5KQ1/8/8/8/8/8 w - - 0 1","g6g7",["Checkmate"])
])
def test_special_moves(fen,uci,parts):
    b = parse_fen(fen)
    m = b.parse_uci(uci)
    text = describe(b,m)
    assert all(p in text for p in parts)
    after = b.copy()
    after.push(m)
    assert transition(b,after.piece_map())==m
    assert b.fen(en_passant="fen")==fen


def test_rules():
    b = chess.Board("7k/5K2/6Q1/8/8/8/8/8 b - - 0 1")
    assert b.is_stalemate()
    b = chess.Board()
    assert transition(b,b.piece_map()) is None
    with pytest.raises(Uncertain):
        transition(b,{})
    for u in ["g1f3","g8f6","f3g1","f6g8"]*2:
        b.push_uci(u)
    assert b.can_claim_threefold_repetition()
    for fen in ["8/8/8/8/8/8/8/8 w - - 0 1","4k3/8/8/8/8/8/8/4K3 w K - 0 1","8/8"]:
        with pytest.raises(ValueError):
            parse_fen(fen)


def test_pgn_replay():
    g = Game(REVIEW,review=read_pgn("1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 *"))
    g.go(4)
    assert g.board.peek().uci()=="b8c6"
    g.go(1)
    assert g.board.ep_square==chess.E3
    g.go(50)
    assert g.board.peek().uci()=="a7a6"
    assert len(list(read_pgn(g.pgn()).mainline_moves()))==6


def test_notifications():
    service = Alerts()
    cfg = dict(voice=False,sound=False)
    assert service.notify("first","",cfg)
    assert not service.notify("first","",cfg)
    assert service.notify("second","",cfg)


def test_real_engine_and_history(tmp_path):
    cfg = settings()
    engine = connect(cfg)
    try:
        assert "Stockfish" in engine.id["name"]
        board = chess.Board()
        lines, duration = search(engine,board,"Fast",18,threading.Event())
        assert len({x.pv[0] for x in lines})==3 and duration>0
        normal, bad = comparison(engine, board, lines, threading.Event())
        assert normal is None or normal.pv[0] in board.legal_moves
        assert bad is None or bad.pv[0] in board.legal_moves
        for line in lines:
            board.variation_san(line.pv)
            assert line.depth>0
            assert line.wdl is None or len(line.wdl) == 3
        wp, dp, lp = win_probs(lines[0].cp, lines[0].mate, lines[0].wdl, True)
        assert wp + dp + lp == 100
        assert 45 <= win_score(wp, dp) <= 65
        assert win_probs(0, 2) == (100, 0, 0)
        assert win_probs(0, -1) == (0, 0, 100)
        assert win_probs(800, None, (1000, 0, 0))[0] < 100
        assert outlook_label(85, 5) == "Winning position"
        assert "equal" in material_summary(board, True).lower()
        assert "down 11" in material_summary(chess.Board("4k3/p7/8/8/8/8/8/3QK1B1 b - - 0 1"), False).lower()
        assert game_phase(board) == "Opening"
        assert "safe" in king_status(board, True).lower()
        assert len(position_tip(board, True, 30)) > 10
        assert tactical_badge(board, lines[0].pv[0], lines[0].cp, lines[0].mate)
        mate = chess.Board("7k/8/5KQ1/8/8/8/8/8 w - - 0 1")
        forced,_ = search(engine,mate,"Fast",18,threading.Event())
        assert forced[0].mate==1
        assert insight(mate,forced[0].pv)[0]=="Checkmate"
        assert evaluation(-forced[0].cp,-forced[0].mate)=="Mated in 1"
        mark = grade(mate,forced[0].pv[0],forced[0],100000)
        assert mark["quality"]=="Best move"
        db = History(tmp_path/"test.sqlite")
        mate.push(forced[0].pv[0])
        db.record("Self-play","White","1-0",[mark],Game(initial=mate).pgn())
        assert db.stats()[1]["Win"]==1
        assert read_pgn(db.rows()[0][-1]).end().board().is_checkmate()
        db.db.close()
    finally:
        engine.quit()


def test_ai_advisor_payload(monkeypatch):
    import io, json
    from core.ai import request_advice
    from core.engine import Line

    captured = {}
    class FakeResp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass

    def fake_open(req, timeout=8.0):
        captured["url"] = req.full_url
        captured["auth"] = req.get_header("Authorization")
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResp(json.dumps({"choices": [{"message": {"content": "Controls the center and develops a knight."}}]}).encode())

    monkeypatch.setattr("urllib.request.urlopen", fake_open)
    b = chess.Board()
    b.push_san("e4")
    b.push_san("c5")
    line = Line((b.parse_san("Nf3"),), 32, None, 15)
    reply = request_advice(b, line, {"nvidia_api_key": "nvapi-test", "nvidia_model": "nvidia/nemotron-3.5-lightning-30b-a3b"})
    assert reply == "Controls the center and develops a knight."
    assert "integrate.api.nvidia.com" in captured["url"]
    assert captured["auth"] == "Bearer nvapi-test"
    assert captured["body"]["model"] == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert "Nf3" in captured["body"]["messages"][1]["content"]
