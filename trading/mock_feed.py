"""
Mock WebsocketFeed for local testing without exchange connection.
Emits simulated price updates at a regular interval.
"""
import asyncio
import random
from PyQt6.QtCore import QObject, pyqtSignal


BASE_PRICES = {
    "BTC": 64287.0,
    "ETH": 1854.0,
    "SOL": 78.0,
    "ARB": 0.70,
}


class MockFeed(QObject):
    price_updated = pyqtSignal(str, float)
    orderbook_updated = pyqtSignal(str, dict)

    def __init__(self, coins: list[str]):
        super().__init__()
        self.coins = coins
        self._running = False
        self._prices = {c: BASE_PRICES.get(c, 100.0) for c in coins}

    async def start(self):
        self._running = True
        while self._running:
            for coin in self.coins:
                # Slumpmässig rörelse ±0.1%
                change = random.uniform(-0.001, 0.001)
                self._prices[coin] *= (1 + change)
                self.price_updated.emit(coin, self._prices[coin])
            await asyncio.sleep(1)

    def stop(self):
        self._running = False
