"""Read only verified practice documents. Rebuild every position from legal history."""
import logging
import re
import threading
import time
from urllib.parse import urlsplit, parse_qs

import chess
import cv2
import mss
import numpy as np
import psutil
import win32gui
import win32process
from PyQt6.QtCore import QObject, pyqtSignal


def page_type(exe, url, title):
    if exe.lower() not in ("msedge.exe", "chrome.exe") or "chess.com" not in title.lower():
        return None

    page = urlsplit(url)

    if page.scheme != "https" or page.netloc not in ("www.chess.com", "chess.com"):
        return None

    if (re.fullmatch(r"/play/(?:computer|bots)(?:/[A-Za-z0-9_.-]+)*/?", page.path)
            and re.search(r'\b(computer|bots?|coach)\b', title, re.I)):
        return "bot"

    if re.fullmatch(r"/classroom(?:/[A-Za-z0-9_-]+)?/?", page.path) and "classroom" in title.lower():
        return "classroom"

    if (re.fullmatch(r"/play(?:/online(?:/[A-Za-z0-9_.-]+)*)?/?", page.path)
            or re.fullmatch(r"/game(?:/live|/daily)?/[A-Za-z0-9_.-]+/?", page.path)):
        return "online"

    return None

def supported_page(exe, url, title):
    return page_type(exe,url,title) is not None


ENDED = {"game over","play again","rematch","checkmate","stalemate","1-0","0-1","1/2-1/2","½-½"}


def verified(exe, url, title, labels):
    words = {s.lower().strip() for s in labels}
    if words & (ENDED | {"rated","tournament"}):
        return False
    return (page_type(exe,url,title) == "bot" and "resign" in words
            and any(re.search(r'\b(bot|bots|computer)\b',s) for s in words))


FIGURINES = str.maketrans({
    "♔": "K", "♚": "K", "♕": "Q", "♛": "Q", "♖": "R", "♜": "R",
    "♗": "B", "♝": "B", "♘": "N", "♞": "N", "♙": "", "♟": "",
    "\u200b": "", "\u200c": "", "\u200d": "", "\ufeff": "", "\ufe0e": "", "\ufe0f": "", "\xa0": " ",
})
PIECE_WORDS = {"king": "K", "queen": "Q", "rook": "R", "bishop": "B", "knight": "N", "pawn": ""}
PIECE_LETTERS = {"k": "K", "q": "Q", "r": "R", "b": "B", "n": "N"}
MOVE_RE = re.compile(r"(?:[KQRBN]?[a-h1-8]{0,2}x?[a-h][1-8](?:=?[QRBN])?|[O0]-[O0](?:-[O0])?)[+#]?[!?]*")
_INTERSTITIAL_RE = re.compile(r"(?:\d+:\d+(?:\.\d+)?|\d+(?:\.\d+)?s|[+-]\d+(?:\.\d+)?|\.\.\.|[!?]+|\(?i\)?)")
_ANNOTATION_WORDS = {
    "i", "info", "en passant", "brilliant", "great", "best", "excellent", "good",
    "book", "inaccuracy", "mistake", "blunder", "miss", "forced", "interesting", "dubious",
}


def _normalize_move(token, after_piece=False):
    if not token:
        return ""
    low = token.lower()
    if low in PIECE_LETTERS:
        return PIECE_LETTERS[low]
    if low == "p":
        return ""
    if re.fullmatch(r"[o0]-[o0](?:-[o0])?[+#!?]*", low):
        return token.upper().replace("0", "O")
    # Chess.com icon font maps white pieces to lowercase (e.g. 'nc3', 'bc4', 'qh3').
    # Only promote leading lowercase piece letter when not already preceded by a standalone piece token (e.g. 'n' + 'bd2' -> 'Nbd2').
    if not after_piece:
        if re.fullmatch(r"[kqrn][a-h1-8]{0,2}x?[a-h][1-8](?:=?[qrbnQRBN])?[+#!?]*", token):
            token = token[0].upper() + token[1:]
        elif re.fullmatch(r"b(?:[a-h1-8]?x?[a-h][1-8]|[a-h][1-8])(?:=?[qrbnQRBN])?[+#!?]*", token):
            # 'b4' or 'bxa3'/'bxc4' is a pawn move; 'bc4', 'bb5+', 'b1c3', 'bxf7+' is a Bishop move.
            if len(token) >= 3:
                if token[1] in "abcdefhg" and token[1] != "x":
                    token = "B" + token[1:]
                elif token[1] == "x" and len(token) >= 4 and token[2] not in "ac":
                    token = "B" + token[1:]
                elif len(token) >= 4 and token[1] in "12345678":
                    token = "B" + token[1:]
    token = re.sub(r"=([qrbn])", lambda m: "=" + m.group(1).upper(), token)
    return token


