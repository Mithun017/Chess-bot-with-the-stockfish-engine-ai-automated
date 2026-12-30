"""Zero-flicker local HTTP server + threaded Stockfish/OCR/AI coordinator."""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import threading
import time
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import chess

from core import ai, coach, config, engine, external, game, launcher

ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = ROOT / "web"


class ChessBridgeService:
    """Thread-safe backend managing Live Chess.com sync, Simulator, Stockfish 19, and NVIDIA AI."""

    def __init__(self, cfg=None, start_monitor=False, mode="local", white=True):
        self.cfg = dict(cfg or config.settings())
        self.lock = threading.RLock()
        self.seq = 1
        self.mode = mode if mode in ("live", "local") else "local"
        self.source = "bot"
        self.white = bool(white)
        self.board = chess.Board()
        self.speed = self.cfg.get("mode", "Fast")
        self.engine_status = "Starting Stockfish…"
        self.status_text = "Ready" if self.mode == "local" else "Checking Chess.com…"
        self.status_kind = "green" if self.mode == "local" else "yellow"
        self.error_text = ""
        self.hwnd = None
        self.hwnd_title = ""
        self.last_frame = 0.0
        self.verified = False

        # Live analysis fields
        self.analyzing = False
        self.ai_loading = False
        self.best_data = None
        self.outlook_data = self._build_outlook(self.board, self.white, 0, None, None, True)
        self.last_move_data = None

        self._closed = False
        self._engine = None
        self._engine_gen = 0
        self._ai_gen = 0
        self._engine_cv = threading.Condition()
        self._engine_job = None
        self._engine_cancel = threading.Event()

        self._ai_cv = threading.Condition()
        self._ai_job = None

        self._monitor_stop = threading.Event()
        self._monitor_gen = 0
        self._monitor_thread = None

        self._engine_thread = threading.Thread(target=self._engine_loop, daemon=True)
        self._ai_thread = threading.Thread(target=self._ai_loop, daemon=True)
        self._engine_thread.start()
        self._ai_thread.start()

        if start_monitor and self.mode == "live":
            self._start_monitor()
        else:
            self._submit_analysis()

    def _bump(self):
        self.seq += 1

    def _build_outlook(self, board, pov, cp, mate=None, wdl=None, same_pov=True):
        wp, dp, lp = coach.win_probs(cp, mate, wdl, same_pov)
        odds = coach.win_score(wp, dp)
        return {
            "win_odds": odds,
            "win_pct": wp,
            "draw_pct": dp,
            "loss_pct": lp,
            "label": coach.outlook_label(odds, lp),
            "material": coach.material_summary(board, pov),
            "phase": coach.game_phase(board),
            "king_status": coach.king_status(board, pov),
            "tip": coach.position_tip(board, pov, cp, mate),
        }

    def _describe_last_move(self, board, pov):
        if not board.move_stack:
            return None
        tmp = board.copy()
        mv = tmp.pop()
        return {
            "uci": mv.uci(),
            "san": tmp.san(mv),
            "from": chess.square_name(mv.from_square),
            "to": chess.square_name(mv.to_square),
            "text": coach.describe(tmp, mv, True),
            "by_opponent": tmp.turn != pov,
        }

    def state(self):
        with self.lock:
            b = self.board
            outcome = b.outcome()
            moves_san = []
            tmp = chess.Board(b.root().fen()) if b.move_stack else b.copy(stack=False)
            for m in b.move_stack:
                moves_san.append(tmp.san(m))
                tmp.push(m)
            return {
                "seq": self.seq,
                "mode": self.mode,
                "source": self.source,
                "source_label": {"bot": "Play Bots", "online": "Play Online", "classroom": "Classroom"}.get(self.source, "Play Bots"),
                "your_side": "white" if self.white else "black",
                "turn": "white" if b.turn == chess.WHITE else "black",
                "move_number": b.fullmove_number,
                "status": self.status_text,
                "status_kind": self.status_kind,
                "engine_status": self.error_text or self.engine_status,
                "analyzing": self.analyzing,
                "ai_loading": self.ai_loading,
                "fen": b.fen(),
                "board_fen": b.board_fen(),
                "legal_moves": [m.uci() for m in b.legal_moves] if self.mode == "local" and not outcome else [],
                "in_check": b.is_check(),
                "game_over": outcome.result() if outcome else None,
                "game_over_reason": outcome.termination.name.replace("_", " ").title() if outcome else "",
                "last_move": self.last_move_data,
                "best": dict(self.best_data) if self.best_data else None,
                "outlook": dict(self.outlook_data),
                "speed": self.speed,
                "moves": moves_san[-40:],
                "hwnd_title": self.hwnd_title,
                "error": self.error_text,
            }

    def _submit_analysis(self):
        with self.lock:
            b = self.board.copy()
            pov = self.white
            outcome = b.outcome()
            self._engine_gen += 1
            self._ai_gen += 1
            token = self._engine_gen
            self.last_move_data = self._describe_last_move(b, pov)

            # Immediately refresh board-only outlook fields without blanking Win Odds
            self.outlook_data["material"] = coach.material_summary(b, pov)
            self.outlook_data["phase"] = coach.game_phase(b)
            self.outlook_data["king_status"] = coach.king_status(b, pov)

            if outcome:
                self.analyzing = False
                self.ai_loading = False
                reason = outcome.termination.name.replace("_", " ").title()
                self.status_text = f"{reason} · {outcome.result()}"
                self.status_kind = "purple" if b.is_checkmate() else "blue"
                if self.best_data:
                    self.best_data["stale"] = True
                self._bump()
                return

            if self.mode == "live" and not self.verified:
                self.analyzing = False
                self.ai_loading = False
                self._bump()
                return

            your_turn = (self.mode == "local") or (b.turn == pov)
            mode_profile = self.speed if your_turn else "Fast"
            if your_turn:
                self.status_text = "King in check · Analyzing…" if b.is_check() else "Your turn · Analyzing…"
                self.status_kind = "red" if b.is_check() else "yellow"
            else:
                self.status_text = f"Waiting for {coach.side(b.turn)}"
                self.status_kind = "blue"

            self.analyzing = True
            self.ai_loading = your_turn
            if self.best_data:
                self.best_data["stale"] = not your_turn
            self._bump()

        with self._engine_cv:
            self._engine_cancel.set()
            self._engine_cancel = threading.Event()
            # Fast instant pass first (single-PV max speed), followed by Deep Stockfish refinement on your turn.
            self._engine_job = (token, b, pov, your_turn, mode_profile, False, self._engine_cancel)
            self._engine_cv.notify()

    def _engine_loop(self):
        try:
            while True:
                with self._engine_cv:
                    self._engine_cv.wait_for(lambda: self._engine_job is not None or self._closed)
                    if self._closed:
                        return
                    token, board, pov, your_turn, profile, is_refine, flag = self._engine_job
                    self._engine_job = None
                try:
                    if self._engine is None:
                        self._engine = engine.connect(self.cfg)
                        with self.lock:
                            self.engine_status = self._engine.id.get("name", "Stockfish") + " connected"
                            self._bump()
                    if flag.is_set():
                        continue
                    try:
                        lines, duration = engine.search(self._engine, board, profile, self.cfg["depth"], flag, count=1)
                    except Exception:
                        if flag.is_set():
                            continue
                        self._disconnect_engine()
                        self._engine = engine.connect(self.cfg)
                        lines, duration = engine.search(self._engine, board, profile, self.cfg["depth"], flag, count=1)
                    if flag.is_set() or not lines:
                        continue
                    best = lines[0]
                    mv = best.pv[0]
                    sign = 1 if pov == board.turn else -1
                    cp = best.cp * sign
                    mate = best.mate * sign if best.mate is not None else None
                    tag, why = coach.insight(board, best.pv)
                    badge = coach.tactical_badge(board, mv, best.cp, best.mate)
                    outlook = self._build_outlook(board, pov, cp, mate, best.wdl, pov == board.turn)

                    ai_req = None
                    should_refine = False
                    with self.lock:
                        if token != self._engine_gen:
                            continue
                        self.analyzing = False
                        self.error_text = ""
                        self.outlook_data = outlook
                        if your_turn:
                            prev_uci = self.best_data.get("uci") if (is_refine and self.best_data) else None
                            sentence = coach.describe(board, mv)
                            bar_pct = int(50 + 50 * cp / (abs(cp) + 230))
                            existing_ai = (self.best_data or {}).get("ai_advice", "") if prev_uci == mv.uci() else ""
                            self.best_data = {
                                "uci": mv.uci(),
                                "san": board.san(mv),
                                "from": chess.square_name(mv.from_square),
                                "to": chess.square_name(mv.to_square),
                                "piece": board.piece_at(mv.from_square).symbol().upper(),
                                "eval_text": coach.evaluation(cp, mate),
                                "cp": cp,
                                "mate": mate,
                                "depth": best.depth,
                                "duration": round(duration, 2),
                                "bar_pct": max(4, min(96, bar_pct)),
                                "instruction": sentence,
                                "reason": why,
                                "badge": badge,
                                "ai_advice": existing_ai,
                                "pv_san": board.variation_san(best.pv[:5]),
                                "stale": False,
                            }
                            if mate:
                                self.status_text = coach.evaluation(cp, mate)
                                self.status_kind = "purple"
                            elif board.is_check():
                                self.status_text = f"{coach.side(board.turn)} in check"
                                self.status_kind = "red"
                            elif badge in ("Brilliant Sacrifice", "Fork", "Pin", "Loose piece"):
                                self.status_text = f"{badge} · {best.depth} ply"
                                self.status_kind = "orange"
                            else:
                                self.status_text = "Your turn · Stockfish Best Move"
                                self.status_kind = "green"
                            if not existing_ai:
                                self._ai_gen += 1
                                ai_req = (token, self._ai_gen, board.copy(), best)
                            should_refine = (not is_refine and profile == "Fast" and best.mate is None)
                        else:
                            if self.best_data:
                                self.best_data["stale"] = True
                            self.status_text = f"Waiting for {coach.side(board.turn)}"
                            self.status_kind = "blue"
                        self._bump()

                    if ai_req is not None:
                        with self._ai_cv:
                            self._ai_job = ai_req
                            self._ai_cv.notify()
                    if should_refine and not flag.is_set() and not self._closed:
                        with self._engine_cv:
                            if self._engine_job is None and token == self._engine_gen:
                                self._engine_job = (token, board, pov, your_turn, "Balanced", True, flag)
                                self._engine_cv.notify()
                except Exception as exc:
                    logging.warning("Engine worker error: %s", exc)
                    self._disconnect_engine()
                    with self.lock:
                        if token == self._engine_gen:
                            self.analyzing = False
                            self.ai_loading = False
                            self.engine_status = f"Engine error: {exc}"
                            self._bump()
        finally:
            self._disconnect_engine()

    def _disconnect_engine(self):
        if self._engine is not None:
            try:
                self._engine.quit()
            except Exception:
                try:
                    self._engine.close()
                except Exception:
                    pass
            self._engine = None

    def _ai_loop(self):
        while True:
            with self._ai_cv:
                self._ai_cv.wait_for(lambda: self._ai_job is not None or self._closed)
                if self._closed:
                    return
                token, ai_gen, board, best_line = self._ai_job
                self._ai_job = None
            text = ""
            try:
                text = ai.request_advice(board, best_line, self.cfg)
            except Exception as exc:
                logging.debug("AI advice skipped: %s", exc)
            with self.lock:
                if token == self._engine_gen and ai_gen == self._ai_gen:
                    self.ai_loading = False
                    if text and self.best_data:
                        self.best_data["ai_advice"] = text
                    self._bump()

    def _start_monitor(self):
        self._stop_monitor()
        self._monitor_gen += 1
        gen = self._monitor_gen
        stop = threading.Event()
        self._monitor_stop = stop
        self._monitor_thread = threading.Thread(target=self._monitor_loop, args=(gen, stop), daemon=True)
        self._monitor_thread.start()

    def _stop_monitor(self):
        self._monitor_gen += 1
        self._monitor_stop.set()

    def _monitor_loop(self, gen, stop):
        try:
            import uiautomation as auto
            import win32gui
        except Exception as exc:
            with self.lock:
                self.status_text = f"Windows monitor unavailable: {exc}"
                self.status_kind = "red"
                self._bump()
            return

        with auto.UIAutomationInitializerInThread():
            stable_key = last_msg = last_hwnd = prev_board = recognizer = tracker = None
            last_white = self.white
            misses = 0
            last_sync = 0.0
            while not stop.is_set() and not self._closed:
                with self.lock:
                    if gen != self._monitor_gen or self.mode != "live":
                        return
                hwnd = external._find_chess_window(last_hwnd)
                if hwnd != last_hwnd:
                    recognizer = tracker = prev_board = None
                    last_sync = 0.0
                now = time.monotonic()
                force_sync = (now - last_sync) >= 0.5
                try:
                    board, detected, eff_white, recognizer, tracker = external._poll_snapshot(
                        hwnd, None, last_white, prev_board if hwnd == last_hwnd else None, recognizer, tracker, force_sync
                    )
                    if force_sync:
                        last_sync = now
                    if stop.is_set():
                        return
                    misses = 0
                    last_hwnd = hwnd
                    prev_board = board
                    last_white = eff_white
                    title = ""
                    try:
                        title = win32gui.GetWindowText(hwnd)
                    except Exception:
                        pass
                    key = (hwnd, board.board_fen(), board.turn, tuple(board.move_stack), eff_white, detected)
                    if stable_key != key:
                        stable_key = key
                        last_msg = None
                        with self.lock:
                            if gen != self._monitor_gen or self.mode != "live":
                                return
                            self.hwnd = hwnd
                            self.hwnd_title = title
                            self.last_frame = now
                            self.verified = True
                            self.error_text = ""
                            self.white = eff_white
                            if detected:
                                self.source = detected
                            self.board = board
                        self._submit_analysis()
                    else:
                        with self.lock:
                            self.last_frame = now
                    delay = 0.06
                except Exception as exc:
                    misses += 1
                    note = str(exc) if isinstance(exc, ValueError) else "Waiting for Chess.com board to appear."
                    if stable_key is None or misses >= 4:
                        stable_key = None
                        recognizer = tracker = None
                        if note != last_msg:
                            last_msg = note
                            with self.lock:
                                if gen != self._monitor_gen or self.mode != "live":
                                    return
                                self.verified = False
                                self.error_text = note
                                self.status_text = "Game finished" if note.startswith("Game finished") else "Waiting for Chess.com"
                                self.status_kind = "gray" if note.startswith("Game finished") else "yellow"
                                self._bump()
                    delay = 0.20
                stop.wait(delay)

    # ---- Public actions ----

    def set_mode(self, mode):
        if mode not in ("live", "local"):
            raise ValueError("Mode must be live or local.")
        with self.lock:
            if self.mode == mode:
                return self.state()
            self.mode = mode
            self.error_text = ""
            if mode == "local":
                self._stop_monitor()
                self.verified = False
                self.best_data = None
                self.status_text = "Sandbox simulator ready"
                self.status_kind = "green"
            else:
                self.verified = False
                self.status_text = "Checking Chess.com…"
                self.status_kind = "yellow"
                self._start_monitor()
            self._bump()
        if mode == "local":
            self._submit_analysis()
        return self.state()

    def set_side(self, white):
        with self.lock:
            self.white = bool(white)
            self._bump()
        self._submit_analysis()
        return self.state()

    def set_speed(self, speed):
        if speed not in engine.PROFILES:
            raise ValueError("Unsupported profile.")
        with self.lock:
            self.speed = speed
            self.cfg["mode"] = speed
            config.save(self.cfg)
            self._bump()
        self._submit_analysis()
        return self.state()

    def play_move(self, uci=None, from_sq=None, to_sq=None, promotion=None):
        with self.lock:
            if self.mode != "local":
                self.mode = "local"
                self._stop_monitor()
            if uci:
                mv = chess.Move.from_uci(uci.strip().lower())
            elif from_sq and to_sq:
                mv = chess.Move.from_uci(f"{from_sq}{to_sq}{promotion or ''}".lower())
            else:
                raise ValueError("Move required.")
            if mv not in self.board.legal_moves:
                # Auto-queen promotion fallback if pawn reaches 8th/1st rank
                promo_mv = chess.Move.from_uci(mv.uci()[:4] + "q")
                if promo_mv in self.board.legal_moves:
                    mv = promo_mv
                else:
                    raise ValueError(f"Illegal move: {mv.uci()}")
            self.board.push(mv)
        self._submit_analysis()
        return self.state()

    def load_fen(self, fen):
        b = chess.Board(fen.strip())
        if not b.is_valid():
            raise ValueError("Invalid chess position.")
        with self.lock:
            if self.mode != "local":
                self.mode = "local"
                self._stop_monitor()
            self.board = b
            self.best_data = None
            self.error_text = ""
        self._submit_analysis()
        return self.state()

    def undo(self):
        with self.lock:
            if self.mode == "local" and self.board.move_stack:
                self.board.pop()
                self.best_data = None
        self._submit_analysis()
        return self.state()

    def reset_board(self):
        with self.lock:
            self._stop_monitor()
            self.mode = "local"
            self.board = chess.Board()
            self.best_data = None
            self.error_text = ""
        self._submit_analysis()
        return self.state()

    def refresh(self):
        from core.access import clear_board_cache
        clear_board_cache()
        with self.lock:
            self.error_text = ""
            if self.mode == "live":
                self.verified = False
                self.status_text = "Refreshing Chess.com sync…"
                self.status_kind = "yellow"
                self._start_monitor()
                self._bump()
                return self.state()
        self._submit_analysis()
        return self.state()

    def shutdown(self):
        with self.lock:
            if self._closed:
                return
            self._closed = True
        self._stop_monitor()
        with self._engine_cv:
            self._engine_cancel.set()
            self._engine_cv.notify_all()
        with self._ai_cv:
            self._ai_cv.notify_all()
        self._disconnect_engine()


