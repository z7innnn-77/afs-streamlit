"""Separate paper account for financing and borrowed-share positions."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import cached_property

from execution import BROKER_FEE_RATE, fee, sales_tax


FINANCE_BUY = "融資買進"
FINANCE_SELL = "融資賣出還款"
SHORT_SELL = "融券賣出（放空）"
SHORT_COVER = "融券買進（回補）"
ACTIONS = (FINANCE_BUY, FINANCE_SELL, SHORT_SELL, SHORT_COVER)
OPENING_ACTIONS = (FINANCE_BUY, SHORT_SELL)
BUYING_ACTIONS = (FINANCE_BUY, SHORT_COVER)
MARKET_ORDER = "市價"
LIMIT_ORDER = "限價"
LOAN_RATE = Decimal("0.60")
COLLATERAL_RATE = Decimal("1.00")
ZERO = Decimal("0.00")


def money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class CreditPosition:
    shares: int = 0
    gross: Decimal = ZERO
    opening_costs: Decimal = ZERO
    funding: Decimal = ZERO  # loan for a long, collateral for a short

    def merge(self, other):
        return CreditPosition(self.shares + other.shares, self.gross + other.gross,
                              self.opening_costs + other.opening_costs, self.funding + other.funding)

    def split(self, shares):
        if not 0 < shares <= self.shares:
            raise ValueError("股數超出這個方向的未平倉部位。")
        if shares == self.shares:
            return self, CreditPosition()
        fraction = Decimal(shares) / self.shares
        portion = CreditPosition(shares, money(self.gross * fraction),
                                 money(self.opening_costs * fraction), money(self.funding * fraction))
        return portion, CreditPosition(self.shares - shares, self.gross - portion.gross,
                                       self.opening_costs - portion.opening_costs, self.funding - portion.funding)

    @property
    def net_proceeds(self):
        return self.gross - self.opening_costs


@dataclass
class CreditLimitOrder:
    ident: int
    symbol: str
    action: str
    shares: int
    limit_price: Decimal
    submitted_at: str
    submitted_tick: int
    valid_day: str
    reserved_cash: Decimal = ZERO
    status: str = "待成交"
    reason: str = ""


class CreditAccount:
    def __init__(self, owner="玩家", initial_capital=1_000_000):
        self.owner = owner
        self.capital = money(initial_capital)
        self.cash = self.capital
        self.realized = ZERO
        self.long_positions = {}
        self.short_positions = {}
        self.trades = []
        self.settlement = None
        self.defaults = []
        self.settlement_payments = []

    @cached_property
    def orders(self):
        # Existing in-memory credit accounts can initialize this on first use.
        return []

    @property
    def pending_orders(self):
        return [order for order in self.orders if order.status == "待成交"]

    @property
    def available_cash(self):
        return self.cash - sum((order.reserved_cash for order in self.pending_orders), ZERO)

    def _positions(self, action):
        return self.long_positions if action in (FINANCE_BUY, FINANCE_SELL) else self.short_positions

    def _available_to_close(self, action, symbol, position):
        reserved = sum(order.shares for order in self.pending_orders
                       if order.action == action and order.symbol == symbol)
        return position.shares - reserved

    def set_capital(self, amount, trading_day):
        if type(amount) is not int or amount < 0:
            raise ValueError("信用資金必須是非負整數。")
        capital = money(amount)
        change = capital - self.capital
        if change < 0 and -change > self.available_cash:
            raise ValueError("只能調低尚未占用的信用資金。")
        self.capital = capital
        self.cash += change
        self.update_settlement(trading_day)

    @classmethod
    def shares_for_budget(cls, market, action, cash):
        if cash <= 0:
            return 0
        price = money(market.price)
        if action == SHORT_SELL:
            return int(cash // (price * COLLATERAL_RATE))
        # Estimate from the proportional commission, then check cent rounding.
        unit = price * (1 - LOAN_RATE + Decimal(str(BROKER_FEE_RATE)))
        shares = int(cash // unit)
        if shares and cls.finance_cost(price * shares) > cash:
            shares -= 1
        return shares

    @staticmethod
    def finance_cost(gross):
        return gross - money(gross * LOAN_RATE) + money(fee(float(gross)))

    def update_settlement(self, trading_day):
        if self.cash >= 0:
            self.settlement = None
        elif self.settlement is None:
            due = date.fromisoformat(trading_day)
            for _ in range(2):
                due += timedelta(days=1)
                while due.weekday() >= 5:
                    due += timedelta(days=1)
            self.settlement = {"應補日": due.isoformat(), "狀態": "待補繳"}
        elif trading_day >= self.settlement["應補日"] and self.settlement["狀態"] == "待補繳":
            self.settlement["狀態"] = "違約交割"
            self.defaults.append({"日期": trading_day, "應補日": self.settlement["應補日"],
                                  "違約金額": -self.cash})

    def pay_settlement(self, amount, trading_day):
        if type(amount) is not int or amount <= 0 or self.cash >= 0:
            raise ValueError("目前需要有效的正整數補繳金額及交割缺口。")
        self.update_settlement(trading_day)
        paid = min(money(amount), -self.cash)
        self.cash += paid
        self.capital += paid
        self.settlement_payments.append({"日期": trading_day, "補繳金額": paid})
        self.update_settlement(trading_day)
        return paid

    @staticmethod
    def _validate_trade(market, action, shares):
        if not market.stock.tradable:
            raise ValueError("此標的尚無可用的新臺幣官方價格，暫不開放信用交易。")
        if action not in ACTIONS:
            raise ValueError("請選擇有效的信用交易方式。")
        if type(shares) is not int or shares <= 0:
            raise ValueError("股數必須為正整數。")
        if not market.quotes:
            raise ValueError("請先推進一筆模擬報價。")
        if action in OPENING_ACTIONS and not market.stock.active:
            raise ValueError("此標的已移出模擬清單，只能平倉。")

    def place_limit(self, market, action, shares, limit_price, timestamp, valid_day):
        self._validate_trade(market, action, shares)
        try:
            limit = Decimal(str(limit_price))
            valid = limit.is_finite() and limit > 0 and limit == money(limit)
        except InvalidOperation:
            valid = False
        if not valid:
            raise ValueError("請輸入有效限價，最多兩位小數。")
        lower, upper = map(money, market.next_limits)
        if not lower <= limit <= upper:
            raise ValueError(f"限價須介於跌停 {lower:,.2f} 與漲停 {upper:,.2f} 元。")
        symbol = market.stock.symbol
        reserved_cash = ZERO
        if action == FINANCE_BUY:
            reserved_cash = self.finance_cost(limit * shares)
        elif action == SHORT_SELL:
            # A higher sale price requires more collateral, up to the daily ceiling.
            reserved_cash = money(upper * shares * COLLATERAL_RATE)
        if action in OPENING_ACTIONS:
            if reserved_cash > self.available_cash:
                raise ValueError(f"信用交易可用現金不足，此委託需預留 {reserved_cash:,.2f} 元。")
        else:
            position = self._positions(action).get(symbol, CreditPosition())
            if shares > self._available_to_close(action, symbol, position):
                raise ValueError("可平倉股數不足，請確認部位和未成交委託。")
        order = CreditLimitOrder(len(self.orders) + 1, symbol, action, shares, money(limit),
                                 timestamp, market.quote_tick, valid_day, reserved_cash)
        self.orders.append(order)
        return order

    def cancel_order(self, ident):
        order = next((order for order in self.pending_orders if order.ident == ident), None)
        if order is None:
            raise ValueError("此信用委託無法取消。")
        order.status = "已取消"

    def advance_orders(self, markets):
        for order in self.pending_orders:
            market = markets[order.symbol]
            if market.quote_tick <= order.submitted_tick:
                continue
            day = market.trading_date.isoformat()
            if day < order.valid_day:
                continue
            price = money(market.price)
            crosses = price <= order.limit_price if order.action in BUYING_ACTIONS else price >= order.limit_price
            if day == order.valid_day and crosses:
                try:
                    self._execute(market, order.action, order.shares, f"{day} {market.clock}", order=order)
                except ValueError as error:
                    order.status = "成交失敗"
                    order.reason = str(error)
                else:
                    order.status = "已成交"
            elif day > order.valid_day or market.phase == 0:
                order.status = "已到期"

    def trade(self, market, action, shares, timestamp):
        return self._execute(market, action, shares, timestamp)

    def _execute(self, market, action, shares, timestamp, *, order=None):
        self._validate_trade(market, action, shares)
        stock = market.stock
        price = money(market.price)
        if not price.is_finite() or price <= 0:
            raise ValueError("目前沒有可用的模擬價格。")
        gross = price * shares
        commission = money(fee(float(gross)))
        tax = money(sales_tax(float(price), shares, stock.is_etf)) if action in (FINANCE_SELL, SHORT_SELL) else ZERO
        positions = self._positions(action)
        position = positions.get(stock.symbol, CreditPosition())
        pnl = ZERO
        if action in OPENING_ACTIONS:
            if action == FINANCE_BUY:
                funding = money(gross * LOAN_RATE)
                cash_change = -(gross - funding + commission)
            else:
                funding = money(gross * COLLATERAL_RATE)
                cash_change = -funding
            available = self.available_cash + (order.reserved_cash if order else ZERO)
            if -cash_change > available:
                raise ValueError(f"信用交易可用現金不足，本次需 {abs(cash_change):,.2f} 元。")
            remaining = position.merge(CreditPosition(shares, gross, commission + tax, funding))
        else:
            available = self._available_to_close(action, stock.symbol, position) + (order.shares if order else 0)
            if shares > available:
                raise ValueError("可平倉股數不足，請確認部位和未成交委託。")
            portion, remaining = position.split(shares)
            funding = -portion.funding
            if action == FINANCE_SELL:
                net_sale = gross - commission - tax
                cash_change = net_sale - portion.funding
                pnl = net_sale - portion.gross - portion.opening_costs
            else:
                cover_cost = gross + commission
                cash_change = portion.funding + portion.net_proceeds - cover_cost
                pnl = portion.net_proceeds - cover_cost

        trading_day = timestamp[:10]
        self.update_settlement(trading_day)
        entry = {
            "時間": timestamp, "操作": action, "代號": stock.code or stock.symbol, "股數": shares,
            "委託方式": LIMIT_ORDER if order else MARKET_ORDER,
            "委託限價": order.limit_price if order else None, "限價單號": order.ident if order else None,
            "成交價": price, "手續費": commission, "證交稅": tax,
            "借款或保證金變動": funding, "現金變動": cash_change, "已實現損益": pnl,
        }
        if remaining.shares:
            positions[stock.symbol] = remaining
        else:
            positions.pop(stock.symbol)
        self.cash += cash_change
        self.realized += pnl
        self.trades.append(entry)
        signed = shares if action in BUYING_ACTIONS else -shares
        if not hasattr(market, "pending_credit_fills"):
            market.pending_credit_fills = []
        market.pending_credit_fills.append((f"信用 · {self.owner}", signed, None, float(price)))
        self.update_settlement(trading_day)
        return price

    def portfolio(self, markets):
        equity = self.cash
        rows = []
        for side, positions in (("融資", self.long_positions), ("融券", self.short_positions)):
            for symbol, holding in positions.items():
                market = markets[symbol]
                stock = market.stock
                value = money(market.price) * holding.shares
                if side == "融資":
                    equity += value - holding.funding
                    unrealized = value - holding.gross - holding.opening_costs
                    locked_proceeds = ZERO
                else:
                    locked_proceeds = holding.net_proceeds
                    equity += holding.funding + locked_proceeds - value
                    unrealized = locked_proceeds - value
                rows.append({
                    "標的": f"{stock.code or symbol} · {stock.name}", "方向": side, "未平倉股數": holding.shares,
                    "開倉均價": money(holding.gross / holding.shares),
                    "融資借款": holding.funding if side == "融資" else ZERO,
                    "融券保證金": holding.funding if side == "融券" else ZERO,
                    "鎖定賣出款": locked_proceeds, "未實現損益": unrealized,
                })
        return equity, rows
