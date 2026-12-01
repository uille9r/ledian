"""T10 免费模型辅助：只发送公开字段，额度耗尽即暂停，规则路径照常运行。"""

import json
import logging
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

LOG = logging.getLogger("ledian")
PUBLIC_FIELDS = ("title", "description", "url")


class Paused(RuntimeError):
    pass


def public_payload(title, description, url):
    """白名单构造请求体：账号、备注、成员 ID 永远不会出现在这里。"""
    return {"title": str(title)[:350], "summary": str(description)[:1000], "url": str(url)[:2000]}


class Assister:
    def __init__(self, store, url="", model="", key="", timeout=20, clock=time.time):
        self.store, self.url, self.model, self.key = store, url, model, key
        self.timeout, self.clock = timeout, clock

    @property
    def enabled(self):
        return bool(self.url and self.model)

    def paused(self):
        return self.store.get_setting("model_paused") is not None

    def status(self):
        return {"enabled": self.enabled, "paused": self.paused(),
                "paused_at": self.store.get_setting("model_paused"), "model": self.model}

    def resume(self):
        self.store.set_setting("model_paused", None)
        return self.status()

    def classify(self, title, description, url):
        """Return model wording, or None when disabled, paused or failing."""
        if not self.enabled or self.paused():
            return None
        body = json.dumps({"model": self.model,
                           "input": public_payload(title, description, url)},
                          ensure_ascii=False).encode("utf-8")
        request = Request(self.url, data=body, method="POST",
                          headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"})
        try:
            with urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read(1_000_000))
            return data.get("output") or data.get("text")
        except HTTPError as exc:
            if exc.code in (402, 429):
                self.store.set_setting("model_paused", int(self.clock()))
                LOG.warning("模型额度耗尽，暂停调用：HTTP %s", exc.code)
                return None
            LOG.warning("模型调用失败：HTTP %s", exc.code)
            return None
        except (URLError, OSError, ValueError) as exc:
            LOG.warning("模型调用失败：%s", exc)
            return None