def _make_handler(service: ChessBridgeService):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send_json(self, data, status=HTTPStatus.OK):
            body = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self):
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/api/state":
                self._send_json(service.state())
                return
            if path == "/" or path == "/index.html":
                target = WEB_DIR / "index.html"
            else:
                rel = path.lstrip("/")
                target = (WEB_DIR / rel).resolve()
                if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
            data = target.read_bytes()
            ctype, _ = mimetypes.guess_type(str(target))
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", (ctype or "text/html") + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            path = urlsplit(self.path).path
            try:
                body = self._read_json()
                if path == "/api/refresh":
                    self._send_json(service.refresh())
                elif path == "/api/mode":
                    self._send_json(service.set_mode(body.get("mode", "live")))
                elif path == "/api/side":
                    self._send_json(service.set_side(bool(body.get("white", True))))
                elif path == "/api/speed":
                    self._send_json(service.set_speed(body.get("speed", "Fast")))
                elif path == "/api/move":
                    self._send_json(service.play_move(body.get("uci"), body.get("from"), body.get("to"), body.get("promotion")))
                elif path == "/api/fen":
                    self._send_json(service.load_fen(body.get("fen", "")))
                elif path == "/api/undo":
                    self._send_json(service.undo())
                elif path == "/api/reset":
                    self._send_json(service.reset_board())
                elif path == "/api/open_chess":
                    target = body.get("target", "desktop")
                    try:
                        import ctypes
                        from ctypes import wintypes
                        ctypes.windll.user32.SetProcessDPIAware()
                        rect = wintypes.RECT()
                        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                            ax, ay, ar, ab = rect.left, rect.top, rect.right, rect.bottom
                        else:
                            ax, ay, ar, ab = 0, 0, 1536, 912
                    except Exception:
                        ax, ay, ar, ab = 0, 0, 1536, 912
                    scale = launcher._dpi_scale()
                    w, h = ar - ax, ab - ay
                    panel_w = round(min(446, max(400, round((w / scale) * 0.29))) * scale)
                    class _Area:
                        def __init__(self, x0, y0, width, height):
                            self._x, self._y, self._w, self._h = x0, y0, width, height
                        def x(self): return self._x
                        def y(self): return self._y
                        def width(self): return self._w
                        def height(self): return self._h
                        def right(self): return self._x + self._w - 1
                    area = _Area(ax, ay, w, h)
                    panel_x = ax + w - panel_w
                    launcher.open_practice(target, area, panel_x)
                    threading.Thread(
                        target=launcher.snap_side_by_side,
                        args=(area, panel_x, panel_w, True, 3.0),
                        daemon=True,
                    ).start()
                    service.set_mode("live")
                    self._send_json(service.state())
                elif path == "/api/minimize":
                    try:
                        import win32con, win32gui
                        def _min(h, _):
                            if win32gui.IsWindowVisible(h) and "chessmind ai" in (win32gui.GetWindowText(h) or "").lower():
                                win32gui.ShowWindow(h, win32con.SW_MINIMIZE)
                            return True
                        win32gui.EnumWindows(_min, None)
                    except Exception:
                        pass
                    self._send_json({"ok": True})
                elif path == "/api/move_window":
                    dx = float(body.get("dx", 0))
                    dy = float(body.get("dy", 0))
                    if dx or dy:
                        try:
                            import ctypes, win32con, win32gui
                            ctypes.windll.user32.SetProcessDPIAware()
                            moved_done = [False]
                            def _mv(h, _):
                                if not moved_done[0] and win32gui.IsWindowVisible(h) and "chessmind ai" in (win32gui.GetWindowText(h) or "").lower():
                                    l, t, _, _ = win32gui.GetWindowRect(h)
                                    scale = launcher._dpi_scale(h)
                                    nx = l + round(dx * scale)
                                    ny = t + round(dy * scale)
                                    win32gui.SetWindowPos(
                                        h, 0, nx, ny, 0, 0,
                                        win32con.SWP_NOSIZE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE,
                                    )
                                    moved_done[0] = True
                                return True
                            win32gui.EnumWindows(_mv, None)
                        except Exception:
                            pass
                    self._send_json({"ok": True})
                elif path == "/api/quit":
                    srv = self.server
                    self._send_json({"ok": True})
                    def _stop_all():
                        time.sleep(0.1)
                        service.shutdown()
                        srv.shutdown()
                    threading.Thread(target=_stop_all, daemon=True).start()
                else:
                    self._send_json({"error": "Unknown endpoint"}, HTTPStatus.NOT_FOUND)
            except Exception as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    return Handler


class ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"


def start_server(port=18765, mode="live", cfg=None, start_monitor=True):
    service = ChessBridgeService(cfg=cfg, start_monitor=start_monitor, mode=mode)
    candidates = [port] if port == 0 else [port, 18765, 28765, 38765, 0]
    server = None
    last_err = None
    for p in candidates:
        try:
            server = ReusableHTTPServer(("127.0.0.1", p), _make_handler(service))
            break
        except OSError as exc:
            last_err = exc
    if server is None:
        service.shutdown()
        raise last_err
    actual_port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, service, actual_port
