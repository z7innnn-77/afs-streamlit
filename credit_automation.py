"""Autonomous simulated credit books driven by valuation, momentum and flow."""

from decimal import Decimal
from math import tanh

from credit_trading import FINANCE_BUY, FINANCE_SELL, SHORT_COVER, SHORT_SELL, CreditAccount
from institutions import FOREIGN_INITIAL_CASH, TRUST_INITIAL_CASH


ACTORS = ("AI 代理人", "一般投資人", "外資", "投信")
INTERVAL = 6
SIGNAL_FLOOR = 0.15
PARTICIPATION = (0.18, 0.08, 0.32, 0.20)


def signals(market):
    recent = market.quotes[-INTERVAL:]
    trend = tanh((market.price / recent[0]["股價"] - 1) * 30)
    value = tanh((market.fundamental / market.price - 1) * 10)
    retail_flow = tanh(sum(agent.last_qty for agent in market.agents) / max(1, market.n * 2))
    depth = max(1, market.depth)
    foreign = tanh(sum(row.get("外資本筆買賣超", 0) for row in recent) / depth)
    trust = tanh(sum(row.get("投信本筆買賣超", 0) for row in recent) / depth)
    return (
        0.65 * value + 0.35 * trend,
        0.75 * trend + 0.25 * retail_flow,
        0.70 * foreign + 0.30 * value,
        0.55 * trust + 0.45 * trend,
    )


class AutomatedCredit:
    def __init__(self):
        self.enabled = False
        self.symbols = ()
        capitals = (10_000_000, 1_000_000, FOREIGN_INITIAL_CASH, TRUST_INITIAL_CASH)
        self.accounts = {actor: CreditAccount(actor, capital) for actor, capital in zip(ACTORS, capitals)}
        self.last_tick = None

    def advance(self, world, tick):
        stamp = world.timestamp
        for account in self.accounts.values():
            account.update_settlement(stamp[:10])
        if tick == self.last_tick or tick % INTERVAL:
            return
        self.last_tick = tick
        exposed = {symbol for a in self.accounts.values() for positions in (a.long_positions, a.short_positions)
                   for symbol in positions}
        watch = tuple(dict.fromkeys((*self.symbols, *sorted(exposed))))
        equities = {actor: max(0, account.portfolio(world.markets)[0])
                    for actor, account in self.accounts.items()}
        for symbol in watch:
            market = world.markets[symbol]
            if len(market.quotes) < INTERVAL or market.quote_tick != tick:
                continue
            for index, (actor, signal) in enumerate(zip(ACTORS, signals(market))):
                account = self.accounts[actor]
                actor_enabled = index < 2 or market.institution_config.enabled
                eligible = self.enabled and symbol in self.symbols and market.stock.active and actor_enabled
                size = 0
                action = FINANCE_BUY if signal >= 0 else SHORT_SELL
                if eligible and abs(signal) >= SIGNAL_FLOOR:
                    allocation = Decimal(str(abs(signal) * 0.6)) / max(1, len(self.symbols))
                    size = account.shares_for_budget(market, action, equities[actor] * allocation)
                liquidity = max(1, int(market.depth * INTERVAL * PARTICIPATION[index]))
                self.rebalance(account, market, action, size, stamp, liquidity)

    @staticmethod
    def rebalance(account, market, action, target, stamp, liquidity):
        symbol = market.stock.symbol
        for opening, closing, positions in (
            (FINANCE_BUY, FINANCE_SELL, account.long_positions),
            (SHORT_SELL, SHORT_COVER, account.short_positions),
        ):
            position = positions.get(symbol)
            held = position.shares if position else 0
            desired = target if action == opening else 0
            if desired < held:
                quantity = min(held - desired, liquidity)
                if quantity:
                    account.trade(market, closing, quantity, stamp)
                    liquidity -= quantity
        positions = account.long_positions if action == FINANCE_BUY else account.short_positions
        position = positions.get(symbol)
        held = position.shares if position else 0
        if target > held:
            opening_shares = min(liquidity, target - held, account.shares_for_budget(market, action, account.cash))
            if opening_shares:
                account.trade(market, action, opening_shares, stamp)
