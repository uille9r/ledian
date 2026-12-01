"""T03 / T05 / T07 / T09 / T10 的验收测试。"""

import json
import os
import threading
import time
import unittest
import uuid
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from ledian.__main__ import Server, configured_sources
from ledian.model import Assister, public_payload
from ledian.searchers import Hit, SearchError
from ledian.searches import run as run_search
from ledian.sources import Entry
from ledian.store import TRACK_SECONDS, Store
from ledian.tracking import Tracker

BOARDS = configured_sources("http://127.0.0.1:6688", None)
WEIBO = BOARDS[0]
ZHIHU = BOARDS[1]


def storage(test):
    path = Path(os.getenv("LEDIAN_TEST_DATA", "data")) / f"test-{uuid.uuid4().hex}.sqlite3"
    test.addCleanup(path.unlink, missing_ok=True)
    return Store(path)


class FakeProvider:
    def __init__(self, provider_id="weibo", hits=None, error=None):
        self.id, self.hits, self.error, self.queries = provider_id, hits or [], error, []

    def search(self, query):
        self.queries.append(query)
        if self.error:
            raise self.error
        return self.hits


class Base(unittest.TestCase):
    def setUp(self):
        self.store = storage(self)
        self.store.configure_sources(BOARDS)
        self.now = int(time.time())
        self.server = Server(("127.0.0.1", 0), self.store, b"test-invite")
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.close)

    def close(self):
        self.server.stop.set()
        self.server.wake()
        self.server.shutdown()
        self.server.server_close()

    def call(self, method, route, body=None, cookie=None):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        headers = {"Content-Type": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        encoded = json.dumps(body).encode() if body is not None else None
        try:
            conn.request(method, route, body=encoded, headers=headers)
            response = conn.getresponse()
            session = response.getheader("Set-Cookie", "").split(";")[0]
            return response.status, json.loads(response.read()), session
        finally:
            conn.close()

    def member(self, name, invite="test-invite"):
        secret = {"username": name, "password": "a-long-password"}
        status, registered, _ = self.call("POST", "/api/register", dict(secret, invite=invite))
        self.assertEqual(status, 201, registered)
        status, _, cookie = self.call("POST", "/api/login", secret)
        self.assertEqual(status, 200)
        return cookie, registered


class MigrationTests(unittest.TestCase):
    def test_migration_is_repeatable_and_keeps_data(self):
        store = storage(self)
        self.assertEqual(store.schema_version(), 2)
        member = store.register("Alice", "a-long-password", 1000)
        reopened = Store(store.path)
        self.assertEqual(reopened.schema_version(), 2)
        self.assertEqual(reopened.members()[0]["id"], member["id"])
        Store(store.path)  # 第三次打开不应重复建表或丢数据
        self.assertEqual(len(Store(store.path).members()), 1)


class AdminTests(Base):
    def test_first_member_is_admin_and_admin_actions_keep_records(self):
        admin, admin_info = self.member("Alice")
        self.assertEqual(admin_info["role"], "admin")
        bob, bob_info = self.member("Bob")
        self.assertEqual(bob_info["role"], "member")
        self.assertEqual(self.call("GET", "/api/admin/users", cookie=bob)[0], 403)
        status, users, _ = self.call("GET", "/api/admin/users", cookie=admin)
        self.assertEqual(status, 200)
        self.assertEqual({row["username"] for row in users["items"]}, {"Alice", "Bob"})

        status, rotated, _ = self.call("POST", "/api/admin/invite", {}, admin)
        self.assertEqual(status, 200)
        self.assertEqual(self.call("POST", "/api/register",
                                   {"username": "Eve", "password": "a-long-password",
                                    "invite": "test-invite"})[0], 403)
        self.assertEqual(self.call("POST", "/api/register",
                                   {"username": "Eve", "password": "a-long-password",
                                    "invite": rotated["invite"]})[0], 201)
        self.assertTrue(Store(self.store.path).invite_matches(rotated["invite"], b"test-invite"))

        self.store.ingest(WEIBO, [Entry("即梦 视频实测", "https://weibo.com/x")], self.now)
        event_id = self.store.events(bob_info["id"], self.now, "recent", "all", [], None,
                                     None, None, None, 20, 0)["items"][0]["id"]
        self.store.push(event_id, bob_info["id"], self.now)

        status, token, _ = self.call("POST", f"/api/admin/users/{bob_info['id']}/reset-token", {}, admin)
        self.assertEqual(status, 200)
        self.assertEqual(self.call("POST", f"/api/admin/users/{admin_info['id']}/disable", {}, admin)[0], 400)
        self.assertEqual(self.call("POST", "/api/reset-password",
                                   {"username": "Bob", "token": "wrong-token",
                                    "password": "another-password"})[0], 400)
        self.assertEqual(self.call("POST", "/api/reset-password",
                                   {"username": "Bob", "token": token["token"],
                                    "password": "another-password"})[0], 200)
        self.assertEqual(self.call("GET", "/api/me", cookie=bob)[0], 401)
        status, signed_in, fresh = self.call("POST", "/api/login", {"username": "Bob", "password": "another-password"})
        self.assertEqual(status, 200)
        self.assertEqual(signed_in["id"], bob_info["id"])
        self.assertEqual(self.store.event(event_id, bob_info["id"], self.now)["push_count"], 1)

        self.assertEqual(self.call("POST", f"/api/admin/users/{bob_info['id']}/disable", {}, admin)[0], 200)
        self.assertEqual(self.call("GET", "/api/me", cookie=fresh)[0], 401)
        self.assertEqual(self.call("POST", "/api/login",
                                   {"username": "Bob", "password": "another-password"})[0], 403)
        self.assertEqual(self.call("POST", f"/api/admin/users/{bob_info['id']}/enable", {}, admin)[0], 200)
        self.assertEqual(self.call("POST", "/api/login",
                                   {"username": "Bob", "password": "another-password"})[0], 200)
        actions = [row["action"] for row in self.call("GET", "/api/admin/audit", cookie=admin)[1]["items"]]
        for expected in ("invite.rotate", "member.reset_token", "member.password_reset",
                         "member.disable", "member.enable"):
            self.assertIn(expected, actions)
        self.assertEqual(self.call("POST", "/api/admin/invite", {})[0], 401)


class EventCardTests(Base):
    def test_qualification_reason_total_and_unmerge(self):
        user, info = self.member("Editor")
        self.store.ingest(WEIBO, [Entry("Claude 7 发布新模型", "https://weibo.com/a")], self.now)
        self.store.ingest(ZHIHU, [Entry("Claude 7 发布新模型后续报道", "https://zhihu.com/a")], self.now)
        status, listing, _ = self.call("GET", "/api/events?scope=qualified&q=Claude", cookie=user)
        self.assertEqual(status, 200)
        self.assertEqual(listing["total"], 1)
        card = listing["items"][0]
        self.assertEqual(card["qualification"], "independent")
        self.assertIn("独立来源", card["qualification_reason"])

        self.store.ingest(WEIBO, [Entry("Gemini 9 发布新模型", "https://weibo.com/b")], self.now + 1)
        other = self.store.events(info["id"], self.now + 1, "recent", "all", ["gemini"],
                                  None, None, None, None, 20, 0)["items"][0]
        status, merged, _ = self.call("POST", f"/api/events/{card['id']}/merge",
                                      {"event_id": other["id"]}, user)
        self.assertEqual(status, 200)
        self.assertEqual(merged["merged_from"][0]["event_id"], other["id"])
        merge_id = merged["merged_from"][0]["merge_id"]

        status, undone, _ = self.call("POST", f"/api/events/{card['id']}/unmerge",
                                      {"merge_id": merge_id}, user)
        self.assertEqual(status, 200, undone)
        self.assertEqual(undone["event_id"], other["id"])
        split = self.store.event(other["id"], info["id"], self.now + 2)
        self.assertEqual(split["title"], "Gemini 9 发布新模型")
        self.assertEqual(len(split["sources"]), 1)
        self.assertEqual(self.store.event(card["id"], info["id"], self.now + 2)["merged_from"], [])
        self.assertEqual(self.call("POST", f"/api/events/{card['id']}/unmerge",
                                   {"merge_id": merge_id}, user)[0], 404)


class SearchTests(Base):
    def test_partial_results_attach_and_share(self):
        user, _ = self.member("Alice")
        other, _ = self.member("Bob")
        self.store.ingest(WEIBO, [Entry("即梦 视频保持角色", "https://weibo.com/role")], self.now)
        event_id = self.store.events(None, self.now, "recent", "all", ["即梦"], None,
                                     None, None, None, 20, 0)["items"][0]["id"]
        hits = [Hit("即梦 视频保持角色", "https://zhihu.com/role"),
                Hit("无关内容分享", "https://zhihu.com/other")]
        provider = FakeProvider("zhihu", hits)
        with patch.dict("ledian.__main__.PROVIDERS", {"zhihu": provider}, clear=True):
            status, started, _ = self.call("POST", "/api/searches", {"q": "即梦 视频"}, user)
            self.assertEqual(status, 201)
            for _ in range(50):
                status, result, _ = self.call("GET", f"/api/searches/{started['id']}", cookie=user)
                self.assertEqual(status, 200)
                if result["status"] != "running":
                    break
                time.sleep(0.1)
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["sources"][0]["status"], "ok")
        by_url = {item["url"]: item for item in result["items"]}
        self.assertEqual(by_url["https://zhihu.com/role"]["event_id"], event_id)
        self.assertIsNone(by_url["https://zhihu.com/other"]["event_id"])
        self.assertEqual(len(self.store.event(event_id, None, self.now)["sources"]), 2)
        self.assertEqual(self.call("GET", f"/api/searches/{started['id']}", cookie=other)[0], 403)

        status, share, _ = self.call("POST", f"/api/searches/{started['id']}/share", {}, user)
        self.assertEqual(status, 200)
        status, shared, _ = self.call("GET", f"/api/shares/{share['token']}", cookie=other)
        self.assertEqual(status, 200)
        self.assertEqual(shared["kind"], "search")
        self.assertEqual(shared["search"]["id"], started["id"])
        self.assertEqual(self.call("GET", "/api/shares/not-a-real-token", cookie=other)[0], 404)

    def test_find_alias_carries_the_search_contract(self):
        user, _ = self.member("Alice")
        other, _ = self.member("Bob")
        provider = FakeProvider("zhihu", [Hit("即梦 视频保持角色", "https://zhihu.com/find")])
        with patch.dict("ledian.__main__.PROVIDERS", {"zhihu": provider}, clear=True):
            status, started, _ = self.call("POST", "/api/find", {"q": "即梦 视频"}, user)
            self.assertEqual(status, 201, started)
            self.assertEqual(started["sources"], ["zhihu"])
            for _ in range(50):
                status, result, _ = self.call("GET", f"/api/find/{started['id']}", cookie=user)
                self.assertEqual(status, 200, result)
                if result["status"] != "running":
                    break
                time.sleep(0.1)
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["id"], started["id"])
        self.assertEqual(result["query"], "即梦 视频")
        self.assertEqual(result["items"][0]["url"], "https://zhihu.com/find")
        self.assertNotIn("member_id", result)
        self.assertEqual(self.call("GET", f"/api/find/{started['id']}", cookie=other)[0], 403)
        self.assertEqual(self.call("GET", "/api/find/" + "0" * 32, cookie=user)[0], 404)
        self.assertEqual(self.call("POST", "/api/find", {"q": "x"}, user)[0], 400)

    def test_one_failed_source_does_not_block_the_rest(self):
        user, _ = self.member("Alice")
        providers = [FakeProvider("zhihu", [Hit("有结果的事件标题", "https://zhihu.com/ok")]),
                     FakeProvider("weibo", error=SearchError("blocked", "HTTP 403"))]
        with patch.dict("ledian.__main__.PROVIDERS", {p.id: p for p in providers}, clear=True):
            _, started, _ = self.call("POST", "/api/searches", {"q": "即梦"}, user)
            for _ in range(50):
                _, result, _ = self.call("GET", f"/api/searches/{started['id']}", cookie=user)
                if result["status"] != "running":
                    break
                time.sleep(0.1)
        statuses = {row["source_id"]: row["status"] for row in result["sources"]}
        self.assertEqual(statuses["zhihu"], "ok")
        self.assertEqual(statuses["weibo"], "blocked")
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(self.call("POST", "/api/searches", {"q": "x"}, user)[0], 400)

    def test_search_runner_marks_unsupported_sources(self):
        store = storage(self)
        member = store.register("Alice", "a-long-password", 1000)
        search_id = store.create_search(member["id"], "即梦", ["weibo", "xiaohongshu"], 1000)
        run_search(store, search_id, "即梦", ["weibo", "xiaohongshu"], providers=[])
        statuses = {row["source_id"]: row["status"] for row in store.search(search_id, 1000)["sources"]}
        self.assertEqual(statuses, {"weibo": "unsupported", "xiaohongshu": "unsupported"})
        self.assertEqual(store.search(search_id, 1000)["status"], "done")
        self.assertEqual(store.search(search_id, 1000 + 999)["status"], "done")


