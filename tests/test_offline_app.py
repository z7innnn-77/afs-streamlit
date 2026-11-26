"""Public-demo boundaries and real trading/export flows."""

import ast
import csv
from io import StringIO
from pathlib import Path
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


ROOT = Path(__file__).resolve().parents[1]


class OfflineAppTests(unittest.TestCase):
    def setUp(self):
        self.http = self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("External HTTP is disabled")))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("External connections are disabled")))
        self.app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=45).run()
        self.assertFalse(self.app.exception)

    def tearDown(self):
        self.http.assert_not_called()

    def test_startup_uses_embedded_prices_and_has_no_external_service_panels(self):
        import window_desk

        world = self.app.session_state["exchange"]
        from universe import UNIVERSE
        self.assertEqual(len(world.markets), len(UNIVERSE["instruments"]))
        self.assertGreater(len(world.markets), 2300)
        self.assertIn(UNIVERSE["quote_dates"]["上市"], world.close_reference)
        self.assertEqual(world.player.spot_settlement_days, 2)
        self.assertFalse({"ai", "reports", "bank"} & window_desk.WINDOWS.keys())
        self.assertFalse(any("Spotify" in item.label for item in self.app.expander))
        prohibited = {"bank", "bank_link", "bank_panel", "spotify_panel", "final_panel", "final_project",
                      "final_ai", "course_reports", "snapshot_v2", "market_ai_panel", "market_reference",
                      "pymysql", "sqlite3", "openai"}
        for file in ROOT.glob("*.py"):
            for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom):
                    self.assertNotIn(node.module, prohibited, str(file))
                if isinstance(node, ast.Import):
                    self.assertFalse({alias.name for alias in node.names} & prohibited, str(file))

    def test_buy_k5_and_exports_include_actual_orders_and_fills(self):
        self.app.selectbox(key="order_type").select("市價").run()
        self.app.number_input(key="order_quantity").set_value(3)
        self.app.button(key="buy").click().run()
        world = self.app.session_state["exchange"]
        self.assertEqual(len(world.player.pending), 1)
        self.app.button(key="next_quote").click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(world.player.positions["AF01"].quantity, 3)
        self.assertGreater(world.player.pending_payable, 0)
        self.app.radio(key="afs_chart_period").set_value("K5").run()
        self.assertFalse(self.app.exception)
        self.app.button(key="prepare_export").click().run()
        self.assertFalse(self.app.exception)
        export = self.app.session_state["exports"]
        files = {name: data for _, name, data in export["files"]}
        self.assertEqual(len(files), 13)
        self.assertTrue(all(isinstance(data, bytes) for data in files.values()))
        orders = list(csv.DictReader(StringIO(files["afs_my_orders.csv"].decode("utf-8-sig"))))
        fills = list(csv.DictReader(StringIO(files["afs_my_trades.csv"].decode("utf-8-sig"))))
        self.assertEqual(len(orders), 1)
        self.assertEqual(sum(int(row["股數"]) for row in fills), 3)
        self.assertEqual(export["timestamp"], world.timestamp)
        daily = list(csv.DictReader(StringIO(files["afs_daily_prices.csv"].decode("utf-8-sig"))))
        self.assertTrue({"價格幣別", "快照日期", "起始價格來源", "可模擬交易"} <= daily[0].keys())

    def test_credit_trading_remains_an_offline_simulation(self):
        from credit_trading import SHORT_SELL

        self.app.button(key="next_quote").click().run()
        symbol = self.app.selectbox(key="afs_credit_symbol").value
        self.app.selectbox(key="afs_credit_action").select(SHORT_SELL)
        self.app.number_input(key="afs_credit_shares").set_value(2)
        self.app.button(key="FormSubmitter:afs_credit_trade-確認信用交易").click().run()
        self.assertFalse(self.app.exception)
        account = self.app.session_state["exchange"].credit_account
        self.assertEqual(account.short_positions[symbol].shares, 2)
        self.app.button(key="next_quote").click().run()
        self.assertFalse(self.app.exception)
        self.assertTrue(account.trades)
        self.app.button(key="prepare_export").click().run()
        self.assertFalse(self.app.exception)
        files = {name: data for _, name, data in self.app.session_state["exports"]["files"]}
        rows = list(csv.DictReader(StringIO(files["afs_credit_trades.csv"].decode("utf-8-sig"))))
        self.assertEqual(len(rows), len(account.trades))

    def test_new_visitor_does_not_share_trades_or_exports(self):
        self.app.button(key="next_quote").click().run()
        self.app.button(key="prepare_export").click().run()
        other = AppTest.from_file(str(ROOT / "app.py"), default_timeout=45).run()
        self.assertFalse(other.exception)
        self.assertEqual(other.session_state["exchange"].markets["AF01"].quote_tick, 0)
        self.assertIsNone(other.session_state["exports"])
        self.assertIsNot(other.session_state["exchange"], self.app.session_state["exchange"])

    def test_new_etf_filters_and_stoppable_forward(self):
        self.app.selectbox(key="universe_filter").select("美債ETF").run()
        self.assertFalse(self.app.exception)
        self.assertEqual(len(self.app.selectbox(key="stock").options), 24)
        self.app.selectbox(key="universe_filter").select("主動式ETF").run()
        self.assertFalse(self.app.exception)
        self.assertEqual(len(self.app.selectbox(key="stock").options), 46)
        self.app.button(key="step1").click().run()
        self.assertFalse(self.app.exception)
        self.assertEqual(self.app.session_state["fast_forward_target"], 54)
        world = self.app.session_state["exchange"]
        tick = next(iter(world.markets.values())).quote_tick
        self.assertEqual(tick, 1)
        self.app.button(key="stop_forward").click().run()
        self.assertFalse(self.app.exception)
        self.assertIsNone(self.app.session_state["fast_forward_target"])
        self.assertEqual(next(iter(world.markets.values())).quote_tick, tick)


if __name__ == "__main__":
    unittest.main()