def _clean_label(text, after_piece=False):
    cleaned = "".join(ch for ch in text.translate(FIGURINES) if ch.isascii()).strip()
    if cleaned.lower() in PIECE_WORDS:
        return PIECE_WORDS[cleaned.lower()]
    if cleaned.lower() == "p":
        return ""
    cleaned = re.sub(
        r"\b(?:white|black)\s+(king|queen|rook|bishop|knight|pawn)\b",
        lambda m: PIECE_WORDS[m.group(1).lower()],
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(
        r"\b(king|queen|rook|bishop|knight)\s+([a-h1-8x+=#!?-]+)\b",
        lambda m: PIECE_WORDS[m.group(1).lower()] + m.group(2),
        cleaned,
        flags=re.I,
    )
    if re.fullmatch(r"[KQRBNkqrnb]\s+\S+", cleaned):
        cleaned = re.sub(r"\s+", "", cleaned)
    return _normalize_move(cleaned, after_piece=after_piece)


def _expand_labels(labels):
    expanded = []
    for raw in labels:
        after_piece = bool(expanded and expanded[-1] in ("K", "Q", "R", "B", "N"))
        text = _clean_label(raw, after_piece=after_piece)
        if not text:
            continue
        m = re.fullmatch(r"(\d+\.)\s*(\S+)", text)
        if m:
            rest = _normalize_move(m.group(2))
            if rest in ("K", "Q", "R", "B", "N") or MOVE_RE.fullmatch(rest):
                expanded.extend((m.group(1), rest))
                continue
        expanded.append(text)
    return expanded


def _find_move_start(cleaned):
    for target_num in ("1.", None):
        for i, s in enumerate(cleaned):
            if not re.fullmatch(r"\d+\.", s):
                continue
            if target_num is not None and s != target_num:
                continue
            for nxt in cleaned[i + 1:i + 5]:
                if nxt in ("K", "Q", "R", "B", "N") or MOVE_RE.fullmatch(nxt):
                    return i
                if re.fullmatch(r"\d+\.", nxt):
                    break
    return next((i for i, s in enumerate(cleaned) if re.fullmatch(r"\d+\.", s)), None)


_TRAILING_UI = ENDED | {
    "resign", "abort", "undo", "show hint", "share", "play bots", "analysis",
    "participants", "games", "explore", "room", "chat", "notes", "draw",
}


def notation(labels):
    """Only accept a contiguous numbered main line, including offscreen scroll rows."""
    cleaned = _expand_labels(labels)
    start = _find_move_start(cleaned)
    if start is None:
        return None
    tokens = []
    pending_piece = ""
    pending_promo = ""
    for i in range(start, len(cleaned)):
        text = cleaned[i]
        if not text:
            continue
        if pending_promo:
            if text in ("Q", "R", "B", "N"):
                tokens.append((pending_promo + text).rstrip("!?"))
                pending_promo = ""
                continue
            if MOVE_RE.fullmatch(pending_promo + text):
                tokens.append((pending_promo + text).rstrip("!?"))
                pending_promo = ""
                continue
            pending_promo = ""
        if re.fullmatch(r"\d+\.",text):
            pending_piece = ""
            if len(tokens)%2 or int(text[:-1]) != len(tokens)//2+1:
                raise ValueError("Incomplete move list. Return to the latest move.")
        elif text in ("K","Q","R","B","N"):
            pending_piece = text
        elif re.fullmatch(r"[a-h1-8x]+=", text):
            pending_promo = text
            pending_piece = ""
        elif tokens and text in ("+", "#"):
            if not tokens[-1].endswith(("+", "#")):
                tokens[-1] += text
        elif MOVE_RE.fullmatch(pending_piece + text):
            tokens.append((pending_piece + text).rstrip("!?"))
            pending_piece = ""
        elif MOVE_RE.fullmatch(text):
            tokens.append(text.rstrip("!?"))
            pending_piece = ""
        elif tokens:
            nxt_num = f"{len(tokens) // 2 + 1}."
            lookahead = cleaned[i + 1:i + 11]
            def _next_is_move(items):
                for j, x in enumerate(items[:4]):
                    if MOVE_RE.fullmatch(x):
                        return True
                    if x in ("K", "Q", "R", "B", "N") and j + 1 < len(items) and MOVE_RE.fullmatch(x + items[j + 1]):
                        return True
                    if re.fullmatch(r"\d+\.", x):
                        return False
                return False
            low = text.lower()
            if low in _TRAILING_UI:
                break
            if (len(tokens) % 2 == 0 and nxt_num in lookahead) or (
                len(tokens) % 2 == 1 and _next_is_move(lookahead)
            ) or (
                _INTERSTITIAL_RE.fullmatch(text) and any(
                    MOVE_RE.fullmatch(x) or x in ("K", "Q", "R", "B", "N") or re.fullmatch(r"\d+\.", x)
                    for x in lookahead[:6]
                )
            ):
                continue
            if i > 0 and re.fullmatch(r"\d+\.", cleaned[i - 1]):
                logging.warning("notation stopped at %r in %r", text, cleaned[max(0, i - 3):i + 4])
            # Stop at trailing UI labels after the move list.
            break
        else:
            raise ValueError("Move list is still updating.")
    if not tokens:
        raise ValueError("Waiting for the next move.")
    return tokens


def _square_energy(frame, sq, white):
    h, w = frame.shape[:2]
    tw, th = w / 8.0, h / 8.0
    file, rank = chess.square_file(sq), chess.square_rank(sq)
    c = file if white else 7 - file
    r = 7 - rank if white else rank
    mx, my = max(3, int(tw * 0.16)), max(3, int(th * 0.16))
    x1, x2 = int(c * tw) + mx, int((c + 1) * tw) - mx
    y1, y2 = int(r * th) + my, int((r + 1) * th) - my
    if x2 <= x1 or y2 <= y1:
        return 0.0
    gray = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_32F).var())


