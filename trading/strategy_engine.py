"""
Strategimotor — läser ticker_signals från TimescaleDB och triggar orders
när signalen byter tillstånd (t.ex. bearish → bullish = köp).

Logik:
  neutral/bearish → bullish  :  KÖP
  bullish → bearish/neutral  :  SÄLJ
"""
import asyncio
import logging

import psycopg2
import psycopg2.extras
from PyQt6.QtCore import QObject, pyqtSignal

logger = logging.getLogger(__name__)

DB_CONFIG = {
    "host": "localhost",
    "port": 5433,
    "database": "borskurser",
    "user": "root",
    "password": "password",
}


class StrategyEngine(QObject):
    # Signaler till UI
    signal_updated = pyqtSignal(str, str, str)   # ticker, timeframe, signal
    order_triggered = pyqtSignal(str, bool)       # ticker, is_buy
    status_changed = pyqtSignal(str)              # statusmeddelande
    engine_stopped = pyqtSignal()

    def __init__(self, client, tickers: list[str], timeframe: str = "1H", poll_interval: int = 60):
        super().__init__()
        self.client = client
        self.tickers = tickers
        self.timeframe = timeframe
        self.poll_interval = poll_interval
        self._running = False
        self._prev_signals: dict[str, str] = {}

    # ------------------------------------------------------------------
    # Start / Stop
    # ------------------------------------------------------------------

    async def start(self):
        self._running = True
        self.status_changed.emit(f"Strategimotor startad — {self.timeframe} — polling var {self.poll_interval}s")
        logger.info("StrategyEngine started")

        while self._running:
            try:
                rows = self._fetch_signals()
                self._process(rows)
            except Exception as e:
                logger.error(f"StrategyEngine fel: {e}")
                self.status_changed.emit(f"DB-fel: {e}")
            await asyncio.sleep(self.poll_interval)

        self.engine_stopped.emit()
        self.status_changed.emit("Strategimotor stoppad")

    def stop(self):
        self._running = False

    def emergency_stop(self):
        """Stänger alla positioner och stoppar motorn."""
        self._running = False
        for ticker in self.tickers:
            try:
                self.client.cancel_all_orders(ticker)
                pos = self.client.get_position(ticker)
                if pos > 0:
                    self.client.place_order(ticker, False, pos)
                    self.status_changed.emit(f"NÖDSTOPP: sålde {pos:.4f} {ticker}")
            except Exception as e:
                logger.error(f"emergency_stop fel för {ticker}: {e}")
        self.status_changed.emit("NÖDSTOPP genomfört — alla positioner stängda")

    # ------------------------------------------------------------------
    # Intern logik
    # ------------------------------------------------------------------

    def _fetch_signals(self) -> list[dict]:
        conn = psycopg2.connect(**DB_CONFIG)
        try:
            with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT ticker, timeframe, close, ma20, ma200, signal
                    FROM ticker_signals
                    WHERE ticker = ANY(%s) AND timeframe = %s
                    """,
                    (self.tickers, self.timeframe),
                )
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()

    def _process(self, rows: list[dict]):
        for row in rows:
            ticker = row["ticker"]
            signal = row["signal"]
            prev = self._prev_signals.get(ticker)

            self.signal_updated.emit(ticker, self.timeframe, signal)

            if prev is None:
                # Första poll — bara registrera, inga orders
                self._prev_signals[ticker] = signal
                continue

            if prev != signal:
                logger.info(f"{ticker} signal: {prev} → {signal}")
                if signal == "bullish":
                    self.order_triggered.emit(ticker, True)
                elif signal == "bearish":
                    self.order_triggered.emit(ticker, False)

            self._prev_signals[ticker] = signal
