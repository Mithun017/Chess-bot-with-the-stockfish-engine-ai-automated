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


def test_engine_strategy_and_elo():
    import threading
    from core.config import settings
    from core.engine import connect, clamp_elo, play_elo, pick_strategy_line, Line

    assert clamp_elo(None) is None
    assert clamp_elo(100) == 200
    assert clamp_elo(200) == 200
    assert clamp_elo(1600) == 1600
    assert clamp_elo(3200) == 3200
    assert clamp_elo(4000) == 3200

    # Queen sacrifice on f6 vs quiet move.
    sac_board = chess.Board("r1bq1rk1/ppp2ppp/2n2n2/2bpp3/2B1P3/2NP1Q2/PPP2PPP/R1B1K2R w KQ - 0 1")
    lines = [
        Line((sac_board.parse_san("Bg5"),), 320, None, 14),
        Line((sac_board.parse_san("Qxf6"),), 290, None, 14),
        Line((sac_board.parse_san("h3"),), 110, None, 14),
        Line((sac_board.parse_san("a3"),), 50, None, 14),
    ]
    best_ln, best_tag = pick_strategy_line(sac_board, lines, "best")
    assert best_ln.pv[0] == sac_board.parse_san("Bg5") and best_tag == "Best Move"

    sac_ln, sac_tag = pick_strategy_line(sac_board, lines, "sacrifice")
    assert sac_ln.pv[0] == sac_board.parse_san("Qxf6") and sac_tag == "Winning Sacrifice"

    dumb_ln, dumb_tag = pick_strategy_line(sac_board, lines, "dumb")
    assert dumb_ln.pv[0] != sac_board.parse_san("Bg5") and dumb_tag == "Play Dumb"

    cfg = settings()
    engine = connect(cfg)
    try:
        for rating in (200, 1600, 3200, None):
            elo_lines, dur = play_elo(engine, chess.Board(), 0.22, rating, threading.Event())
            assert elo_lines and elo_lines[0].pv[0] in chess.Board().legal_moves
            assert dur >= 0
    finally:
        engine.quit()


def test_classify_all_move_categories():
    from core.coach import MOVE_CATEGORIES, classify_move, empty_move_counts

    counts = empty_move_counts()
    assert tuple(counts.keys()) == MOVE_CATEGORIES and len(counts) == 10

    start = chess.Board()
    e4 = start.parse_san("e4")
    a4 = start.parse_san("a4")
    # Book opening move
    assert classify_move(start, e4, e4, 25, None, 20, 25, None, is_sacrifice=False) == "book"

    mid = chess.Board("r1bq1rk1/ppp2ppp/2n2n2/2bpp3/2B1P3/2NP1Q2/PPP2PPP/R1B1K2R w KQ - 0 9")
    best_mv = mid.parse_san("Bg5")
    alt_mv = mid.parse_san("h3")
    sac_mv = mid.parse_san("Qxf6")
    # Brilliant sacrifice only in non-crushing position
    assert classify_move(mid, sac_mv, sac_mv, 320, None, 100, 320, None, is_sacrifice=True) == "brilliant"
    # +10 / Mate-in-8 crushing endgame must NOT award a fake Brilliant
    assert classify_move(mid, sac_mv, sac_mv, 1200, 8, 900, 1150, 9, is_sacrifice=True) != "brilliant"
    # Great only-move (large Win% gap over 2nd choice)
    assert classify_move(mid, best_mv, best_mv, 240, None, -20, 240, None, is_sacrifice=False) == "great"
    # Best move (small Win% gap)
    assert classify_move(mid, best_mv, best_mv, 120, None, 105, 120, None, is_sacrifice=False) == "best"
    # Excellent / Good / Inaccuracy / Mistake / Blunder by Win% loss
    assert classify_move(mid, alt_mv, best_mv, 120, None, 90, 108, None) == "excellent"
    assert classify_move(mid, alt_mv, best_mv, 120, None, 90, 60, None) == "good"
    assert classify_move(mid, alt_mv, best_mv, 120, None, 90, 25, None) == "inaccuracy"
    assert classify_move(mid, alt_mv, best_mv, 120, None, 90, -100, None) == "mistake"
    assert classify_move(mid, alt_mv, best_mv, 120, None, 90, -280, None) == "blunder"
    # Missed win
    assert classify_move(mid, alt_mv, best_mv, 450, None, 120, 20, None) == "miss"


def test_openings_catalog_and_detection():
    from core.openings import OPENINGS_BY_ID, catalog, detect_opening, find_book_move

    items = catalog()
    assert len(items) >= 30
    whites = [it["id"] for it in items if it["side"] == "white"]
    blacks = [it["id"] for it in items if it["side"] == "black"]
    assert whites[0] == "italian" and whites[-1] == "bird"
    assert blacks[0] == "sicilian" and blacks[-1] == "budapest"
    assert {"auto", "english", "englund", "italian", "sicilian", "london", "kings_indian"} <= set(OPENINGS_BY_ID)

    start = chess.Board()
    mv_eng, exact_eng, spec_eng = find_book_move(start, "english")
    assert mv_eng == chess.Move.from_uci("c2c4") and exact_eng and spec_eng.name == "English Opening"

    after_d4 = chess.Board()
    after_d4.push_san("d4")
    mv_englund, exact_englund, spec_englund = find_book_move(after_d4, "englund")
    assert mv_englund == chess.Move.from_uci("e7e5") and exact_englund and spec_englund.name == "Englund Gambit"

    det_d4 = detect_opening(after_d4, pov_white=False)
    assert "d4" in det_d4["detected"] and det_d4["recommended_id"]

    after_e4 = chess.Board()
    after_e4.push_san("e4")
    det_e4 = detect_opening(after_e4, pov_white=False)
    assert "e4" in det_e4["detected"] and det_e4["recommended_id"] == "sicilian"
