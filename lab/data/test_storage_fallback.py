import unittest
from datetime import date
from unittest.mock import patch
from urllib.error import HTTPError

import refresh


PAGE = b"""<html><title>Lower 48 States Natural Gas Working Underground Storage (Billion Cubic Feet)</title>
<table><tr><td>2026-Dec</td><td>12/04</td><td>3,811</td><td>12/11</td><td>3,756</td>
<td>&nbsp;</td><td>&nbsp;</td></tr></table></html>"""
AS_OF = date(2026, 12, 20)


class StorageHistoryFallbackTest(unittest.TestCase):
    def test_selects_official_table_and_preserves_net_change(self):
        blocked = HTTPError(refresh.STORAGE, 403, "Forbidden", {}, None)
        with patch.object(refresh, "download", side_effect=[blocked, (PAGE, {"url": refresh.STORAGE_HTML})]) as fetch:
            data, omitted, meta = refresh.load_storage(AS_OF)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], [refresh.STORAGE, refresh.STORAGE_HTML])
        self.assertEqual(meta["url"], refresh.STORAGE_HTML)
        self.assertEqual(omitted, {})
        self.assertEqual(refresh.storage_rows(data), [["2026-12-04", 3811, None], ["2026-12-11", 3756, -55]])

    def test_rejects_bad_identity_and_duplicate_date(self):
        for blob in (b"<html>Forbidden</html>", PAGE.replace(b"12/11", b"12/04")):
            with self.assertRaises(ValueError):
                refresh.read_storage_html(blob, AS_OF)

    def test_rejects_future_data(self):
        with self.assertRaises(ValueError):
            refresh.read_storage_html(PAGE, date(2026, 12, 10))

    def test_reconciles_real_cached_snapshot_and_rejects_stale_bulletin(self):
        from pathlib import Path
        folder = Path(__file__).resolve().parent
        week = date.fromisoformat(__import__("json").loads((folder/"manifest.json").read_text())["sources"]["storage"]["max_date"])
        import csv
        with (folder/"storage.csv").open() as handle:
            rows = list(csv.DictReader(handle))
        stock, previous = (r["working_gas_bcf"] for r in rows[-1:-3:-1])
        bulletin = (f'"Working Gas in Underground Storage, Lower 48"\n'
                    f'"Released at 10:30 for the Week Ending {week:%B %d, %Y}"\n'
                    f'Total,{stock},,,{previous}\n').encode()
        with patch.object(refresh, "download", return_value=(bulletin, {"url": refresh.BULLETIN})):
            values, _, meta = refresh.load_cached_storage(week, folder)
            self.assertEqual(values[week], float(stock))
            self.assertEqual(meta["status"], "cached")
        with patch.object(refresh, "download", return_value=(bulletin.replace(f"Total,{stock},".encode(), b"Total,1,"), {})):
            with self.assertRaises(ValueError):
                refresh.load_cached_storage(week, folder)
