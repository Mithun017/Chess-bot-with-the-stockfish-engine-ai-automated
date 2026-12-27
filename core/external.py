"""Opt-in, read-only Windows accessibility bridge. No browser scripting."""
import threading
import time
import re

import win32gui
import win32process
import psutil
from PyQt6.QtCore import QObject, pyqtSignal


def supported_page(exe, url, title):
    if exe.lower() not in ("msedge.exe","chrome.exe"):
        return False
    if url not in ("https://www.chess.com/play/computer","https://chess.com/play/computer",
                   "https://www.chess.com/play/computer/","https://chess.com/play/computer/"):
        return False
    if not re.search(r'\b(computer|bots?)\b', title.lower()) or "chess.com" not in title.lower():
        return False
    return True


def verified(exe, url, title, labels):
    if not supported_page(exe,url,title):
        return False
    words = {s.lower().strip() for s in labels}
    if words & {"rated","tournament","game over","play again","rematch","checkmate","stalemate"}:
        return False
    return "resign" in words and any(re.search(r'\b(bot|bots|computer)\b',s) for s in words)


def document_url(doc, auto):
    value = doc.GetPattern(auto.PatternId.ValuePattern)
    return value.Value if value else doc.GetLegacyIAccessiblePattern().Value


def locate(auto):
    hwnd = win32gui.GetForegroundWindow()
    _,pid = win32process.GetWindowThreadProcessId(hwnd)
    exe = psutil.Process(pid).name()
    title = win32gui.GetWindowText(hwnd)
    if exe.lower() not in ("chrome.exe","msedge.exe") or "chess.com" not in title.lower():
        raise ValueError("Focus a Chrome or Edge computer game and recalibrate.")
    root = auto.ControlFromHandle(hwnd)
    doc = root.DocumentControl(searchDepth=16)
    if not doc.Exists(.4,.1) or doc.IsOffscreen:
        raise ValueError("Browser document unavailable.")
    url = document_url(doc,auto)
    if not supported_page(exe,url,title) or doc.GetParentControl() is None:
        raise ValueError("Computer practice URL or title unverified.")
    parent = doc.GetParentControl()
    while parent:
        if parent.ControlTypeName == 'DocumentControl':
            raise ValueError("Embedded document rejected.")
        if parent.NativeWindowHandle == hwnd:
            break
        parent = parent.GetParentControl()
    if not parent:
        raise ValueError("No matching top-level browser.")
    labels, boards = [], []
    for i,(node,_) in enumerate(auto.WalkControl(doc,maxDepth=22)):
        if i > 850:
            raise ValueError("Page structure unsupported.")
        if node.IsOffscreen:
            continue
        if node.ControlTypeName in ("ButtonControl","TextControl","HyperlinkControl","HeadingControl"):
            labels.append(node.Name)
        if node.AutomationId in ("board-play-computer","board-vs-personalities","board-vs-computer") or node.Name.lower() in ("chessboard","chess board"):
            box = node.BoundingRectangle
            w,h = box.right-box.left,box.bottom-box.top
            if w>=240 and abs(w-h)<=3:
                boards.append((node,(box.left,box.top,box.right,box.bottom)))
    if not verified(exe,url,title,labels) or len(boards)!=1:
        raise ValueError("Cannot verify an active bot and one accessible board. Use local practice.")
    return hwnd,doc,url,boards[0],title


def unobstructed(hwnd, rect):
    if win32gui.GetForegroundWindow()!=hwnd or win32gui.IsIconic(hwnd):
        return False
    l,t,r,b = rect
    import win32api
    if not any(bounds[0]<=l<r<=bounds[2] and bounds[1]<=t<b<=bounds[3]
               for _,_,bounds in win32api.EnumDisplayMonitors()):
        return False
    x,y,u,v = win32gui.GetWindowRect(hwnd)
    if not (x<=l<r<=u and y<=t<b<=v):
        return False
    above = win32gui.GetWindow(hwnd,3)  # GW_HWNDPREV
    while above:
        if win32gui.IsWindowVisible(above) and not win32gui.IsIconic(above):
            x,y,u,v = win32gui.GetWindowRect(above)
            if max(x,l)<min(u,r) and max(y,t)<min(v,b):
                return False
        above = win32gui.GetWindow(above,3)
    return True


class Monitor(QObject):
    update = pyqtSignal(int,str,object)

    def __init__(self):
        super().__init__()
        self.version = 0
        self.stop_event = threading.Event()

    def stop(self):
        self.version += 1
        self.stop_event.set()

    def start(self, board, white, templates=None):
        self.stop()
        self.stop_event = threading.Event()
        threading.Thread(target=self.run,args=(self.version,self.stop_event,board.copy(),white,templates),
                         daemon=True).start()

    def run(self, version, stop, b, white, templates):
        try:
            import uiautomation as auto
            import mss
            import numpy as np
            from core.vision import Recognizer, transition, Uncertain
            with auto.UIAutomationInitializerInThread(), mss.MSS() as capture:
                hwnd,doc,url,(node,rect),title = locate(auto)
                last_scan = time.monotonic()
                changed = True
                candidate, count, errors = None,0,0
                while not stop.is_set():
                    if time.monotonic()-last_scan > 2:
                        handle,doc,url,(node,rect),title = locate(auto)
                        if handle!=hwnd:
                            raise ValueError("Browser changed.")
                        last_scan = time.monotonic()
                    box = node.BoundingRectangle
                    rect = (box.left,box.top,box.right,box.bottom)
                    if (not unobstructed(hwnd,rect) or node.IsOffscreen or doc.IsOffscreen
                            or document_url(doc,auto)!=url or win32gui.GetWindowText(hwnd)!=title
                            or abs(rect[2]-rect[0]-rect[3]+rect[1])>3 or rect[2]-rect[0]<240):
                        raise ValueError("Board obscured or session changed. Monitoring stopped.")
                    if stop.is_set():
                        return
                    frame = np.asarray(capture.grab(rect))
                    if not templates:
                        templates = Recognizer(frame,white)
                    try:
                        move = transition(b,templates.read(frame))
                        errors = 0
                    except Uncertain:
                        errors += 1
                        if errors >= 6:
                            raise
                        move = "unsettled"
                    if move and not changed:
                        changed = True
                        self.update.emit(version,"changing",None)
                    if changed:
                        count = count+1 if move==candidate else 1
                        candidate = move
                        if count>=2 and move!="unsettled":
                            if move:
                                b.push(move)
                            self.update.emit(version,"stable",(move,templates,hwnd))
                            if b.is_game_over():
                                return
                            changed,count = False,0
                    if not changed:
                        self.update.emit(version,"heartbeat",time.monotonic())
                    stop.wait(.18)
        except Exception as exc:
            if not stop.is_set():
                self.update.emit(version,"error",str(exc)[:160])