def _candidates(board, token, frame_fn, white):
    out = []
    seen = set()
    bare_square = bool(re.fullmatch(r"[a-h][1-8][+#]?", token))
    if bare_square:
        try:
            m = board.parse_san(token)
            out.append(m)
            seen.add(m.uci())
        except ValueError:
            pass
    for piece in "KQRBN":
        try:
            m = board.parse_san(piece + token)
            if m.uci() not in seen:
                out.append(m)
                seen.add(m.uci())
        except ValueError:
            pass
    if not bare_square and not out:
        try:
            m = board.parse_san(token)
            out.append(m)
        except ValueError:
            pass
    if len(out) > 1 and frame_fn is not None:
        frame = frame_fn()
        if frame is not None:
            out.sort(key=lambda m: _square_energy(frame, m.from_square, white))
    return out


def _disambiguate(board, token, frame_fn, white):
    candidates = _candidates(board, token, frame_fn, white)
    return candidates[0] if candidates else None


def _solve_tokens(board, tokens, idx, frame_fn, white, budget, strict_pawn=False):
    if idx == len(tokens):
        return board
    if budget[0] <= 0 or board.is_game_over():
        return None
    budget[0] -= 1
    token = tokens[idx]
    bare_square = bool(re.fullmatch(r"[a-h][1-8][+#]?", token))
    candidates = []
    if not bare_square or strict_pawn:
        try:
            candidates = [board.parse_san(token)]
        except ValueError:
            pass
    if not candidates:
        candidates = _candidates(board, token, frame_fn, white)
    elif bare_square and strict_pawn:
        extra = [m for m in _candidates(board, token, frame_fn, white) if m not in candidates]
        candidates.extend(extra)
    for move in candidates:
        if not board.is_legal(move):
            continue
        nxt = board.copy()
        nxt.push(move)
        solved = _solve_tokens(nxt, tokens, idx + 1, frame_fn, white, budget, strict_pawn)
        if solved is not None:
            return solved
    return None


