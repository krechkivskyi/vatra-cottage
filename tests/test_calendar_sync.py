import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/update_calendar_availability.py'
EMPTY = 'BEGIN:VCALENDAR\nVERSION:2.0\nEND:VCALENDAR\n'
EVENT = """BEGIN:VEVENT
DTSTART;VALUE=DATE:20270101
DTEND;VALUE=DATE:20270103
END:VEVENT
"""
BOOKED = EMPTY.replace('END:VCALENDAR', EVENT + 'END:VCALENDAR')
INTERVAL = {'start': '2027-01-01', 'end': '2027-01-03'}


class CalendarSyncTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.data = self.root / 'data/calendar-availability.json'
        self.data.parent.mkdir()
        self.data.write_text(json.dumps({
            'generatedAt': '2026-12-01T00:00:00+00:00',
            'cottages': {'1': [INTERVAL], '2': []},
        }))
        self.original = self.data.read_bytes()

    def sync(self, first, second, expected):
        env = dict(os.environ, PYTHONIOENCODING='utf-8')
        for number, feed in enumerate([first, second], 1):
            path = self.root / f'secret-token-{number}.ics'
            if feed is not None:
                path.write_text(feed, encoding='utf-8')
            env[f'BOOKING_CALENDAR_{number}'] = path.as_uri() if feed != '' else ''
        result = subprocess.run([sys.executable, str(SCRIPT)], cwd=self.root,
                                env=env, capture_output=True, encoding='utf-8')
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertNotIn('secret-token', result.stdout + result.stderr)
        if expected:
            self.assertNotIn('не змінилися', result.stdout)
        return result

    def test_unchanged(self):
        result = self.sync(BOOKED, EMPTY, 0)
        self.assertIn('не змінилися', result.stdout)
        self.assertEqual(self.data.read_bytes(), self.original)

    def test_partial_failure_then_recovery(self):
        result = self.sync(None, BOOKED, 3)
        self.assertIn('календар 1', result.stderr)
        self.assertEqual(json.loads(self.data.read_bytes())['cottages'],
                         {'1': [INTERVAL], '2': [INTERVAL]})
        self.sync(EMPTY, BOOKED, 0)
        self.assertEqual(json.loads(self.data.read_bytes())['cottages'],
                         {'1': [], '2': [INTERVAL]})

    def test_both_failed(self):
        result = self.sync(None, '', 3)
        for number in (1, 2):
            self.assertIn(f'календар {number}', result.stderr)
        self.assertEqual(self.data.read_bytes(), self.original)

    def test_invalid_feed_preserves_entire_calendar(self):
        for feed in ['<html>error</html>', BOOKED.split('END:VCALENDAR')[0],
                     BOOKED.replace('20270103', '20270101'),
                     BOOKED.replace(EVENT, EVENT + EVENT.replace('20270101', 'bad')),
                     BOOKED.replace('END:VEVENT', '')]:
            with self.subTest(feed=feed):
                self.sync(feed, EMPTY, 3)
                self.assertEqual(self.data.read_bytes(), self.original)

    def test_invalid_fallback(self):
        self.data.write_text(json.dumps({'cottages': {'1': [], '2': [None]}}))
        before = self.data.read_bytes()
        self.sync(BOOKED, None, 1)
        self.assertEqual(self.data.read_bytes(), before)

    def test_no_fallback(self):
        self.data.unlink()
        self.sync(BOOKED, None, 1)
        self.assertFalse(self.data.exists())
