import json
import time
import urllib.request

from services.web_server import start_server


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _get(url):
    with _OPENER.open(url, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def _post(url, data):
    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with _OPENER.open(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


def _wait_ready(base):
    end = time.monotonic() + 15
    while time.monotonic() < end:
        st = _get(f"{base}/api/state")
        if not st["analyzing"] and st["best"] is not None:
            return st
        time.sleep(0.08)
    raise AssertionError("Stockfish web backend did not finish in time")


def test_web_ui_server_pipeline(tmp_path):
    import re, shutil, subprocess
    from pathlib import Path
    html_text = Path(__file__).resolve().parents[1].joinpath("web", "index.html").read_text(encoding="utf-8")
    m = re.search(r"<script>(.*)</script>", html_text, re.S)
    assert m is not None
    if shutil.which("node"):
        js_file = tmp_path / "app.js"
        js_file.write_text(m.group(1), encoding="utf-8")
        proc = subprocess.run(["node", "--check", str(js_file)], text=True, capture_output=True)
        assert proc.returncode == 0, proc.stderr

    server, service, port = start_server(port=0, mode="local", start_monitor=False)
    base = f"http://127.0.0.1:{port}"
    try:
        with _OPENER.open(f"{base}/", timeout=5) as r:
            html = r.read().decode("utf-8")
            assert "GAME OUTLOOK" in html and "AI COACH" in html
            assert "NVIDIA AI COACH" not in html
            assert "/favicon.ico" in html and "/logo.png" in html and 'aria-label="CheckPoint 64"' in html
            assert 'class="header"' not in html and 'id="btn-min"' not in html and 'id="btn-close"' not in html
        with _OPENER.open(f"{base}/favicon.ico", timeout=5) as r:
            ico_bytes = r.read()
            assert ico_bytes[:4] == b"\x00\x00\x01\x00" and len(ico_bytes) > 1000
        with _OPENER.open(f"{base}/logo.png", timeout=5) as r:
            png_bytes = r.read()
            assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n" and len(png_bytes) > 1000
            assert 'id="strat-best"' in html and 'id="strat-sac"' in html
            assert 'id="strat-dumb"' in html and 'id="elo-select"' in html
            assert 'id="grade-strip"' in html and 'id="opening-btn"' in html and 'id="opening-menu"' in html and 'id="opening-suggest"' in html
            assert 'id="engine-status"' not in html
            assert 'id="live-pill"' in html and ">LIVE<" in html
            assert 'value="200"' in html and 'value="3200"' in html and 'value="max"' in html
        st = _wait_ready(base)
        assert st["best"]["uci"] in st["legal_moves"]
        assert 0 <= st["outlook"]["win_odds"] <= 100
        assert st["outlook"]["win_pct"] + st["outlook"]["draw_pct"] + st["outlook"]["loss_pct"] == 100

        # Play top move and verify last_move + move_number + live move_counts update smoothly.
        played = _post(f"{base}/api/move", {"uci": st["best"]["uci"]})
        assert played["last_move"]["uci"] == st["best"]["uci"]
        st2 = _wait_ready(base)
        assert st2["turn"] == "black"
        grade_deadline = time.monotonic() + 8
        while sum(st2["move_counts"].values()) == 0 and time.monotonic() < grade_deadline:
            time.sleep(0.05)
            st2 = _get(f"{base}/api/state")
        assert sum(st2["move_counts"].values()) == 1
        assert st2["last_grade"] is not None

        undone_move = _post(f"{base}/api/undo", {})
        assert undone_move["move_number"] == 1 and sum(undone_move["move_counts"].values()) == 0
        _wait_ready(base)
        _post(f"{base}/api/move", {"uci": st["best"]["uci"]})
        _wait_ready(base)

        # Load a 20-move mid-game position directly and verify Black/White analysis + Win Odds.
        mid_fen = "5knr/p4ppp/1P1q4/3p4/1R1n2P1/7P/P4P2/2BR2K1 b - - 0 20"
        _post(f"{base}/api/side", {"white": False})
        _post(f"{base}/api/fen", {"fen": mid_fen})
        st3 = _wait_ready(base)
        assert st3["move_number"] == 20 and st3["your_side"] == "black"
        assert st3["best"]["san"]

        undone = _post(f"{base}/api/reset", {})
        assert undone["move_number"] == 1

        # Verify ELO setting (200 -> 1600 -> 3200 -> Max) and Play Dumb 2-move auto-revert.
        for rating in (200, 1600, 3200):
            elo_st = _post(f"{base}/api/elo", {"elo": rating})
            assert elo_st["elo"] == rating
            elo_ready = _wait_ready(base)
            assert elo_ready["elo"] == rating and elo_ready["best"]["uci"] in elo_ready["legal_moves"]
        max_st = _post(f"{base}/api/elo", {"elo": "Max"})
        assert max_st["elo"] is None

        sac_st = _post(f"{base}/api/strategy", {"strategy": "sacrifice"})
        assert sac_st["strategy"] == "sacrifice"
        sac_ready = _wait_ready(base)
        assert sac_ready["strategy"] == "sacrifice" and sac_ready["best"]["uci"]

        dumb_st = _post(f"{base}/api/strategy", {"strategy": "dumb"})
        assert dumb_st["strategy"] == "dumb" and dumb_st["dumb_left"] == 2
        d1 = _wait_ready(base)
        assert d1["strategy"] == "dumb" and d1["dumb_left"] == 2
        _post(f"{base}/api/move", {"uci": d1["best"]["uci"]})
        d2 = _wait_ready(base)
        assert d2["strategy"] == "dumb" and d2["dumb_left"] == 1
        _post(f"{base}/api/move", {"uci": d2["best"]["uci"]})
        d3 = _wait_ready(base)
        assert d3["strategy"] == "best" and d3["dumb_left"] == 0

        assert _post(f"{base}/api/move_window", {"dx": 0, "dy": 0}).get("ok") is True

        # Verify Opening selector: English (1. c4) for White, Englund Gambit (1. d4 e5) for Black.
        _post(f"{base}/api/reset", {})
        _post(f"{base}/api/side", {"white": True})
        op_eng = _post(f"{base}/api/opening", {"opening": "english"})
        assert op_eng["opening"] == "english" and len(op_eng["openings"]) >= 30
        eng_ready = _wait_ready(base)
        assert eng_ready["best"]["uci"] == "c2c4"

        _post(f"{base}/api/reset", {})
        _post(f"{base}/api/side", {"white": False})
        _post(f"{base}/api/opening", {"opening": "englund"})
        d4_st = _post(f"{base}/api/move", {"uci": "d2d4"})
        assert d4_st["opening_info"]["detected"]
        englund_ready = _wait_ready(base)
        assert englund_ready["best"]["uci"] == "e7e5"
        _post(f"{base}/api/opening", {"opening": "auto"})
        _post(f"{base}/api/side", {"white": True})

        # Simulate live multi-ply tracking from mid-game (2-ply jump + checkmate + new game reset).
        import chess
        mid_start = chess.Board("5knr/p4ppp/1P1q4/3p4/1R1n2P1/7P/P4P2/2BR2K1 w - - 0 20")
        with service.lock:
            service.mode = "live"
            service.verified = True
            service.white = True
            service._reset_match_stats()
            service._live_synced = True
            service._record_player_move(service.board, mid_start, True, initial_sync=True)
            service.board = mid_start.copy()
        assert sum(service.state()["move_counts"].values()) == 0

        two_step = mid_start.copy()
        w_mv = two_step.parse_san("Rbxd4")
        two_step.push(w_mv)
        b_mv = two_step.parse_san("Qe5")
        two_step.push(b_mv)
        with service.lock:
            service._record_player_move(service.board, two_step, True, initial_sync=False)
            service.board = two_step.copy()
        service._submit_analysis()
        end_wait = time.monotonic() + 12
        while time.monotonic() < end_wait:
            st_live = service.state()
            if sum(st_live["move_counts"].values()) >= 1 and not service._grade_queue:
                break
            time.sleep(0.05)
        assert sum(service.state()["move_counts"].values()) == 1

        # New match from starting board resets counters back to 0.
        with service.lock:
            fresh = chess.Board()
            service._record_player_move(service.board, fresh, True, initial_sync=False)
            service.board = fresh
        assert sum(service.state()["move_counts"].values()) == 0

        quit_resp = _post(f"{base}/api/quit", {})
        assert quit_resp.get("ok") is True
    finally:
        service.shutdown()
        server.shutdown()
