"""Coverage, classification and new ETF trading boundaries."""
from datetime import date
import unittest

from credit_trading import CreditAccount, FINANCE_BUY
from execution import tick_cents
from market import EXPANDED_INSTRUMENTS, Exchange
from universe import FILTERS, UNIVERSE, matches


class TaiwanUniverseTests(unittest.TestCase):
    def test_unique_complete_identifiers_and_no_futures(self):
        stocks = EXPANDED_INSTRUMENTS
        self.assertEqual(len(stocks), 2377)
        self.assertEqual(len({s.symbol for s in stocks}), len(stocks))
        self.assertEqual(len({s.code for s in stocks}), len(stocks))
        self.assertEqual(sum(s.is_etf for s in stocks), 353)
        self.assertEqual(sum(s.active_fund for s in stocks), 46)
        self.assertFalse(any(s.name.startswith("期") for s in stocks if s.is_etf))
        self.assertEqual(len(UNIVERSE["excluded"]), 14)
        self.assertTrue({"00679B", "00687B", "00719B", "00980A", "00981A", "00400A", "00985D"} <= {s.code for s in stocks})
        self.assertTrue(all(not s.basket for s in stocks if s.is_etf))
        self.assertTrue(all(s.taiwan_weight_pct == 0 for s in stocks if s.is_etf or s.exchange == "上櫃"))

    def test_filters_include_all_treasury_bond_and_active_funds(self):
        stocks = EXPANDED_INSTRUMENTS
        self.assertTrue(all(any(matches(s, f) for s in stocks) for f in FILTERS))
        treasury = [s for s in stocks if matches(s, "美債ETF")]
        self.assertEqual(len(treasury), 24)
        self.assertTrue(all(matches(s, "債券ETF") and matches(s, "ETF") for s in treasury))
        self.assertEqual(sum(matches(s, "主動式ETF") for s in stocks), 46)
        self.assertTrue(all(not matches(s, "上市股票") for s in stocks if s.is_etf))
        foreign = [s for s in stocks if s.currency != "TWD"]
        self.assertEqual(len(foreign), 6)
        self.assertTrue(all(not s.tradable for s in foreign))

    def test_no_price_is_never_a_tradeable_fake_quote(self):
        unpriced = next(s for s in EXPANDED_INSTRUMENTS if s.code == "4804")
        sample = (EXPANDED_INSTRUMENTS[0], unpriced)
        world = Exchange(instruments=sample)
        with self.assertRaisesRegex(ValueError, "官方價格"):
            world.place_order(unpriced.symbol, "買入", 1)
        world.quote()
        with self.assertRaisesRegex(ValueError, "官方價格"):
            CreditAccount().trade(world.markets[unpriced.symbol], FINANCE_BUY, 1, world.timestamp)

    def test_treasury_and_active_etf_use_etf_ticks_and_tax(self):
        chosen = tuple(s for s in EXPANDED_INSTRUMENTS if s.code in ("2330", "00679B", "00980A"))
        world = Exchange(instruments=chosen, start_date=date(2026, 11, 27), baseline_date=date(2026, 11, 26))
        world.enable_realistic_execution()
        for stock in chosen:
            if not stock.is_etf:
                continue
            world.place_order(stock.symbol, "買入", 1)
        world.quote()
        for stock in chosen:
            if not stock.is_etf:
                continue
            self.assertEqual(world.player.positions[stock.symbol].quantity, 1)
            market = world.markets[stock.symbol]
            self.assertTrue(all(round(p * 100) % tick_cents(round(p * 100), True) == 0 for levels in market.book.values() for p, _ in levels))
            world.place_order(stock.symbol, "賣出", 1)
        world.quote()
        sold = [t for t in world.player.trades if t["買賣"] == "賣出"]
        self.assertEqual(len(sold), 2)
        for trade in sold:
            self.assertEqual(trade["證交稅"], round(trade["成交金額"] * 0.001, 2))


if __name__ == "__main__":
    unittest.main()