def _history_matches_tokens(tokens, move_stack):
    if not move_stack:
        return True
    if len(tokens) < len(move_stack):
        return False
    probe = chess.Board()
    for mv, raw_tok in zip(move_stack, tokens):
        if mv not in probe.legal_moves:
            return False
        san = probe.san(mv).rstrip("+#!?")
        tok = (raw_tok or "").rstrip("+#!?")
        if tok != san and not (san and san[0] in "KQRBN" and tok == san[1:]):
            return False
        probe.push(mv)
    return True


def replay(tokens, frame_fn=None, white=True, prev=None):
    strict_pawn = any(t and t[0] in "KQRBN" for t in tokens)
    if (
        prev is not None
        and len(tokens) >= len(prev.move_stack)
        and _history_matches_tokens(tokens, prev.move_stack)
    ):
        solved = _solve_tokens(prev.copy(), tokens, len(prev.move_stack), frame_fn, white, [400], strict_pawn)
        if solved is not None:
            return solved
    solved = _solve_tokens(chess.Board(), tokens, 0, frame_fn, white, [800], strict_pawn)
    if solved is None:
        raise ValueError("Incomplete or invalid move history.")
    return solved


def explorer_moves(link):
    parsed = urlsplit(link)
    if parsed.scheme!="https" or parsed.netloc!="www.chess.com" or parsed.path!="/analysis/explorer":
        return None
    query = parse_qs(parsed.query,keep_blank_values=True)
    if "moveList" not in query:
        return None
    moves = query["moveList"][0].split()
    if query.get("ply") != [str(len(moves))]:
        raise ValueError("Return to the latest move to reconnect.")
    return moves


def _validate_page_controls(exe, url, title, rows, kind):
    if page_type(exe, url, title) != kind:
        raise ValueError("Focus the matching Chess.com practice page.")
    visible = {name.lower() for name, _, _, _, hidden, _ in rows if not hidden}
    if visible & (ENDED - {"1-0", "0-1", "1/2-1/2", "½-½"}) or (visible & ENDED and "resign" not in visible):
        raise ValueError("Game finished. Choose Rematch or New Bot on Chess.com.")
    if kind != "online" and (visible & {"rated", "tournament"}):
        raise ValueError("Unsupported game.")
    if kind == "bot":
        if not verified(exe, url, title, visible) or "play bots" not in visible:
            raise ValueError("Start a game in Play Bots. Waiting for active game controls.")
        if not any(name.lower() == "resign" and typ == 50000 and not hidden for name, _, _, typ, hidden, _ in rows):
            raise ValueError("Waiting for active bot controls.")
    elif kind == "classroom":
        if not {"analysis", "participants"} <= visible or "resign" in visible:
            raise ValueError("Open a Classroom room and select Analysis.")
    elif kind == "online":
        if not any(name.lower() in ("resign", "abort") and typ == 50000 and not hidden for name, _, _, typ, hidden, _ in rows):
            raise ValueError("Start a game in Play Online. Waiting for active game controls.")
    else:
        raise ValueError("Unsupported Chess.com page type.")
    return visible


