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

    if page.path in ("/play/computer", "/play/computer/") and re.search(r'\b(computer|bots?)\b', title, re.I):
        return "bot"

    if re.fullmatch(r"/classroom(?:/[A-Za-z0-9_-]+)?/?", page.path) and "classroom" in title.lower():
        return "classroom"

    if (re.fullmatch(r"/play(?:/online(?:/[A-Za-z0-9_-]+)?)?/?", page.path)
            or re.fullmatch(r"/game(?:/live|/daily)?/[A-Za-z0-9_-]+/?", page.path)):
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
MOVE_RE = re.compile(r"(?:[KQRBN]?[a-h1-8]{0,2}x?[a-h][1-8](?:=?[QRBN])?|[O0]-[O0](?:-[O0])?)[+#]?[!?]*")
_INTERSTITIAL_RE = re.compile(r"(?:\d+:\d+(?:\.\d+)?|\d+(?:\.\d+)?s|[+-]\d+(?:\.\d+)?|\.\.\.|[!?]+)")


def _clean_label(text):
    cleaned = "".join(ch for ch in text.translate(FIGURINES) if ch.isascii()).strip()
    if cleaned.lower() in PIECE_WORDS:
        return PIECE_WORDS[cleaned.lower()]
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
    if re.fullmatch(r"[KQRBN]\s+\S+", cleaned):
        cleaned = re.sub(r"\s+", "", cleaned)
    return cleaned


def _expand_labels(labels):
    expanded = []
    for raw in labels:
        text = _clean_label(raw)
        if not text:
            continue
        m = re.fullmatch(r"(\d+\.)\s*(\S+)", text)
        if m and (m.group(2) in ("K", "Q", "R", "B", "N") or MOVE_RE.fullmatch(m.group(2))):
            expanded.extend((m.group(1), m.group(2)))
        else:
            expanded.append(text)
    return expanded


def _find_move_start(cleaned):
    for i, s in enumerate(cleaned):
        if not re.fullmatch(r"\d+\.", s):
            continue
        for nxt in cleaned[i + 1:i + 4]:
            if nxt in ("K", "Q", "R", "B", "N") or MOVE_RE.fullmatch(nxt):
                return i
            if re.fullmatch(r"\d+\.", nxt):
                break
    return next((i for i, s in enumerate(cleaned) if re.fullmatch(r"\d+\.", s)), None)


