import asyncio
import logging
from datetime import datetime

from utils.db import get_cursor
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QSpinBox, QHeaderView
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont

logger = logging.getLogger(__name__)

TIMEFRAMES = ["5min", "15min", "1H", "4H", "D"]
TICKERS = ["BTC", "ETH", "SOL", "LINK", "SUI", "RENDER", "NEAR", "S", "HYPE", "FARTCOIN"]
COLUMNS = ["Coin"] + TIMEFRAMES + ["5min(%)", "15min(%)", "D(%)", "ATR 5min", "ATR 15min", "ATR 1H"]

SIGNAL_STYLE = {
    "bullish":  {"bg": "#77cc77", "fg": "#004400"},
    "bearish":  {"bg": "#ee7777", "fg": "#440000"},
    "neutral":  {"bg": "#4a4a4a", "fg": "#eeeeee"},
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

        self.table.setStyleSheet(
            "QTableWidget { background-color: #2a2a2a; color: #eeeeee; gridline-color: #444444; }"
            "QHeaderView::section { background-color: #333333; color: #eeeeee; border: 1px solid #444444; }"
        )
        self.table.setColumnWidth(0, 90)   # Coin
        header = self.table.horizontalHeader()
        for col in range(1, len(COLUMNS)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)

        layout.addWidget(self.table)

        legend = QLabel("Bullish: pris > MA20 & MA200 — Bearish: pris < MA20 & MA200 — Neutralt: övriga fall")
        legend.setStyleSheet("color: #888888; font-size: 10px; padding: 4px;")
        layout.addWidget(legend)

    # ------------------------------------------------------------------

    def _fetch_data(self) -> tuple[dict[str, dict[str, str]], dict[str, float | None], dict[str, float | None], dict[str, float | None], dict[str, float | None], dict[str, float | None], dict[str, float | None]]:
        pct_sql = """
            SELECT DISTINCT ON (ticker) ticker, pct
            FROM (
                SELECT ticker,
                       ROUND(
                         (close - LAG(close) OVER (PARTITION BY ticker ORDER BY datetime))
                         / LAG(close) OVER (PARTITION BY ticker ORDER BY datetime) * 100
                       , 2) AS pct,
                       datetime
                FROM ohlcv
                WHERE timeframe = %s
                  AND datetime >= NOW() - INTERVAL '3 days'
            ) sub
            WHERE pct IS NOT NULL
            ORDER BY ticker, datetime DESC
        """
        with get_cursor() as cur:
            cur.execute(
                "SELECT ticker, timeframe, signal FROM ticker_signals WHERE timeframe = ANY(%s) ORDER BY ticker, timeframe",
                (TIMEFRAMES,),
            )
            signal_rows = cur.fetchall()

            cur.execute(pct_sql, ("5min",))
            pct5_rows = cur.fetchall()

            cur.execute(pct_sql, ("15min",))
            pct15_rows = cur.fetchall()

            cur.execute(pct_sql, ("D",))
            pctD_rows = cur.fetchall()

            cur.execute("SELECT ticker, atr_exp FROM atr WHERE timeframe = '5min'")
            atr5_rows = cur.fetchall()

            cur.execute("SELECT ticker, atr_exp FROM atr WHERE timeframe = '15min'")
            atr15_rows = cur.fetchall()

            cur.execute("SELECT ticker, atr_exp FROM atr WHERE timeframe = '1H'")
            atr1h_rows = cur.fetchall()

        signals: dict[str, dict[str, str]] = {}
        for row in signal_rows:
            t = row["ticker"]
            if t not in signals:
                signals[t] = {}
            signals[t][row["timeframe"]] = row["signal"]

        pct5:  dict[str, float | None] = {row["ticker"]: float(row["pct"]) for row in pct5_rows}
        pct15: dict[str, float | None] = {row["ticker"]: float(row["pct"]) for row in pct15_rows}
        pctD:  dict[str, float | None] = {row["ticker"]: float(row["pct"]) for row in pctD_rows}

        def _to_atr_dict(rows) -> dict[str, float | None]:
            return {row["ticker"]: float(row["atr_exp"]) for row in rows if row["atr_exp"] is not None}

        return signals, pct5, pct15, pctD, _to_atr_dict(atr5_rows), _to_atr_dict(atr15_rows), _to_atr_dict(atr1h_rows)

    async def _refresh(self):
        self.status_label.setText("Hämtar...")
        self.refresh_btn.setEnabled(False)
        try:
            loop = asyncio.get_event_loop()
            signals, pct5, pct15, pctD, atr5, atr15, atr1h = await loop.run_in_executor(None, self._fetch_data)
            self._populate_table(signals, pct5, pct15, pctD, atr5, atr15, atr1h)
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

    def _atr_item(self, val: float | None) -> QTableWidgetItem:
        if val is not None:
            text = f"{val:.3f}x"
            bg = "#77cc77" if val >= 1.0 else "#ee7777"
            fg = "#004400" if val >= 1.0 else "#440000"
        else:
            text, bg, fg = "—", "#1e1e1e", "#666666"
        item = QTableWidgetItem(text)
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        item.setBackground(QColor(bg))
        item.setForeground(QColor(fg))
        return item

    def _pct_item(self, val: float | None) -> QTableWidgetItem:
        if val is not None:
            text = f"{val:+.2f}%"
            bg = "#77cc77" if val >= 0 else "#ee7777"
            fg = "#004400" if val >= 0 else "#440000"
        else:
            text, bg, fg = "—", "#1e1e1e", "#666666"
        item = QTableWidgetItem(text)
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        item.setBackground(QColor(bg))
        item.setForeground(QColor(fg))
        return item

    def _populate_table(
        self,
        signals: dict[str, dict[str, str]],
        pct5: dict[str, float | None],
        pct15: dict[str, float | None],
        pctD: dict[str, float | None],
        atr5: dict[str, float | None],
        atr15: dict[str, float | None],
        atr1h: dict[str, float | None],
    ):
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

            # 5min(%), 15min(%), D(%)
            pct_col = len(TIMEFRAMES) + 1
            self.table.setItem(row_idx, pct_col,     self._pct_item(pct5.get(ticker)))
            self.table.setItem(row_idx, pct_col + 1, self._pct_item(pct15.get(ticker)))
            self.table.setItem(row_idx, pct_col + 2, self._pct_item(pctD.get(ticker)))

            # ATR-exp per timeframe — grön ≥1.0 expanderande, röd <1.0 kontraherande
            self.table.setItem(row_idx, pct_col + 3, self._atr_item(atr5.get(ticker)))
            self.table.setItem(row_idx, pct_col + 4, self._atr_item(atr15.get(ticker)))
            self.table.setItem(row_idx, pct_col + 5, self._atr_item(atr1h.get(ticker)))
