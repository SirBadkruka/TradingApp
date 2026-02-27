import asyncio
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QStatusBar, QPushButton, QMessageBox, QTabWidget, QLabel
)
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt

from ui.order_panel import OrderPanel
from ui.strategy_panel import StrategyPanel
from ui.signal_panel import SignalPanel
from ui.chart_panel import ChartPanel
from ui.hotkey_settings import HotkeySettingsDialog
from ui.positions_panel import PositionsPanel
from ui.api_settings import ApiSettingsDialog
from utils.hotkey_manager import HotkeyManager


class MainWindow(QMainWindow):
    def __init__(self, client, ws_feed):
        super().__init__()
        self.client = client
        self.ws_feed = ws_feed
        self.setWindowTitle("HotKey Trader — Hyperliquid")
        self.setMinimumSize(520, 680)
        self.resize(620, 900)

        self._build_ui()
        self._setup_hotkeys()
        self._connect_signals()

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        # Anslutningsstatus + miljöväxlare
        top_row = QHBoxLayout()

        self.conn_label = QLabel()
        self.conn_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self._update_conn_label()
        top_row.addWidget(self.conn_label, stretch=1)

        self.env_btn = QPushButton()
        self.env_btn.setFixedWidth(110)
        self.env_btn.clicked.connect(self._switch_env)
        self._update_env_btn()
        top_row.addWidget(self.env_btn)

        layout.addLayout(top_row)

        # Flikar: Manuell handel | Algo
        self.tabs = QTabWidget()

        self.order_panel = OrderPanel(self.client)
        self.tabs.addTab(self.order_panel, "Manuell handel")

        self.strategy_panel = StrategyPanel(self.client)
        self.tabs.addTab(self.strategy_panel, "Algo-strategi")

        self.signal_panel = SignalPanel(self.client)
        self.tabs.addTab(self.signal_panel, "Signal")

        self.chart_panel = ChartPanel(self.client)
        self.tabs.addTab(self.chart_panel, "Graf")

        self.positions_panel = PositionsPanel(self.client)
        self.tabs.addTab(self.positions_panel, "Positioner")

        layout.addWidget(self.tabs)

        close_btn = QPushButton("Stäng applikationen")
        close_btn.setStyleSheet("background-color: #333333; color: #aaaaaa;")
        close_btn.clicked.connect(self._confirm_close)
        layout.addWidget(close_btn)

        self._build_menu()
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Ansluter...")

    def _build_menu(self):
        menu = self.menuBar()
        settings_menu = menu.addMenu("Inställningar")
        hotkey_action = settings_menu.addAction("Hotkeys...")
        hotkey_action.triggered.connect(self._open_hotkey_settings)
        api_action = settings_menu.addAction("API-nycklar...")
        api_action.triggered.connect(self._open_api_settings)

    def _setup_hotkeys(self):
        self.hm = HotkeyManager(self)
        self._callbacks = {
            "buy": self.order_panel.on_buy,
            "sell": self.order_panel.on_sell,
            "cancel_all": self.order_panel.on_cancel_all,
            "size_increase": self.order_panel.increase_size,
            "size_decrease": self.order_panel.decrease_size,
            "size_1x": lambda: self.order_panel.set_multiplier(1),
            "size_2x": lambda: self.order_panel.set_multiplier(2),
            "size_3x": lambda: self.order_panel.set_multiplier(3),
            "size_4x": lambda: self.order_panel.set_multiplier(4),
            "size_5x": lambda: self.order_panel.set_multiplier(5),
            "reduce_25": lambda: self.order_panel.reduce_position(0.25),
            "reduce_50": lambda: self.order_panel.reduce_position(0.50),
            "reduce_75": lambda: self.order_panel.reduce_position(0.75),
            "increase_50": lambda: self.order_panel.increase_position(0.50),
            "increase_100": lambda: self.order_panel.increase_position(1.00),
        }
        for action, cb in self._callbacks.items():
            self.hm.register(action, cb)

    def _update_conn_label(self):
        if self.client._live:
            self.conn_label.setText("● Ansluten Hyp")
            self.conn_label.setStyleSheet("color: #00cc44; font-weight: bold; padding: 4px;")
        else:
            self.conn_label.setText("● Ej ansluten Hyp")
            self.conn_label.setStyleSheet("color: #cc3333; font-weight: bold; padding: 4px;")

    def _update_env_btn(self):
        if self.client.is_testnet:
            self.env_btn.setText("TESTNET")
            self.env_btn.setStyleSheet(
                "background-color: #cc7700; color: white; font-weight: bold; border-radius: 4px; padding: 4px;"
            )
        else:
            self.env_btn.setText("MAINNET")
            self.env_btn.setStyleSheet(
                "background-color: #005599; color: white; font-weight: bold; border-radius: 4px; padding: 4px;"
            )

    def _switch_env(self):
        target_testnet = not self.client.is_testnet
        target_name = "TESTNET" if target_testnet else "MAINNET"

        if target_testnet and not self.client.has_testnet_keys:
            QMessageBox.warning(
                self, "Testnet-nycklar saknas",
                "Lägg till HL_TESTNET_WALLET_ADDRESS och HL_TESTNET_PRIVATE_KEY i .env\n"
                "Skapa nycklar på: https://app.hyperliquid-testnet.xyz/API"
            )
            return

        reply = QMessageBox.question(
            self, "Byt miljö",
            f"Byt till {target_name}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.client.switch_environment(target_testnet)
        asyncio.ensure_future(self.ws_feed.switch_environment(target_testnet))
        self._update_conn_label()
        self._update_env_btn()
        self.status_bar.showMessage(f"Bytte till {target_name}")

    def _connect_signals(self):
        self.ws_feed.price_updated.connect(self.order_panel.update_price)
        self.ws_feed.price_updated.connect(self.strategy_panel.update_price)
        self.ws_feed.price_updated.connect(self._on_price_update)

    def _on_price_update(self, coin: str, price: float):
        self.status_bar.showMessage(f"{coin}: ${price:,.2f}")

    def _open_hotkey_settings(self):
        dlg = HotkeySettingsDialog(self.hm, self._callbacks, self)
        dlg.exec()

    def _open_api_settings(self):
        dlg = ApiSettingsDialog(self.client, self)
        if dlg.exec():
            self._update_conn_label()
            self._update_env_btn()

    def closeEvent(self, event):
        event.ignore()
        self._confirm_close()

    def _confirm_close(self):
        first = QMessageBox.question(
            self, "Stäng applikationen",
            "Vill du stänga applikationen?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if first != QMessageBox.StandardButton.Yes:
            return
        second = QMessageBox.warning(
            self, "Är du helt säker?",
            "Är du helt säker på att du vill avsluta?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if second == QMessageBox.StandardButton.Yes:
            QApplication.quit()
