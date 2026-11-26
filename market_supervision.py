"""Evaluate AFS surveillance from completed simulated trading days."""

from collections import defaultdict
from statistics import mean


NORMAL = "一般"
NOTICE = "注意股"
DISPOSITION = "處置股"
LOOKBACK = 6
NOTICE_STREAK = 3
DISPOSITION_SESSIONS = 5


def supervision(market):
    return getattr(market, "supervision_status", NORMAL)


def evaluate_supervision(markets, session, histories=None):
    """Apply the supported six-day price criterion and its disposition streak."""
    criteria = {}
    by_exchange = defaultdict(list)
    by_sector = defaultdict(list)
    for symbol, market in markets.items():
        stock = market.stock
        if not stock.active or stock.basket:
            continue
        recent = histories[symbol] if histories is not None else market.history[-LOOKBACK:]
        if len(recent) != LOOKBACK or any(row["狀態"] != "收盤" for row in recent):
            continue
        start, end = recent[0], recent[-1]
        change = round((end["收盤"] / start["昨收"] - 1) * 100, 8)
        spread = round(abs(end["收盤"] - start["收盤"]), 2)
        criteria[symbol] = change, spread, end["收盤"]
        by_exchange[stock.exchange].append(change)
        by_sector[stock.exchange, stock.sector].append(change)
    exchange_means = {name: mean(values) for name, values in by_exchange.items()}
    sector_means = {name: mean(values) for name, values in by_sector.items() if len(values) >= 5}

    for symbol, (change, spread, close) in criteria.items():
        market = markets[symbol]
        through = getattr(market, "disposition_through", 0)
        if session <= through:
            if session == through:
                market.supervision_status = NORMAL
                market.notice_streak = 0
            continue
        stock = market.stock
        market_gap = round(abs(change - exchange_means[stock.exchange]), 8)
        sector_average = sector_means.get((stock.exchange, stock.sector))
        sector_gap = round(abs(change - sector_average), 8) if sector_average is not None else None
        flagged = (close >= 5 and (abs(change) > 32 or (abs(change) > 25 and spread >= 50))
                   and market_gap >= 20 and (sector_gap is None or sector_gap >= 20))
        streak = getattr(market, "notice_streak", 0) + 1 if flagged else 0
        market.notice_streak = streak
        market.supervision_change = change
        market.supervision_gap = market_gap
        if streak >= NOTICE_STREAK:
            market.supervision_status = DISPOSITION
            market.disposition_through = session + DISPOSITION_SESSIONS
        else:
            market.supervision_status = NOTICE if flagged else NORMAL


def replay_supervision(markets, session):
    histories = {symbol: [row for row in market.history if row["狀態"] == "收盤"]
                 for symbol, market in markets.items()}
    sessions = len(next(iter(histories.values()), ()))
    for end in range(LOOKBACK, sessions + 1):
        windows = {symbol: rows[end - LOOKBACK:end] for symbol, rows in histories.items()}
        evaluate_supervision(markets, session - sessions + end, windows)
