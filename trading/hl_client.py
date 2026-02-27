"""
Hyperliquid client wrapper.
Handles order placement and account info via the hyperliquid-python-sdk.

Kräver följande i .env:
    HL_WALLET_ADDRESS=0x...
    HL_PRIVATE_KEY=0x...

Om nycklarna saknas körs klienten i mock-läge (orders printas i terminalen).
"""
import logging
import os

import eth_account
from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)


class HyperliquidClient:

    def __init__(self):
        self.is_testnet = os.getenv("HL_TESTNET", "false").lower() == "true"

        if self.is_testnet:
            self.wallet_address = os.getenv("HL_TESTNET_WALLET_ADDRESS", "")
            private_key = os.getenv("HL_TESTNET_PRIVATE_KEY", "")
        else:
            self.wallet_address = os.getenv("HL_WALLET_ADDRESS", "")
            private_key = os.getenv("HL_PRIVATE_KEY", "")

        if private_key:
            self._setup_live(private_key)
        else:
            logger.warning("HL_PRIVATE_KEY saknas — kör i mock-läge")
            self._setup_mock()

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------

    def _setup_live(self, private_key: str):
        from hyperliquid.exchange import Exchange
        from hyperliquid.info import Info
        from hyperliquid.utils.constants import MAINNET_API_URL, TESTNET_API_URL

        api_url = TESTNET_API_URL if self.is_testnet else MAINNET_API_URL
        env_label = "TESTNET" if self.is_testnet else "MAINNET"

        self.wallet = eth_account.Account.from_key(private_key)
        if not self.wallet_address:
            self.wallet_address = self.wallet.address

        self.info = Info(api_url, skip_ws=True)
        self.exchange = Exchange(self.wallet, api_url, account_address=self.wallet_address)
        self._live = True
        logger.info(f"Ansluten till Hyperliquid {env_label}: {self.wallet_address}")

    def _setup_mock(self):
        self.wallet = None
        self.info = None
        self.exchange = None
        self._live = False
        self._mock_balance = 100_000.0
        self._mock_positions = {}  # coin -> size

    @property
    def has_testnet_keys(self) -> bool:
        return bool(os.getenv("HL_TESTNET_PRIVATE_KEY", ""))

    def switch_environment(self, testnet: bool):
        self.is_testnet = testnet
        if testnet:
            self.wallet_address = os.getenv("HL_TESTNET_WALLET_ADDRESS", "")
            private_key = os.getenv("HL_TESTNET_PRIVATE_KEY", "")
        else:
            self.wallet_address = os.getenv("HL_WALLET_ADDRESS", "")
            private_key = os.getenv("HL_PRIVATE_KEY", "")

        if private_key:
            self._setup_live(private_key)
        else:
            logger.warning("Privat nyckel saknas — kör i mock-läge")
            self._setup_mock()

    # ------------------------------------------------------------------
    # Balance
    # ------------------------------------------------------------------

    def get_balance_and_margin(self) -> tuple[float, float]:
        """Returnerar (saldo, margin_i_bruk). Ett API-anrop."""
        if self._live:
            try:
                spot_state = self.info.spot_user_state(self.wallet_address)
                spot_usdc = sum(
                    float(b["total"])
                    for b in spot_state.get("balances", [])
                    if b["coin"] == "USDC"
                )
                state = self.info.user_state(self.wallet_address)
                perps = float(state["marginSummary"]["accountValue"])
                margin_used = float(state["marginSummary"]["totalMarginUsed"])
                return spot_usdc + perps, margin_used
            except Exception as e:
                logger.error(f"get_balance_and_margin error: {e}")
                return 0.0, 0.0
        return self._mock_balance, 0.0

    @property
    def balance(self) -> float:
        return self.get_balance_and_margin()[0]

    # ------------------------------------------------------------------
    # Position
    # ------------------------------------------------------------------

    def get_position(self, coin: str) -> float:
        if self._live:
            try:
                state = self.info.user_state(self.wallet_address)
                for pos in state.get("assetPositions", []):
                    if pos["position"]["coin"] == coin:
                        return abs(float(pos["position"]["szi"]))
                return 0.0
            except Exception as e:
                logger.error(f"get_position error: {e}")
                return 0.0
        return self._mock_positions.get(coin, 0.0)

    def get_position_with_direction(self, coin: str) -> tuple[float, bool | None]:
        """Returnerar (abs_size, is_long). is_long=None om ingen position."""
        if self._live:
            try:
                state = self.info.user_state(self.wallet_address)
                for pos in state.get("assetPositions", []):
                    if pos["position"]["coin"] == coin:
                        szi = float(pos["position"]["szi"])
                        if abs(szi) > 0:
                            return abs(szi), szi > 0
                return 0.0, None
            except Exception as e:
                logger.error(f"get_position_with_direction error: {e}")
                return 0.0, None
        pos = self._mock_positions.get(coin, 0.0)
        return pos, (True if pos > 0 else None)

    def get_account_state(self):
        if self._live:
            try:
                return self.info.user_state(self.wallet_address)
            except Exception as e:
                logger.error(f"get_account_state error: {e}")
                return {}
        return {"balance": self._mock_balance}

    # ------------------------------------------------------------------
    # Orders
    # ------------------------------------------------------------------

    def place_order(self, coin: str, is_buy: bool, size: float, price: float = None):
        if self._live:
            try:
                if is_buy:
                    result = self.exchange.market_open(coin, True, size)
                else:
                    result = self.exchange.market_open(coin, False, size)

                logger.info(f"place_order result: {result}")

                if result.get("status") == "ok":
                    # Kolla att ordern faktiskt gick igenom på exchange-nivå
                    statuses = (
                        result.get("response", {})
                        .get("data", {})
                        .get("statuses", [])
                    )
                    for s in statuses:
                        if "error" in s:
                            return False, s["error"]
                    return True, None
                else:
                    return False, str(result)
            except Exception as e:
                logger.error(f"place_order error: {e}")
                return False, str(e)

        # Mock-läge
        cost = size * (price or 0)
        if is_buy:
            if price and cost > self._mock_balance:
                return False, f"Otillräckligt saldo (${self._mock_balance:,.2f})"
            if price:
                self._mock_balance -= cost
            self._mock_positions[coin] = self._mock_positions.get(coin, 0.0) + size
        else:
            pos = self._mock_positions.get(coin, 0.0)
            if size > pos:
                return False, f"Otillräcklig position ({pos:.4f} {coin})"
            if price:
                self._mock_balance += cost
            self._mock_positions[coin] = pos - size

        action = "BUY" if is_buy else "SELL"
        print(f"[ORDER] {action} {size} {coin} @ {'market' if price is None else price}")
        return True, None

    def close_position(self, coin: str) -> tuple[bool, str | None]:
        if self._live:
            try:
                result = self.exchange.market_close(coin)
                logger.info(f"close_position result: {result}")
                if result is None:
                    return False, f"Ingen öppen position i {coin}"
                if result.get("status") == "ok":
                    statuses = (
                        result.get("response", {})
                        .get("data", {})
                        .get("statuses", [])
                    )
                    for s in statuses:
                        if "error" in s:
                            return False, s["error"]
                    return True, None
                return False, str(result)
            except Exception as e:
                logger.error(f"close_position error: {e}")
                return False, str(e)
        return True, None

    def get_position_levels(self, coin: str) -> dict:
        """Returnerar entry-pris, stop loss-pris och riktning för ett coin.
        Returnerar {} om ingen öppen position finns."""
        if not self._live:
            return {}
        try:
            state = self.info.user_state(self.wallet_address)
            entry_px = None
            direction = None
            for p in state.get("assetPositions", []):
                pos = p["position"]
                if pos["coin"] == coin and abs(float(pos["szi"])) > 0:
                    entry_px = float(pos["entryPx"]) if pos.get("entryPx") else None
                    direction = "LONG" if float(pos["szi"]) > 0 else "SHORT"
                    break
            if entry_px is None:
                return {}

            sl_px = None
            orders = self.info.frontend_open_orders(self.wallet_address)
            for o in orders:
                ot = o.get("orderType", "")
                if o.get("coin") == coin and "Stop" in ot:
                    sl_px = float(o["triggerPx"]) if o.get("triggerPx") else None
                    break

            return {"entry": entry_px, "sl": sl_px, "direction": direction}
        except Exception as e:
            logger.error(f"get_position_levels error: {e}")
            return {}

    def place_stop_loss(self, coin: str, is_buy: bool, size: float, sl_price: float) -> tuple[bool, str | None]:
        """Lägger en stop loss-order (reduce_only trigger-order) på Hyperliquid."""
        if self._live:
            try:
                result = self.exchange.order(
                    coin,
                    not is_buy,   # SL är motsatt riktning mot positionen
                    size,
                    sl_price,
                    {"trigger": {"triggerPx": sl_price, "isMarket": True, "tpsl": "sl"}},
                    reduce_only=True,
                )
                logger.info(f"place_stop_loss result: {result}")
                if result.get("status") == "ok":
                    statuses = (
                        result.get("response", {})
                        .get("data", {})
                        .get("statuses", [])
                    )
                    for s in statuses:
                        if "error" in s:
                            return False, s["error"]
                    return True, None
                return False, str(result)
            except Exception as e:
                logger.error(f"place_stop_loss error: {e}")
                return False, str(e)
        print(f"[STOP LOSS] {'SELL' if is_buy else 'BUY'} {size} {coin} @ ${sl_price:,.2f}")
        return True, None

    def place_take_profit(self, coin: str, is_buy: bool, size: float, tp_price: float) -> tuple[bool, str | None]:
        """Lägger en take profit-order (reduce_only trigger-order) på Hyperliquid."""
        if self._live:
            try:
                result = self.exchange.order(
                    coin,
                    not is_buy,
                    size,
                    tp_price,
                    {"trigger": {"triggerPx": tp_price, "isMarket": True, "tpsl": "tp"}},
                    reduce_only=True,
                )
                logger.info(f"place_take_profit result: {result}")
                if result.get("status") == "ok":
                    statuses = (
                        result.get("response", {})
                        .get("data", {})
                        .get("statuses", [])
                    )
                    for s in statuses:
                        if "error" in s:
                            return False, s["error"]
                    return True, None
                return False, str(result)
            except Exception as e:
                logger.error(f"place_take_profit error: {e}")
                return False, str(e)
        print(f"[TAKE PROFIT] {'SELL' if is_buy else 'BUY'} {size} {coin} @ ${tp_price:,.2f}")
        return True, None

    def cancel_all_orders(self, coin: str = None):
        if self._live:
            try:
                open_orders = self.info.open_orders(self.wallet_address)
                cancels = [
                    {"coin": o["coin"], "oid": o["oid"]}
                    for o in open_orders
                    if coin is None or o["coin"] == coin
                ]
                if cancels:
                    self.exchange.bulk_cancel(cancels)
                    logger.info(f"Cancellerade {len(cancels)} orders")
            except Exception as e:
                logger.error(f"cancel_all_orders error: {e}")
            return

        print(f"[CANCEL] All orders{' for ' + coin if coin else ''}")
