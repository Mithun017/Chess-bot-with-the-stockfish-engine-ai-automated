"""Batch reads of public Chromium accessibility properties on the bot page."""
import win32gui
import win32process
import psutil
from uiautomation.uiautomation import _AutomationClient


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
        raise ValueError("Open the official Chess.com computer practice page.")
    if not supported_page(exe,url,doc.CurrentName):
        raise ValueError("Computer practice document title unavailable.")
    return client,doc,exe,url,title


def read_nodes(client, doc):
    cache = client.CreateCacheRequest()
    for prop in (30001,30005,30011,30012,30003,30022):
        cache.AddProperty(prop)
    items = doc.FindAllBuildCache(4,client.CreateTrueCondition(),cache)
    if items.Length > 4000:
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
        if not item.CachedIsOffscreen and w >= 240 and abs(w - h) <= 12 and w < doc_w * 0.95 and w * h > best_area:
            best_area = w * h
            board_rect = (rect.left, rect.top, rect.right, rect.bottom)
        link = ""
        if "explorer" in name.lower() and item.CachedControlType in (50000, 50005):
            link = item.GetCurrentPropertyValue(30045) or item.GetCurrentPropertyValue(30093)
        rows.append((name,item.CachedAutomationId or "",item.CachedClassName or "",
                     item.CachedControlType,item.CachedIsOffscreen,link))
    return rows, board_rect
