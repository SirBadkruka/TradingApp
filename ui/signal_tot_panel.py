import asyncio
import logging
from datetime import datetime

from utils.db import get_cursor
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QSpinBox, QHeaderView,
    QDoubleSpinBox
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont

logger = logging.getLogger(__name__)

TIMEFRAMES = ["5min", "15min", "1H", "4H", "D"]
TICKERS = ["BTC", "ETH", "SOL", "LINK", "SUI", "RENDER", "NEAR", "S", "HYPE", "FARTCOIN"]
COLUMNS = ["Coin"] + TIMEFRAMES + ["Fund 24H", "5min(%)", "15min(%)", "D(%)"]

SIGNAL_STYLE = {
    "bullish": {"bg": "#77cc77", "fg": "#004400"},
    "bearish": {"bg": "#ee7777", "fg": "#440000"},
    "neutral": {"bg": "#4a4a4a", "fg": "#eeeeee"},
}

# Funding-tröskel för att signal ska gälla (% per timme × 10000 = visas i UI som "bps/h")
# Bullish giltigt om 24H funding ≤ +THRESHOLD
# Bearish giltigt om 24H funding ≥ −THRESHOLD
DEFAULT_THRESHOLD = 0.000008   # 0.0008% per timme ≈ 64% av Hyperliquid-cap


def _apply_funding_filter(signal: str, funding_24h: float | None, threshold: float) -> str:
    """Returnerar justerad signal baserat på funding rate."""
    if signal == "neutral" or funding_24h is None:
        return "neutral"
    if signal == "bullish" and funding_24h > threshold:
        return "neutral"
    if signal == "bearish" and funding_24h < -threshold:
        return "neutral"
    return signal


