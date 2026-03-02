import os
import sys
import subprocess
import asyncio
from PyQt6.QtWidgets import QApplication
import qasync

from trading.hl_client import HyperliquidClient
from trading.websocket_feed import WebsocketFeed
from ui.main_window import MainWindow

SCHEDULER_DIR = "/home/ofor/tradingdatabas"
SCHEDULER_PID = "/tmp/hl_scheduler.pid"


def _ensure_scheduler():
    """Startar schedulern om den inte redan kör."""
    if os.path.exists(SCHEDULER_PID):
        try:
            with open(SCHEDULER_PID) as f:
                pid = int(f.read().strip())
            os.kill(pid, 0)  # kontrollerar att processen lever
            return  # redan igång
        except (ProcessLookupError, ValueError):
            pass  # PID-filen är gammal — starta om

    subprocess.Popen(
        [sys.executable, "scheduler.py"],
        cwd=SCHEDULER_DIR,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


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

    _ensure_scheduler()
    client = HyperliquidClient()
    coins = ["BTC", "ETH", "SOL", "LINK", "SUI", "RENDER", "NEAR", "S", "HYPE", "FARTCOIN"]
    ws_feed = WebsocketFeed(coins, testnet=client.is_testnet)

    window = MainWindow(client, ws_feed)
    window.resize(1200, 900)
    window.show()

    ws_feed._task = asyncio.ensure_future(ws_feed.start())

    with loop:
        loop.run_forever()


if __name__ == "__main__":
    main()
