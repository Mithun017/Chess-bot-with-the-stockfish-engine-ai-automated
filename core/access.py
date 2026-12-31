"""Batch reads of public Chromium accessibility properties on the bot page."""
from functools import reduce
import time
import win32gui
import win32process
import psutil
from uiautomation.uiautomation import _AutomationClient

_BOARD_CACHE = {}
_FAST_RECT_CACHE = {}
_ROW_TYPES = (50000, 50020, 50005, 50018, 50002, 50013, 50007, 50029)
_BOARD_TYPES = (50026, 50025, 50033, 50006)


def clear_board_cache():
    _BOARD_CACHE.clear()
    _FAST_RECT_CACHE.clear()


def cached_window_board_rect(hwnd):
    """Return cached (board_rect, title) for hwnd if window bounds and title are unchanged."""
    item = _FAST_RECT_CACHE.get(hwnd)
    if not item:
        return None
    title, wrect, brect = item
    try:
        if win32gui.GetWindowText(hwnd) != title:
            return None
        if win32gui.GetWindowRect(hwnd) != wrect:
            return None
    except Exception:
        return None
    return brect


def set_cached_window_board_rect(hwnd, title, brect):
    if not brect:
        return
    try:
        wrect = win32gui.GetWindowRect(hwnd)
        _FAST_RECT_CACHE[hwnd] = (title, wrect, brect)
    except Exception:
        pass


def _or_types(client, types):
    conds = [client.CreatePropertyCondition(30003, t) for t in types]
    return reduce(client.CreateOrCondition, conds)


def _find_board_rect(client, doc, doc_w, cache_key):
    now = time.monotonic()
    cached = _BOARD_CACHE.get(cache_key)
    if cached and now - cached[0] < 2.0:
        return cached[1]
    cache = client.CreateCacheRequest()
    for prop in (30001, 30022):
        cache.AddProperty(prop)
    board_rect = None
    best_area = 0
    for cond in (_or_types(client, _BOARD_TYPES), client.CreateTrueCondition()):
        items = doc.FindAllBuildCache(4, cond, cache)
        for i in range(items.Length):
            item = items.GetElement(i)
            if item.CachedIsOffscreen:
                continue
            rect = item.CachedBoundingRectangle
            w, h = rect.right - rect.left, rect.bottom - rect.top
            if w >= 240 and abs(w - h) <= 16 and w < doc_w * 0.95 and w * h > best_area:
                best_area = w * h
                board_rect = (rect.left, rect.top, rect.right, rect.bottom)
        if board_rect is not None:
            break
    if board_rect is not None:
        _BOARD_CACHE[cache_key] = (now, board_rect)
    return board_rect


def browser_document(hwnd):
    from core.external import supported_page
    title = win32gui.GetWindowText(hwnd)
    if "chess.com" not in title.lower():
        raise ValueError("Focus the Chess.com computer game.")
    exe = psutil.Process(win32process.GetWindowThreadProcessId(hwnd)[1]).name()
    if exe.lower() not in ("chrome.exe", "msedge.exe"):
        raise ValueError("Use Chrome or Edge for computer practice.")
    client = _AutomationClient.instance().IUIAutomation
    app = client.ElementFromHandle(hwnd)
    # TreeScope_Descendants, UIA_ControlTypePropertyId, UIA_DocumentControlTypeId
    doc = app.FindFirst(4, client.CreatePropertyCondition(30003, 50030))
    if not doc:
        raise ValueError("Browser document unavailable. Restore the Chess.com window.")
    url = doc.GetCurrentPropertyValue(30045) or doc.GetCurrentPropertyValue(30093)
    if not isinstance(url,str) or not supported_page(exe,url,title):
        raise ValueError(f"Open the official Chess.com page (got {url!r}).")
    if not supported_page(exe,url,doc.CurrentName or title):
        raise ValueError("Computer practice document title unavailable.")
    return client,doc,exe,url,title


def read_nodes(client, doc):
    cache = client.CreateCacheRequest()
    for prop in (30001,30005,30011,30012,30003,30022):
        cache.AddProperty(prop)
    items = doc.FindAllBuildCache(4, _or_types(client, _ROW_TYPES), cache)
    if items.Length > 8000:
        raise ValueError("Page too large for reliable monitoring.")
    doc_rect = doc.CurrentBoundingRectangle
    doc_w = max(1, doc_rect.right - doc_rect.left)
    board_rect = None
    best_area = 0
    rows = []
    for i in range(items.Length):
        item = items.GetElement(i)
        name = (item.CachedName or "").strip()
        rect = item.CachedBoundingRectangle
        w, h = rect.right - rect.left, rect.bottom - rect.top
        if not item.CachedIsOffscreen and w >= 240 and abs(w - h) <= 16 and w < doc_w * 0.95 and w * h > best_area:
            best_area = w * h
            board_rect = (rect.left, rect.top, rect.right, rect.bottom)
        link = ""
        if "explorer" in name.lower() and item.CachedControlType in (50000, 50005):
            link = item.GetCurrentPropertyValue(30045) or item.GetCurrentPropertyValue(30093)
        rows.append((name,item.CachedAutomationId or "",item.CachedClassName or "",
                     item.CachedControlType,item.CachedIsOffscreen,link))
    if board_rect is None:
        url = doc.GetCurrentPropertyValue(30045) or doc.GetCurrentPropertyValue(30093) or ""
        cache_key = (url, doc_rect.left, doc_rect.top, doc_rect.right, doc_rect.bottom)
        board_rect = _find_board_rect(client, doc, doc_w, cache_key)
    return rows, board_rect