class SignalTotPanel(QWidget):
    def __init__(self, client, parent=None):
        super().__init__(parent)
        self.client = client
        self._refresh_task = None
        self._build_ui()
        asyncio.ensure_future(self._refresh())

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # Rad 1: auto-refresh + uppdatera-knapp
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

        # Rad 2: funding-tröskel
        threshold_row = QHBoxLayout()
        threshold_row.addWidget(QLabel("Funding-tröskel (% per timme):"))

        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setRange(0.0001, 0.01)
        self.threshold_spin.setSingleStep(0.0001)
        self.threshold_spin.setDecimals(4)
        self.threshold_spin.setValue(DEFAULT_THRESHOLD * 100)   # visa som %
        self.threshold_spin.setSuffix(" %")
        self.threshold_spin.setFixedWidth(110)
        self.threshold_spin.setToolTip(
            "Bullish ogiltigt om 24H funding > tröskeln\n"
            "Bearish ogiltigt om 24H funding < −tröskeln"
        )
        threshold_row.addWidget(self.threshold_spin)
        threshold_row.addStretch()
        layout.addLayout(threshold_row)

        # Tabell
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)

        hdr_font = QFont()
        hdr_font.setPointSize(10)
        hdr_font.setBold(True)
        self.table.horizontalHeader().setFont(hdr_font)

        self.table.setStyleSheet(
            "QTableWidget { background-color: #2a2a2a; color: #eeeeee; gridline-color: #444444; }"
            "QHeaderView::section { background-color: #333333; color: #eeeeee; border: 1px solid #444444; }"
        )
        self.table.setColumnWidth(0, 90)   # Coin
        hdr = self.table.horizontalHeader()
        for col in range(1, len(COLUMNS)):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)

        layout.addWidget(self.table)

        legend = QLabel(
            "Bullish/Bearish gäller bara vid balanserad funding  |  "
            "Fund 24H = snitt senaste 24h  |  Grön = negativ, Röd = positiv"
        )
        legend.setStyleSheet("color: #888888; font-size: 10px; padding: 4px;")
        layout.addWidget(legend)

    # ------------------------------------------------------------------

    def _fetch_data(self):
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

            funding_sql = """
                SELECT ticker, AVG(funding_rate) AS rate
                FROM funding_rates
                WHERE datetime >= NOW() - INTERVAL %s
                GROUP BY ticker
            """
            cur.execute(funding_sql, ("1 hour",))
            funding_1h_rows = cur.fetchall()

            cur.execute(funding_sql, ("4 hours",))
            funding_4h_rows = cur.fetchall()

            cur.execute(funding_sql, ("24 hours",))
            funding_24h_rows = cur.fetchall()

        signals: dict[str, dict[str, str]] = {}
        for row in signal_rows:
            t = row["ticker"]
            if t not in signals:
                signals[t] = {}
            signals[t][row["timeframe"]] = row["signal"]

        pct5  = {row["ticker"]: float(row["pct"]) for row in pct5_rows}
        pct15 = {row["ticker"]: float(row["pct"]) for row in pct15_rows}
        pctD  = {row["ticker"]: float(row["pct"]) for row in pctD_rows}

        funding_1h  = {row["ticker"]: float(row["rate"]) for row in funding_1h_rows}
        funding_4h  = {row["ticker"]: float(row["rate"]) for row in funding_4h_rows}
        funding_24h = {row["ticker"]: float(row["rate"]) for row in funding_24h_rows}

        return signals, pct5, pct15, pctD, funding_1h, funding_4h, funding_24h

    async def _refresh(self):
        self.status_label.setText("Hämtar...")
        self.refresh_btn.setEnabled(False)
        try:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(None, self._fetch_data)
            self._populate_table(*result)  # signals, pct5, pct15, pctD, f1h, f4h, f24h
            self.status_label.setText(f"Uppdaterad {datetime.now().strftime('%H:%M:%S')}")
        except Exception as e:
            logger.error(f"SignalTotPanel refresh fel: {e}")
            self.status_label.setText(f"Fel: {e}")
        finally:
            self.refresh_btn.setEnabled(True)

        if self._refresh_task:
            self._refresh_task.cancel()
        self._refresh_task = asyncio.ensure_future(self._schedule_next())

    async def _schedule_next(self):
        await asyncio.sleep(self.interval_spin.value())
        await self._refresh()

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

    def _funding_item(self, rate: float | None) -> QTableWidgetItem:
        if rate is None:
            item = QTableWidgetItem("—")
            item.setBackground(QColor("#1e1e1e"))
            item.setForeground(QColor("#666666"))
        else:
            text = f"{rate * 100:+.4f}%"
            if rate > 0:
                bg, fg = "#ee7777", "#440000"
            elif rate < 0:
                bg, fg = "#77cc77", "#004400"
            else:
                bg, fg = "#4a4a4a", "#eeeeee"
            item = QTableWidgetItem(text)
            item.setBackground(QColor(bg))
            item.setForeground(QColor(fg))
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        return item

    def _populate_table(self, signals, pct5, pct15, pctD, funding_1h, funding_4h, funding_24h):
        # Tröskel: UI visar % → omvandla till fraction
        threshold = self.threshold_spin.value() / 100.0

        # Vilket funding-fönster som används per timeframe
        tf_funding = {
            "5min":  funding_1h,
            "15min": funding_1h,
            "1H":    funding_1h,
            "4H":    funding_4h,
            "D":     funding_24h,
        }

        tickers = [t for t in TICKERS if t in signals]
        self.table.setRowCount(len(tickers))

        for row_idx, ticker in enumerate(tickers):
            # Coin
            coin_item = QTableWidgetItem(ticker)
            coin_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            coin_item.setFont(QFont("monospace", 10, QFont.Weight.Bold))
            self.table.setItem(row_idx, 0, coin_item)

            # Signaler per timeframe — filtrerade med matchande funding-fönster
            for col_idx, tf in enumerate(TIMEFRAMES, start=1):
                raw_signal = signals[ticker].get(tf, "neutral")
                fund = tf_funding[tf].get(ticker)
                signal = _apply_funding_filter(raw_signal, fund, threshold)
                style = SIGNAL_STYLE.get(signal, {"bg": "#1e1e1e", "fg": "#666666"})
                item = QTableWidgetItem(signal.upper())
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                item.setBackground(QColor(style["bg"]))
                item.setForeground(QColor(style["fg"]))
                self.table.setItem(row_idx, col_idx, item)

            # Fund 24H (referenskolumn)
            fund_col = len(TIMEFRAMES) + 1
            self.table.setItem(row_idx, fund_col, self._funding_item(funding_24h.get(ticker)))

            # 5min(%), 15min(%), D(%)
            pct_col = fund_col + 1
            self.table.setItem(row_idx, pct_col,     self._pct_item(pct5.get(ticker)))
            self.table.setItem(row_idx, pct_col + 1, self._pct_item(pct15.get(ticker)))
            self.table.setItem(row_idx, pct_col + 2, self._pct_item(pctD.get(ticker)))
