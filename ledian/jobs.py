"""Background collection and event tracking jobs.

Jobs are deliberately synchronous and deterministic so they can run from a
Windows Task Scheduler process or a long-lived service thread.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from .app import db, now
from .sources import SourceAdapter, SourceResult, default_registry


def _save_source(conn, result: SourceResult) -> int:
    row = conn.execute("SELECT id FROM sources WHERE platform=? AND url=?", (result.platform, result.url)).fetchone()
    if row:
        conn.execute("UPDATE sources SET title=?,captured_at=?,rank=?,summary=?,status=? WHERE id=?", (result.title, result.captured_at, result.rank, result.summary, result.status, row["id"]))
        return row["id"]
    return conn.execute("INSERT INTO sources(platform,title,url,captured_at,rank,summary,status) VALUES(?,?,?,?,?,?,?)", (result.platform, result.title, result.url, result.captured_at, result.rank, result.summary, result.status)).lastrowid


def collect_once(registry: dict[str, SourceAdapter] | None = None) -> dict[str, dict]:
    """Collect every source independently and return per-platform health."""
    registry = registry or default_registry()
    output: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=max(1, len(registry))) as pool:
        futures = {pool.submit(adapter.trending): platform for platform, adapter in registry.items()}
        for future in as_completed(futures):
            platform = futures[future]
            try:
                results = future.result()
                conn = db()
                for result in results:
                    _save_source(conn, result)
                conn.commit(); conn.close()
                output[platform] = {"status": "success", "count": len(results), "at": now()}
            except Exception as exc:
                output[platform] = {"status": "failure", "error": str(exc), "at": now()}
    return output


def track_once(registry: dict[str, SourceAdapter] | None = None, timestamp: int | None = None) -> int:
    """Search active events and attach newly found sources until their deadline."""
    registry = registry or default_registry()
    timestamp = timestamp or now()
    conn = db()
    events = conn.execute("SELECT id,title FROM events WHERE state='in_library' AND tracking_until>?", (timestamp,)).fetchall()
    attached = 0
    for event in events:
        for adapter in registry.values():
            try:
                results = adapter.search(event["title"])
            except Exception:
                continue
            for result in results:
                source_id = _save_source(conn, result)
                before = conn.total_changes
                conn.execute("INSERT OR IGNORE INTO event_sources(event_id,source_id) VALUES(?,?)", (event["id"], source_id))
                if conn.total_changes > before:
                    attached += 1
        conn.execute("UPDATE events SET updated_at=? WHERE id=?", (timestamp, event["id"]))
    conn.commit(); conn.close()
    return attached


def run_forever(interval_seconds: int = 600, registry: dict[str, SourceAdapter] | None = None) -> None:
    """Run collection every ten minutes and tracking on the same cadence."""
    while True:
        collect_once(registry)
        track_once(registry)
        time.sleep(interval_seconds)
