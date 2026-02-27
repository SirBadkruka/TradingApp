"""
Strategipanel — visar signalstatus per ticker och styr strategimotorn.
"""
import asyncio
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QComboBox, QGroupBox, QTableWidget,
    QTableWidgetItem, QSpinBox, QDoubleSpinBox, QCheckBox, QScrollArea
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QColor

from trading.strategy_engine import StrategyEngine

SIGNAL_COLORS = {
    "bullish": "#1a7a1a",
    "bearish": "#8b0000",
    "neutral": "#555555",
}

ALL_TICKERS = ["BTC", "ETH", "SOL", "LINK", "SUI", "RENDER", "NEAR", "S", "HYPE", "FARTCOIN"]
TIMEFRAMES = ["5min", "15min", "1H", "4H", "D"]


class StrategyPanel(QWidget):
    def __init__(self, client, parent=None):
        super().__init__(parent)
        self.client = client
        self.engine: StrategyEngine | None = None
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # --- Ticker-val (två rader) ---
        ticker_group = QGroupBox("Välj tickers")
        ticker_vlayout = QVBoxLayout(ticker_group)
        self.ticker_checks: dict[str, QCheckBox] = {}
        half = (len(ALL_TICKERS) + 1) // 2
        for row_tickers in [ALL_TICKERS[:half], ALL_TICKERS[half:]]:
            row = QHBoxLayout()
            for ticker in row_tickers:
                cb = QCheckBox(ticker)
                cb.setChecked(ticker in ("BTC", "ETH", "SOL"))
                self.ticker_checks[ticker] = cb
                row.addWidget(cb)
            row.addStretch()
            ticker_vlayout.addLayout(row)
        layout.addWidget(ticker_group)

        # --- Konfiguration ---
        config_group = QGroupBox("Algo-konfiguration")
        config_layout = QHBoxLayout(config_group)

        config_layout.addWidget(QLabel("Timeframe:"))
        self.selected_timeframe = "1H"
        self._tf_buttons: dict[str, QPushButton] = {}
        for tf in TIMEFRAMES:
            btn = QPushButton(tf)
            btn.setFixedWidth(52)
            btn.clicked.connect(lambda _, t=tf: self._on_tf_changed(t))
            self._tf_buttons[tf] = btn
            config_layout.addWidget(btn)
        self._set_tf_active("1H")

        config_layout.addWidget(QLabel("Polling:"))
        self.poll_spin = QSpinBox()
        self.poll_spin.setRange(10, 3600)
        self.poll_spin.setValue(60)
        self.poll_spin.setSuffix(" s")
        config_layout.addWidget(self.poll_spin)

        layout.addWidget(config_group)

        # --- Orderstorlek ---
        size_group = QGroupBox("Orderstorlek per trade")
        size_layout = QHBoxLayout(size_group)

        size_layout.addWidget(QLabel("Typ:"))
        self.size_type_combo = QComboBox()
        self.size_type_combo.addItems(["Fast belopp ($)", "% av saldo"])
        self.size_type_combo.currentIndexChanged.connect(self._on_size_type_changed)
        size_layout.addWidget(self.size_type_combo)

        self.size_spin = QDoubleSpinBox()
        self.size_spin.setDecimals(2)
        self.size_spin.setRange(1, 1_000_000)
        self.size_spin.setValue(100)
        self.size_spin.setPrefix("$")
        size_layout.addWidget(self.size_spin)

        self.size_hint = QLabel("")
        self.size_hint.setStyleSheet("color: #888888;")
        size_layout.addWidget(self.size_hint)

        layout.addWidget(size_group)

        # --- Signaltabell ---
        signal_group = QGroupBox("Signaler")
        signal_layout = QVBoxLayout(signal_group)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Ticker", "Signal", "Pris", "Orderstorlek"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setFixedHeight(180)
        signal_layout.addWidget(self.table)
        layout.addWidget(signal_group)

        # --- Knappar ---
        btn_row = QHBoxLayout()

        self.start_btn = QPushButton("Starta algo")
        self.start_btn.setStyleSheet("background-color: #1a5c1a; color: white; font-weight: bold;")
        self.start_btn.setFixedHeight(40)
        self.start_btn.clicked.connect(self._toggle_engine)
        btn_row.addWidget(self.start_btn)

        self.stop_btn = QPushButton("NÖDSTOPP")
        self.stop_btn.setStyleSheet("background-color: #8b0000; color: white; font-weight: bold; font-size: 13px;")
        self.stop_btn.setFixedHeight(40)
        self.stop_btn.clicked.connect(self._emergency_stop)
        self.stop_btn.setEnabled(False)
        btn_row.addWidget(self.stop_btn)

        layout.addLayout(btn_row)

        # --- Statusrad ---
        self.status_label = QLabel("Algo inaktiv")
        font = QFont()
        font.setItalic(True)
        self.status_label.setFont(font)
        self.status_label.setStyleSheet("color: #888888;")
        layout.addWidget(self.status_label)

    # ------------------------------------------------------------------
    # Orderstorlek
    # ------------------------------------------------------------------

    def _on_size_type_changed(self, index: int):
        if index == 0:  # Fast belopp
            self.size_spin.setPrefix("$")
            self.size_spin.setSuffix("")
            self.size_spin.setRange(1, 1_000_000)
            self.size_spin.setValue(1000)
        else:  # % av saldo
            self.size_spin.setPrefix("")
            self.size_spin.setSuffix(" %")
            self.size_spin.setRange(0.1, 100)
            self.size_spin.setValue(5)

    def _calc_order_size(self, price: float) -> float:
        """Beräknar antal enheter att köpa/sälja baserat på vald typ."""
        if price <= 0:
            return 0.0
        if self.size_type_combo.currentIndex() == 0:
            return round(self.size_spin.value() / price, 6)
        else:
            balance = self.client.balance
            usd = balance * (self.size_spin.value() / 100)
            return round(usd / price, 6)

    # ------------------------------------------------------------------
    # Timeframe-val
    # ------------------------------------------------------------------

    def _set_tf_active(self, tf: str):
        for t, btn in self._tf_buttons.items():
            if t == tf:
                btn.setStyleSheet("background-color: #444444; color: white; font-weight: bold;")
            else:
                btn.setStyleSheet("")

    def _on_tf_changed(self, tf: str):
        self.selected_timeframe = tf
        self._set_tf_active(tf)

    # ------------------------------------------------------------------
    # Start / Stop
    # ------------------------------------------------------------------

    def _selected_tickers(self) -> list[str]:
        return [t for t, cb in self.ticker_checks.items() if cb.isChecked()]

    def _toggle_engine(self):
        if self.engine and self.engine._running:
            self.engine.stop()
            self._set_stopped_state()
        else:
            self._start_engine()

    def _start_engine(self):
        tickers = self._selected_tickers()
        if not tickers:
            self.status_label.setText("Välj minst en ticker!")
            return

        self.engine = StrategyEngine(
            client=self.client,
            tickers=tickers,
            timeframe=self.selected_timeframe,
            poll_interval=self.poll_spin.value(),
        )
        self.engine.signal_updated.connect(self._on_signal_updated)
        self.engine.order_triggered.connect(self._on_order_triggered)
        self.engine.status_changed.connect(self._on_status_changed)
        self.engine.engine_stopped.connect(self._on_engine_stopped)

        asyncio.ensure_future(self.engine.start())

        self.start_btn.setText("Stoppa algo")
        self.start_btn.setStyleSheet("background-color: #885500; color: white; font-weight: bold;")
        self.stop_btn.setEnabled(True)
        self._lock_config(True)

    def _emergency_stop(self):
        if self.engine:
            self.engine.emergency_stop()
        self._set_stopped_state()

    def _set_stopped_state(self):
        self.start_btn.setText("Starta algo")
        self.start_btn.setStyleSheet("background-color: #1a5c1a; color: white; font-weight: bold;")
        self.stop_btn.setEnabled(False)
        self._lock_config(False)

    def _lock_config(self, locked: bool):
        for btn in self._tf_buttons.values():
            btn.setEnabled(not locked)
        self.poll_spin.setEnabled(not locked)
        self.size_type_combo.setEnabled(not locked)
        self.size_spin.setEnabled(not locked)
        for cb in self.ticker_checks.values():
            cb.setEnabled(not locked)

    # ------------------------------------------------------------------
    # Signalhantering från motorn
    # ------------------------------------------------------------------

    def _on_signal_updated(self, ticker: str, timeframe: str, signal: str):
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0) and self.table.item(row, 0).text() == ticker:
                self._set_row(row, ticker, signal)
                return
        row = self.table.rowCount()
        self.table.insertRow(row)
        self._set_row(row, ticker, signal)

    def _set_row(self, row: int, ticker: str, signal: str):
        color = QColor(SIGNAL_COLORS.get(signal, "#555555"))
        for col, text in enumerate([ticker, signal.upper(), "", ""]):
            item = QTableWidgetItem(text)
            item.setBackground(color)
            item.setForeground(QColor("white"))
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, col, item)

    def update_price(self, coin: str, price: float):
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0) and self.table.item(row, 0).text() == coin:
                price_item = self.table.item(row, 2)
                if price_item:
                    price_item.setText(f"${price:,.2f}")
                size_item = self.table.item(row, 3)
                if size_item:
                    sz = self._calc_order_size(price)
                    size_item.setText(f"{sz:.6f}")

    def _on_order_triggered(self, ticker: str, is_buy: bool):
        price = self._get_price_for(ticker)
        size = self._calc_order_size(price)
        if size <= 0:
            self._on_status_changed(f"ALGO: {ticker} — kan inte beräkna orderstorlek (pris saknas)")
            return
        ok, err = self.client.place_order(ticker, is_buy, size, price)
        action = "KÖP" if is_buy else "SÄLJ"
        if ok:
            self._on_status_changed(f"ALGO: {action} {size:.6f} {ticker} @ ${price:,.2f}")
        else:
            self._on_status_changed(f"ALGO NEKAD: {err}")

    def _get_price_for(self, ticker: str) -> float:
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0) and self.table.item(row, 0).text() == ticker:
                item = self.table.item(row, 2)
                if item and item.text():
                    try:
                        return float(item.text().replace("$", "").replace(",", ""))
                    except ValueError:
                        pass
        return 0.0

    def _on_status_changed(self, msg: str):
        self.status_label.setText(msg)

    def _on_engine_stopped(self):
        self._set_stopped_state()
