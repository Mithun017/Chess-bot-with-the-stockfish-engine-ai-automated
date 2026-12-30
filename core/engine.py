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


def search(engine, board, mode, target, cancelled, count=3):
    seconds = {"Fast": .45, "Balanced": 2.0, "Deep": 7.0}[mode]
    extra_depth = 6 if mode == 'Deep' else (3 if mode == 'Balanced' else 0)
    return analyse(engine, board, seconds, target + extra_depth, cancelled, count=count)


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
