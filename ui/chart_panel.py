import asyncio
import logging

import psycopg2
import psycopg2.extras
import pyqtgraph as pg
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPainter, QPicture
from pyqtgraph import GraphicsObject

logger = logging.getLogger(__name__)

COINS = ["BTC", "ETH", "SOL", "LINK", "SUI", "RENDER", "NEAR", "S", "HYPE", "FARTCOIN"]
TIMEFRAMES = ["5min", "15min", "1H", "4H", "D"]

SIGNAL_BORDER = {
    "bullish": "2px solid #66dd66",
    "bearish": "2px solid #dd6666",
    "neutral": "2px solid #555555",
}

DB_CONFIG = {
    "host": "localhost",
    "port": 5433,
    "database": "borskurser",
    "user": "root",
    "password": "password",
}

pg.setConfigOption("background", "#1e1e1e")
pg.setConfigOption("foreground", "#cccccc")


class CandlestickItem(GraphicsObject):
    def __init__(self, data, candle_width: float = 3600):
        super().__init__()
        self.data = data  # list of (t, open, high, low, close)
        self.candle_width = candle_width
        self.picture = QPicture()
        self._draw()

    def _draw(self):
        p = QPainter(self.picture)
        half = self.candle_width / 2

        for t, o, h, l, c in self.data:
            color = QColor("#66dd66") if c >= o else QColor("#dd6666")
            p.setPen(pg.mkPen(color))
            p.setBrush(pg.mkBrush(color))
            p.drawLine(
                pg.QtCore.QPointF(t, l),
                pg.QtCore.QPointF(t, h)
            )
            body_top = max(o, c)
            body_bot = min(o, c)
            body_h = body_top - body_bot or 0.001
            p.drawRect(
                pg.QtCore.QRectF(t - half, body_bot, self.candle_width, body_h)
            )
        p.end()

    def paint(self, p, *args):
        p.drawPicture(0, 0, self.picture)

    def boundingRect(self):
        return pg.QtCore.QRectF(self.picture.boundingRect())


