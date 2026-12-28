"""Offline regression for customer stock ranks without option-feed dependency."""
import ast
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock
import pandas as pd
import scanner_engine
from customer_view import PUBLIC_COLUMNS, cards_html

class StockCandleRankingTests(TestCase):
    def setUp(self):
        self.st = Mock()
        self.access = Mock(return_value=True)
        self.cards = Mock()
        tree = ast.parse(Path(__file__).with_name("fin1.py").read_text())
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_render_stock_candle_ranking")
        ns = dict(st=self.st, _verified_live_research=self.access, scanner_engine=scanner_engine,
                  pd=pd, _scanner_display_df=lambda df: df, _scan_candle_label=str,
                  _render_customer_cards=self.cards)
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "stock_ranking", "exec"), ns)
        self.render = ns["_render_stock_candle_ranking"]

    def fixture(self, tf, now):
        target = scanner_engine.expected_completed_end(tf, now)
        stamp = target.strftime("%d-%b-%Y %H:%M IST")
        data = pd.DataFrame([
            dict(Ticker="AAA.NS", Close=100, PreviousCandleMove="+1.00 (+1.01%)",
                 SignalCandleTimeIST=stamp, MarketDataStatus="LATEST AVAILABLE (NOT EXCHANGE-GUARANTEED LIVE)",
                 TechnicalScore=99, PremiumToken="PRIVATE"),
            dict(Ticker="BBB.NS", Close=200, PreviousCandleMove="-6.00 (-2.91%)",
                 SignalCandleTimeIST=stamp, MarketDataStatus="LATEST AVAILABLE (NOT EXCHANGE-GUARANTEED LIVE)",
                 TechnicalScore=65, PremiumToken="PRIVATE"),
        ])
        data.attrs["imt_scheduler_boundary"] = str(target)
        return data

    def test_all_timeframes_use_existing_stock_rank_during_and_after_session(self):
        for open_, moment in [(True, "2026-12-28 11:21"), (False, "2026-12-28 16:00")]:
            now = pd.Timestamp(moment, tz="Asia/Kolkata")
            for tf in ("5m", "10m", "15m", "30m", "1h", "4h", "1d", "1w", "1mo"):
                with self.subTest(tf=tf, market_open=open_):
                    self.cards.reset_mock()
                    self.render(self.fixture(tf, now), tf, now, market_open=open_)
                    self.cards.assert_called_once()
                    view = self.cards.call_args.args[0]
                    self.assertEqual(list(view.columns), list(PUBLIC_COLUMNS))
                    # Keep original score order, not largest absolute candle movement.
                    self.assertEqual(view.Stock.tolist(), ["AAA", "BBB"])
                    self.assertEqual(view.Rank.tolist(), [1, 2])
                    self.assertNotIn("PRIVATE", cards_html(view))
                    self.assertTrue(any("premium-confirmed" in c.args[0] for c in self.st.caption.call_args_list))

    def test_no_stale_rank_and_no_access_leak(self):
        now = pd.Timestamp("2026-12-28 11:21", tz="Asia/Kolkata")
        frame = self.fixture("5m", now)
        self.render(frame, "5m", now+pd.Timedelta(minutes=5), market_open=True)
        self.cards.assert_not_called()
        self.st.info.assert_called()
        self.access.return_value = False
        self.st.reset_mock()
        self.render(frame, "5m", now, market_open=True)
        self.cards.assert_not_called()
        self.st.markdown.assert_not_called()
        self.access.assert_called_with("fno_index")

    def test_verified_empty_is_not_a_feed_failure_or_fabricated_rank(self):
        now = pd.Timestamp("2026-12-28 11:21", tz="Asia/Kolkata")
        frame = self.fixture("5m", now).iloc[0:0]
        self.render(frame, "5m", now, market_open=True)
        self.cards.assert_not_called()
        self.assertIn("No stocks matched", self.st.info.call_args.args[0])

