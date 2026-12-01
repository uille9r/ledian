"""Free per-platform search adapters for 「帮我找」 and 48 小时追踪.

Every adapter is a thin, replaceable object with one job: turn a query into
title/link pairs, or raise `SearchError` with an observable status. The caller
records that status per source, so one blocked platform never hides the rest.
"""

import json
import os
import re
from dataclasses import dataclass
from html import unescape
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urljoin, urlsplit
from urllib.request import Request, urlopen

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125 Safari/537.36"
MAX_RESPONSE = 1_500_000
TIMEOUT = 12
ANCHOR = re.compile(r"""<a\b[^>]*?href=["']([^"'#]+)["'][^>]*>(.*?)</a>""", re.S | re.I)
TAGS = re.compile(r"<[^>]+>")
NOISE = re.compile(r"^(登录|注册|首页|下载|更多|设置|搜索|微博|知乎|抖音|头条|反馈|举报|关于|帮助)$")


class SearchError(Exception):
    """`status` is one of blocked / timeout / error so the UI can say why."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Hit:
    title: str
    url: str
    description: str = ""
    published: int | None = None
    rank: int | None = None


def clean(value, length=300):
    text = " ".join(unescape(TAGS.sub(" ", value or "")).split())
    return text[:length]


def download(url, timeout=TIMEOUT, cookie="", referer=""):
    headers = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"}
    if cookie:
        headers["Cookie"] = cookie
    if referer:
        headers["Referer"] = referer
    request = Request(url, headers=headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            data = response.read(MAX_RESPONSE + 1)
    except HTTPError as exc:
        raise SearchError("blocked" if exc.code in (401, 403, 418, 412) else "error",
                          f"HTTP {exc.code}") from exc
    except (TimeoutError, URLError) as exc:
        reason = getattr(exc, "reason", exc)
        raise SearchError("timeout" if "timed out" in str(reason).lower() else "error", str(reason)[:120]) from exc
    except OSError as exc:
        raise SearchError("error", str(exc)[:120]) from exc
    if len(data) > MAX_RESPONSE:
        raise SearchError("error", "响应超过 1.5 MB")
    return data


JUNK_PATH = re.compile(r"download|/app|login|register|/help|/about", re.I)


def query_tokens(query):
    return [token for token in re.split(r"\s+", (query or "").strip()) if len(token) >= 2]


def html_hits(payload, host, base="", limit=20, query=""):
    """Conservative link extraction: same-host anchors that mention the query."""
    text = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else payload
    tokens = query_tokens(query)
    hits, seen = [], set()
    for href, inner in ANCHOR.findall(text):
        url = urljoin(base, href) if base else href
        if url.startswith("//"):
            url = "https:" + url
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            continue
        if host not in parts.hostname:
            continue
        title = clean(inner)
        if len(title) < 8 or NOISE.match(title) or url in seen or JUNK_PATH.search(parts.path or ""):
            continue
        if tokens and not any(token in title for token in tokens):
            continue
        seen.add(url)
        hits.append(Hit(title, url, "", None, len(hits) + 1))
        if len(hits) >= limit:
            break
    return hits


def zhihu_hits(payload):
    data = json.loads(payload)
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise SearchError("error", "知乎返回结构变化")
    hits, seen = [], set()
    for row in rows:
        obj = row.get("object") if isinstance(row, dict) else None
        if not isinstance(obj, dict):
            continue
        question = obj.get("question")
        title = clean(obj.get("title") or (question.get("name") if isinstance(question, dict) else "") or "")
        target = obj.get("url") or obj.get("id")
        if not title or not target:
            continue
        url = target if str(target).startswith("http") else f"https://www.zhihu.com/question/{target}"
        ident = obj.get("id") or url
        if ident in seen:
            continue
        seen.add(ident)
        hits.append(Hit(title, url, clean(obj.get("excerpt") or ""), None, len(hits) + 1))
        if len(hits) >= 20:
            break
    return hits


class Provider:
    """A platform search endpoint. Subclasses override `parse` when needed."""

    id = ""
    host = ""
    template = ""
    json_api = False

    def url(self, query):
        return self.template.format(q=quote(query))

    def parse(self, payload, query=""):
        if self.json_api:
            return zhihu_hits(payload)
        return html_hits(payload, self.host, self.template.split("{")[0], query=query)

    cookie_env = ""

    @property
    def cookie(self):
        return os.environ.get(self.cookie_env, "") if self.cookie_env else ""

    def search(self, query):
        """单次请求；被拦、超时、空结果都以状态返回，不抛给整轮任务。"""
        if not query.strip():
            raise SearchError("error", "查询词为空")
        hits = self.parse(download(self.url(query), cookie=self.cookie, referer=f"https://{self.host}/"), query)
        if not hits:
            raise SearchError("empty", "没有匹配结果或页面结构已变化")
        return hits


class Weibo(Provider):
    id, host, cookie_env = "weibo", "weibo.com", "LEDIAN_COOKIE_WEIBO"
    template = "https://s.weibo.com/weibo?q={q}&Refer=weibo_search"


class Zhihu(Provider):
    id, host, json_api, cookie_env = "zhihu", "zhihu.com", True, "LEDIAN_COOKIE_ZHIHU"
    template = "https://www.zhihu.com/api/v4/search_v3?t=general&q={q}&correction=1&offset=0&limit=20"


class Douyin(Provider):
    id, host, cookie_env = "douyin", "douyin.com", "LEDIAN_COOKIE_DOUYIN"
    template = "https://www.douyin.com/search/{q}?type=general"


class Toutiao(Provider):
    id, host, cookie_env = "toutiao", "toutiao.com", "LEDIAN_COOKIE_TOUTIAO"
    template = "https://so.toutiao.com/search?keyword={q}&pd=synthesis"


class ThePaper(Provider):
    id, host = "thepaper", "thepaper.cn"
    template = "https://www.thepaper.cn/searchResult?searchWord={q}"


class QQNews(Provider):
    id, host = "qq-news", "news.qq.com"
    template = "https://i.news.qq.com/trpc.qqnews_web.pc_search_svr.SearchApi/search?query={q}&page=0&page_size=20"


PROVIDERS = {provider.id: provider() for provider in (Weibo, Zhihu, Douyin, Toutiao, ThePaper, QQNews)}


def providers_for(source_ids):
    return [PROVIDERS[source_id] for source_id in source_ids if source_id in PROVIDERS]


def probe(query, only=None):
    """Record真实可用性：`python -m ledian.searchers 即梦视频`."""
    report = {}
    for provider in providers_for(only or list(PROVIDERS)):
        try:
            hits = provider.search(query)
            report[provider.id] = {"status": "ok", "count": len(hits),
                                   "sample": [{"title": hit.title, "url": hit.url} for hit in hits[:3]]}
        except SearchError as exc:
            report[provider.id] = {"status": exc.status, "error": str(exc)}
    return report


if __name__ == "__main__":
    import sys

    print(json.dumps(probe(" ".join(sys.argv[1:]) or "即梦视频"), ensure_ascii=False, indent=2))