class ChartPanel(QWidget):
    def __init__(self, client, parent=None):
        super().__init__(parent)
        self.client = client
        self.selected_coin = "BTC"
        self.selected_tf = "1H"
        self._build_ui()
        asyncio.ensure_future(self._refresh())

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # --- Coin-knappar (två rader) ---
        self._coin_buttons: dict[str, QPushButton] = {}
        half = (len(COINS) + 1) // 2
        for row_idx, row_coins in enumerate([COINS[:half], COINS[half:]]):
            coin_row = QHBoxLayout()
            if row_idx == 0:
                coin_row.addWidget(QLabel("Coin:"))
            else:
                coin_row.addSpacing(38)  # justera mot "Coin:"-etiketten ovan
            for coin in row_coins:
                btn = QPushButton(coin)
                btn.setFixedWidth(70)
                btn.clicked.connect(lambda _, c=coin: self._on_coin_changed(c))
                self._coin_buttons[coin] = btn
                coin_row.addWidget(btn)
            coin_row.addStretch()
            layout.addLayout(coin_row)

        # --- Timeframe-knappar + antal ljus ---
        tf_row = QHBoxLayout()
        tf_row.addWidget(QLabel("Timeframe:"))
        self._tf_buttons: dict[str, QPushButton] = {}
        for tf in TIMEFRAMES:
            btn = QPushButton(tf)
            btn.setFixedWidth(52)
            btn.clicked.connect(lambda _, t=tf: self._on_tf_changed(t))
            self._tf_buttons[tf] = btn
            tf_row.addWidget(btn)

        tf_row.addSpacing(20)
        tf_row.addWidget(QLabel("Ljus:"))
        self.candle_spin = QSpinBox()
        self.candle_spin.setRange(20, 500)
        self.candle_spin.setValue(100)
        tf_row.addWidget(self.candle_spin)

        self.refresh_btn = QPushButton("Uppdatera")
        self.refresh_btn.clicked.connect(lambda: asyncio.ensure_future(self._refresh()))
        tf_row.addWidget(self.refresh_btn)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #888888; font-style: italic;")
        tf_row.addStretch()
        tf_row.addWidget(self.status_label)
        layout.addLayout(tf_row)

        # --- Graf ---
        date_axis = pg.DateAxisItem(orientation="bottom")
        self.plot_widget = pg.PlotWidget(axisItems={"bottom": date_axis})
        self.plot_widget.showGrid(x=True, y=True, alpha=0.2)
        self.plot_widget.getAxis("left").setStyle(tickFont=pg.QtGui.QFont("monospace", 8))
        self.plot_widget.getAxis("bottom").hide()
        self._legend = self.plot_widget.addLegend(offset=(10, 10))
        layout.addWidget(self.plot_widget, stretch=4)

        # --- Volymstaplar ---
        date_axis_vol = pg.DateAxisItem(orientation="bottom")
        self.vol_widget = pg.PlotWidget(axisItems={"bottom": date_axis_vol})
        self.vol_widget.showGrid(x=True, y=True, alpha=0.2)
        self.vol_widget.getAxis("left").setStyle(tickFont=pg.QtGui.QFont("monospace", 7))
        self.vol_widget.getAxis("bottom").setStyle(tickFont=pg.QtGui.QFont("monospace", 8))
        self.vol_widget.getPlotItem().vb.setXLink(self.plot_widget.getPlotItem().vb)
        layout.addWidget(self.vol_widget, stretch=1)

        # --- Crosshair ---
        pen = pg.mkPen("#888888", width=1, style=pg.QtCore.Qt.PenStyle.DashLine)
        self._vline = pg.InfiniteLine(angle=90, movable=False, pen=pen)
        self._hline = pg.InfiniteLine(angle=0,  movable=False, pen=pen,
            label="${value:,.2f}",
            labelOpts={"position": 0.05, "color": "#cccccc", "fill": "#1e1e1e", "movable": True})
        self.plot_widget.addItem(self._vline, ignoreBounds=True)
        self.plot_widget.addItem(self._hline, ignoreBounds=True)

        self._proxy = pg.SignalProxy(
            self.plot_widget.scene().sigMouseMoved,
            rateLimit=30,
            slot=self._on_mouse_moved,
        )

        self._tf_signals: dict[str, str] = {}
        self._coin_signals: dict[str, str] = {}
        self._set_coin_active("BTC")
        self._set_tf_active("1H")

    # ------------------------------------------------------------------

    def _on_mouse_moved(self, evt):
        pos = evt[0]
        vb = self.plot_widget.getPlotItem().vb
        if vb.sceneBoundingRect().contains(pos):
            mp = vb.mapSceneToView(pos)
            self._vline.setPos(mp.x())
            self._hline.setPos(mp.y())

    def _set_coin_active(self, coin: str):
        for c, btn in self._coin_buttons.items():
            border = SIGNAL_BORDER.get(self._coin_signals.get(c, "neutral"), "2px solid #555555")
            if c == coin:
                btn.setStyleSheet(f"background-color: #666666; color: white; font-weight: bold; border: {border};")
            else:
                btn.setStyleSheet(f"border: {border};")

    def _set_tf_active(self, tf: str):
        for t, btn in self._tf_buttons.items():
            border = SIGNAL_BORDER.get(self._tf_signals.get(t, "neutral"), "2px solid #555555")
            if t == tf:
                btn.setStyleSheet(f"background-color: #666666; color: white; font-weight: bold; border: {border};")
            else:
                btn.setStyleSheet(f"border: {border};")

    def _on_coin_changed(self, coin: str):
        self.selected_coin = coin
        self._set_coin_active(coin)
        asyncio.ensure_future(self._refresh())

    def _on_tf_changed(self, tf: str):
        self.selected_tf = tf
        self._set_tf_active(tf)
        asyncio.ensure_future(self._refresh())

    # ------------------------------------------------------------------

    def _fetch_signals(self, coin: str) -> dict[str, str]:
        conn = psycopg2.connect(**DB_CONFIG)
        try:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(
                    "SELECT timeframe, signal FROM ticker_signals WHERE ticker = %s",
                    (coin,),
                )
                return {row["timeframe"]: row["signal"] for row in cur.fetchall()}
        finally:
            conn.close()

    def _fetch_all_coin_signals(self, tf: str) -> dict[str, str]:
        conn = psycopg2.connect(**DB_CONFIG)
        try:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(
                    "SELECT ticker, signal FROM ticker_signals WHERE timeframe = %s",
                    (tf,),
                )
                return {row["ticker"]: row["signal"] for row in cur.fetchall()}
        finally:
            conn.close()

    def _fetch_chart_data(self, coin: str, tf: str, limit: int):
        ohlcv = self._fetch_ohlcv(coin, tf, limit + 200)
        levels = self.client.get_position_levels(coin)
        signals = self._fetch_signals(coin)
        coin_signals = self._fetch_all_coin_signals(tf)
        return ohlcv, levels, signals, coin_signals

    def _fetch_ohlcv(self, coin: str, tf: str, limit: int):
        conn = psycopg2.connect(**DB_CONFIG)
        try:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT datetime, open, high, low, close, volume
                    FROM ohlcv
                    WHERE ticker = %s AND timeframe = %s
                    ORDER BY datetime DESC
                    LIMIT %s
                    """,
                    (coin, tf, limit),
                )
                rows = cur.fetchall()
        finally:
            conn.close()
        return list(reversed(rows))

    async def _refresh(self):
        self.refresh_btn.setEnabled(False)
        self.status_label.setText("Hämtar...")
        try:
            coin = self.selected_coin
            tf = self.selected_tf
            limit = self.candle_spin.value()
            loop = asyncio.get_event_loop()
            rows, levels, signals, coin_signals = await loop.run_in_executor(None, self._fetch_chart_data, coin, tf, limit)
            self._tf_signals = signals
            self._coin_signals = coin_signals
            self._set_tf_active(self.selected_tf)
            self._set_coin_active(self.selected_coin)
            self._draw_chart(rows, levels, limit)
            from datetime import datetime
            self.status_label.setText(f"{coin} {tf} — {datetime.now().strftime('%H:%M:%S')}")
        except Exception as e:
            logger.error(f"ChartPanel refresh fel: {e}")
            self.status_label.setText(f"Fel: {e}")
        finally:
            self.refresh_btn.setEnabled(True)

    def _add_hline(self, price: float, color: str, label: str):
        line = pg.InfiniteLine(
            pos=price,
            angle=0,
            pen=pg.mkPen(color, width=1, style=pg.QtCore.Qt.PenStyle.DashLine),
            label=f"{label}: ${{value:,.2f}}",
            labelOpts={"color": color, "position": 0.05, "fill": "#1e1e1e"},
        )
        self.plot_widget.addItem(line)

    def _draw_chart(self, rows, levels: dict, display_limit: int = 100):
        self.plot_widget.clear()
        self._legend.clear()
        self.vol_widget.clear()
        self.plot_widget.addItem(self._vline, ignoreBounds=True)
        self.plot_widget.addItem(self._hline, ignoreBounds=True)

        if not rows:
            return

        # Beräkna MA på alla hämtade candles (limit+200) för korrekt MA200
        all_closes = [float(row["close"]) for row in rows]

        ma20_all, ma200_all = [], []
        for i in range(len(all_closes)):
            ma20_all.append(sum(all_closes[max(0, i - 19):i + 1]) / min(i + 1, 20))
            ma200_all.append(sum(all_closes[max(0, i - 199):i + 1]) / min(i + 1, 200))

        # Visa bara de senaste display_limit candlarna
        rows = rows[-display_limit:]
        ma20_all = ma20_all[-display_limit:]
        ma200_all = ma200_all[-display_limit:]

        # Konvertera datetime till Unix-timestamp (sekunder)
        timestamps = [row["datetime"].timestamp() for row in rows]

        # Beräkna ljusbredd från valt timeframe (70% av intervallet)
        tf_seconds = {"5min": 300, "15min": 900, "1H": 3600, "4H": 14400, "D": 86400}
        candle_width = tf_seconds.get(self.selected_tf, 3600) * 0.7

        candles = []
        for ts, row in zip(timestamps, rows):
            candles.append((ts, float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"])))

        # Candlesticks
        self.plot_widget.addItem(CandlestickItem(candles, candle_width))
        self.plot_widget.enableAutoRange()

        # MA20
        ma20_item = self.plot_widget.plot(timestamps, ma20_all, pen=pg.mkPen("#ff9900", width=2))
        ma20_item.setZValue(10)
        self._legend.addItem(ma20_item, "MA20")

        # MA200
        ma200_item = self.plot_widget.plot(timestamps, ma200_all, pen=pg.mkPen("#4488ff", width=2))
        ma200_item.setZValue(10)
        self._legend.addItem(ma200_item, "MA200")

        # Entry och Stop Loss
        if levels.get("entry"):
            self._add_hline(levels["entry"], "#ffcc00", "Entry")
        if levels.get("sl"):
            self._add_hline(levels["sl"], "#ff4444", "SL")

        # Volym
        volumes = [float(row["volume"] or 0) for row in rows]
        vol_brushes = [
            pg.mkBrush("#66dd6680") if float(row["close"]) >= float(row["open"])
            else pg.mkBrush("#dd666680")
            for row in rows
        ]
        vol_bars = pg.BarGraphItem(
            x=timestamps,
            height=volumes,
            width=candle_width,
            brushes=vol_brushes,
            pen=pg.mkPen(None),
        )
        self.vol_widget.addItem(vol_bars)
        self.vol_widget.enableAutoRange()
