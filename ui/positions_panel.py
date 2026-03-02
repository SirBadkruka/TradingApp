"""
Visar alla öppna positioner på Hyperliquid.
Uppdateras automatiskt var 15:e sekund.
"""
import asyncio
import logging
from datetime import datetime

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont

logger = logging.getLogger(__name__)

COLUMNS = ["Coin", "Size", "Riktning", "Entry", "Marknadspris", "PnL", ""]


class PositionsPanel(QWidget):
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
        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #888888; font-style: italic;")
        ctrl_row.addWidget(self.status_label)
        ctrl_row.addStretch()

        self.refresh_btn = QPushButton("Uppdatera nu")
        self.refresh_btn.clicked.connect(lambda: asyncio.ensure_future(self._refresh()))
        ctrl_row.addWidget(self.refresh_btn)
        layout.addLayout(ctrl_row)

        # Tabell
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.horizontalHeader().setStretchLastSection(True)

        font = QFont()
        font.setPointSize(10)
        font.setBold(True)
        self.table.horizontalHeader().setFont(font)

        self.table.setStyleSheet(
            "QTableWidget { background-color: #2a2a2a; color: #eeeeee; gridline-color: #444444; }"
            "QHeaderView::section { background-color: #333333; color: #eeeeee; border: 1px solid #444444; }"
        )
        self.table.setColumnWidth(0, 70)   # Coin
        self.table.setColumnWidth(1, 100)  # Size
        self.table.setColumnWidth(2, 80)   # Riktning
        self.table.setColumnWidth(3, 110)  # Entry
        self.table.setColumnWidth(4, 110)  # Marknadspris
        self.table.setColumnWidth(5, 100)  # PnL
        self.table.setColumnWidth(6, 70)   # Stäng-knapp

        layout.addWidget(self.table)

        # Summering
        self.total_label = QLabel("")
        self.total_label.setStyleSheet("font-size: 11px; padding: 4px;")
        layout.addWidget(self.total_label)

    def _fetch_positions(self):
        state = self.client.get_account_state()
        return state.get("assetPositions", [])

    async def _refresh(self):
        self.refresh_btn.setEnabled(False)
        self.status_label.setText("Hämtar...")
        try:
            loop = asyncio.get_event_loop()
            positions = await loop.run_in_executor(None, self._fetch_positions)
            self._populate(positions)
            self.status_label.setText(f"Uppdaterad {datetime.now().strftime('%H:%M:%S')}")
        except Exception as e:
            logger.error(f"PositionsPanel refresh fel: {e}")
            self.status_label.setText(f"Fel: {e}")
        finally:
            self.refresh_btn.setEnabled(True)

        if self._refresh_task:
            self._refresh_task.cancel()
        self._refresh_task = asyncio.ensure_future(self._schedule_next())

    async def _close(self, coin: str):
        loop = asyncio.get_event_loop()
        ok, err = await loop.run_in_executor(None, lambda: self.client.close_position(coin))
        if ok:
            self.status_label.setText(f"Stängde {coin}")
        else:
            self.status_label.setText(f"Fel: {err}")
        await self._refresh()

    async def _schedule_next(self):
        await asyncio.sleep(15)
        await self._refresh()

    def _populate(self, positions):
        # Filtrera bort noll-positioner
        active = [
            p for p in positions
            if abs(float(p["position"]["szi"])) > 0
        ]

        self.table.setRowCount(len(active))

        total_pnl = 0.0
        for row, p in enumerate(active):
            pos = p["position"]
            coin = pos["coin"]
            szi = float(pos["szi"])
            entry = float(pos["entryPx"]) if pos.get("entryPx") else 0.0
            market_px = float(pos.get("positionValue", 0)) / abs(szi) if szi else 0.0
            unrealized_pnl = float(pos.get("unrealizedPnl", 0))
            total_pnl += unrealized_pnl

            direction = "LONG" if szi > 0 else "SHORT"
            dir_color = "#66dd66" if szi > 0 else "#dd6666"
            dir_bg = "#1a4a1a" if szi > 0 else "#4a1a1a"

            pnl_color = "#66dd66" if unrealized_pnl >= 0 else "#dd6666"
            pnl_bg = "#1a4a1a" if unrealized_pnl >= 0 else "#4a1a1a"

            def cell(text, bg=None, fg="#eeeeee", bold=False):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if bg:
                    item.setBackground(QColor(bg))
                item.setForeground(QColor(fg))
                if bold:
                    f = QFont()
                    f.setBold(True)
                    item.setFont(f)
                return item

            self.table.setItem(row, 0, cell(coin, bold=True))
            self.table.setItem(row, 1, cell(f"{abs(szi):.5f}"))
            self.table.setItem(row, 2, cell(direction, bg=dir_bg, fg=dir_color, bold=True))
            self.table.setItem(row, 3, cell(f"${entry:,.2f}"))
            self.table.setItem(row, 4, cell(f"${market_px:,.2f}" if market_px else "—"))
            self.table.setItem(row, 5, cell(
                f"{unrealized_pnl:+.2f}$",
                bg=pnl_bg, fg=pnl_color, bold=True
            ))

            close_btn = QPushButton("Stäng")
            close_btn.setStyleSheet(
                "background-color: #cc2233; color: white; font-weight: bold; border-radius: 3px;"
            )
            close_btn.clicked.connect(lambda _, c=coin: asyncio.ensure_future(self._close(c)))
            self.table.setCellWidget(row, 6, close_btn)

        if active:
            pnl_color = "#66dd66" if total_pnl >= 0 else "#dd6666"
            self.total_label.setText(
                f"Totalt orealiserad PnL: "
                f"<span style='color:{pnl_color}; font-weight:bold;'>{total_pnl:+.2f}$</span>"
            )
            self.total_label.setTextFormat(Qt.TextFormat.RichText)
        else:
            self.total_label.setText("Inga öppna positioner")
            self.total_label.setStyleSheet("color: #888888; font-size: 11px; padding: 4px;")
