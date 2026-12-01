"""Run one 「帮我找」 query across platforms, isolating each source's failure."""

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from .searchers import SearchError, providers_for

LOG = logging.getLogger("ledian")


def _hit_dicts(hits):
    return [{"title": hit.title, "url": hit.url, "description": hit.description,
             "published": hit.published, "rank": hit.rank, "origin": hit.url} for hit in hits]


def run(store, search_id, query, provider_ids, providers=None, clock=time.time):
    """Each platform writes its own row as soon as it returns (分批展示)."""
    chosen = providers if providers is not None else providers_for(provider_ids)
    known = {provider.id for provider in chosen}
    for source_id in provider_ids:
        if source_id not in known:
            store.search_source_done(search_id, source_id, "unsupported", "该来源暂未提供免费搜索", [], int(clock()))
    if not chosen:
        return {}
    report = {}
    with ThreadPoolExecutor(max_workers=min(4, len(chosen))) as pool:
        jobs = {pool.submit(provider.search, query): provider for provider in chosen}
        for job in as_completed(jobs):
            provider = jobs[job]
            now = int(clock())
            try:
                hits = job.result()
                store.search_source_done(search_id, provider.id, "ok", "", _hit_dicts(hits), now)
                report[provider.id] = "ok"
            except SearchError as exc:
                store.search_source_done(search_id, provider.id, exc.status, str(exc), [], now)
                report[provider.id] = exc.status
            except Exception as exc:  # noqa: BLE001 - 单源异常不得中断整轮
                LOG.exception("搜索源 %s 处理失败", provider.id)
                store.search_source_done(search_id, provider.id, "error", str(exc), [], now)
                report[provider.id] = "error"
    return report
