"""headless 采集与追踪编排（jobs）的验收测试。"""

import os
import time
import unittest
import uuid
from pathlib import Path

from ledian.__main__ import configured_sources
from ledian.jobs import collect_once, run_forever, track_once
from ledian.searchers import Hit
from ledian.sources import Entry
from ledian.store import Store

BOARDS = configured_sources("http://127.0.0.1:6688", None)


def storage(test):
    path = Path(os.getenv("LEDIAN_TEST_DATA", "data")) / f"test-{uuid.uuid4().hex}.sqlite3"
    test.addCleanup(path.unlink, missing_ok=True)
    return Store(path)


class FakeProvider:
    def __init__(self, provider_id="zhihu", hits=None):
        self.id, self.hits = provider_id, hits or []

    def search(self, query):
        return self.hits


class CollectOnceTests(unittest.TestCase):
    def setUp(self):
        self.store = storage(self)
        self.sources = BOARDS[:2]
        self.store.configure_sources(self.sources)
        self.now = int(time.time())

    def test_one_failed_source_does_not_block_the_others(self):
        def reader(source):
            if source.id == self.sources[1].id:
                raise OSError("采集失败")
            return [Entry("Claude 7 发布新模型", "https://weibo.com/jobs")]

        report = collect_once(self.store, self.sources, reader=reader)

        self.assertEqual(report[self.sources[0].id], {"count": 1})
        self.assertIn("error", report[self.sources[1].id])
        titles = [card["title"] for card in
                  self.store.events(None, self.now, "recent", "all", ["claude"], None,
                                    None, None, None, 20, 0)["items"]]
        self.assertEqual(titles, ["Claude 7 发布新模型"])

    def test_report_is_keyed_by_source_id(self):
        report = collect_once(self.store, self.sources, reader=lambda source: [])
        self.assertEqual(set(report), {source.id for source in self.sources})
        self.assertTrue(all(outcome == {"count": 0} for outcome in report.values()))


class TrackOnceTests(unittest.TestCase):
    def setUp(self):
        self.store = storage(self)
        self.sources = BOARDS[:2]
        self.store.configure_sources(self.sources)
        self.now = int(time.time())

    def _pushed_event(self):
        member = self.store.register("Alice", "a-long-password", self.now)
        self.store.ingest(self.sources[0], [Entry("即梦 视频保持角色", "https://weibo.com/role")], self.now)
        event_id = self.store.events(member["id"], self.now, "recent", "all", ["即梦"], None,
                                     None, None, None, 20, 0)["items"][0]["id"]
        self.store.push(event_id, member["id"], self.now)
        return member, event_id

    def test_attaches_only_reports_of_the_same_event(self):
        member, event_id = self._pushed_event()
        provider = FakeProvider(hits=[Hit("即梦 视频保持角色", "https://zhihu.com/role"),
                                      Hit("完全无关的另一件事", "https://zhihu.com/other")])

        report = track_once(self.store, providers=[provider], now=self.now + 600, interval=0)

        self.assertEqual(report["events"], 1)
        self.assertEqual(report["attached"], 1)
        urls = [row["url"] for row in
                self.store.event(event_id, member["id"], self.now + 600)["sources"]]
        self.assertIn("https://zhihu.com/role", urls)
        self.assertNotIn("https://zhihu.com/other", urls)

    def test_ends_tracking_after_deadline(self):
        self._pushed_event()
        report = track_once(self.store, providers=[], now=self.now + 48 * 3600 + 1, interval=0)
        self.assertEqual(report["events"], 0)
        self.assertEqual(self.store.tracking_state()[0]["status"], "ended")


class RunForeverTests(unittest.TestCase):
    def setUp(self):
        self.store = storage(self)
        self.sources = BOARDS[:1]
        self.store.configure_sources(self.sources)

    def test_runs_the_requested_number_of_rounds(self):
        calls = []

        def reader(source):
            calls.append(source.id)
            return [Entry("Gemini 9 发布新模型", "https://weibo.com/round")]

        rounds = run_forever(self.store, self.sources, interval=0, rounds=2, reader=reader,
                             providers=[])

        self.assertEqual(calls, [self.sources[0].id] * 2)
        self.assertEqual(len(rounds), 2)
        self.assertTrue(all("collect" in round_result for round_result in rounds))

    def test_a_failed_round_does_not_stop_the_loop(self):
        seen = []

        def reader(source):
            seen.append(1)
            if len(seen) == 1:
                raise OSError("首轮失败")
            return []

        rounds = run_forever(self.store, self.sources, interval=0, rounds=2, reader=reader,
                             providers=[])

        self.assertEqual(len(seen), 2)
        self.assertIn("error", rounds[0]["collect"][self.sources[0].id])
        self.assertEqual(rounds[1]["collect"][self.sources[0].id], {"count": 0})


if __name__ == "__main__":
    unittest.main()
