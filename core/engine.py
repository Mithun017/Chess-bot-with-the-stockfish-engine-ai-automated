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


def limits(cfg):
    free = psutil.virtual_memory().available // (1024 * 1024)
    threads = cfg['threads'] or min(4, max(1, (os.cpu_count() or 2) // 4))
    return {"Threads": min(threads, os.cpu_count() or 1),
            "Hash": max(16, min(cfg['hash'], free // 5))}


def connect(cfg):
    engine = chess.engine.SimpleEngine.popen_uci(str(binary(cfg)), timeout=15,
                                                creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        engine.configure(limits(cfg))
        engine.ping()
        return engine
    except Exception:
        engine.close()
        raise


def search(engine, board, mode, target, cancelled):
    seconds = {"Fast": .5, "Balanced": 1.6, "Deep": 7.0}[mode]
    depth = target if mode != 'Deep' else target + 6
    start = time.monotonic()
    with engine.analysis(board, chess.engine.Limit(time=seconds, depth=depth), multipv=3) as stream:
        for _ in stream:
            if cancelled.is_set():
                stream.stop()
                return [], 0
        lines = []
        for row in stream.multipv:
            if row.get('pv') and 'score' in row:
                score = row['score'].pov(board.turn)
                lines.append(Line(tuple(row['pv']), score.score(mate_score=100000), score.mate(), row['depth']))
    if not lines:
        raise RuntimeError("No legal engine continuation.")
    return lines, time.monotonic() - start


class Engine(QObject):
    result = pyqtSignal(int, object, float)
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

    def submit(self, board, mode):
        with self.cv:
            self.cancel()
            self.cancelled = threading.Event()
            self.pending = self.generation, board.copy(), mode, self.cancelled
            self.cv.notify()
            return self.generation

    def run(self):
        try:
            while True:
                with self.cv:
                    self.cv.wait_for(lambda: self.pending or self.closing)
                    if self.closing:
                        return
                    token, board, mode, flag = self.pending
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
