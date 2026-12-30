"""Local 2D chessboard OCR using AndrewSpano/2d-chess-ocr ONNX models."""
from dataclasses import dataclass
from pathlib import Path
import threading
import urllib.request

import chess
import cv2
import numpy as np

from core.config import ROOT

MODELS_DIR = ROOT / "models"
MEDIUM_MODEL = MODELS_DIR / "yolo26m-finetuned.onnx"
NANO_MODEL = MODELS_DIR / "yolo26n-finetuned.onnx"
HF_BASE = "https://huggingface.co/AndrewSpano/2d-chess-ocr/resolve/main/"

CLASS_NAMES = {
    0: "chessboard",
    1: "black_pawn", 2: "black_rook", 3: "black_bishop",
    4: "black_knight", 5: "black_king", 6: "black_queen",
    7: "white_pawn", 8: "white_rook", 9: "white_bishop",
    10: "white_knight", 11: "white_king", 12: "white_queen",
    13: "rank_one_id", 14: "last_move_start_tile", 15: "last_move_end_tile",
}
PIECE_TO_FEN = {
    "black_pawn": "p", "black_rook": "r", "black_bishop": "b",
    "black_knight": "n", "black_king": "k", "black_queen": "q",
    "white_pawn": "P", "white_rook": "R", "white_bishop": "B",
    "white_knight": "N", "white_king": "K", "white_queen": "Q",
}

_SESSION_LOCK = threading.Lock()
_SESSION = None


@dataclass(frozen=True)
class OCRResult:
    board_fen: str
    flipped: bool | None
    turn: str | None
    board_conf: float
    turn_conf: float
    board_xyxy: tuple[float, float, float, float]


def ensure_model(path=MEDIUM_MODEL):
    if path.is_file():
        return path
    if NANO_MODEL.is_file():
        return NANO_MODEL
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    urllib.request.urlretrieve(HF_BASE + path.name, str(tmp))
    tmp.replace(path)
    return path


def _get_session():
    global _SESSION
    with _SESSION_LOCK:
        if _SESSION is not None:
            return _SESSION
        import onnxruntime as ort
        model_path = ensure_model()
        _SESSION = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
        return _SESSION


def _infer_boxes(image, conf=0.25):
    sess = _get_session()
    h, w = image.shape[:2]
    if h < 120 or w < 120:
        return []
    scale = min(640.0 / w, 640.0 / h)
    nw, nh = int(round(w * scale)), int(round(h * scale))
    resized = cv2.resize(image[:, :, :3], (nw, nh), interpolation=cv2.INTER_LINEAR)
    dw, dh = (640 - nw) / 2.0, (640 - nh) / 2.0
    top, bottom = int(round(dh - 0.1)), int(round(dh + 0.1))
    left, right = int(round(dw - 0.1)), int(round(dw + 0.1))
    padded = cv2.copyMakeBorder(resized, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(114, 114, 114))
    blob = np.ascontiguousarray(padded[:, :, ::-1].transpose(2, 0, 1), dtype=np.float32) / 255.0
    raw = sess.run(None, {"images": blob[None]})[0][0]
    boxes = []
    for x1, y1, x2, y2, score, cls_id in raw:
        if float(score) >= conf:
            boxes.append({
                "class_id": int(cls_id),
                "conf": float(score),
                "xyxy": (
                    (float(x1) - left) / scale,
                    (float(y1) - top) / scale,
                    (float(x2) - left) / scale,
                    (float(y2) - top) / scale,
                ),
            })
    return boxes


def _build_fen(grid, flipped):
    rows = range(7, -1, -1) if flipped else range(8)
    cols = range(7, -1, -1) if flipped else range(8)
    ranks = []
    for r in rows:
        rank_str = ""
        empty = 0
        for c in cols:
            cell = grid[r][c]
            if cell is None:
                empty += 1
            else:
                if empty:
                    rank_str += str(empty)
                    empty = 0
                rank_str += PIECE_TO_FEN[cell[0]]
        if empty:
            rank_str += str(empty)
        ranks.append(rank_str)
    return "/".join(ranks)


