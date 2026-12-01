import os
import unittest
from pathlib import Path


class CoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = Path(__file__).parent / ".test-data"
        cls.data.mkdir(exist_ok=True)
        os.environ["LEDIAN_DATA_DIR"] = str(cls.data)
        os.environ["LEDIAN_DB"] = str(cls.data / "test.sqlite3")
        os.environ["LEDIAN_SEED"] = "0"
        from ledian import app
        cls.app = app
        app.DATA_DIR = cls.data
        app.DB_PATH = cls.data / "test.sqlite3"
        if app.DB_PATH.exists(): app.DB_PATH.unlink()
        app.init_db()

    def test_password_hash_round_trip(self):
        encoded = self.app.hash_password("correct horse")
        self.assertTrue(self.app.verify_password("correct horse", encoded))
        self.assertFalse(self.app.verify_password("wrong", encoded))

    def test_schema_and_recommendation_are_idempotent(self):
        conn = self.app.db()
        event = conn.execute("INSERT INTO events(title,created_at,updated_at) VALUES(?,?,?)", ("事件", self.app.now(), self.app.now()))
        event_id = event.lastrowid
        user = conn.execute("INSERT INTO users(username,password_hash,created_at) VALUES(?,?,?)", ("alice", self.app.hash_password("password123"), self.app.now()))
        user_id = user.lastrowid
        first = conn.execute("INSERT OR IGNORE INTO recommendations(event_id,user_id,created_at) VALUES(?,?,?)", (event_id, user_id, self.app.now()))
        second = conn.execute("INSERT OR IGNORE INTO recommendations(event_id,user_id,created_at) VALUES(?,?,?)", (event_id, user_id, self.app.now()))
        conn.commit()
        self.assertEqual(first.rowcount, 1)
        self.assertEqual(second.rowcount, 0)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM recommendations").fetchone()[0], 1)
        conn.close()

    def test_collection_isolates_source_failures(self):
        from ledian.sources import SourceResult, StaticAdapter
        from ledian.jobs import collect_once

        class Broken:
            platform = "坏来源"
            def trending(self): raise RuntimeError("timeout")
            def search(self, query): return []

        registry = {
            "微博": StaticAdapter("微博", [SourceResult("微博", "测试热点", "https://example.test/hot", self.app.now())]),
            "坏来源": Broken(),
        }
        result = collect_once(registry)
        self.assertEqual(result["微博"]["status"], "success")
        self.assertEqual(result["坏来源"]["status"], "failure")
        conn = self.app.db()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM sources WHERE url=?", ("https://example.test/hot",)).fetchone()[0], 1)
        conn.close()


if __name__ == "__main__": unittest.main()
