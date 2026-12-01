"""不依赖 HTTP 服务的采集与追踪编排。

服务进程里已经有 `Server.collect_loop` 和 `Tracker.loop`；这里把它们抽成
可以单独调用的形态，给 Windows 计划任务或独立 worker 进程用（不监听端口）。

数据层一律走 `Store`（表结构由 `migrations.py` 管理），本模块不写任何 SQL，
也不维护第二套 schema。
"""

import logging
import threading
import time

from .sources import collect
from .tracking import Tracker

LOG = logging.getLogger("ledian")
INTERVAL = 600


def collect_once(store, sources, reader=None, changed=None):
    """跑一轮采集，返回逐源结果。

    `sources.collect` 已经做了逐源隔离：单个来源失败只会得到
    `{"error": ...}`，其它来源照常入库。
    """
    options = {}
    if reader is not None:
        options["reader"] = reader
    if changed is not None:
        options["changed"] = changed
    return collect(store, sources, **options)


def track_once(store, providers=None, now=None, interval=900):
    """跑一轮 48 小时追踪；`now` 缺省取当前时间。"""
    return Tracker(store, interval=interval, providers=providers).tick(now)


def run_forever(store, sources, interval=INTERVAL, rounds=None, stop=None,
               reader=None, providers=None):
    """按 `interval` 秒重复「采集 + 追踪」。

    `rounds` 给整数时只跑固定轮次，便于计划任务与测试；缺省则一直跑到
    `stop` 被置位。任一轮或任一阶段抛异常都只记日志，不中断循环。
    """
    stop = stop or threading.Event()
    summaries = []
    while not stop.is_set():
        started = time.monotonic()
        summary = {}
        try:
            summary["collect"] = collect_once(store, sources, reader=reader)
        except Exception as exc:  # noqa: BLE001 - 单轮失败不得拖垮 worker
            LOG.exception("采集轮次失败")
            summary["collect_error"] = str(exc)
        try:
            summary["track"] = track_once(store, providers=providers, interval=interval)
        except Exception as exc:  # noqa: BLE001 - 同上
            LOG.exception("追踪轮次失败")
            summary["track_error"] = str(exc)
        summaries.append(summary)
        if rounds is not None and len(summaries) >= rounds:
            break
        # 无限循环时至少歇 1 秒，避免 --interval 0 变成空转烧 CPU
        pause = interval - (time.monotonic() - started)
        stop.wait(max(0 if rounds is not None else 1, pause))
    return summaries