def position(exe,url,title,rows,kind,frame_fn=None,white=True,prev=None):
    visible = _validate_page_controls(exe, url, title, rows, kind)
    explorer = None
    for name, _, _, _, _, link in rows:
        if "explorer" in name.lower() and link:
            try:
                explorer = explorer_moves(link)
            except ValueError:
                explorer = None
            break
    texts = []
    for name,_,_,typ,_,_ in rows:
        if typ==50000 and name.lower() in ("resign","abort"):
            break
        if typ==50020 and name:
            texts.append(name)
    if kind=="bot" and "Play Bots" in texts:
        idx = texts.index("Play Bots")
        if any(re.fullmatch(r"\d+\.", t.strip()) for t in texts[idx + 1:]):
            texts = texts[idx + 1:]
    if kind=="classroom":
        # Read the first numbered line, excluding analysis tabs and controls.
        start = next((i for i,t in enumerate(texts) if t=="1."),None)
        if start is None:
            raise ValueError("Make the first move in a standard Classroom game.")
        texts = texts[start:]
        for i,word in enumerate(texts):
            if word.lower() in {"analysis","games","explore","participants","room","chat","notes"}:
                texts = texts[:i]
                break
    listed = None
    try:
        listed = notation(texts)
    except ValueError:
        if explorer is None:
            raise
    if listed is not None:
        if explorer is not None and len(explorer) >= len(listed):
            return replay(explorer, frame_fn, white, prev)
        if explorer is not None and len(explorer) < len(listed):
            merged = explorer + listed[len(explorer):]
            try:
                return replay(merged, frame_fn, white, prev)
            except ValueError:
                pass
        return replay(listed, frame_fn, white, prev)
    if explorer is not None:
        return replay(explorer, frame_fn, white, prev)
    if kind=="bot" and "undo" in visible and "show hint" in visible and not any(
            re.search(r"\d+\.|[a-h][1-8]",t) for t in texts):
        return replay([])
    if kind=="online" and "abort" in visible and not any(
            re.fullmatch(r"\d+\.",t.strip()) for t in texts):
        return replay([])
    raise ValueError("Waiting for a complete standard move list.")


def _grab_board(rect):
    if not rect:
        return None
    l, t, r, b = rect
    if r - l < 240 or b - t < 240:
        return None
    with mss.mss() as sct:
        shot = sct.grab({"left": l, "top": t, "width": r - l, "height": b - t})
        return np.asarray(shot)[:, :, :3]


def _grab_ocr_crop(hwnd, rect):
    if not rect:
        return None
    l, t, r, b = rect
    w, h = r - l, b - t
    if w < 240 or h < 240:
        return None
    pad = max(60, int(w * 0.16))
    try:
        wl, wt, wr, wb = win32gui.GetWindowRect(hwnd)
    except Exception:
        wl, wt, wr, wb = l - pad, t - pad, r + pad, b + pad
    cl, ct = max(wl, l - pad), max(wt, t - pad)
    cr, cb = min(wr, r + pad), min(wb, b + pad)
    if cr - cl < 240 or cb - ct < 240:
        return None
    with mss.mss() as sct:
        shot = sct.grab({"left": cl, "top": ct, "width": cr - cl, "height": cb - ct})
        return np.asarray(shot)[:, :, :3]


def _window_exe(hwnd):
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        return psutil.Process(pid).name().lower() if pid else ""
    except (psutil.Error, OSError):
        return ""


def _is_chess_browser(hwnd):
    if not hwnd or not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
        return False
    if "chess.com" not in win32gui.GetWindowText(hwnd).lower():
        return False
    return _window_exe(hwnd) in ("chrome.exe", "msedge.exe")


def _find_chess_window(last_hwnd=None):
    fg = win32gui.GetForegroundWindow()
    if _is_chess_browser(fg):
        return fg
    if _is_chess_browser(last_hwnd):
        return last_hwnd
    found = []
    def _collect(hwnd, _):
        if _is_chess_browser(hwnd):
            found.append(hwnd)
    try:
        win32gui.EnumWindows(_collect, None)
    except Exception:
        pass
    return found[0] if found else fg