def read_board(image, conf=0.25):
    """Extract board FEN, orientation, and last-move turn from a BGR screenshot."""
    if image is None:
        return None
    boxes = _infer_boxes(image, conf=conf)
    boards = [b for b in boxes if b["class_id"] == 0]
    if not boards:
        return None
    board = max(boards, key=lambda b: (b["xyxy"][2] - b["xyxy"][0]) * (b["xyxy"][3] - b["xyxy"][1]))
    bx1, by1, bx2, by2 = board["xyxy"]
    bw, bh = bx2 - bx1, by2 - by1
    if bw < 160 or bh < 160:
        return None

    pieces = [b for b in boxes if 1 <= b["class_id"] <= 12]
    rank1s = [b for b in boxes if b["class_id"] == 13]
    lmes = [b for b in boxes if b["class_id"] == 15]

    grid = [[None] * 8 for _ in range(8)]
    for p in pieces:
        cx = (p["xyxy"][0] + p["xyxy"][2]) / 2.0
        cy = (p["xyxy"][1] + p["xyxy"][3]) / 2.0
        if bx1 <= cx <= bx2 and by1 <= cy <= by2:
            col = max(0, min(7, int((cx - bx1) / (bw / 8.0))))
            row = max(0, min(7, int((cy - by1) / (bh / 8.0))))
            if grid[row][col] is None or p["conf"] > grid[row][col][1]:
                grid[row][col] = (CLASS_NAMES[p["class_id"]], p["conf"])

    flipped = None
    if rank1s:
        best_r1 = max(rank1s, key=lambda b: b["conf"])
        r1_cy = (best_r1["xyxy"][1] + best_r1["xyxy"][3]) / 2.0
        flipped = r1_cy < ((by1 + by2) / 2.0)

    turn = None
    turn_conf = 0.0
    if lmes:
        best_lme = max(lmes, key=lambda b: b["conf"])
        lx1, ly1, lx2, ly2 = best_lme["xyxy"]
        best_piece = None
        for p in pieces:
            cx = (p["xyxy"][0] + p["xyxy"][2]) / 2.0
            cy = (p["xyxy"][1] + p["xyxy"][3]) / 2.0
            if lx1 <= cx <= lx2 and ly1 <= cy <= ly2:
                if best_piece is None or p["conf"] > best_piece["conf"]:
                    best_piece = p
        if best_piece is not None:
            # CLASS_NAMES 1..6 are black pieces, 7..12 are white pieces; lme marks the side that just moved.
            turn = "w" if best_piece["class_id"] <= 6 else "b"
            turn_conf = (best_lme["conf"] + best_piece["conf"]) / 2.0

    fen = _build_fen(grid, bool(flipped))
    return OCRResult(
        board_fen=fen,
        flipped=flipped,
        turn=turn,
        board_conf=board["conf"],
        turn_conf=turn_conf,
        board_xyxy=board["xyxy"],
    )


def _infer_castling(board):
    rights = ""
    if board.piece_at(chess.E1) == chess.Piece(chess.KING, chess.WHITE):
        if board.piece_at(chess.H1) == chess.Piece(chess.ROOK, chess.WHITE):
            rights += "K"
        if board.piece_at(chess.A1) == chess.Piece(chess.ROOK, chess.WHITE):
            rights += "Q"
    if board.piece_at(chess.E8) == chess.Piece(chess.KING, chess.BLACK):
        if board.piece_at(chess.H8) == chess.Piece(chess.ROOK, chess.BLACK):
            rights += "k"
        if board.piece_at(chess.A8) == chess.Piece(chess.ROOK, chess.BLACK):
            rights += "q"
    return rights or "-"


def board_from_ocr(ocr, fallback_white=True, fallback_turn=None):
    """Build a valid chess.Board from an OCRResult, or return None if invalid."""
    if ocr is None:
        return None
    turn_char = ocr.turn or fallback_turn or ("w" if fallback_white else "b")
    try:
        base = chess.Board(f"{ocr.board_fen} {turn_char} - - 0 1")
        castling = _infer_castling(base)
        board = chess.Board(f"{ocr.board_fen} {turn_char} {castling} - 0 1")
        if board.is_valid():
            return board
    except ValueError:
        pass
    return None


def step_by_ocr(prev_board, ocr_fen):
    """Find a unique 1-ply or 2-ply legal move sequence from prev_board matching ocr_fen."""
    if prev_board is None or not ocr_fen:
        return None
    if prev_board.board_fen() == ocr_fen:
        return []
    matches_1 = []
    temp = prev_board.copy(stack=False)
    for move in prev_board.legal_moves:
        temp.push(move)
        if temp.board_fen() == ocr_fen:
            matches_1.append(move)
        temp.pop()
    if len(matches_1) == 1:
        return [matches_1[0]]
    matches_2 = {}
    for m1 in prev_board.legal_moves:
        temp.push(m1)
        for m2 in temp.legal_moves:
            temp.push(m2)
            if temp.board_fen() == ocr_fen:
                matches_2[temp.board_fen() + temp.ep_square.__repr__()] = [m1, m2]
                if len(matches_2) > 1:
                    temp.pop()
                    temp.pop()
                    return None
            temp.pop()
        temp.pop()
    if len(matches_2) == 1:
        return next(iter(matches_2.values()))
    return None
