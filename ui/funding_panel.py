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

TICKERS = ["BTC", "ETH", "SOL", "LINK", "SUI", "RENDER", "NEAR", "S", "HYPE", "FARTCOIN"]

# label → SQL-intervall (None = senaste raden per ticker)
PERIODS = [
    ("Nu",   None),
    ("4H",   "4 hours"),
    ("24H",  "24 hours"),
    ("7D",   "7 days"),
    ("30D",  "30 days"),
]

COLUMNS = ["Coin"] + [p[0] for p in PERIODS]

# Skalvärde för heatmap-intensitet — Hyperliquid cappar positiv funding på 0.0000125
# Vid detta värde nås full röd/grön färg. Negativa rates kan gå lägre → djupare grön.
MAX_RATE = 0.0000125


def _funding_color(rate: float) -> str:
    """Returnerar bakgrundsfärg (hex) för ett funding rate-värde."""
    clamped = max(-1.0, min(1.0, rate / MAX_RATE))
    t = abs(clamped)

    # Bas (neutral): #3a3a3a
    base_r, base_g, base_b = 58, 58, 58

    if clamped > 0:
        # Positiv funding → röd
        target_r, target_g, target_b = 170, 30, 30
    else:
        # Negativ funding → grön
        target_r, target_g, target_b = 20, 130, 20

    r = int(base_r + (target_r - base_r) * t)
    g = int(base_g + (target_g - base_g) * t)
    b = int(base_b + (target_b - base_b) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


class FundingPanel(QWidget):
    def __init__(self, client, parent=None):
        super().__init__(parent)
        self.client = client
        self._refresh_task = None
        self._build_ui()
        asyncio.ensure_future(self._refresh())

    def _build_ui(self):
        layout = QVBoxLayout(self)

        ctrl_row = QHBoxLayout()
        ctrl_row.addWidget(QLabel("Auto-refresh var"))

        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(10, 3600)
        self.interval_spin.setValue(300)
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
        self.table.setColumnWidth(0, 90)
        hdr = self.table.horizontalHeader()
        for col in range(1, len(COLUMNS)):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)

        layout.addWidget(self.table)

        legend = QLabel(
            "Grön = negativ funding (shorts betalar longs)  |  Röd = positiv (longs betalar shorts)  |  Värden: % per timme"
        )
        legend.setStyleSheet("color: #888888; font-size: 10px; padding: 4px;")
        layout.addWidget(legend)

    # ------------------------------------------------------------------

    def _fetch_data(self) -> dict[str, dict[str, float | None]]:
        result: dict[str, dict[str, float | None]] = {t: {} for t in TICKERS}

        with get_cursor() as cur:
            for label, interval in PERIODS:
                if interval is None:
                    cur.execute("""
                        SELECT DISTINCT ON (ticker) ticker, funding_rate AS rate
                        FROM funding_rates
                        ORDER BY ticker, datetime DESC
                    """)
                else:
                    cur.execute("""
                        SELECT ticker, AVG(funding_rate) AS rate
                        FROM funding_rates
                        WHERE datetime >= NOW() - INTERVAL %s
                        GROUP BY ticker
                    """, (interval,))

                rates = {row["ticker"]: float(row["rate"]) for row in cur.fetchall()}
                for ticker in TICKERS:
                    result[ticker][label] = rates.get(ticker)

        return result

    async def _refresh(self):
        self.status_label.setText("Hämtar...")
        self.refresh_btn.setEnabled(False)
        try:
            loop = asyncio.get_event_loop()
            data = await loop.run_in_executor(None, self._fetch_data)
            self._populate_table(data)
            self.status_label.setText(f"Uppdaterad {datetime.now().strftime('%H:%M:%S')}")
        except Exception as e:
            logger.error(f"FundingPanel refresh fel: {e}")
            self.status_label.setText(f"Fel: {e}")
        finally:
            self.refresh_btn.setEnabled(True)

        if self._refresh_task:
            self._refresh_task.cancel()
        self._refresh_task = asyncio.ensure_future(self._schedule_next())

    async def _schedule_next(self):
        await asyncio.sleep(self.interval_spin.value())
        await self._refresh()

    def _populate_table(self, data: dict[str, dict[str, float | None]]):
        tickers = [t for t in TICKERS if any(v is not None for v in data[t].values())]
        self.table.setRowCount(len(tickers))

        cell_font = QFont("monospace", 9)
        coin_font = QFont("monospace", 10, QFont.Weight.Bold)

        for row_idx, ticker in enumerate(tickers):
            coin_item = QTableWidgetItem(ticker)
            coin_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            coin_item.setFont(coin_font)
            self.table.setItem(row_idx, 0, coin_item)

            for col_idx, (label, _) in enumerate(PERIODS, start=1):
                rate = data[ticker].get(label)
                if rate is not None:
                    text = f"{rate * 100:+.4f}%"
                    bg = _funding_color(rate)
                    fg = "#eeeeee"
                else:
                    text, bg, fg = "—", "#1e1e1e", "#666666"

                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                item.setFont(cell_font)
                item.setBackground(QColor(bg))
                item.setForeground(QColor(fg))
                self.table.setItem(row_idx, col_idx, item)
