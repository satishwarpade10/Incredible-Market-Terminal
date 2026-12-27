"""Source routing regression checks; no live credentials or requests."""
import ast
import inspect
import unittest
from pathlib import Path
from unittest.mock import Mock
from types import SimpleNamespace
import pandas as pd

ROOT = Path(__file__).parent

def function(path, name, namespace):
    tree = ast.parse((ROOT / path).read_text())
    node = next(x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == name)
    module = ast.Module(body=[node], type_ignores=[])
    exec(compile(module, str(path), 'exec', flags=__import__('__future__').annotations.compiler_flag), namespace)
    return namespace[name]

class SourcePolicyTests(unittest.TestCase):
    def test_angel_historical_rest_does_not_login(self):
        ns = {'_login': Mock(side_effect=AssertionError('Historical login forbidden'))}
        ns['history_enabled'] = function('angel_data.py', 'history_enabled', ns)
        candles = function('angel_data.py', '_candles', ns)
        self.assertIsNone(candles('NSE', '123', 'ONE_DAY', None, None))
        self.assertIsNone(candles('NFO', '456', 'FIVE_MINUTE', None, None))
        self.assertIsNone(candles('NFO', 'not-a-token', 'ONE_DAY', None, None))
        ns['_login'].assert_not_called()
    def test_only_exact_nfo_daily_can_use_angel_rest(self):
        from datetime import datetime
        from unittest.mock import Mock
        smart = Mock()
        smart.getCandleData.return_value = {"status":True,"data":[["2026-12-24T09:15:00+05:30",10,16,9,15,100]]}
        ns = {'_login':Mock(return_value=smart),'_throttle':lambda:True}
        ns['history_enabled'] = function('angel_data.py','history_enabled',ns)
        candles = function('angel_data.py','_candles',ns)
        start,end = datetime(2026,12,1,9,15),datetime(2026,12,24,15,30)
        self.assertEqual(candles('NFO','456','ONE_DAY',start,end),smart.getCandleData.return_value['data'])
        smart.getCandleData.assert_called_once_with({'exchange':'NFO','symboltoken':'456','interval':'ONE_DAY','fromdate':'2026-12-01 09:15','todate':'2026-12-24 15:30'})
        self.assertIsNone(candles('NSE','123','ONE_DAY',start,end))
        self.assertIsNone(candles('NFO','456','FIVE_MINUTE',start,end))
        self.assertEqual(smart.getCandleData.call_count,1)
    def test_history_entrypoints_fail_closed_before_cache_and_credentials(self):
        ns = {'history_enabled': lambda: False, 'is_enabled': Mock(side_effect=AssertionError())}
        self.assertIsNone(function('angel_data.py', 'fetch_ohlcv', ns)('UBL.NS','1d','1y'))
        self.assertEqual(function('angel_data.py', 'fetch_many', ns)(['UBL.NS'],'1d','1y'), {})
        ns['is_enabled'].assert_not_called()
    def test_main_and_history_explorer_no_angel_history(self):
        for filename in ('fin1.py','app.py','historical_service.py'):
            tree = ast.parse((ROOT / filename).read_text())
            direct = [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value,ast.Name)
                      and n.value.id == 'angel_data' and n.attr in ('fetch_ohlcv','fetch_many','history_quota_wait')]
            self.assertEqual(direct, [], filename)
    def test_live_login_still_calls_login(self):
        ns = {'_login': Mock(return_value='live-session')}
        self.assertEqual(function('angel_data.py','session',ns)(), 'live-session')
        ns['_login'].assert_called_once()
if __name__ == '__main__':
    unittest.main()