def notation(labels):
    """Only accept a contiguous numbered main line, including offscreen scroll rows."""
    cleaned = _expand_labels(labels)
    start = _find_move_start(cleaned)
    if start is None:
        return None
    tokens = []
    pending_piece = ""
    for i in range(start, len(cleaned)):
        text = cleaned[i]
        if not text:
            continue
        if re.fullmatch(r"\d+\.",text):
            pending_piece = ""
            if len(tokens)%2 or int(text[:-1]) != len(tokens)//2+1:
                raise ValueError("Incomplete move list. Return to the latest move.")
        elif text in ("K","Q","R","B","N"):
            pending_piece = text
        elif MOVE_RE.fullmatch(pending_piece + text):
            tokens.append((pending_piece + text).rstrip("!?"))
            pending_piece = ""
        elif MOVE_RE.fullmatch(text):
            tokens.append(text.rstrip("!?"))
            pending_piece = ""
        elif tokens:
            nxt_num = f"{len(tokens) // 2 + 1}."
            lookahead = cleaned[i + 1:i + 8]
            if (len(tokens) % 2 == 0 and nxt_num in lookahead) or (
                _INTERSTITIAL_RE.fullmatch(text) and any(
                    MOVE_RE.fullmatch(x) or x in ("K", "Q", "R", "B", "N") or re.fullmatch(r"\d+\.", x)
                    for x in lookahead[:3]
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


def _disambiguate(board, token, frame_fn, white):
    candidates = []
    if re.fullmatch(r"[a-h][1-8][+#]?", token):
        try:
            candidates.append(board.parse_san(token))
        except ValueError:
            pass
    for piece in "KQRBN":
        try:
            candidates.append(board.parse_san(piece + token))
        except ValueError:
            pass
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1 and frame_fn is not None:
        frame = frame_fn()
        if frame is not None:
            return min(candidates, key=lambda m: _square_energy(frame, m.from_square, white))
    return None


def replay(tokens, frame_fn=None, white=True, prev=None):
    if prev is not None and len(tokens) >= len(prev.move_stack):
        try:
            board = prev.copy()
            for token in tokens[len(prev.move_stack):]:
                if board.is_game_over():
                    raise ValueError("Move after end of game.")
                move = None
                if frame_fn is not None and re.fullmatch(r"[a-h][1-8][+#]?", token):
                    move = _disambiguate(board, token, frame_fn, white)
                if move is None:
                    try:
                        move = board.parse_san(token)
                    except ValueError:
                        move = _disambiguate(board, token, frame_fn, white)
                if not move or not board.is_legal(move):
                    raise ValueError("Incomplete or invalid move history.")
                board.push(move)
            return board
        except ValueError:
            pass
    board = chess.Board()
    for token in tokens:
        if board.is_game_over():
            raise ValueError("Move after end of game.")
        move = None
        if frame_fn is not None and re.fullmatch(r"[a-h][1-8][+#]?", token):
            move = _disambiguate(board, token, frame_fn, white)
        if move is None:
            try:
                move = board.parse_san(token)
            except ValueError:
                move = _disambiguate(board, token, frame_fn, white)
        if not move or not board.is_legal(move):
            raise ValueError("Incomplete or invalid move history.")
        board.push(move)
    return board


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
    explorer = next((explorer_moves(link) for name,_,_,_,_,link in rows if "explorer" in name.lower() and link),None)
    texts = []
    for name,_,_,typ,_,_ in rows:
        if typ==50000 and name.lower() in ("resign","abort"):
            break
        if typ==50020 and name:
            texts.append(name)
    if kind=="bot" and "Play Bots" in texts:
        texts = texts[texts.index("Play Bots")+1:]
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


def _poll_snapshot(hwnd, kind=None, white=True, prev=None, recognizer=None, tracker=None):
    from core.access import browser_document, clear_board_cache, read_nodes
    from core.vision import FrameTracker, Uncertain, detect_orientation, transition_any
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
    frame = _grab_board(board_rect)
    def frame_fn():
        return frame
    effective_white = white

    if recognizer is not None and (frame is None or frame.shape[:2] != recognizer.shape):
        recognizer = None
    if tracker is not None and (frame is None or frame.shape[:2] != tracker.shape):
        tracker = None

    if tracker is None and recognizer is None and frame is not None:
        detected_white, new_rec = detect_orientation(frame, strict_only=True)
        if new_rec is not None:
            recognizer = new_rec
            effective_white = detected_white
        else:
            seed = None
            try:
                seed = position(exe, url, title, rows, target, frame_fn, effective_white, prev)
            except ValueError:
                pass
            if seed is not None:
                detected_white, new_rec = detect_orientation(frame, seed)
                if detected_white is not None:
                    if detected_white != effective_white:
                        effective_white = detected_white
                        try:
                            seed = position(exe, url, title, rows, target, frame_fn, effective_white, prev)
                        except ValueError:
                            pass
                    if new_rec is not None:
                        recognizer = new_rec
                    tracker = FrameTracker(frame, effective_white, seed)
                    return seed, detected, effective_white, recognizer, tracker
                other_white = not effective_white
                try:
                    other_seed = position(exe, url, title, rows, target, frame_fn, other_white, prev)
                    detected_white, new_rec = detect_orientation(frame, other_seed)
                    if detected_white is not None:
                        effective_white = detected_white
                        if new_rec is not None:
                            recognizer = new_rec
                        tracker = FrameTracker(frame, effective_white, other_seed)
                        return other_seed, detected, effective_white, recognizer, tracker
                except ValueError:
                    pass

    if recognizer is not None and frame is not None and prev is not None:
        try:
            observed = recognizer.read(frame)
            if observed == chess.Board().piece_map() and len(prev.move_stack) > 0:
                fresh = chess.Board()
                if tracker is not None:
                    tracker.sync(frame, effective_white, fresh)
                return fresh, detected, effective_white, recognizer, tracker
            if observed == prev.piece_map():
                try:
                    uia_board = position(exe, url, title, rows, target, frame_fn, effective_white, prev)
                    if len(uia_board.move_stack) > len(prev.move_stack) and uia_board.piece_map() == observed:
                        if tracker is not None:
                            tracker.sync(frame, effective_white, uia_board)
                        return uia_board, detected, effective_white, recognizer, tracker
                except ValueError:
                    pass
                return prev, detected, effective_white, recognizer, tracker
            try:
                step = transition_any(prev, observed)
                if step:
                    board = prev.copy()
                    for m in step:
                        board.push(m)
                    if tracker is not None:
                        tracker.sync(frame, effective_white, board)
                    return board, detected, effective_white, recognizer, tracker
            except Uncertain:
                pass
        except Uncertain:
            pass

    if tracker is not None and frame is not None and prev is not None:
        if tracker.white != effective_white:
            tracker.sync(frame, effective_white, prev)
        try:
            step = tracker.step(frame)
            if step:
                return tracker.board.copy(), detected, effective_white, recognizer, tracker
        except Uncertain:
            clear_board_cache()
            tracker = None
        # Check if UIA moved ahead (e.g. brand-new game reset or multi-move jump).
        try:
            uia_board = position(exe, url, title, rows, target, frame_fn, effective_white, prev)
            n_uia, n_prev = len(uia_board.move_stack), len(prev.move_stack)
            if n_uia > n_prev or (n_uia < n_prev and n_uia <= 1):
                if n_uia <= 1 and n_prev > n_uia:
                    recognizer = None
                detected_white, new_rec = detect_orientation(frame, uia_board)
                if detected_white is not None:
                    effective_white = detected_white
                if new_rec is not None:
                    recognizer = new_rec
                if tracker is not None:
                    tracker.sync(frame, effective_white, uia_board)
                return uia_board, detected, effective_white, recognizer, tracker
        except ValueError:
            pass
        return prev, detected, effective_white, recognizer, tracker

    board = position(exe, url, title, rows, target, frame_fn, effective_white, prev)
    if frame is not None:
        detected_white, new_rec = detect_orientation(frame, board)
        if detected_white is not None:
            effective_white = detected_white
        if new_rec is not None:
            recognizer = new_rec
        if tracker is None:
            try:
                tracker = FrameTracker(frame, effective_white, board)
            except Uncertain:
                pass
    return board, detected, effective_white, recognizer, tracker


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
            while not stop.is_set():
                hwnd = _find_chess_window(last_hwnd)
                if hwnd != last_hwnd:
                    recognizer = None
                    tracker = None
                    prev_board = None
                try:
                    board, detected, effective_white, recognizer, tracker = _poll_snapshot(
                        hwnd, kind, last_white, prev_board if hwnd == last_hwnd else None, recognizer, tracker
                    )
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
                    key = hwnd,tuple(board.move_stack)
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
