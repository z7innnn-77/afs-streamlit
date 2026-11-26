"""Embedded official identifiers and offline simulator selection rules."""
import json
from pathlib import Path


UNIVERSE = json.loads(Path(__file__).with_name("data").joinpath("taiwan_universe.json").read_text(encoding="utf-8"))
FILTERS = ("全部", "上市股票", "上櫃股票", "ETF", "美債ETF", "債券ETF", "主動式ETF", "股票ETF", "上市官方可當沖")


def load_instruments(stock_type):
    return tuple(stock_type(**row) for row in UNIVERSE["instruments"])


def matches(stock, category):
    if category == "全部":
        return stock.active
    if category in ("上市股票", "上櫃股票"):
        return not stock.is_etf and stock.exchange == category[:2]
    if category == "ETF":
        return stock.is_etf
    if category == "債券ETF":
        return stock.fund_type in ("美債ETF", "債券ETF")
    if category == "主動式ETF":
        return stock.is_etf and stock.active_fund
    if category == "上市官方可當沖":
        return stock.exchange == "上市" and stock.day_trade_verified
    return stock.is_etf and stock.fund_type == category


def price_note(stock):
    note = f"{stock.exchange}｜{stock.fund_type or '股票'}｜{stock.price_basis} {stock.price_asof}"
    if not stock.tradable:
        return note + f"｜{stock.currency}｜本版僅列名，無可用新臺幣交易基準"
    return note + "｜後續報價為模擬"
