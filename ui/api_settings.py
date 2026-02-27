"""
Dialog för att ange/redigera Hyperliquid API-nycklar direkt i appen.
Sparar till .env-filen och återinitierar klienten utan omstart.
"""
import os
from pathlib import Path

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QFormLayout, QDialogButtonBox,
    QGroupBox, QMessageBox
)

ENV_PATH = Path(__file__).parent.parent / ".env"


def _read_env_value(key: str) -> str:
    """Läs ett värde direkt från .env utan att ladda om os.environ."""
    if not ENV_PATH.exists():
        return ""
    for line in ENV_PATH.read_text().splitlines():
        line = line.strip()
        if line.startswith(f"{key}="):
            return line[len(key) + 1:].strip().strip('"').strip("'")
    return ""


def _write_env_value(key: str, value: str):
    """Skriv/uppdatera ett nyckel-värde-par i .env."""
    from dotenv import set_key
    set_key(str(ENV_PATH), key, value)


class _KeyRow(QHBoxLayout):
    """Rad med textfält, maskerat för privata nycklar."""
    def __init__(self, placeholder: str, secret: bool = False):
        super().__init__()
        self.field = QLineEdit()
        self.field.setPlaceholderText(placeholder)
        if secret:
            self.field.setEchoMode(QLineEdit.EchoMode.Password)
        self.addWidget(self.field, stretch=1)

    def text(self) -> str:
        return self.field.text().strip()

    def setText(self, value: str):
        self.field.setText(value)


class ApiSettingsDialog(QDialog):
    def __init__(self, client, parent=None):
        super().__init__(parent)
        self.client = client
        self.setWindowTitle("API-nycklar — Hyperliquid")
        self.setMinimumWidth(480)
        self._build_ui()
        self._load_current_values()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # --- Mainnet ---
        mainnet_box = QGroupBox("Mainnet")
        mainnet_form = QFormLayout(mainnet_box)

        self.mainnet_address = _KeyRow("0x...")
        mainnet_form.addRow("Wallet address:", self.mainnet_address)

        self.mainnet_key = _KeyRow("0x...", secret=True)
        mainnet_form.addRow("Private key:", self.mainnet_key)

        layout.addWidget(mainnet_box)

        # --- Testnet ---
        testnet_box = QGroupBox("Testnet")
        testnet_form = QFormLayout(testnet_box)

        self.testnet_address = _KeyRow("0x...")
        testnet_form.addRow("Wallet address:", self.testnet_address)

        self.testnet_key = _KeyRow("0x...", secret=True)
        testnet_form.addRow("Private key:", self.testnet_key)

        layout.addWidget(testnet_box)

        # Info-text
        info = QLabel(
            "Nycklarna sparas till .env och klienten återansluts direkt.\n"
            "Lämna fält tomma för att behålla befintliga värden."
        )
        info.setStyleSheet("color: #888888; font-size: 11px;")
        info.setWordWrap(True)
        layout.addWidget(info)

        # Knappar
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save |
            QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _load_current_values(self):
        self.mainnet_address.setText(_read_env_value("HL_WALLET_ADDRESS"))
        self.mainnet_key.setText(_read_env_value("HL_PRIVATE_KEY"))
        self.testnet_address.setText(_read_env_value("HL_TESTNET_WALLET_ADDRESS"))
        self.testnet_key.setText(_read_env_value("HL_TESTNET_PRIVATE_KEY"))

    def _save(self):
        ma = self.mainnet_address.text()
        mk = self.mainnet_key.text()
        ta = self.testnet_address.text()
        tk = self.testnet_key.text()

        # Skriv endast fält som inte är tomma
        if ma:
            _write_env_value("HL_WALLET_ADDRESS", ma)
            os.environ["HL_WALLET_ADDRESS"] = ma
        if mk:
            _write_env_value("HL_PRIVATE_KEY", mk)
            os.environ["HL_PRIVATE_KEY"] = mk
        if ta:
            _write_env_value("HL_TESTNET_WALLET_ADDRESS", ta)
            os.environ["HL_TESTNET_WALLET_ADDRESS"] = ta
        if tk:
            _write_env_value("HL_TESTNET_PRIVATE_KEY", tk)
            os.environ["HL_TESTNET_PRIVATE_KEY"] = tk

        # Återinitialisera klienten med aktuell miljö
        try:
            self.client.switch_environment(self.client.is_testnet)
            status = "Ansluten" if self.client._live else "Mock-läge (nycklar saknas?)"
            QMessageBox.information(self, "Sparat", f"Nycklar sparade.\nStatus: {status}")
        except Exception as e:
            QMessageBox.warning(self, "Fel", f"Nycklar sparade till .env men anslutning misslyckades:\n{e}")

        self.accept()