class TrackingTests(unittest.TestCase):
    def setUp(self):
        self.store = storage(self)
        self.store.configure_sources(BOARDS)
        self.now = int(time.time())

    def test_push_starts_tracking_and_expires_after_48_hours(self):
        member = self.store.register("Alice", "a-long-password", self.now)
        self.store.ingest(WEIBO, [Entry("即梦 视频保持角色", "https://weibo.com/role")], self.now)
        event_id = self.store.events(member["id"], self.now, "recent", "all", ["即梦"], None,
                                     None, None, None, 20, 0)["items"][0]["id"]
        self.store.push(event_id, member["id"], self.now)
        self.assertEqual(self.store.tracking_state()[0]["deadline"], self.now + TRACK_SECONDS)

        provider = FakeProvider("zhihu", [Hit("即梦 视频保持角色", "https://zhihu.com/role"),
                                         Hit("完全无关的另一件事", "https://zhihu.com/other")])
        tracker = Tracker(self.store, interval=0, providers=[provider])
        report = tracker.tick(self.now + 600)
        self.assertEqual(report["attached"], 1)
        urls = [row["url"] for row in self.store.event(event_id, member["id"], self.now + 600)["sources"]]
        self.assertIn("https://zhihu.com/role", urls)
        self.assertNotIn("https://zhihu.com/other", urls)

        report = tracker.tick(self.now + TRACK_SECONDS + 1)
        self.assertEqual(report["events"], 0)
        self.assertEqual(self.store.tracking_state()[0]["status"], "ended")

    def test_merge_carries_tracking_and_keeps_the_later_deadline(self):
        member = self.store.register("Alice", "a-long-password", self.now)
        self.store.ingest(WEIBO, [Entry("Claude 7 发布新模型", "https://weibo.com/t1")], self.now)
        self.store.ingest(ZHIHU, [Entry("Gemini 9 推出新功能", "https://zhihu.com/t2")], self.now)
        cards = {card["title"]: card["id"] for card in
                 self.store.events(member["id"], self.now, "recent", "all", [], None,
                                   None, None, None, 20, 0)["items"]}
        target, other = cards["Claude 7 发布新模型"], cards["Gemini 9 推出新功能"]

        # 先给目标卡开追踪，再给被并方开一个更晚到期的追踪
        self.store.push(target, member["id"], self.now)
        self.store.push(other, member["id"], self.now + 100)
        self.assertEqual(len(self.store.tracking_state()), 2)

        self.store.merge(target, other, member["id"], self.now + 200)

        state = self.store.tracking_state()
        self.assertEqual([row["event_id"] for row in state], [target])
        self.assertEqual(state[0]["deadline"], self.now + 100 + TRACK_SECONDS)
        self.assertEqual(state[0]["status"], "active")

    def test_merge_keeps_tracking_when_target_was_never_pushed(self):
        member = self.store.register("Alice", "a-long-password", self.now)
        self.store.ingest(WEIBO, [Entry("Claude 7 发布新模型", "https://weibo.com/u1")], self.now)
        self.store.ingest(ZHIHU, [Entry("Gemini 9 推出新功能", "https://zhihu.com/u2")], self.now)
        cards = {card["title"]: card["id"] for card in
                 self.store.events(member["id"], self.now, "recent", "all", [], None,
                                   None, None, None, 20, 0)["items"]}
        target, other = cards["Claude 7 发布新模型"], cards["Gemini 9 推出新功能"]

        self.store.push(other, member["id"], self.now)
        deadline = self.store.tracking_state()[0]["deadline"]

        self.store.merge(target, other, member["id"], self.now + 10)

        state = self.store.tracking_state()
        self.assertEqual([row["event_id"] for row in state], [target])
        self.assertEqual(state[0]["deadline"], deadline)

    def test_restart_resumes_or_ends_by_deadline(self):
        member = self.store.register("Alice", "a-long-password", self.now)
        for idx, offset in enumerate((0, -TRACK_SECONDS)):
            self.store.ingest(WEIBO, [Entry(f"事件标题 {idx}", f"https://weibo.com/{idx}")], self.now + offset)
        recent, old = [row["id"] for row in self.store.events(
            member["id"], self.now, "recent", "all", [], None, None, None, None, 20, 0)["items"]]
        self.store.push(recent, member["id"], self.now)
        self.store.push(old, member["id"], self.now - TRACK_SECONDS)

        reopened = Store(self.store.path)
        state = reopened.resume_trackings(self.now + 10)
        self.assertEqual((state["active"], state["ended"]), (1, 1))
        state = reopened.resume_trackings(self.now + TRACK_SECONDS + 10)
        self.assertEqual(state["active"], 0)
        self.assertEqual({row["status"] for row in reopened.tracking_state()}, {"ended"})


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.store = storage(self)

    def test_payload_only_contains_public_fields(self):
        payload = public_payload("标题", "摘要", "https://example.com")
        self.assertEqual(set(payload), {"title", "summary", "url"})

    def test_quota_exhaustion_pauses_without_blocking_rules(self):
        assister = Assister(self.store, url="http://127.0.0.1:9/model", model="free-test")
        self.assertTrue(assister.enabled)
        self.assertIsNone(assister.classify("标题", "摘要", "https://example.com"))
        self.store.set_setting("model_paused", 12345)
        self.assertTrue(assister.paused())
        self.assertIsNone(assister.classify("标题", "摘要", "https://example.com"))
        self.assertFalse(assister.resume()["paused"])


class AuthLimitTests(Base):
    def test_successful_auth_clears_the_ip_counter(self):
        self.member("Alice")  # 注册成功一次、登录成功一次
        with self.store.db() as db:
            keys = {row["key"] for row in db.execute("SELECT key FROM auth_limits")}
        self.assertNotIn("login:127.0.0.1", keys)
        self.assertNotIn("register:127.0.0.1", keys)

        # 计数被清掉后，失败尝试只会按账号累计，不会一上来就 429
        for _ in range(3):
            status, _, _ = self.call("POST", "/api/login",
                                     {"username": "ghost", "password": "wrong-password"})
            self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()
