import asyncio
import logging
from datetime import datetime

import psycopg2
import psycopg2.extras
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QSpinBox, QHeaderView
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont

logger = logging.getLogger(__name__)

TIMEFRAMES = ["5min", "15min", "1H", "4H", "D"]
TICKERS = ["BTC", "ETH", "SOL", "LINK", "SUI", "RENDER", "NEAR", "S", "HYPE", "FARTCOIN"]
COLUMNS = ["Coin"] + TIMEFRAMES + ["D(%)"]

SIGNAL_STYLE = {
    "bullish":  {"bg": "#1a4a1a", "fg": "#66dd66"},
    "bearish":  {"bg": "#4a1a1a", "fg": "#dd6666"},
    "neutral":  {"bg": "#525252", "fg": "#aaaaaa"},
}

DB_CONFIG = {
    "host": "localhost",
    "port": 5433,
    "database": "borskurser",
    "user": "root",
    "password": "password",
}


class SignalPanel(QWidget):
    def __init__(self, client, parent=None):
        super().__init__(parent)
        self.client = client
        self._refresh_task = None
        self._build_ui()
        asyncio.ensure_future(self._refresh())

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # Kontrollrad
        ctrl_row = QHBoxLayout()
        ctrl_row.addWidget(QLabel("Auto-refresh var"))
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(10, 3600)
        self.interval_spin.setValue(60)
        self.interval_spin.setSuffix(" s")
        ctrl_row.addWidget(self.interval_spin)

        self.refresh_btn = QPushButton("Uppdatera nu")
        self.refresh_btn.clicked.connect(lambda: asyncio.ensure_future(self._refresh()))
        ctrl_row.addWidget(self.refresh_btn)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #888888; font-style: italic;")
        ctrl_row.addStretch()
        ctrl_row.addWidget(self.status_label)
        layout.addLayout(ctrl_row)

        # Tabell
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)

        font = QFont()
        font.setPointSize(10)
        font.setBold(True)
        self.table.horizontalHeader().setFont(font)

        self.table.setColumnWidth(0, 90)   # Coin
        header = self.table.horizontalHeader()
        for col in range(1, len(COLUMNS)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)

        layout.addWidget(self.table)

        legend = QLabel("Bullish: pris > MA20 & MA200 — Bearish: pris < MA20 & MA200 — Neutralt: övriga fall")
        legend.setStyleSheet("color: #888888; font-size: 10px; padding: 4px;")
        layout.addWidget(legend)

    # ------------------------------------------------------------------

    def _fetch_data(self) -> tuple[dict[str, dict[str, str]], dict[str, float | None]]:
        conn = psycopg2.connect(**DB_CONFIG)
        try:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                # Signaler per timeframe
                cur.execute(
                    """
                    SELECT ticker, timeframe, signal
                    FROM ticker_signals
                    WHERE timeframe = ANY(%s)
                    ORDER BY ticker, timeframe
                    """,
                    (TIMEFRAMES,),
                )
                signal_rows = cur.fetchall()

                # D(%) — senaste dagliga förändringen
                cur.execute(
                    """
                    SELECT DISTINCT ON (ticker) ticker, pct
                    FROM (
                        SELECT ticker,
                               ROUND(
                                 (close - LAG(close) OVER (PARTITION BY ticker ORDER BY datetime))
                                 / LAG(close) OVER (PARTITION BY ticker ORDER BY datetime) * 100
                               , 2) AS pct,
                               datetime
                        FROM ohlcv
                        WHERE timeframe = 'D'
                          AND datetime >= NOW() - INTERVAL '3 days'
                    ) sub
                    WHERE pct IS NOT NULL
                    ORDER BY ticker, datetime DESC
                    """
                )
                pct_rows = cur.fetchall()
        finally:
            conn.close()

        signals: dict[str, dict[str, str]] = {}
        for row in signal_rows:
            t = row["ticker"]
            if t not in signals:
                signals[t] = {}
            signals[t][row["timeframe"]] = row["signal"]

        pct: dict[str, float | None] = {row["ticker"]: float(row["pct"]) for row in pct_rows}

        return signals, pct

    async def _refresh(self):
        self.status_label.setText("Hämtar...")
        self.refresh_btn.setEnabled(False)
        try:
            loop = asyncio.get_event_loop()
            signals, pct = await loop.run_in_executor(None, self._fetch_data)
            self._populate_table(signals, pct)
            self.status_label.setText(f"Uppdaterad {datetime.now().strftime('%H:%M:%S')}")
        except Exception as e:
            logger.error(f"SignalPanel refresh fel: {e}")
            self.status_label.setText(f"Fel: {e}")
        finally:
            self.refresh_btn.setEnabled(True)

        if self._refresh_task:
            self._refresh_task.cancel()
        self._refresh_task = asyncio.ensure_future(self._schedule_next())

    async def _schedule_next(self):
        await asyncio.sleep(self.interval_spin.value())
        await self._refresh()

    def _populate_table(self, signals: dict[str, dict[str, str]], pct: dict[str, float | None]):
        tickers = [t for t in TICKERS if t in signals]
        self.table.setRowCount(len(tickers))

        for row_idx, ticker in enumerate(tickers):
            # Coin
            coin_item = QTableWidgetItem(ticker)
            coin_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            coin_item.setFont(QFont("monospace", 10, QFont.Weight.Bold))
            self.table.setItem(row_idx, 0, coin_item)

            # Signaler per timeframe
            for col_idx, tf in enumerate(TIMEFRAMES, start=1):
                signal = signals[ticker].get(tf, "—")
                style = SIGNAL_STYLE.get(signal, {"bg": "#1e1e1e", "fg": "#666666"})
                item = QTableWidgetItem(signal.upper())
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                item.setBackground(QColor(style["bg"]))
                item.setForeground(QColor(style["fg"]))
                self.table.setItem(row_idx, col_idx, item)

            # D(%)
            pct_val = pct.get(ticker)
            pct_col = len(COLUMNS) - 1
            if pct_val is not None:
                pct_text = f"{pct_val:+.2f}%"
                bg = "#1a4a1a" if pct_val >= 0 else "#4a1a1a"
                fg = "#66dd66" if pct_val >= 0 else "#dd6666"
            else:
                pct_text = "—"
                bg = "#1e1e1e"
                fg = "#666666"

            pct_item = QTableWidgetItem(pct_text)
            pct_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            pct_item.setBackground(QColor(bg))
            pct_item.setForeground(QColor(fg))
            self.table.setItem(row_idx, pct_col, pct_item)
