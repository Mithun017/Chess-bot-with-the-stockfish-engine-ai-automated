"""One UCI process, one active search and at most one pending position."""
import os
import subprocess
import threading
import time
from dataclasses import dataclass

import chess.engine
import psutil
from PyQt6.QtCore import QObject, pyqtSignal

from core.config import binary


@dataclass(frozen=True)
class Line:
    pv: tuple
    cp: int
    mate: int | None
    depth: int
    wdl: tuple[int, int, int] | None = None


def limits(cfg):
    free = psutil.virtual_memory().available // (1024 * 1024)
    threads = cfg['threads'] or min(8, max(2, (os.cpu_count() or 4) // 2))
    return {"Threads": min(threads, os.cpu_count() or 1),
            "Hash": max(16, min(cfg['hash'], free // 5))}


def connect(cfg):
    engine = chess.engine.SimpleEngine.popen_uci(str(binary(cfg)), timeout=15,
                                                creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        cfg_opts = limits(cfg)
        if "UCI_ShowWDL" in engine.options:
            cfg_opts["UCI_ShowWDL"] = True
        engine.configure(cfg_opts)
        engine.ping()
        return engine
    except Exception:
        engine.close()
        raise


def analyse(engine, board, seconds, depth, cancelled, count=3, roots=None):
    start = time.monotonic()
    with engine.analysis(board, chess.engine.Limit(time=seconds, depth=depth),
                         multipv=count,root_moves=roots) as stream:
        for _ in stream:
            if cancelled.is_set():
                stream.stop()
                return [], 0
        lines = []
        for row in stream.multipv:
            if row.get('pv') and 'score' in row:
                score = row['score'].pov(board.turn)
                wdl_obj = row.get('wdl')
                wdl = None
                if wdl_obj is not None:
                    pw = wdl_obj.pov(board.turn)
                    wdl = (int(pw.wins), int(pw.draws), int(pw.losses))
                lines.append(Line(tuple(row['pv']), score.score(mate_score=100000), score.mate(), row['depth'], wdl))
    if not lines:
        raise RuntimeError("No legal engine continuation.")
    return lines, time.monotonic() - start


ELO_MIN = 200
ELO_MAX = 3200
UCI_ELO_MIN = 1320
UCI_ELO_MAX = 3190
_PIECE_VALUES = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
}


def search(engine, board, mode, target, cancelled, count=3):
    seconds = {"Fast": .45, "Balanced": 2.0, "Deep": 7.0}[mode]
    extra_depth = 6 if mode == 'Deep' else (3 if mode == 'Balanced' else 0)
    return analyse(engine, board, seconds, target + extra_depth, cancelled, count=count)


def clamp_elo(elo):
    """Clamp target ELO to 200-3200, or return None for Max strength."""
    if elo is None:
        return None
    return max(ELO_MIN, min(ELO_MAX, int(elo)))


def set_strength(engine, elo=None):
    """Configure Stockfish UCI_LimitStrength and UCI_Elo (1320-3190) or unlimited full strength."""
    opts = getattr(engine, "options", {})
    if "UCI_LimitStrength" not in opts:
        return
    target = clamp_elo(elo)
    if target is None:
        engine.configure({"UCI_LimitStrength": False})
    else:
        uci_elo = max(UCI_ELO_MIN, min(UCI_ELO_MAX, target))
        cfg = {"UCI_LimitStrength": True}
        if "UCI_Elo" in opts:
            cfg["UCI_Elo"] = uci_elo
        engine.configure(cfg)


def _pick_low_elo_line(lines, target_elo):
    """Select an ELO-appropriate move for sub-1320 ratings (200-1319) using multi-PV ranking."""
    if len(lines) <= 1:
        return lines[0]
    best = lines[0]
    frac = max(0.0, min(1.0, (UCI_ELO_MIN - target_elo) / float(UCI_ELO_MIN - ELO_MIN)))
    min_drop = int(20 + 180 * frac)
    max_drop = int(110 + 750 * frac)
    # Allow novice blunders at <= 500 ELO while avoiding obvious self-mates above that when safer errors exist.
    non_mate = [
        ln for ln in lines[1:]
        if not (ln.mate is not None and ln.mate < 0 and (best.mate is None or best.mate >= 0))
    ]
    pool = non_mate if (non_mate and target_elo > 500) else lines[1:]
    cands = [ln for ln in pool if min_drop <= (best.cp - ln.cp) <= max_drop]
    if cands:
        idx = min(len(cands) - 1, int(round(frac * (len(cands) - 1))))
        return cands[idx]
    idx = min(len(pool) - 1, int(round(frac * 0.85 * (len(pool) - 1))))
    return pool[idx]


def play_elo(engine, board, seconds, elo, cancelled):
    """Select an ELO-calibrated move (200-3200 or Max), then score that move cleanly for display."""
    if cancelled.is_set():
        return [], 0.0
    target = clamp_elo(elo)
    if target is None:
        return analyse(engine, board, seconds, 24, cancelled, count=1)

    start = time.monotonic()
    if target < UCI_ELO_MIN:
        set_strength(engine, None)
        count = min(20, max(1, board.legal_moves.count()))
        lines, _ = analyse(engine, board, min(max(seconds, 0.12), 0.28), 7, cancelled, count=count)
        if cancelled.is_set() or not lines:
            return [], 0.0
        picked = _pick_low_elo_line(lines, target)
        scored, _ = analyse(engine, board, 0.18, 10, cancelled, count=1, roots=[picked.pv[0]])
        return scored, time.monotonic() - start

    set_strength(engine, target)
    try:
        res = engine.play(board, chess.engine.Limit(time=min(max(seconds, 0.12), 0.35)))
    finally:
        try:
            set_strength(engine, None)
        except Exception:
            pass
    if cancelled.is_set() or res is None or res.move is None:
        return [], 0.0
    lines, _ = analyse(engine, board, min(seconds, 0.25), 10, cancelled, count=1, roots=[res.move])
    return lines, time.monotonic() - start


def _material_balance(board, color):
    total = 0
    for pt, val in _PIECE_VALUES.items():
        total += val * (len(board.pieces(pt, color)) - len(board.pieces(pt, not color)))
    return total


def is_sacrifice(board, move, reply=None):
    """Return True if playing move puts material at risk on enemy-controlled squares or over 1 reply."""
    piece = board.piece_at(move.from_square)
    if piece is None:
        return False
    moving_val = _PIECE_VALUES.get(piece.piece_type, 0)
    captured = board.piece_at(move.to_square)
    cap_val = 1 if board.is_en_passant(move) else (_PIECE_VALUES.get(captured.piece_type, 0) if captured else 0)
    after = board.copy(stack=False)
    after.push(move)
    enemy = not board.turn
    # Direct material sacrifice onto an enemy square with legal capture losing material unless countered.
    legal_captures = [r for r in after.legal_moves if r.to_square == move.to_square]
    if moving_val - cap_val >= 1 and legal_captures:
        attackers = [
            _PIECE_VALUES.get(after.piece_type_at(r.from_square), 9)
            for r in legal_captures
        ]
        cheapest_attacker = min(attackers)
        defended = after.is_attacked_by(board.turn, move.to_square)
        if (not defended and moving_val > cap_val) or cheapest_attacker < moving_val:
            return True
    # Temporary tactical sacrifice over the first opponent reply in the PV.
    if reply is not None and reply in after.legal_moves:
        after_reply = after.copy(stack=False)
        after_reply.push(reply)
        if _material_balance(after_reply, board.turn) <= _material_balance(board, board.turn) - 1:
            return True
    return False


def _is_sacrifice(board, line):
    return is_sacrifice(board, line.pv[0], line.pv[1] if len(line.pv) >= 2 else None)


def pick_strategy_line(board, lines, strategy="best"):
    """Select the engine line matching 'best', 'sacrifice', or 'dumb' strategy."""
    if not lines:
        raise RuntimeError("No legal engine continuation.")
    best = lines[0]
    if strategy == "sacrifice":
        for line in lines:
            if not _is_sacrifice(board, line):
                continue
            winning = (line.mate is not None and line.mate > 0) or (
                line.cp >= 80 and (best.mate is None or best.mate > 3) and (best.cp - line.cp <= 180 or line.cp >= 300)
            )
            if winning:
                return line, "Winning Sacrifice"
        return best, "Best Move"
    if strategy == "dumb":
        if len(lines) == 1:
            return best, "Play Dumb"
        non_losing = [
            ln for ln in lines[1:]
            if not (ln.mate is not None and ln.mate < 0 and (best.mate is None or best.mate >= 0))
        ]
        pool = non_losing or lines[1:]
        sweet = [ln for ln in pool if 120 <= (best.cp - ln.cp) <= 500]
        if sweet:
            return sweet[-1], "Play Dumb"
        inaccurate = [ln for ln in pool if (best.cp - ln.cp) >= 60]
        if inaccurate:
            return inaccurate[-1], "Play Dumb"
        return pool[-1], "Play Dumb"
    return best, "Best Move"


def comparison(engine, board, lines, cancelled):
    """Screen legal moves, then recheck the weakest candidate beside the top choice."""
    best = lines[0]
    count = board.legal_moves.count()
    if count < 2:
        return None, None
    screen, _ = analyse(engine, board, .32, 7, cancelled, count)
    if cancelled.is_set():
        return None, None
    candidates = {line.pv[0]:line for line in screen+lines if line.pv[0]!=best.pv[0]}
    normal = next((line for line in lines[1:] if best.cp-line.cp<=90),None)
    others = [line for line in candidates.values() if line!=normal]
    if not others:
        return normal, None
    worst = min(others,key=lambda line:line.cp)
    pair,_ = analyse(engine, board, .16, 14, cancelled, 2, [best.pv[0],worst.pv[0]])
    scores = {line.pv[0]:line for line in pair}
    confirmed = scores.get(worst.pv[0])
    reference = scores.get(best.pv[0])
    if not confirmed or not reference or min(reference.cp,best.cp)-confirmed.cp<=200:
        return normal,None
    return normal,confirmed


class Engine(QObject):
    result = pyqtSignal(int, object, float)
    compared = pyqtSignal(int,object,object)
    status = pyqtSignal(str)
    error = pyqtSignal(int, str)

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.cv = threading.Condition()
        self.pending = self.engine = None
        self.cancelled = threading.Event()
        self.closing = False
        self.generation = 0
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.worker.start()

    def cancel(self):
        with self.cv:
            self.generation += 1
            self.pending = None
            self.cancelled.set()

    def submit(self, board, mode, compare=True):
        with self.cv:
            self.cancel()
            self.cancelled = threading.Event()
            self.pending = self.generation, board.copy(), mode, self.cancelled,compare
            self.cv.notify()
            return self.generation

    def run(self):
        try:
            while True:
                with self.cv:
                    self.cv.wait_for(lambda: self.pending or self.closing)
                    if self.closing:
                        return
                    token, board, mode, flag, compare = self.pending
                    self.pending = None
                try:
                    if not self.engine:
                        self.engine = connect(self.cfg)
                        self.status.emit(self.engine.id['name'] + " connected")
                    if flag.is_set():
                        continue
                    lines, duration = search(self.engine, board, mode, self.cfg["depth"], flag)
                    if not flag.is_set():
                        self.result.emit(token, lines, duration)
                        if compare and not flag.is_set():
                            normal, bad = comparison(self.engine,board,lines,flag)
                            if not flag.is_set():
                                self.compared.emit(token,normal,bad)
                except Exception as exc:
                    self.disconnect()
                    self.status.emit("Engine offline")
                    self.error.emit(token, str(exc))
        finally:
            self.disconnect()

    def disconnect(self):
        if self.engine:
            try:
                self.engine.quit()
            except Exception:
                self.engine.close()
            self.engine = None

    def shutdown(self):
        with self.cv:
            self.cancel()
            self.closing = True
            self.cv.notify()
        self.worker.join(3)
        if self.worker.is_alive() and self.engine:
            self.engine.close()
            self.worker.join(2)