def snapshot(hwnd,kind=None,white=True,prev=None):
    from core.access import browser_document, clear_board_cache, read_nodes
    client,doc,exe,url,title = browser_document(hwnd)
    if doc.CurrentIsOffscreen:
        raise ValueError("Restore the Chess.com window.")
    rows, board_rect = read_nodes(client,doc)
    if (doc.CurrentIsOffscreen or win32gui.GetWindowText(hwnd)!=title or
            (doc.GetCurrentPropertyValue(30045) or doc.GetCurrentPropertyValue(30093))!=url):
        raise ValueError("Practice page changed.")
    cached_frame = []
    def frame_fn():
        if not cached_frame:
            cached_frame.append(_grab_board(board_rect))
        return cached_frame[0]
    detected = page_type(exe,url,title)
    target = kind or detected
    board = position(exe,url,title,rows,target,frame_fn,white,prev)
    return board, detected


_LAST_UIA_WARN = None


def _warn_uia_once(exc):
    global _LAST_UIA_WARN
    msg = str(exc)
    if msg != _LAST_UIA_WARN and "Waiting for the next move" not in msg:
        _LAST_UIA_WARN = msg
        logging.warning("UIA sync fallback: %s", msg)


def _poll_snapshot(hwnd, kind=None, white=True, prev=None, recognizer=None, tracker=None, force_sync=False):
    from core.access import (
        browser_document,
        cached_window_board_rect,
        clear_board_cache,
        read_nodes,
        set_cached_window_board_rect,
    )
    from core.ocr import board_from_ocr, read_board, step_by_ocr
    from core.vision import FrameTracker, Uncertain, detect_orientation

    # Fast 50ms pixel-only pass between full UIA/OCR syncs when FrameTracker is already locked on.
    if not force_sync and prev is not None and tracker is not None:
        fast_rect = cached_window_board_rect(hwnd)
        if fast_rect is not None:
            fast_frame = _grab_board(fast_rect)
            if fast_frame is not None and fast_frame.shape[:2] == tracker.shape:
                if tracker.white != white:
                    tracker.sync(fast_frame, white, prev)
                try:
                    step = tracker.step(fast_frame)
                    if step:
                        return tracker.board.copy(), kind, white, recognizer, tracker
                    return prev, kind, white, recognizer, tracker
                except Uncertain:
                    clear_board_cache()
                    tracker = None

    if force_sync:
        clear_board_cache()
    client, doc, exe, url, title = browser_document(hwnd)
    if doc.CurrentIsOffscreen:
        raise ValueError("Restore the Chess.com window.")
    rows, board_rect = read_nodes(client, doc)
    if (doc.CurrentIsOffscreen or win32gui.GetWindowText(hwnd) != title or
            (doc.GetCurrentPropertyValue(30045) or doc.GetCurrentPropertyValue(30093)) != url):
        raise ValueError("Practice page changed.")
    detected = page_type(exe, url, title)
    target = kind or detected
    _validate_page_controls(exe, url, title, rows, target)
    set_cached_window_board_rect(hwnd, title, board_rect)
    frame = _grab_board(board_rect)
    def frame_fn():
        return frame
    effective_white = white

    if recognizer is not None and (frame is None or frame.shape[:2] != recognizer.shape):
        recognizer = None
    if tracker is not None and (frame is None or frame.shape[:2] != tracker.shape):
        tracker = None

    def _run_ocr():
        crop = _grab_ocr_crop(hwnd, board_rect)
        if crop is None:
            return None
        try:
            return read_board(crop)
        except Exception as exc:
            _warn_uia_once(f"OCR skipped: {exc}")
            return None

    def _sync_orientation_and_advance(candidate):
        nonlocal effective_white
        ocr = _run_ocr()
        if ocr is not None and ocr.board_conf >= 0.72:
            if ocr.flipped is not None:
                effective_white = not ocr.flipped
            # Advance UIA only if OCR shows a valid 1-2 move continuation strictly ahead of UIA.
            if ocr.board_fen != candidate.board_fen():
                steps = step_by_ocr(candidate, ocr.board_fen)
                if steps:
                    confirm = _run_ocr()
                    if confirm is not None and confirm.board_fen == ocr.board_fen:
                        nxt = candidate.copy()
                        for m in steps:
                            nxt.push(m)
                        return nxt, effective_white
        return candidate, effective_white

    # Initial connection / Refresh / Recovery: combine UIA and 2D Chess OCR.
    if prev is None or tracker is None:
        seed = None
        try:
            seed = position(exe, url, title, rows, target, frame_fn, effective_white, None)
        except ValueError as exc:
            _warn_uia_once(exc)
        if seed is not None:
            seed, effective_white = _sync_orientation_and_advance(seed)
            if frame is not None:
                det_w, new_rec = detect_orientation(frame, seed)
                if det_w is not None and det_w != effective_white:
                    effective_white = det_w
                if new_rec is not None:
                    recognizer = new_rec
                try:
                    tracker = FrameTracker(frame, effective_white, seed)
                except Uncertain:
                    pass
            return seed, detected, effective_white, recognizer, tracker

        ocr = _run_ocr()
        if ocr is not None:
            if ocr.flipped is not None:
                effective_white = not ocr.flipped
            ocr_board = board_from_ocr(ocr, fallback_white=effective_white)
            if ocr_board is not None:
                if ocr.flipped is None and frame is not None:
                    det_w, _ = detect_orientation(frame, ocr_board)
                    if det_w is not None:
                        effective_white = det_w
                if frame is not None:
                    try:
                        tracker = FrameTracker(frame, effective_white, ocr_board)
                    except Uncertain:
                        pass
                return ocr_board, detected, effective_white, recognizer, tracker
        raise ValueError("Waiting for Chess.com board to appear.")

    # Full UIA sync + FrameTracker + OCR fallback (never overwrite valid DOM history with stackless OCR).
    uia_board = None
    try:
        uia_board = position(exe, url, title, rows, target, frame_fn, effective_white, prev)
    except ValueError as exc:
        _warn_uia_once(exc)

    if uia_board is not None:
        if (uia_board.board_fen() != prev.board_fen()
                or uia_board.turn != prev.turn
                or len(uia_board.move_stack) > len(prev.move_stack)):
            n_uia, n_prev = len(uia_board.move_stack), len(prev.move_stack)
            if n_uia <= 1 and n_prev > n_uia:
                recognizer = None
                clear_board_cache()
            det_w, new_rec = detect_orientation(frame, uia_board) if frame is not None else (None, None)
            if det_w is not None:
                effective_white = det_w
            if new_rec is not None:
                recognizer = new_rec
            if frame is not None:
                tracker.sync(frame, effective_white, uia_board)
            return uia_board, detected, effective_white, recognizer, tracker

    moved = False
    if tracker is not None and frame is not None:
        if tracker.white != effective_white:
            tracker.sync(frame, effective_white, prev)
        try:
            step = tracker.step(frame)
            if step:
                moved = True
                board = tracker.board.copy()
                if uia_board is not None and uia_board.board_fen() == board.board_fen() and len(uia_board.move_stack) >= len(board.move_stack):
                    return uia_board, detected, effective_white, recognizer, tracker
                return board, detected, effective_white, recognizer, tracker
        except Uncertain:
            clear_board_cache()
            tracker = None

    # Fallback when FrameTracker missed a move, or auto-heal when prev diverged from confirmed OCR.
    if force_sync and not moved and (uia_board is None or uia_board.board_fen() == prev.board_fen()):
        ocr = _run_ocr()
        if ocr is not None and ocr.board_conf >= 0.72:
            if ocr.flipped is not None:
                effective_white = not ocr.flipped
            if ocr.board_fen != prev.board_fen():
                steps = step_by_ocr(prev, ocr.board_fen)
                if steps:
                    confirm = _run_ocr()
                    if confirm is not None and confirm.board_fen == ocr.board_fen:
                        nxt = prev.copy()
                        for m in steps:
                            nxt.push(m)
                        if frame is not None:
                            tracker = FrameTracker(frame, effective_white, nxt)
                        return nxt, detected, effective_white, recognizer, tracker
                else:
                    confirm = _run_ocr()
                    if confirm is not None and confirm.board_fen == ocr.board_fen and confirm.board_conf >= 0.74:
                        healed = None
                        for pop_n in (1, 2):
                            if len(prev.move_stack) < pop_n:
                                break
                            base = prev.copy()
                            for _ in range(pop_n):
                                base.pop()
                            rb_steps = step_by_ocr(base, confirm.board_fen)
                            if rb_steps:
                                for m in rb_steps:
                                    base.push(m)
                                healed = base
                                break
                        if healed is None:
                            healed = board_from_ocr(confirm, fallback_white=effective_white)
                        if healed is not None:
                            if frame is not None:
                                try:
                                    tracker = FrameTracker(frame, effective_white, healed)
                                except Uncertain:
                                    tracker = None
                            return healed, detected, effective_white, recognizer, tracker

    return prev, detected, effective_white, recognizer, tracker


