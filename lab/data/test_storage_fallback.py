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
