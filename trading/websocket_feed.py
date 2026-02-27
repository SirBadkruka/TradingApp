"""
Hyperliquid websocket feed.
Streams real-time price and orderbook data.
"""
import asyncio
import json
import websockets
from PyQt6.QtCore import QObject, pyqtSignal

HL_WS_MAINNET = "wss://api.hyperliquid.xyz/ws"
HL_WS_TESTNET = "wss://api.hyperliquid-testnet.xyz/ws"


class WebsocketFeed(QObject):
    price_updated = pyqtSignal(str, float)      # coin, price
    orderbook_updated = pyqtSignal(str, dict)   # coin, {bids, asks}

    def __init__(self, coins: list[str], testnet: bool = False):
        super().__init__()
        self.coins = coins
        self._running = False
        self._ws_url = HL_WS_TESTNET if testnet else HL_WS_MAINNET
        self._task = None

    async def switch_environment(self, testnet: bool):
        self._ws_url = HL_WS_TESTNET if testnet else HL_WS_MAINNET
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = asyncio.ensure_future(self.start())

    async def start(self):
        self._running = True
        try:
            async with websockets.connect(self._ws_url) as ws:
                for coin in self.coins:
                    await ws.send(json.dumps({
                        "method": "subscribe",
                        "subscription": {"type": "l2Book", "coin": coin}
                    }))
                    await ws.send(json.dumps({
                        "method": "subscribe",
                        "subscription": {"type": "trades", "coin": coin}
                    }))
                while self._running:
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=30)
                        self._handle(json.loads(msg))
                    except asyncio.TimeoutError:
                        await ws.send(json.dumps({"method": "ping"}))
        except asyncio.CancelledError:
            pass

    def stop(self):
        self._running = False

    def _handle(self, data: dict):
        channel = data.get("channel", "")
        if channel == "l2Book":
            coin = data["data"]["coin"]
            bids = data["data"]["levels"][0]
            asks = data["data"]["levels"][1]
            self.orderbook_updated.emit(coin, {"bids": bids, "asks": asks})
            if bids:
                self.price_updated.emit(coin, float(bids[0]["px"]))
        elif channel == "trades":
            trades = data.get("data", [])
            if trades:
                coin = trades[0]["coin"]
                self.price_updated.emit(coin, float(trades[0]["px"]))