def sync_finished_moves(hwnd, prev, white=True):
    """Best-effort read of final moves (e.g., checkmate before end-of-game modal blocks _validate_page_controls)."""
    if prev is None or not prev.move_stack:
        return None
    from core.access import browser_document, clear_board_cache, read_nodes
    clear_board_cache()
    _, doc, exe, url, title = browser_document(hwnd)
    kind = page_type(exe, url, title)
    if not kind:
        return None
    rows, _ = read_nodes(None, doc)
    texts = []
    for name, _, _, typ, _, _ in rows:
        if typ == 50000 and name.lower() in ("resign", "abort", "rematch", "new bot", "play again"):
            break
        if typ == 50020 and name:
            texts.append(name)
    listed = _tokens(texts)
    if not listed or len(listed) <= len(prev.move_stack):
        return None
    return replay(listed, None, white, prev)


class Monitor(QObject):
    update = pyqtSignal(int,str,object)

    def __init__(self):
        super().__init__()
        self.version = 0
        self.stop_event = threading.Event()

    def stop(self):
        self.version += 1
        self.stop_event.set()

    def start(self, kind=None, white=True):
        self.stop()
        self.stop_event = threading.Event()
        threading.Thread(target=self.run,args=(self.version,self.stop_event,kind,white),daemon=True).start()

    def run(self, version, stop, kind, white):
        import uiautomation as auto
        with auto.UIAutomationInitializerInThread():
            stable = message = last_hwnd = prev_board = last_kind = recognizer = tracker = None
            last_white = white
            misses = 0
            last_sync = 0.0
            while not stop.is_set():
                hwnd = _find_chess_window(last_hwnd)
                if hwnd != last_hwnd:
                    recognizer = None
                    tracker = None
                    prev_board = None
                    last_sync = 0.0
                now = time.monotonic()
                force_sync = (now - last_sync) >= 0.5
                try:
                    board, detected, effective_white, recognizer, tracker = _poll_snapshot(
                        hwnd, kind, last_white, prev_board if hwnd == last_hwnd else None, recognizer, tracker, force_sync
                    )
                    if force_sync:
                        last_sync = now
                    if stop.is_set():
                        return
                    misses = 0
                    last_hwnd = hwnd
                    prev_board = board
                    if effective_white != last_white:
                        last_white = effective_white
                        self.update.emit(version, "side", effective_white)
                    if detected != last_kind:
                        last_kind = detected
                        self.update.emit(version,"source",detected)
                    key = hwnd, board.board_fen(), board.turn, tuple(board.move_stack)
                    if stable != key:
                        stable = key
                        message = None
                        self.update.emit(version,"stable",(board,hwnd,time.monotonic()))
                    else:
                        self.update.emit(version,"heartbeat",time.monotonic())
                    delay = .05
                except Exception as exc:
                    misses += 1
                    note = str(exc) if isinstance(exc,ValueError) else "Waiting for the Chess.com window to finish loading."
                    if stable is None or misses >= 3:
                        stable = None
                        recognizer = None
                        tracker = None
                        if note!=message:
                            message = note
                            self.update.emit(version,"error",note)
                    delay = .18
                stop.wait(delay)
