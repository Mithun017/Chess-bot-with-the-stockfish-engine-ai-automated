"""Zero-flicker local HTTP server + threaded Stockfish/OCR/AI coordinator."""
from __future__ import annotations

from collections import deque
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

from core import ai, coach, config, engine, external, game, launcher, openings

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
        self.strategy = "best"
        self.dumb_left = 0
        self.dumb_turn_key = None
        self.elo = None
        self.opening = "auto"
        self.opening_info = openings.detect_opening(self.board, self.white)
        self.move_counts = coach.empty_move_counts()
        self.last_grade = None
        self._grade_history = []
        self._graded_plies = set()
        self._grade_queue = deque()
        self._live_synced = False
        self._ply_cursor = 0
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
        self._match_gen = 0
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
                "verified": bool(self.verified),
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
                "strategy": self.strategy,
                "dumb_left": self.dumb_left,
                "elo": self.elo,
                "opening": self.opening,
                "opening_info": dict(self.opening_info),
                "openings": openings.catalog(),
                "move_counts": dict(self.move_counts),
                "last_grade": dict(self.last_grade) if self.last_grade else None,
                "moves": moves_san[-40:],
                "hwnd_title": self.hwnd_title,
                "error": self.error_text,
            }

    def _reset_match_stats(self):
        self._match_gen += 1
        self.move_counts = coach.empty_move_counts()
        self.last_grade = None
        self._grade_history = []
        self._graded_plies = set()
        self._grade_queue.clear()
        self._ply_cursor = 0

    def _enqueue_move(self, cur_board, mv, ply, pov):
        if ply in self._graded_plies:
            return
        if any(item[2] == ply for item in self._grade_queue):
            return
        after_b = cur_board.copy(stack=False)
        after_b.push(mv)
        self._grade_queue.append((cur_board.copy(stack=False), mv, ply, pov, after_b))

    def _record_player_move(self, prev_board, next_board, pov, initial_sync=False):
        prev_len = len(prev_board.move_stack)
        next_len = len(next_board.move_stack)

        # Detect genuine brand-new game start from the opening position (not OCR empty move_stack fallback).
        is_starting_pos = next_board.board_fen() == chess.STARTING_BOARD_FEN
        is_opening_ply = (
            next_len in (1, 2)
            and next_board.root().board_fen() == chess.STARTING_BOARD_FEN
            and self._ply_cursor >= 4
        )
        if not initial_sync and ((is_starting_pos and prev_board.board_fen() != chess.STARTING_BOARD_FEN) or is_opening_ply):
            self._reset_match_stats()

        # First live position synced (e.g. joining mid-game at Move 49): establish baseline cleanly without counting prior moves.
        if initial_sync:
            self._ply_cursor = next_len
            if next_len in (1, 2) and prev_len == 0 and prev_board.board_fen() == chess.STARTING_BOARD_FEN:
                cur = chess.Board()
                for i, mv in enumerate(next_board.move_stack, start=1):
                    if cur.turn == pov and mv in cur.legal_moves:
                        self._enqueue_move(cur, mv, i, pov)
                    cur.push(mv)
            return

        # Case 1: Full move history extends previous board (+1, +2 bot fast reply, +3, +4...).
        if next_len > prev_len and next_board.move_stack[:prev_len] == prev_board.move_stack:
            cur = prev_board.copy()
            for idx in range(prev_len, next_len):
                mv = next_board.move_stack[idx]
                ply = idx + 1
                self._ply_cursor = max(self._ply_cursor, ply)
                if cur.turn == pov and mv in cur.legal_moves:
                    self._enqueue_move(cur, mv, ply, pov)
                cur.push(mv)
            return

        # Case 2: Self-heal if corrected tail diverged from a glitched last 1-3 plies (e.g., e7e6 -> e7e5).
        common = 0
        while common < min(prev_len, next_len) and prev_board.move_stack[common] == next_board.move_stack[common]:
            common += 1
        if prev_len > 0 and common > 0 and (prev_len - common) <= 3 and next_len >= common:
            self._ply_cursor = common
            while self._grade_queue and self._grade_queue[-1][2] > common:
                self._grade_queue.pop()
            self._grade_history = [g for g in self._grade_history if g[0] <= common]
            self.move_counts = coach.empty_move_counts()
            self._graded_plies = {g[0] for g in self._grade_history}
            for _, _, cat in self._grade_history:
                self.move_counts[cat] = self.move_counts.get(cat, 0) + 1
            self.last_grade = (
                {"ply": self._grade_history[-1][0], "san": self._grade_history[-1][1], "category": self._grade_history[-1][2]}
                if self._grade_history else None
            )
            cur = next_board.root()
            for idx in range(next_len):
                mv = next_board.move_stack[idx]
                if idx >= common:
                    ply = idx + 1
                    self._ply_cursor = max(self._ply_cursor, ply)
                    if cur.turn == pov and mv in cur.legal_moves:
                        self._enqueue_move(cur, mv, ply, pov)
                cur.push(mv)
            return

        # Case 3: Tracked by FrameTracker or OCR step without matching move_stack (e.g., OCR-seeded mid-game board).
        if next_board.board_fen() != prev_board.board_fen():
            steps = None
            if next_len > 0:
                # Re-verify if single or two-ply delta shares move tail
                tail = list(next_board.move_stack[-min(4, next_len):])
                cur = prev_board.copy(stack=False)
                valid_tail = []
                for idx_start in range(len(tail)):
                    cur_try = prev_board.copy(stack=False)
                    ok = True
                    for m in tail[idx_start:]:
                        if m in cur_try.legal_moves:
                            cur_try.push(m)
                        else:
                            ok = False
                            break
                    if ok and cur_try.board_fen() == next_board.board_fen():
                        valid_tail = tail[idx_start:]
                        break
                if valid_tail:
                    steps = valid_tail
            if not steps:
                from core.ocr import step_by_ocr
                steps = step_by_ocr(prev_board, next_board.board_fen())
            if steps:
                cur = prev_board.copy(stack=False)
                for mv in steps:
                    self._ply_cursor += 1
                    ply = self._ply_cursor
                    if cur.turn == pov and mv in cur.legal_moves:
                        self._enqueue_move(cur, mv, ply, pov)
                    cur.push(mv)

    def _submit_analysis(self):
        with self.lock:
            b = self.board.copy()
            pov = self.white
            outcome = b.outcome()
            self._engine_gen += 1
            self._ai_gen += 1
            token = self._engine_gen
            self.last_move_data = self._describe_last_move(b, pov)
            self.opening_info = openings.detect_opening(b, pov)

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
                has_grades = bool(self._grade_queue)
                self._bump()
                if not has_grades:
                    return
                strat = self.strategy
                dumb_left = self.dumb_left
                target_elo = self.elo
                opening_id = self.opening
                with self._engine_cv:
                    self._engine_cancel.set()
                    self._engine_cancel = threading.Event()
                    self._engine_job = (token, b, pov, False, "Fast", False, strat, dumb_left, target_elo, opening_id, self._engine_cancel, True)
                    self._engine_cv.notify()
                return

            if self.mode == "live" and not self.verified:
                self.analyzing = False
                self.ai_loading = False
                if not self._grade_queue:
                    self._bump()
                    return
                self._bump()
                with self._engine_cv:
                    self._engine_cancel.set()
                    self._engine_cancel = threading.Event()
                    self._engine_job = (token, b, pov, False, "Fast", False, self.strategy, self.dumb_left, self.elo, self.opening, self._engine_cancel, True)
                    self._engine_cv.notify()
                return

            your_turn = (self.mode == "local") or (b.turn == pov)
            if self.strategy == "dumb" and your_turn:
                turn_key = (b.board_fen(), b.turn)
                if self.dumb_turn_key is None:
                    self.dumb_turn_key = turn_key
                elif turn_key != self.dumb_turn_key:
                    self.dumb_turn_key = turn_key
                    self.dumb_left = max(0, self.dumb_left - 1)
                    if self.dumb_left == 0:
                        self.strategy = "best"
                        self.dumb_turn_key = None
            strat = self.strategy
            dumb_left = self.dumb_left
            target_elo = self.elo
            opening_id = self.opening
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
            self._engine_job = (token, b, pov, your_turn, mode_profile, False, strat, dumb_left, target_elo, opening_id, self._engine_cancel, False)
            self._engine_cv.notify()

    def _run_strategy_search(self, board, your_turn, profile, strat, target_elo, opening_id, flag):
        if your_turn and strat == "dumb":
            count = min(16, max(1, board.legal_moves.count()))
            lines, duration = engine.analyse(self._engine, board, 0.32, min(10, self.cfg["depth"]), flag, count=count)
            best, strat_label = engine.pick_strategy_line(board, lines, "dumb")
            return best, duration, strat_label
        if your_turn and strat == "sacrifice":
            count = min(8, max(1, board.legal_moves.count()))
            lines, duration = engine.search(self._engine, board, profile, self.cfg["depth"], flag, count=count)
            best, strat_label = engine.pick_strategy_line(board, lines, "sacrifice")
            return best, duration, strat_label
        if your_turn and opening_id and opening_id != "auto":
            book_mv, is_exact, op_spec = openings.find_book_move(board, opening_id)
            if book_mv is not None:
                engine.set_strength(self._engine, None)
                if is_exact:
                    lines, duration = engine.analyse(
                        self._engine, board, 0.22, 12, flag, count=1, roots=[book_mv]
                    )
                    if lines:
                        return lines[0], duration, f"Book: {op_spec.name}"
                else:
                    top_lines, duration = engine.search(self._engine, board, "Fast", self.cfg["depth"], flag, count=1)
                    if book_mv == top_lines[0].pv[0]:
                        return top_lines[0], duration, f"Opening: {op_spec.name}"
                    setup_lines, s_dur = engine.analyse(
                        self._engine, board, 0.16, 11, flag, count=1, roots=[book_mv]
                    )
                    if setup_lines and (top_lines[0].mate is None or setup_lines[0].mate is not None) and (top_lines[0].cp - setup_lines[0].cp) <= 130:
                        return setup_lines[0], duration + s_dur, f"Opening: {op_spec.name}"
                    return top_lines[0], duration, "Best Move"
        if your_turn and target_elo is not None:
            secs = 0.25 if profile == "Fast" else 0.50
            lines, duration = engine.play_elo(self._engine, board, secs, target_elo, flag)
            if not lines:
                return None, duration, f"ELO {target_elo}"
            return lines[0], duration, f"ELO {target_elo}"
        if profile == "Fast":
            lines, duration = engine.analyse(
                self._engine, board, 0.16, min(14, self.cfg["depth"]), flag, count=1
            )
            return lines[0], duration, "Best Move"
        lines, duration = engine.search(self._engine, board, profile, self.cfg["depth"], flag, count=1)
        return lines[0], duration, "Best Move"

    def _drain_grade_queue(self, cancel_flag):
        while not self._closed and not cancel_flag.is_set():
            with self._engine_cv:
                if self._engine_job is not None:
                    return
            with self.lock:
                if not self._grade_queue:
                    return
                match_gen = self._match_gen
                prev_b, mv, ply, pov, after_b = self._grade_queue[0]
            if mv not in prev_b.legal_moves:
                with self.lock:
                    if self._grade_queue and self._grade_queue[0][2] == ply:
                        self._grade_queue.popleft()
                continue

            engine.set_strength(self._engine, None)
            pre_count = min(2, max(1, prev_b.legal_moves.count()))
            pre_lines, _ = engine.analyse(self._engine, prev_b, 0.24, 13, cancel_flag, count=pre_count)
            if cancel_flag.is_set():
                return
            if not pre_lines:
                with self.lock:
                    if self._grade_queue and self._grade_queue[0][2] == ply:
                        self._grade_queue.popleft()
                continue

            top = pre_lines[0]
            second_cp = pre_lines[1].cp if len(pre_lines) >= 2 else None
            second_mate = pre_lines[1].mate if len(pre_lines) >= 2 else None
            best_cp, best_mate = top.cp, top.mate

            if after_b.is_checkmate():
                after_cp, after_mate, after_pv = 100000, 0, ()
            elif after_b.is_stalemate() or after_b.is_insufficient_material():
                after_cp, after_mate, after_pv = 0, None, ()
            elif mv == top.pv[0]:
                after_cp, after_mate, after_pv = top.cp, top.mate, top.pv[1:]
            elif len(pre_lines) >= 2 and mv == pre_lines[1].pv[0]:
                after_cp, after_mate, after_pv = pre_lines[1].cp, pre_lines[1].mate, pre_lines[1].pv[1:]
            else:
                # Evaluate played move on prev_b at matching depth to eliminate horizon mismatches.
                mv_lines, _ = engine.analyse(
                    self._engine, prev_b, 0.22, max(12, top.depth), cancel_flag, count=1, roots=[mv]
                )
                if cancel_flag.is_set():
                    return
                if mv_lines:
                    after_cp, after_mate, after_pv = mv_lines[0].cp, mv_lines[0].mate, mv_lines[0].pv[1:]
                    # Verify potential large drops with a joint same-depth comparison of [best, played].
                    if coach.win_expectancy(best_cp, best_mate) - coach.win_expectancy(after_cp, after_mate) > 8.5:
                        pair, _ = engine.analyse(
                            self._engine, prev_b, 0.28, max(14, top.depth), cancel_flag, count=2, roots=[top.pv[0], mv]
                        )
                        if cancel_flag.is_set():
                            return
                        for ln in pair:
                            if ln.pv[0] == top.pv[0]:
                                best_cp, best_mate = ln.cp, ln.mate
                            elif ln.pv[0] == mv:
                                after_cp, after_mate, after_pv = ln.cp, ln.mate, ln.pv[1:]
                else:
                    after_cp, after_mate, after_pv = top.cp, top.mate, ()

            reply = after_pv[0] if after_pv else None
            is_sac = engine.is_sacrifice(prev_b, mv, reply)
            cat = coach.classify_move(
                prev_b, mv, top.pv[0], best_cp, best_mate, second_cp, after_cp, after_mate,
                is_sacrifice=is_sac, second_mate=second_mate,
            )
            san = prev_b.san(mv)
            with self.lock:
                if match_gen != self._match_gen:
                    continue
                if self._grade_queue and self._grade_queue[0][2] == ply:
                    self._grade_queue.popleft()
                if self.mode == "local" and ply > len(self.board.move_stack):
                    continue
                if ply not in self._graded_plies:
                    self._graded_plies.add(ply)
                    self._grade_history.append((ply, san, cat))
                    self.move_counts[cat] = self.move_counts.get(cat, 0) + 1
                    self.last_grade = {"ply": ply, "san": san, "category": cat}
                    self._bump()

    def _engine_loop(self):
        try:
            while True:
                with self._engine_cv:
                    self._engine_cv.wait_for(lambda: self._engine_job is not None or self._closed)
                    if self._closed:
                        return
                    token, board, pov, your_turn, profile, is_refine, strat, dumb_left, target_elo, opening_id, flag, grade_only = self._engine_job
                    self._engine_job = None
                try:
                    if self._engine is None:
                        self._engine = engine.connect(self.cfg)
                        with self.lock:
                            self.engine_status = self._engine.id.get("name", "Stockfish") + " connected"
                            self._bump()
                    if flag.is_set():
                        continue
                    if grade_only:
                        self._drain_grade_queue(flag)
                        continue
                    try:
                        best, duration, strat_label = self._run_strategy_search(
                            board, your_turn, profile, strat, target_elo, opening_id, flag
                        )
                    except Exception:
                        if flag.is_set():
                            continue
                        self._disconnect_engine()
                        self._engine = engine.connect(self.cfg)
                        best, duration, strat_label = self._run_strategy_search(
                            board, your_turn, profile, strat, target_elo, opening_id, flag
                        )
                    if flag.is_set() or best is None:
                        continue
                    mv = best.pv[0]
                    sign = 1 if pov == board.turn else -1
                    cp = best.cp * sign
                    mate = best.mate * sign if best.mate is not None else None
                    tag, why = coach.insight(board, best.pv)
                    badge = coach.tactical_badge(board, mv, best.cp, best.mate)
                    if your_turn and strat == "dumb":
                        badge = f"Play Dumb ({dumb_left} left)"
                    elif your_turn and strat == "sacrifice" and strat_label == "Winning Sacrifice":
                        badge = "Winning Sacrifice"
                    elif your_turn and strat_label.startswith(("Book: ", "Opening: ")):
                        badge = strat_label
                    elif your_turn and target_elo is not None and badge in ("", "Best Move"):
                        badge = f"ELO {target_elo}"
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
                            if strat == "dumb":
                                self.status_text = f"Your turn · Play Dumb ({dumb_left} left)"
                                self.status_kind = "orange"
                            elif mate:
                                self.status_text = coach.evaluation(cp, mate)
                                self.status_kind = "purple"
                            elif board.is_check():
                                self.status_text = f"{coach.side(board.turn)} in check"
                                self.status_kind = "red"
                            elif badge == "Winning Sacrifice" or badge in ("Brilliant Sacrifice", "Fork", "Pin", "Loose piece"):
                                self.status_text = f"{badge} · {best.depth} ply"
                                self.status_kind = "orange"
                            elif badge.startswith(("Book: ", "Opening: ")):
                                self.status_text = f"Your turn · {badge}"
                                self.status_kind = "green"
                            elif target_elo is not None:
                                self.status_text = f"Your turn · ELO {target_elo} Mode"
                                self.status_kind = "green"
                            else:
                                self.status_text = "Your turn · Max 100% Stockfish"
                                self.status_kind = "green"
                            if not existing_ai:
                                self._ai_gen += 1
                                ai_req = (token, self._ai_gen, board.copy(), best)
                            should_refine = (
                                not is_refine
                                and profile == "Fast"
                                and best.mate is None
                                and strat == "best"
                                and target_elo is None
                                and not strat_label.startswith(("Book: ", "Opening: "))
                            )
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
                    if not is_refine:
                        self._drain_grade_queue(flag)
                    if should_refine and not flag.is_set() and not self._closed:
                        with self._engine_cv:
                            if self._engine_job is None and token == self._engine_gen:
                                self._engine_job = (token, board, pov, your_turn, "Deep", True, strat, dumb_left, target_elo, opening_id, flag, False)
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
                force_sync = (now - last_sync) >= 0.25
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
                    det_eff = detected or self.source
                    key = (hwnd, board.board_fen(), board.turn, tuple(board.move_stack), eff_white, det_eff)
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
                            first_sync = not self._live_synced
                            self._live_synced = True
                            self._record_player_move(self.board, board, eff_white, initial_sync=first_sync)
                            self.board = board
                        self._submit_analysis()
                    else:
                        with self.lock:
                            self.last_frame = now
                    delay = 0.04
                except Exception as exc:
                    misses += 1
                    note = str(exc) if isinstance(exc, ValueError) else "Waiting for Chess.com board to appear."
                    if note.startswith("Game finished") and prev_board is not None and not prev_board.is_game_over():
                        try:
                            final_b = external.sync_finished_moves(hwnd, prev_board, last_white)
                        except Exception:
                            final_b = None
                        if final_b is not None:
                            prev_board = final_b
                            with self.lock:
                                if gen != self._monitor_gen or self.mode != "live":
                                    return
                                self._record_player_move(self.board, final_b, last_white, initial_sync=False)
                                self.board = final_b
                            self._submit_analysis()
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
                self._live_synced = False
                self.best_data = None
                self.status_text = "Sandbox simulator ready"
                self.status_kind = "green"
            else:
                self.verified = False
                self._live_synced = False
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
            prev_board = self.board.copy()
            self.board.push(mv)
            self._record_player_move(prev_board, self.board, self.white)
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
            self._reset_match_stats()
            self.error_text = ""
        self._submit_analysis()
        return self.state()

    def set_strategy(self, strategy):
        kind = str(strategy or "best").strip().lower()
        if kind not in ("best", "sacrifice", "dumb"):
            kind = "best"
        with self.lock:
            self.strategy = kind
            if kind == "dumb":
                self.dumb_left = 2
                self.dumb_turn_key = None
            else:
                self.dumb_left = 0
                self.dumb_turn_key = None
            self.best_data = None
            self.error_text = ""
        self._submit_analysis()
        return self.state()

    def set_elo(self, value):
        raw = "" if value is None else str(value).strip().lower()
        if raw in ("", "max", "full", "unlimited"):
            target = None
        else:
            try:
                target = engine.clamp_elo(int(raw))
            except ValueError as exc:
                raise ValueError(f"Enter ELO {engine.ELO_MIN}–{engine.ELO_MAX} or Max.") from exc
        with self.lock:
            self.elo = target
            self.strategy = "best"
            self.dumb_left = 0
            self.dumb_turn_key = None
            self.best_data = None
            self.error_text = ""
        self._submit_analysis()
        return self.state()

    def set_opening(self, opening_id):
        oid = str(opening_id or "auto").strip().lower()
        if oid not in openings.OPENINGS_BY_ID:
            oid = "auto"
        with self.lock:
            self.opening = oid
            self.best_data = None
            self.error_text = ""
        self._submit_analysis()
        return self.state()

    def undo(self):
        with self.lock:
            if self.mode == "local" and self.board.move_stack:
                self.board.pop()
                self.best_data = None
                cur_len = len(self.board.move_stack)
                self._ply_cursor = cur_len
                while self._grade_queue and self._grade_queue[-1][2] > cur_len:
                    self._grade_queue.pop()
                self._grade_history = [g for g in self._grade_history if g[0] <= cur_len]
                self.move_counts = coach.empty_move_counts()
                self._graded_plies = {g[0] for g in self._grade_history}
                for _, _, cat in self._grade_history:
                    self.move_counts[cat] = self.move_counts.get(cat, 0) + 1
                self.last_grade = (
                    {"ply": self._grade_history[-1][0], "san": self._grade_history[-1][1], "category": self._grade_history[-1][2]}
                    if self._grade_history else None
                )
        self._submit_analysis()
        return self.state()

    def reset_board(self):
        with self.lock:
            self._stop_monitor()
            self.mode = "local"
            self.board = chess.Board()
            self.best_data = None
            self.dumb_turn_key = None
            if self.strategy == "dumb":
                self.dumb_left = 2
            self._reset_match_stats()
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
                self._live_synced = False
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
                elif path == "/api/strategy":
                    self._send_json(service.set_strategy(body.get("strategy", "best")))
                elif path == "/api/elo":
                    self._send_json(service.set_elo(body.get("elo")))
                elif path == "/api/opening":
                    self._send_json(service.set_opening(body.get("opening", "auto")))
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
                            t = (win32gui.GetWindowText(h) or "").lower()
                            if win32gui.IsWindowVisible(h) and ("checkpoint 64" in t or "chessmind ai" in t):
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
                                t = (win32gui.GetWindowText(h) or "").lower()
                                if not moved_done[0] and win32gui.IsWindowVisible(h) and ("checkpoint 64" in t or "chessmind ai" in t):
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
