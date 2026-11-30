import importlib
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'py-script'))
scheduler = importlib.import_module('app_scheduler')


class SchedulerTestCase(unittest.TestCase):
    def test_marketplace_cancellation_disables_processing(self):
        response = mock.Mock()
        response.json.return_value = {'enabled': False}
        with mock.patch.object(scheduler.requests, 'get', return_value=response) as get:
            self.assertFalse(scheduler.marketplace_enabled(123, 'https://example.test/status', 'secret'))
        self.assertEqual('https://example.test/status/123', get.call_args.args[0])
        self.assertEqual('Bearer secret', get.call_args.kwargs['headers']['Authorization'])

    def test_marketplace_check_requires_admin_token(self):
        with self.assertRaisesRegex(RuntimeError, 'MARKETPLACE_ADMIN_TOKEN'):
            scheduler.marketplace_enabled(123, 'https://example.test/status', '')

    def test_paginated_app_installations(self):
        session = mock.Mock()
        with mock.patch.object(scheduler, 'api', side_effect=[[{'id': i} for i in range(100)], [{'id': 101}]]) as api:
            installations = list(scheduler.pages(session, '/app/installations'))
        self.assertEqual(101, len(installations))
        self.assertEqual(2, api.call_count)
        self.assertEqual({'per_page': 100, 'page': 2}, api.call_args.kwargs['params'])


if __name__ == '__main__':
    unittest.main()
