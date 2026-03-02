from datetime import datetime, timezone, timedelta
import asyncio
import logging

from utils.db import get_cursor
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QDoubleSpinBox, QComboBox, QGroupBox, QTextEdit
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QKeySequence, QShortcut

logger = logging.getLogger(__name__)

BASE_ORDER_USD = 2.0   # Default orderstorlek i dollar

# Antal decimaler per coin (szDecimals från Hyperliquid meta)
SZ_DECIMALS = {
    "BTC": 5, "ETH": 4, "SOL": 2, "ARB": 1,
    "SUI": 1, "HYPE": 2, "LINK": 2, "NEAR": 1,
}


class OrderPanel(QWidget):
    data_warning = pyqtSignal(str)  # tom sträng = ingen varning

    def __init__(self, client, parent=None):
        super().__init__(parent)
        self.client = client
        self.current_coin = "BTC"
        self.current_price = 0.0
        self.btc_price = 0.0
        self._cached_balance = 0.0
        self.base_usd = BASE_ORDER_USD
        self.multiplier = 1.0
        self.sl_timeframe = "1H"
        self._hl_high: float | None = None
        self._hl_low: float | None = None
        self.tp_pct = 1.0
        self._build_ui()
        asyncio.ensure_future(self._high_low_loop())
        asyncio.ensure_future(self._balance_loop())

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # Balance + Margin på samma rad
        balance_row = QHBoxLayout()
        self.balance_label = QLabel("Saldo: hämtar...")
        font_balance = QFont()
        font_balance.setPointSize(11)
        self.balance_label.setFont(font_balance)
        balance_row.addWidget(self.balance_label)

        balance_row.addSpacing(20)

        self.margin_label = QLabel("Margin: —")
        self.margin_label.setStyleSheet("color: #aaaaaa; font-size: 11px;")
        self.margin_label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        balance_row.addWidget(self.margin_label)
        balance_row.addStretch()
        layout.addLayout(balance_row)

        # Coin selector
        coin_row = QHBoxLayout()
        coin_row.addWidget(QLabel("Marknad:"))
        self.coin_combo = QComboBox()
        self.coin_combo.addItems(["BTC", "ETH", "SOL", "LINK", "SUI", "RENDER", "NEAR", "S", "HYPE", "FARTCOIN"])
        self.coin_combo.currentTextChanged.connect(self._on_coin_changed)
        self.coin_combo.currentTextChanged.connect(lambda _: asyncio.ensure_future(self._refresh_high_low()))
        coin_row.addWidget(self.coin_combo)
        layout.addLayout(coin_row)

        # High / Low från DB
        hl_group = QGroupBox("High / Low (stop loss-referens)")
        hl_layout = QVBoxLayout(hl_group)

        tf_row = QHBoxLayout()
        tf_row.addWidget(QLabel("Timeframe:"))
        self._sl_tf_buttons: dict[str, QPushButton] = {}
        for tf in ["5min", "15min", "1H", "4H", "D"]:
            btn = QPushButton(tf)
            btn.setFixedWidth(52)
            btn.clicked.connect(lambda _, t=tf: self._on_sl_tf_changed(t))
            self._sl_tf_buttons[tf] = btn
            tf_row.addWidget(btn)
        tf_row.addStretch()
        hl_layout.addLayout(tf_row)
        self._set_sl_tf_active("1H")

        btn_row = QHBoxLayout()
        self.high_btn = QPushButton("High: —")
        self.high_btn.setStyleSheet(
            "background-color: #dddddd; color: #cc2222; "
            "border: 1px solid #cccccc; padding: 4px;"
        )
        self.high_btn.setToolTip("Klicka för att sätta som stop loss-pris")
        self.high_btn.clicked.connect(self._set_sl_from_high)

        self.low_btn = QPushButton("Low: —")
        self.low_btn.setStyleSheet(
            "background-color: #dddddd; color: #228822; "
            "border: 1px solid #cccccc; padding: 4px;"
        )
        self.low_btn.setToolTip("Klicka för att sätta som stop loss-pris")
        self.low_btn.clicked.connect(self._set_sl_from_low)

        btn_row.addWidget(self.high_btn)
        btn_row.addWidget(self.low_btn)
        hl_layout.addLayout(btn_row)

        sl_row = QHBoxLayout()
        sl_row.addWidget(QLabel("Stop loss-pris:"))
        self.sl_price_spin = QDoubleSpinBox()
        self.sl_price_spin.setDecimals(2)
        self.sl_price_spin.setMinimum(0)
        self.sl_price_spin.setMaximum(10_000_000)
        self.sl_price_spin.setPrefix("$")
        self.sl_price_spin.setValue(0)
        self.sl_price_spin.setSpecialValueText("—")
        self.sl_price_spin.setFixedHeight(32)
        sl_row.addWidget(self.sl_price_spin)
        hl_layout.addLayout(sl_row)

        layout.addWidget(hl_group)

        # Take Profit
        tp_group = QGroupBox("Take Profit")
        tp_layout = QVBoxLayout(tp_group)

        tp_andel_row = QHBoxLayout()
        tp_andel_row.addWidget(QLabel("Andel:"))
        self._tp_pct_buttons: dict[float, QPushButton] = {}
        for label, pct in [("25%", 0.25), ("50%", 0.50), ("75%", 0.75), ("100%", 1.0)]:
            btn = QPushButton(label)
            btn.setFixedWidth(52)
            btn.clicked.connect(lambda _, p=pct: self._set_tp_pct(p))
            self._tp_pct_buttons[pct] = btn
            tp_andel_row.addWidget(btn)
        tp_andel_row.addStretch()
        tp_layout.addLayout(tp_andel_row)
        self._set_tp_pct_active(1.0)

        tp_price_row = QHBoxLayout()
        tp_price_row.addWidget(QLabel("TP-pris:"))
        self.tp_price_spin = QDoubleSpinBox()
        self.tp_price_spin.setDecimals(2)
        self.tp_price_spin.setMinimum(0)
        self.tp_price_spin.setMaximum(10_000_000)
        self.tp_price_spin.setPrefix("$")
        self.tp_price_spin.setValue(0)
        self.tp_price_spin.setSpecialValueText("—")
        self.tp_price_spin.setFixedHeight(32)
        tp_price_row.addWidget(self.tp_price_spin)
        self.tp_high_btn = QPushButton("High")
        self.tp_high_btn.setFixedWidth(52)
        self.tp_high_btn.setToolTip("Sätt TP till senaste High")
        self.tp_high_btn.clicked.connect(self._set_tp_from_high)
        tp_price_row.addWidget(self.tp_high_btn)
        self.tp_low_btn = QPushButton("Low")
        self.tp_low_btn.setFixedWidth(52)
        self.tp_low_btn.setToolTip("Sätt TP till senaste Low")
        self.tp_low_btn.clicked.connect(self._set_tp_from_low)
        tp_price_row.addWidget(self.tp_low_btn)
        tp_layout.addLayout(tp_price_row)

        tp_now_row = QHBoxLayout()
        tp_now_row.addStretch()
        self.tp_now_btn = QPushButton("Sätt TP nu")
        self.tp_now_btn.setStyleSheet("background-color: #225588; color: white;")
        self.tp_now_btn.setToolTip("Placera TP-order på befintlig position")
        self.tp_now_btn.clicked.connect(lambda: asyncio.ensure_future(self._on_set_tp_now()))
        tp_now_row.addWidget(self.tp_now_btn)
        tp_layout.addLayout(tp_now_row)

        layout.addWidget(tp_group)

        # Price display
        price_row = QHBoxLayout()
        self.price_label = QLabel("— —")
        font_price = QFont()
        font_price.setPointSize(16)
        font_price.setBold(True)
        self.price_label.setFont(font_price)
        self.price_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        price_row.addWidget(self.price_label, stretch=2)

        self.btc_ref_label = QLabel("")
        font_btc = QFont()
        font_btc.setPointSize(9)
        self.btc_ref_label.setFont(font_btc)
        self.btc_ref_label.setStyleSheet("color: #222222;")
        self.btc_ref_label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        price_row.addWidget(self.btc_ref_label, stretch=1)
        layout.addLayout(price_row)

        # Order size i dollar
        size_group = QGroupBox("Orderstorlek")
        size_layout = QVBoxLayout(size_group)

        base_row = QHBoxLayout()
        base_row.addWidget(QLabel("Basstorlek ($):"))
        self.size_spin = QDoubleSpinBox()
        self.size_spin.setDecimals(0)
        self.size_spin.setMinimum(1)
        self.size_spin.setMaximum(1_000_000)
        self.size_spin.setPrefix("$")
        self.size_spin.setValue(self.base_usd)
        self.size_spin.setFixedHeight(32)
        self.size_spin.valueChanged.connect(self._on_size_changed)
        base_row.addWidget(self.size_spin)
        size_layout.addLayout(base_row)
        size_layout.addSpacing(8)

        mult_row = QHBoxLayout()
        self._mult_buttons: dict[int, QPushButton] = {}
        for mult in range(1, 11):
            btn = QPushButton(f"{mult}x")
            btn.clicked.connect(lambda _, m=mult: self.set_multiplier(m))
            self._mult_buttons[mult] = btn
            mult_row.addWidget(btn)
        size_layout.addLayout(mult_row)

        self.effective_size_label = QLabel(self._effective_label())
        size_layout.addWidget(self.effective_size_label)
        layout.addWidget(size_group)

        # Buy / Sell buttons
        trade_row = QHBoxLayout()
        self.buy_btn = QPushButton("LONG (F1)")
        self.buy_btn.setStyleSheet("background-color: #00aa44; color: white; font-weight: bold; font-size: 14px;")
        self.buy_btn.setFixedHeight(44)
        self.buy_btn.clicked.connect(self.on_buy)

        self.sell_btn = QPushButton("SHORT (F10)")
        self.sell_btn.setStyleSheet("background-color: #cc2233; color: white; font-weight: bold; font-size: 14px;")
        self.sell_btn.setFixedHeight(44)
        self.sell_btn.clicked.connect(self.on_sell)

        trade_row.addWidget(self.buy_btn)
        trade_row.addWidget(self.sell_btn)
        layout.addLayout(trade_row)

        # Stäng position
        self.close_btn = QPushButton("CLOSE POSITION (Ctrl+W)")
        self.close_btn.setStyleSheet("background-color: #cc2233; color: white; font-weight: bold; font-size: 13px;")
        self.close_btn.setFixedHeight(40)
        self.close_btn.clicked.connect(self.on_close_position)
        layout.addWidget(self.close_btn)

        QShortcut(QKeySequence("Ctrl+W"), self).activated.connect(self.on_close_position)

        # Cancel button
        self.cancel_btn = QPushButton("CANCEL ALL (F3)")
        self.cancel_btn.setStyleSheet("background-color: #555555; color: white;")
        self.cancel_btn.clicked.connect(self.on_cancel_all)
        layout.addWidget(self.cancel_btn)

        # Position scaling
        scale_group = QGroupBox("Justera position")
        scale_layout = QHBoxLayout(scale_group)

        for label, pct in [("−25% (F5)", 0.25), ("−50% (F6)", 0.50), ("−75% (F7)", 0.75)]:
            btn = QPushButton(label)
            btn.setStyleSheet("background-color: #882222; color: white;")
            btn.clicked.connect(lambda _, p=pct: self.reduce_position(p))
            scale_layout.addWidget(btn)

        for label, pct in [("+50% (F8)", 0.50), ("+100% (F9)", 1.00)]:
            btn = QPushButton(label)
            btn.setStyleSheet("background-color: #226622; color: white;")
            btn.clicked.connect(lambda _, p=pct: self.increase_position(p))
            scale_layout.addWidget(btn)

        layout.addWidget(scale_group)

        # Order log
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setFixedHeight(120)
        self.log.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.log.setStyleSheet("background-color: #1e1e1e; color: #cccccc; font-family: monospace;")
        layout.addWidget(self.log)

    # ------------------------------------------------------------------
    # Hjälpmetoder
    # ------------------------------------------------------------------

    def _effective_usd(self) -> float:
        return self.base_usd * self.multiplier

    def _effective_label(self) -> str:
        usd = self._effective_usd()
        if self.current_price > 0:
            coins = usd / self.current_price
            return f"Order: ${usd:,.0f}  ({coins:.6f} {self.current_coin})"
        return f"Order: ${usd:,.0f}"

    def _usd_to_coins(self, usd: float) -> float:
        if self.current_price <= 0:
            return 0.0
        decimals = SZ_DECIMALS.get(self.current_coin, 4)
        return round(usd / self.current_price, decimals)

    def _on_coin_changed(self, coin: str):
        self.current_coin = coin
        self.current_price = 0.0
        self.price_label.setText(f"{coin}  —")
        if coin == "BTC":
            self.btc_ref_label.setText("")
        elif self.btc_price:
            self.btc_ref_label.setText(f"BTC ${self.btc_price:,.0f}")
        self._update_size_label()
        self.sl_price_spin.setValue(0)

    def _on_size_changed(self, value: float):
        self.base_usd = value
        self._update_size_label()

    def set_multiplier(self, mult: int):
        self.multiplier = float(mult)
        for m, btn in self._mult_buttons.items():
            btn.setStyleSheet("background-color: #aaaaaa; color: #111111; font-weight: bold;" if m == mult else "")
        self._update_size_label()

    def increase_size(self):
        self.size_spin.setValue(self.size_spin.value() * 1.1)

    def decrease_size(self):
        self.size_spin.setValue(self.size_spin.value() * 0.9)

    def _update_size_label(self):
        self.effective_size_label.setText(self._effective_label())

    def update_price(self, coin: str, price: float):
        if coin == "BTC":
            self.btc_price = price
            if self.current_coin == "BTC":
                self.btc_ref_label.setText("")
            else:
                self.btc_ref_label.setText(f"BTC ${price:,.0f}")
        if coin == self.current_coin:
            self.current_price = price
            self.price_label.setText(f"{coin}  ${price:,.2f}")
            self._update_size_label()

    def _log(self, msg: str):
        ts = datetime.now().strftime("%H:%M:%S")
        self.log.append(f"[{ts}] {msg}")

    async def _balance_loop(self):
        while True:
            try:
                await self._refresh_balance()
            except Exception as e:
                logger.error(f"_balance_loop fel: {e}")
            await asyncio.sleep(30)

    async def _refresh_balance(self):
        loop = asyncio.get_event_loop()
        balance, margin = await loop.run_in_executor(None, self.client.get_balance_and_margin)
        self._cached_balance = balance
        self.balance_label.setText(f"Saldo: ${balance:,.2f}")
        if margin > 0:
            self.margin_label.setText(f"Margin i bruk: ${margin:,.2f}")
            self.margin_label.setStyleSheet("color: #ffaa44; font-size: 11px;")
        else:
            self.margin_label.setText("Margin: —")
            self.margin_label.setStyleSheet("color: #aaaaaa; font-size: 11px;")

    # ------------------------------------------------------------------
    # High / Low från DB
    # ------------------------------------------------------------------

    def _fetch_high_low(self, coin: str, timeframe: str):
        try:
            with get_cursor() as cur:
                cur.execute(
                    "SELECT high, low, datetime FROM ohlcv WHERE ticker = %s AND timeframe = %s ORDER BY datetime DESC LIMIT 1",
                    (coin, timeframe),
                )
                row = cur.fetchone()
            if row:
                return float(row["high"]), float(row["low"]), row["datetime"]
        except Exception as e:
            logger.error(f"_fetch_high_low fel: {e}")
        return None, None, None

    # Max ålder per timeframe innan varning visas
    _STALE_LIMITS = {
        "5min": timedelta(minutes=15),
        "15min": timedelta(minutes=30),
        "1H":   timedelta(hours=2),
        "4H":   timedelta(hours=8),
        "D":    timedelta(days=2),
    }

    async def _refresh_high_low(self):
        loop = asyncio.get_event_loop()
        high, low, candle_dt = await loop.run_in_executor(
            None, self._fetch_high_low, self.current_coin, self.sl_timeframe
        )
        self._hl_high = high
        self._hl_low = low
        if high is not None:
            self.high_btn.setText(f"High: ${high:,.2f}")
        else:
            self.high_btn.setText("High: —")
        if low is not None:
            self.low_btn.setText(f"Low: ${low:,.2f}")
        else:
            self.low_btn.setText("Low: —")

        # Åldersvarning via signal
        if candle_dt is not None:
            now = datetime.now(timezone.utc)
            if candle_dt.tzinfo is None:
                candle_dt = candle_dt.replace(tzinfo=timezone.utc)
            age = now - candle_dt
            limit = self._STALE_LIMITS.get(self.sl_timeframe, timedelta(hours=2))
            if age > limit:
                total_minutes = int(age.total_seconds()) // 60
                days = total_minutes // 1440
                hours = (total_minutes % 1440) // 60
                mins = total_minutes % 60
                if days:
                    age_str = f"{days}d {hours}h"
                elif hours:
                    age_str = f"{hours}h {mins}min"
                else:
                    age_str = f"{mins} min"
                self.data_warning.emit(f"⚠ DB-data {age_str} gammal — starta schedulern")
            else:
                self.data_warning.emit("")
        else:
            self.data_warning.emit("")

    async def _high_low_loop(self):
        while True:
            await self._refresh_high_low()
            await asyncio.sleep(60)

    def _set_sl_tf_active(self, tf: str):
        for t, btn in self._sl_tf_buttons.items():
            if t == tf:
                btn.setStyleSheet("background-color: #225588; color: white; font-weight: bold;")
            else:
                btn.setStyleSheet("")

    def _on_sl_tf_changed(self, tf: str):
        self.sl_timeframe = tf
        self._set_sl_tf_active(tf)
        self.sl_price_spin.setValue(0)
        asyncio.ensure_future(self._refresh_high_low())

    def _set_sl_from_high(self):
        if self._hl_high is not None:
            self.sl_price_spin.setValue(self._hl_high)

    def _set_sl_from_low(self):
        if self._hl_low is not None:
            self.sl_price_spin.setValue(self._hl_low)

    def _set_tp_pct(self, pct: float):
        self.tp_pct = pct
        self._set_tp_pct_active(pct)

    def _set_tp_pct_active(self, pct: float):
        for p, btn in self._tp_pct_buttons.items():
            if p == pct:
                btn.setStyleSheet("background-color: #225588; color: white; font-weight: bold;")
            else:
                btn.setStyleSheet("")

    def _set_tp_from_high(self):
        if self._hl_high is not None:
            self.tp_price_spin.setValue(self._hl_high)

    def _set_tp_from_low(self):
        if self._hl_low is not None:
            self.tp_price_spin.setValue(self._hl_low)

    async def _on_set_tp_now(self):
        tp = self.tp_price_spin.value()
        if tp <= 0:
            self._log("NEKAD — inget TP-pris angivet")
            return
        loop = asyncio.get_event_loop()
        pos_size, is_long = await loop.run_in_executor(
            None, self.client.get_position_with_direction, self.current_coin
        )
        if pos_size <= 0 or is_long is None:
            self._log(f"NEKAD — ingen öppen position i {self.current_coin}")
            return
        decimals = SZ_DECIMALS.get(self.current_coin, 4)
        tp_size = round(pos_size * self.tp_pct, decimals)
        ok, err = self.client.place_take_profit(self.current_coin, is_long, tp_size, tp)
        if ok:
            self._log(f"TAKE PROFIT satt @ ${tp:,.2f}  ({int(self.tp_pct*100)}% av position)")
            self.tp_price_spin.setValue(0)
        else:
            self._log(f"TAKE PROFIT MISSLYCKADES — {err}")

    # ------------------------------------------------------------------
    # Order-actions
    # ------------------------------------------------------------------

    def on_buy(self):
        usd = self._effective_usd()
        size = self._usd_to_coins(usd)
        if size <= 0:
            self._log("NEKAD — inget pris tillgängligt ännu")
            return
        ok, err = self.client.place_order(self.current_coin, True, size, self.current_price)
        if ok:
            self._log(f"KÖP  ${usd:,.0f}  →  {size:.6f} {self.current_coin} @ ${self.current_price:,.2f}")
            asyncio.ensure_future(self._refresh_balance())
            self._place_sl_if_set(True, size)
            self._place_tp_if_set(True, size)
        else:
            self._log(f"NEKAD — {err}")

    def on_close_position(self):
        ok, err = self.client.close_position(self.current_coin)
        if ok:
            self._log(f"STÄNG POSITION  {self.current_coin}")
            asyncio.ensure_future(self._refresh_balance())
        else:
            self._log(f"NEKAD — {err}")

    def on_sell(self):
        usd = self._effective_usd()
        size = self._usd_to_coins(usd)
        if size <= 0:
            self._log("NEKAD — inget pris tillgängligt ännu")
            return
        ok, err = self.client.place_order(self.current_coin, False, size, self.current_price)
        if ok:
            self._log(f"SÄLJ ${usd:,.0f}  →  {size:.6f} {self.current_coin} @ ${self.current_price:,.2f}")
            asyncio.ensure_future(self._refresh_balance())
            self._place_sl_if_set(False, size)
            self._place_tp_if_set(False, size)
        else:
            self._log(f"NEKAD — {err}")

    def _place_sl_if_set(self, is_buy: bool, size: float):
        sl = self.sl_price_spin.value()
        if sl <= 0:
            return
        self.sl_price_spin.setValue(0)
        ok, err = self.client.place_stop_loss(self.current_coin, is_buy, size, sl)
        if ok:
            self._log(f"STOP LOSS satt @ ${sl:,.2f}")
        else:
            self._log(f"STOP LOSS MISSLYCKADES — {err}")

    def _place_tp_if_set(self, is_buy: bool, size: float):
        tp = self.tp_price_spin.value()
        if tp <= 0:
            return
        decimals = SZ_DECIMALS.get(self.current_coin, 4)
        tp_size = round(size * self.tp_pct, decimals)
        ok, err = self.client.place_take_profit(self.current_coin, is_buy, tp_size, tp)
        if ok:
            self._log(f"TAKE PROFIT satt @ ${tp:,.2f}  ({int(self.tp_pct*100)}%)")
            self.tp_price_spin.setValue(0)
        else:
            self._log(f"TAKE PROFIT MISSLYCKADES — {err}")

    def on_cancel_all(self):
        self.client.cancel_all_orders(self.current_coin)
        self._log(f"CANCEL alla {self.current_coin}")

    def reduce_position(self, pct: float):
        pos = self.client.get_position(self.current_coin)
        if pos <= 0:
            self._log(f"NEKAD — ingen öppen position i {self.current_coin}")
            return
        decimals = SZ_DECIMALS.get(self.current_coin, 4)
        size = round(pos * pct, decimals)
        value = size * self.current_price
        if value < 10:
            self._log(f"NEKAD — ordervärde ${value:.2f} under Hyperliquids minimum $10")
            return
        ok, err = self.client.place_order(self.current_coin, False, size, self.current_price)
        if ok:
            proceeds = size * self.current_price
            self._log(f"MINSKA {int(pct*100)}%  SÄLJ {size} {self.current_coin} @ ${self.current_price:,.2f}  (+${proceeds:,.2f})")
            asyncio.ensure_future(self._refresh_balance())
        else:
            self._log(f"NEKAD — {err}")

    def increase_position(self, pct: float):
        pos = self.client.get_position(self.current_coin)
        if pos <= 0:
            self._log(f"NEKAD — ingen öppen position att öka i {self.current_coin}")
            return
        decimals = SZ_DECIMALS.get(self.current_coin, 4)
        size = round(pos * pct, decimals)
        cost = size * self.current_price
        ok, err = self.client.place_order(self.current_coin, True, size, self.current_price)
        if ok:
            self._log(f"ÖKA +{int(pct*100)}%  KÖP {size:.6f} {self.current_coin} @ ${self.current_price:,.2f}  (kostnad: ${cost:,.2f})")
            asyncio.ensure_future(self._refresh_balance())
        else:
            self._log(f"NEKAD — {err}")
