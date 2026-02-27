import json
import os
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "../config/hotkeys.json")


class HotkeyManager:
    def __init__(self, window):
        self.window = window
        self.shortcuts = {}
        self.bindings = self._load()

    def _load(self):
        with open(CONFIG_PATH, "r") as f:
            return json.load(f)

    def save(self):
        with open(CONFIG_PATH, "w") as f:
            json.dump(self.bindings, f, indent=2)

    def register(self, action: str, callback):
        key = self.bindings.get(action)
        if not key:
            return
        if action in self.shortcuts:
            self.shortcuts[action].deleteLater()
        shortcut = QShortcut(QKeySequence(key), self.window)
        shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        shortcut.activated.connect(callback)
        self.shortcuts[action] = shortcut

    def update(self, action: str, new_key: str, callback=None):
        self.bindings[action] = new_key
        self.save()
        if callback:
            self.register(action, callback)

    def get_key(self, action: str) -> str:
        return self.bindings.get(action, "")
