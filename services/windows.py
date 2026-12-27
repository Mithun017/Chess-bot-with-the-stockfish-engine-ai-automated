import ctypes
import ctypes.wintypes as wt
import winsound
import pythoncom
import win32com.client
from PyQt6.QtCore import QAbstractNativeEventFilter, QTimer

ACTIONS = ["Resume", "Pause", "Reanalyze", "Toggle voice", "Show / hide panel", "Calibrate"]


class Hotkeys(QAbstractNativeEventFilter):
    def __init__(self, actions):
        super().__init__()
        self.actions = actions
        self.active = {}

    def clear(self):
        for key in self.active:
            ctypes.windll.user32.UnregisterHotKey(None, key)
        self.active.clear()

    def register(self, keys):
        self.clear()
        failed = []
        for i, key in enumerate(keys):
            # RegisterHotKey checks availability atomically. Never displace an owner.
            if not key:
                continue
            if ctypes.windll.user32.RegisterHotKey(None, 1200+i, 0x4000, 111 + key):
                self.active[1200+i] = self.actions[i]
            else:
                failed.append(f"F{key}")
        return failed

    def nativeEventFilter(self, eventType, message):
        msg = wt.MSG.from_address(int(message))
        if msg.message == 0x312 and msg.wParam in self.active:
            QTimer.singleShot(0, self.active[msg.wParam])
            return True, 0
        return False, 0


class Alerts:
    def __init__(self):
        self.last = None
        self.speaker = None

    def silence(self):
        if self.speaker:
            try:
                self.speaker.Speak("", 3)
            except pythoncom.com_error:
                self.speaker = None

    def notify(self, key, text, cfg):
        if self.last == key:
            return False
        self.last = key
        if cfg['sound']:
            try:
                winsound.PlaySound("SystemNotification", winsound.SND_ALIAS | winsound.SND_ASYNC)
            except RuntimeError:
                pass  # Audio devices can disappear while the trainer is running.
        if cfg['voice']:
            try:
                if not self.speaker:
                    self.speaker = win32com.client.Dispatch("SAPI.SpVoice")
                self.speaker.Speak(text, 3)
            except (pythoncom.com_error, OSError, AttributeError):
                self.speaker = None
                raise RuntimeError("Windows speech is unavailable. Install an English voice.")
        return True
