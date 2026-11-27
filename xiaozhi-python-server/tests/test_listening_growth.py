from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from core.conversation.growth import LOCAL_TIME, record_listen, record_turn, snapshot
from core.music.listening import ListenProgress


class ListeningGrowthTests(unittest.TestCase):
    at = datetime(2026, 11, 21, 23, 58, tzinfo=LOCAL_TIME)

    def test_only_delivered_audio_counts(self):
        listen = ListenProgress()
        listen.observe(59000, 1000, self.at)
        listen.complete_from_start = False  # Seek or skip to the end.
        listen.observe(999, 1000, self.at, finished=True)
        self.assertIsNone(listen.qualified_at)
        listen.observe(1, 1000, self.at)
        self.assertEqual(listen.qualified_at, self.at)

    def test_incomplete_track_resets_at_midnight(self):
        listen = ListenProgress()
        listen.observe(59000, 1000, self.at)
        tomorrow = self.at + timedelta(minutes=2)
        listen.observe(1000, 1000, tomorrow, finished=True)
        self.assertIsNone(listen.qualified_at)

    def test_duplicate_delivery_and_daily_listening_limit(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'growth.sqlite3'
            for i in range(45):
                record_turn(str(i), self.at, path)
            with ThreadPoolExecutor(max_workers=3) as pool:
                list(pool.map(lambda i: record_listen(str(i), self.at, path), [1, 2, 3] * 3))
            data = snapshot(self.at, path)
            self.assertEqual((data['songs'], data['todayPoints'], data['rounds']), (3, 20, 45))
            self.assertEqual(next(task[2:] for task in data['tasks'] if task[0] == '一起听歌'),
                             ('已完成 1 / 1 次', {'complete': True, 'detail': '今日已达上限'}))
            tomorrow = self.at + timedelta(days=1)
            for i in range(4, 6):
                record_listen(str(i), tomorrow, path)
            partial = snapshot(tomorrow, path)
            self.assertEqual(next(task[2:] for task in partial['tasks'] if task[0] == '一起听歌'),
                             ('已完成 0 / 1 次', {'complete': False, 'detail': '本组 2 / 3 首'}))
            for i in range(6, 10):
                record_listen(str(i), tomorrow, path)
            data = snapshot(tomorrow, path)
            self.assertEqual((data['songs'], data['todayPoints'], data['points']), (6, 5, 25))
            self.assertEqual(sum(record['points'] for record in data['records'] if '首歌' in record['reason']), 10)
