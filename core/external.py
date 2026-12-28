"""Read only verified practice documents. Rebuild every position from legal history."""
import re
import threading
import time
from urllib.parse import urlsplit, parse_qs

import chess
import win32gui
from PyQt6.QtCore import QObject, pyqtSignal


def page_type(exe, url, title):
    if exe.lower() not in ("msedge.exe","chrome.exe") or "chess.com" not in title.lower():
        return None
    page = urlsplit(url)
    if page.scheme != "https" or page.netloc not in ("www.chess.com","chess.com"):
        return None
    if page.path in ("/play/computer", "/play/computer/") and re.search(r'\b(computer|bots?)\b',title,re.I):
        return "bot"
    if re.fullmatch(r"/classroom(?:/[A-Za-z0-9_-]+)?/?",page.path) and "classroom" in title.lower():
        return "classroom"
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
    "\u200b": "", "\ufeff": "",
})
MOVE_RE = re.compile(r"(?:[KQRBN]?[a-h1-8]{0,2}x?[a-h][1-8](?:=?[QRBN])?|[O0]-[O0](?:-[O0])?)[+#]?[!?]*")


def _clean_label(text):
    cleaned = "".join(ch for ch in text.translate(FIGURINES) if not ("\ue000" <= ch <= "\uf8ff"))
    return cleaned.strip()


def notation(labels):
    """Only accept a contiguous numbered main line, including offscreen scroll rows."""
    cleaned = [_clean_label(s) for s in labels]
    start = next((i for i,s in enumerate(cleaned) if re.fullmatch(r"\d+\.",s)),None)
    if start is None:
        return None
    tokens = []
    pending_piece = ""
    for text in cleaned[start:]:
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
            # Stop at trailing UI labels after the move list.
            break
        else:
            raise ValueError("Move list is still updating.")
    if not tokens:
        raise ValueError("Waiting for the next move.")
    return tokens


def replay(tokens):
    board = chess.Board()
    for token in tokens:
        if board.is_game_over():
            raise ValueError("Move after end of game.")
        try:
            move = board.parse_san(token)
        except ValueError:
            candidates = []
            for piece in "KQRBN":
                try:
                    candidates.append(board.parse_san(piece + token))
                except ValueError:
                    pass
            if len(candidates) != 1:
                raise ValueError("Incomplete or invalid move history.")
            move = candidates[0]
        if not board.is_legal(move):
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


def position(exe,url,title,rows,kind):
    if page_type(exe,url,title)!=kind:
        raise ValueError("Focus the matching Chess.com practice page.")
    visible = {name.lower() for name,_,_,_,hidden,_ in rows if not hidden}
    if visible & (ENDED-{"1-0","0-1","1/2-1/2","½-½"}) or (visible & ENDED and "resign" not in visible):
        raise ValueError("Game finished. Choose Rematch or New Bot on Chess.com.")
    if visible & {"rated","tournament"}:
        raise ValueError("Unsupported game.")
    if kind=="bot":
        if not verified(exe,url,title,visible) or "play bots" not in visible:
            raise ValueError("Start a game in Play Bots. Waiting for active game controls.")
        if not any(name.lower()=="resign" and typ==50000 and not hidden for name,_,_,typ,hidden,_ in rows):
            raise ValueError("Waiting for active bot controls.")
    elif not {"analysis","participants"}<=visible or "resign" in visible:
        raise ValueError("Open a Classroom room and select Analysis.")
    explorer = next((explorer_moves(link) for name,_,_,_,_,link in rows if "explorer" in name.lower() and link),None)
    texts = []
    for name,_,_,typ,_,_ in rows:
        if typ==50000 and name.lower()=="resign":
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
            return replay(explorer)
        if explorer is not None and len(explorer) < len(listed):
            merged = explorer + listed[len(explorer):]
            try:
                return replay(merged)
            except ValueError:
                pass
        return replay(listed)
    if explorer is not None:
        return replay(explorer)
    if kind!="bot" or "undo" not in visible or "show hint" not in visible or any(
            re.search(r"\d+\.|[a-h][1-8]",t) for t in texts):
        raise ValueError("Waiting for a complete standard move list.")
    return replay([])


def snapshot(hwnd,kind):
    from core.access import browser_document, read_nodes
    client,doc,exe,url,title = browser_document(hwnd)
    if doc.CurrentIsOffscreen:
        raise ValueError("Restore the Chess.com window.")
    rows = list(read_nodes(client,doc))
    if (doc.CurrentIsOffscreen or win32gui.GetWindowText(hwnd)!=title or
            (doc.GetCurrentPropertyValue(30045) or doc.GetCurrentPropertyValue(30093))!=url):
        raise ValueError("Practice page changed.")
    return position(exe,url,title,rows,kind)


class Monitor(QObject):
    update = pyqtSignal(int,str,object)

    def __init__(self):
        super().__init__()
        self.version = 0
        self.stop_event = threading.Event()

    def stop(self):
        self.version += 1
        self.stop_event.set()

    def start(self, kind):
        self.stop()
        self.stop_event = threading.Event()
        threading.Thread(target=self.run,args=(self.version,self.stop_event,kind),daemon=True).start()

    def run(self, version, stop, kind):
        import uiautomation as auto
        with auto.UIAutomationInitializerInThread():
            stable = previous = message = last_hwnd = None
            while not stop.is_set():
                fg = win32gui.GetForegroundWindow()
                title = win32gui.GetWindowText(fg) if fg else ""
                if fg and "chess.com" in title.lower():
                    hwnd = fg
                elif last_hwnd and win32gui.IsWindow(last_hwnd) and not win32gui.IsIconic(last_hwnd):
                    hwnd = last_hwnd
                else:
                    hwnd = fg
                try:
                    board = snapshot(hwnd,kind)
                    if stop.is_set():
                        return
                    last_hwnd = hwnd
                    key = hwnd,tuple(board.move_stack)
                    if key!=previous:
                        self.update.emit(version,"changing",None)
                        previous,stable,message = key,None,None
                    elif stable!=key:
                        stable = key
                        self.update.emit(version,"stable",(board,hwnd,time.monotonic()))
                    else:
                        self.update.emit(version,"heartbeat",time.monotonic())
                    delay = .095
                except Exception as exc:
                    previous = stable = None
                    note = str(exc) if isinstance(exc,ValueError) else "Waiting for the Chess.com window to finish loading."
                    if note!=message:
                        message = note
                        self.update.emit(version,"error",note)
                    delay = .45
                stop.wait(delay)
