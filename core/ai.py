"""Asynchronous NVIDIA NIM chess coach combined with Stockfish analysis."""
import json
import os
import threading
import urllib.error
import urllib.request

import chess
from PyQt6.QtCore import QObject, pyqtSignal

NVIDIA_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
DEFAULT_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"
DEFAULT_KEY = ""


def _recent_pgn(board, limit=10):
    temp = chess.Board()
    pairs = []
    start = max(0, len(board.move_stack) - limit)
    for idx, move in enumerate(board.move_stack):
        san = temp.san(move)
        if idx >= start:
            if temp.turn == chess.WHITE:
                pairs.append(f"{temp.fullmove_number}. {san}")
            elif not pairs:
                pairs.append(f"{temp.fullmove_number}... {san}")
            else:
                pairs[-1] = f"{pairs[-1]} {san}"
        temp.push(move)
    return " ".join(pairs) or "Starting position"


def _eval_text(cp, mate):
    if mate is not None:
        return f"Mate in {abs(mate)}" if mate > 0 else f"Opponent mates in {abs(mate)}"
    return f"{cp / 100:+.2f}"


def request_advice(board, best_line, cfg, timeout=4.5):
    api_key = cfg.get("nvidia_api_key") or os.getenv("NVIDIA_API_KEY") or DEFAULT_KEY
    model = cfg.get("nvidia_model") or DEFAULT_MODEL
    if not api_key:
        return ""
    from core.coach import win_probs, material_summary, game_phase, king_status
    move = best_line.pv[0]
    san = board.san(move)
    pv_san = board.variation_san(best_line.pv[:5])
    side_name = "White" if board.turn == chess.WHITE else "Black"
    score = _eval_text(best_line.cp, best_line.mate)
    wp, dp, lp = win_probs(best_line.cp, best_line.mate, best_line.wdl, True)
    mat = material_summary(board, board.turn)
    phase = game_phase(board)
    ks = king_status(board, board.turn)
    prompt = (
        f"Side to move: {side_name} ({phase})\n"
        f"Win/Draw/Loss: {wp}% / {dp}% / {lp}% | {mat} | {ks}\n"
        f"Recent moves: {_recent_pgn(board)}\n"
        f"FEN: {board.fen()}\n"
        f"Stockfish best move: {san} ({chess.square_name(move.from_square)} to {chess.square_name(move.to_square)})\n"
        f"Eval: {score} (depth {best_line.depth})\n"
        f"Top line: {pv_san}\n"
        "In 1-2 short, crisp sentences (max 28 words, plain text, no filler), state the exact tactical or positional reason for this move."
    )
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "You are a concise chess coach. Explain moves clearly in 1-2 short sentences (under 28 words) with no markdown, bullets, or filler.",
            },
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 72,
        "temperature": 0.2,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    req = urllib.request.Request(
        NVIDIA_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    content = (data.get("choices") or [{}])[0].get("message", {}).get("content") or ""
    text = " ".join(content.strip().split())
    if len(text) > 190:
        cut = text[:190]
        last_dot = max(cut.rfind("."), cut.rfind("!"))
        text = cut[:last_dot + 1].strip() if last_dot >= 45 else (cut.rsplit(" ", 1)[0].rstrip(",;:") + "...")
    return text


class Advisor(QObject):
    ready = pyqtSignal(int, str)

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.cv = threading.Condition()
        self.pending = None
        self.closing = False
        self.generation = 0
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.worker.start()

    def cancel(self):
        with self.cv:
            self.generation += 1
            self.pending = None

    def submit(self, token, board, best_line):
        with self.cv:
            self.generation += 1
            self.pending = (token, self.generation, board.copy(), best_line)
            self.cv.notify()

    def run(self):
        while True:
            with self.cv:
                self.cv.wait_for(lambda: self.pending is not None or self.closing)
                if self.closing:
                    return
                token, gen, board, best_line = self.pending
                self.pending = None
            try:
                text = request_advice(board, best_line, self.cfg)
            except (OSError, urllib.error.URLError, ValueError, KeyError, TimeoutError):
                text = ""
            if text and gen == self.generation and not self.closing:
                self.ready.emit(token, text)

    def shutdown(self):
        with self.cv:
            self.closing = True
            self.pending = None
            self.cv.notify()
        self.worker.join(2)
