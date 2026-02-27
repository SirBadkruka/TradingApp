from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QKeySequenceEdit, QFormLayout, QDialogButtonBox
)
from PyQt6.QtGui import QKeySequence


class HotkeySettingsDialog(QDialog):
    def __init__(self, hotkey_manager, callbacks: dict, parent=None):
        super().__init__(parent)
        self.hm = hotkey_manager
        self.callbacks = callbacks
        self.editors = {}
        self.setWindowTitle("Hotkey Settings")
        self.setMinimumWidth(400)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        form = QFormLayout()

        actions = {
            "buy": "Köp",
            "sell": "Sälj",
            "cancel_all": "Cancel alla orders",
            "size_increase": "Öka storlek",
            "size_decrease": "Minska storlek",
            "size_1x": "Storlek 1x",
            "size_2x": "Storlek 2x",
            "size_3x": "Storlek 3x",
            "size_4x": "Storlek 4x",
            "size_5x": "Storlek 5x",
            "reduce_25": "Minska position 25%",
            "reduce_50": "Minska position 50%",
            "reduce_75": "Minska position 75%",
            "increase_50": "Öka position 50%",
            "increase_100": "Öka position 100%",
        }

        for action, label in actions.items():
            editor = QKeySequenceEdit(QKeySequence(self.hm.get_key(action)))
            self.editors[action] = editor
            form.addRow(label, editor)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save |
            QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _save(self):
        for action, editor in self.editors.items():
            new_key = editor.keySequence().toString()
            if new_key:
                cb = self.callbacks.get(action)
                self.hm.update(action, new_key, cb)
        self.accept()
