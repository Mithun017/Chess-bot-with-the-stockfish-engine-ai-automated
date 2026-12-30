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
            assert "GAME OUTLOOK" in html and "NVIDIA AI COACH" in html
        st = _wait_ready(base)
        assert st["best"]["uci"] in st["legal_moves"]
        assert 0 <= st["outlook"]["win_odds"] <= 100
        assert st["outlook"]["win_pct"] + st["outlook"]["draw_pct"] + st["outlook"]["loss_pct"] == 100

        # Play top move and verify last_move + move_number update smoothly.
        played = _post(f"{base}/api/move", {"uci": st["best"]["uci"]})
        assert played["last_move"]["uci"] == st["best"]["uci"]
        st2 = _wait_ready(base)
        assert st2["turn"] == "black"

        # Load a 20-move mid-game position directly and verify Black/White analysis + Win Odds.
        mid_fen = "5knr/p4ppp/1P1q4/3p4/1R1n2P1/7P/P4P2/2BR2K1 b - - 0 20"
        _post(f"{base}/api/side", {"white": False})
        _post(f"{base}/api/fen", {"fen": mid_fen})
        st3 = _wait_ready(base)
        assert st3["move_number"] == 20 and st3["your_side"] == "black"
        assert st3["best"]["san"]

        undone = _post(f"{base}/api/reset", {})
        assert undone["move_number"] == 1
        assert _post(f"{base}/api/move_window", {"dx": 0, "dy": 0}).get("ok") is True
        quit_resp = _post(f"{base}/api/quit", {})
        assert quit_resp.get("ok") is True
    finally:
        service.shutdown()
        server.shutdown()
