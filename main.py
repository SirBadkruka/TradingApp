import sys
import asyncio
from PyQt6.QtWidgets import QApplication
import qasync

from trading.hl_client import HyperliquidClient
from trading.websocket_feed import WebsocketFeed
from ui.main_window import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet("""
        QPushButton {
            border-radius: 6px;
            border: 1px solid #aaaaaa;
            background-color: #e8e8e8;
            color: #111111;
            padding: 3px 6px;
        }
        QPushButton:hover {
            background-color: #d0d0d0;
        }
    """)
    loop = qasync.QEventLoop(app)
    asyncio.set_event_loop(loop)

    client = HyperliquidClient()
    coins = ["BTC", "ETH", "SOL", "LINK", "SUI", "RENDER", "NEAR", "S", "HYPE", "FARTCOIN"]
    ws_feed = WebsocketFeed(coins, testnet=client.is_testnet)

    window = MainWindow(client, ws_feed)
    window.show()

    ws_feed._task = asyncio.ensure_future(ws_feed.start())

    with loop:
        loop.run_forever()


if __name__ == "__main__":
    main()
