"""T09：首次推荐后 48 小时内的主动追踪，重启后按截止时间继续或结束。"""

import logging
import threading
import time

from .searchers import SearchError, providers_for

LOG = logging.getLogger("ledian")
TRACK_SOURCES = ("weibo", "zhihu", "toutiao", "thepaper", "qq-news", "douyin")


class Tracker:
    def __init__(self, store, interval=900, sources=TRACK_SOURCES, providers=None, clock=time.time):
        self.store, self.interval, self.sources = store, interval, list(sources)
        self.providers = providers if providers is not None else providers_for(self.sources)
        self.clock = clock

    def tick(self, now=None):
        now = int(self.clock()) if now is None else now
        state = self.store.resume_trackings(now)
        summary = {"ended": state["ended"], "events": 0, "attached": 0, "errors": 0}
        for row in self.store.due_trackings(now, self.interval):
            query = row["title"][:40]
            attached = 0
            for provider in self.providers:
                try:
                    hits = [hit.__dict__ for hit in provider.search(query)]
                except SearchError as exc:
                    summary["errors"] += 1
                    LOG.info("追踪 %s 的 %s 未取到材料：%s", row["event_id"], provider.id, exc)
                    continue
                attached += self.store.tracking_hits(row["event_id"], provider.id, hits, now)
            self.store.mark_tracking_run(row["event_id"], now, "ended" if now >= row["deadline"] else "active")
            summary["events"] += 1
            summary["attached"] += attached
        summary["active"] = self.store.resume_trackings(now)["active"]
        return summary

    def loop(self, stop, period=60):
        while not stop.wait(period):
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - 追踪失败不得拖垮服务
                LOG.exception("追踪轮次失败")


def start(server, store, period=60):
    tracker = Tracker(store)
    stop = threading.Event()
    thread = threading.Thread(target=tracker.loop, args=(stop, period), daemon=True)
    thread.start()
    return tracker, stop, thread
