"""Ledian v1 local HTTP application.

The first slice uses only Python's standard library so it can run on the team's
Windows service computer without a package installation step.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import secrets
import sqlite3
import time
import uuid
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .sources import default_registry

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("LEDIAN_DATA_DIR", ROOT / "data"))
DB_PATH = Path(os.environ.get("LEDIAN_DB", DATA_DIR / "ledian.sqlite3"))
HOST = os.environ.get("LEDIAN_HOST", "0.0.0.0")
PORT = int(os.environ.get("LEDIAN_PORT", "8080"))
SESSION_TTL = 7 * 24 * 60 * 60


def now() -> int:
    return int(time.time())


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 180_000)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    salt_hex, digest_hex = encoded.split("$", 1)
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 180_000)
    return hmac.compare_digest(candidate.hex(), digest_hex)


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'member',
  active INTEGER NOT NULL DEFAULT 1,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sources (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  platform TEXT NOT NULL,
  title TEXT NOT NULL,
  url TEXT NOT NULL,
  captured_at INTEGER NOT NULL,
  rank INTEGER,
  summary TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'success',
  UNIQUE(platform, url)
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL DEFAULT 'AI行业',
  product TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'candidate',
  confidence TEXT NOT NULL DEFAULT 'low',
  tracking_until INTEGER,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS event_sources (
  event_id INTEGER NOT NULL,
  source_id INTEGER NOT NULL,
  PRIMARY KEY(event_id, source_id)
);
CREATE TABLE IF NOT EXISTS recommendations (
  event_id INTEGER NOT NULL,
  user_id INTEGER NOT NULL,
  created_at INTEGER NOT NULL,
  PRIMARY KEY(event_id, user_id)
);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id INTEGER NOT NULL,
  user_id INTEGER NOT NULL,
  kind TEXT NOT NULL,
  body TEXT NOT NULL,
  read_at INTEGER,
  created_at INTEGER NOT NULL,
  UNIQUE(event_id, user_id, kind)
);
CREATE TABLE IF NOT EXISTS searches (
  id TEXT PRIMARY KEY, user_id INTEGER NOT NULL, query TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'running', created_at INTEGER NOT NULL, completed_at INTEGER
);
CREATE TABLE IF NOT EXISTS search_results (
  search_id TEXT NOT NULL, source_id INTEGER NOT NULL, PRIMARY KEY(search_id, source_id)
);
CREATE TABLE IF NOT EXISTS shares (
  token TEXT PRIMARY KEY, search_id TEXT NOT NULL, user_id INTEGER NOT NULL, created_at INTEGER NOT NULL
);
"""


def db() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    conn = db()
    conn.executescript(SCHEMA)
    invite = conn.execute("SELECT value FROM settings WHERE key='invite_code'").fetchone()
    if not invite:
        conn.execute("INSERT INTO settings(key,value) VALUES('invite_code',?)", (os.environ.get("LEDIAN_INVITE", "ledian-dev"),))
    if not conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
        admin_password = os.environ.get("LEDIAN_ADMIN_PASSWORD", "change-me")
        conn.execute("INSERT INTO users(username,password_hash,role,created_at) VALUES(?,?,?,?)", ("admin", hash_password(admin_password), "admin", now()))
    conn.commit()
    conn.close()


def seed_demo() -> None:
    conn = db()
    if conn.execute("SELECT 1 FROM events LIMIT 1").fetchone():
        conn.close()
        return
    source = conn.execute("INSERT INTO sources(platform,title,url,captured_at,rank,summary) VALUES(?,?,?,?,?,?)", ("演示来源", "即梦视频保持角色一致性引发讨论", "https://example.com/ledian/demo", now(), 3, "演示数据，请替换为真实来源"))
    event = conn.execute("INSERT INTO events(title,summary,category,product,state,confidence,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)", ("即梦视频保持角色一致性引发讨论", "多个创作者分享了保持角色一致性的工作流。", "关注产品", "即梦", "candidate", "medium", now(), now()))
    conn.execute("INSERT INTO event_sources(event_id,source_id) VALUES(?,?)", (event.lastrowid, source.lastrowid))
    conn.commit()
    conn.close()


def json_bytes(data: object) -> bytes:
    return json.dumps(data, ensure_ascii=False).encode("utf-8")


class App(BaseHTTPRequestHandler):
    server_version = "Ledian/0.1"

    def log_message(self, *_args: object) -> None:
        return

    def send_json(self, data: object, status: int = 200, headers: dict[str, str] | None = None) -> None:
        body = json_bytes(data)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(length) or b"{}")

    def current_user(self) -> sqlite3.Row | None:
        token = self.headers.get("X-Session")
        if not token:
            cookie = self.headers.get("Cookie", "")
            token = next((part.split("=", 1)[1] for part in cookie.split("; ") if part.startswith("ledian_session=")), None)
        if not token:
            return None
        conn = db()
        row = conn.execute("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires_at>? AND u.active=1", (token, now())).fetchone()
        conn.close()
        return row

    def require_user(self) -> sqlite3.Row | None:
        user = self.current_user()
        if not user:
            self.send_json({"error": "需要登录"}, HTTPStatus.UNAUTHORIZED)
        return user

    def do_GET(self) -> None:
        path = urlparse(self.path)
        if path.path == "/health":
            self.send_json({"ok": True, "service": "ledian"})
            return
        if path.path == "/":
            self.send_html(INDEX_HTML)
            return
        if path.path == "/api/me":
            user = self.current_user()
            self.send_json({"user": dict(user) if user else None})
            return
        if path.path == "/api/events":
            self.list_events(parse_qs(path.query))
            return
        if path.path == "/api/notifications":
            user = self.require_user()
            if user: self.list_notifications(user["id"])
            return
        if path.path.startswith("/api/find/"):
            self.get_search(path.path.rsplit("/", 1)[-1]); return
        if path.path.startswith("/api/shares/"):
            self.get_share(path.path.rsplit("/", 1)[-1]); return
        self.send_json({"error": "未找到"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        handlers = {
            "/api/register": self.register,
            "/api/login": self.login,
            "/api/logout": self.logout,
            "/api/events": self.create_event,
            "/api/recommend": self.recommend,
            "/api/notifications/read": self.read_notifications,
            "/api/sources": self.create_source,
            "/api/find": self.find,
            "/api/shares": self.create_share,
        }
        handler = handlers.get(path)
        if handler:
            handler()
        else:
            self.send_json({"error": "未找到"}, HTTPStatus.NOT_FOUND)

    def send_html(self, content: str) -> None:
        body = content.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def register(self) -> None:
        data = self.read_json()
        username, password, invite = data.get("username", "").strip(), data.get("password", ""), data.get("invite", "")
        if len(username) < 2 or len(password) < 8:
            self.send_json({"error": "用户名至少 2 个字符，密码至少 8 个字符"}, 400); return
        conn = db()
        expected = conn.execute("SELECT value FROM settings WHERE key='invite_code'").fetchone()["value"]
        if not hmac.compare_digest(invite, expected):
            conn.close(); self.send_json({"error": "邀请码无效"}, 403); return
        try:
            conn.execute("INSERT INTO users(username,password_hash,created_at) VALUES(?,?,?)", (username, hash_password(password), now()))
            conn.commit()
        except sqlite3.IntegrityError:
            conn.close(); self.send_json({"error": "用户名已存在"}, 409); return
        conn.close(); self.login_with_credentials(username, password)

    def login(self) -> None:
        data = self.read_json()
        self.login_with_credentials(data.get("username", ""), data.get("password", ""))

    def login_with_credentials(self, username: str, password: str) -> None:
        conn = db()
        user = conn.execute("SELECT * FROM users WHERE username=? AND active=1", (username,)).fetchone()
        if not user or not verify_password(password, user["password_hash"]):
            conn.close(); self.send_json({"error": "用户名或密码错误"}, 401); return
        token = secrets.token_urlsafe(32)
        conn.execute("INSERT INTO sessions(token,user_id,expires_at) VALUES(?,?,?)", (token, user["id"], now() + SESSION_TTL))
        conn.commit(); conn.close()
        self.send_json({"user": {"id": user["id"], "username": user["username"], "role": user["role"]}}, headers={"Set-Cookie": f"ledian_session={token}; HttpOnly; SameSite=Lax; Max-Age={SESSION_TTL}"})

    def logout(self) -> None:
        token = self.headers.get("X-Session")
        if token:
            conn = db(); conn.execute("DELETE FROM sessions WHERE token=?", (token,)); conn.commit(); conn.close()
        self.send_json({"ok": True}, headers={"Set-Cookie": "ledian_session=; Max-Age=0; HttpOnly"})

    def list_events(self, query: dict[str, list[str]]) -> None:
        conn = db()
        where, args = ["1=1"], []
        q = query.get("q", [""])[0].strip()
        category = query.get("category", [""])[0].strip()
        state = query.get("state", [""])[0].strip()
        if q: where.append("(e.title LIKE ? OR e.summary LIKE ? OR e.product LIKE ?)"); args += [f"%{q}%"] * 3
        if category: where.append("e.category=?"); args.append(category)
        if state: where.append("e.state=?"); args.append(state)
        rows = conn.execute(f"SELECT e.*, COUNT(DISTINCT r.user_id) AS recommend_count FROM events e LEFT JOIN recommendations r ON r.event_id=e.id WHERE {' AND '.join(where)} GROUP BY e.id ORDER BY e.updated_at DESC", args).fetchall()
        payload = []
        for row in rows:
            sources = conn.execute("SELECT s.* FROM sources s JOIN event_sources es ON es.source_id=s.id WHERE es.event_id=? ORDER BY s.captured_at DESC", (row["id"],)).fetchall()
            payload.append({**dict(row), "sources": [dict(source) for source in sources]})
        conn.close(); self.send_json({"events": payload})

    def create_event(self) -> None:
        user = self.require_user()
        if not user: return
        data = self.read_json(); title = data.get("title", "").strip()
        if not title: self.send_json({"error": "标题不能为空"}, 400); return
        conn = db(); stamp = now()
        cur = conn.execute("INSERT INTO events(title,summary,category,product,state,confidence,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)", (title, data.get("summary", ""), data.get("category", "AI行业"), data.get("product", ""), data.get("state", "candidate"), data.get("confidence", "low"), stamp, stamp))
        conn.commit(); event_id = cur.lastrowid; conn.close(); self.send_json({"id": event_id}, 201)

    def create_source(self) -> None:
        user = self.require_user()
        if not user: return
        data = self.read_json()
        conn = db()
        cur = conn.execute("INSERT OR IGNORE INTO sources(platform,title,url,captured_at,rank,summary,status) VALUES(?,?,?,?,?,?,?)", (data.get("platform", ""), data.get("title", ""), data.get("url", ""), data.get("captured_at", now()), data.get("rank"), data.get("summary", ""), data.get("status", "success")))
        conn.commit(); conn.close(); self.send_json({"id": cur.lastrowid}, 201)

    def find(self) -> None:
        user = self.require_user()
        if not user: return
        query = self.read_json().get("query", "").strip()
        if not query:
            self.send_json({"error": "查询内容不能为空"}, 400); return
        search_id = uuid.uuid4().hex
        conn = db(); conn.execute("INSERT INTO searches(id,user_id,query,created_at) VALUES(?,?,?,?)", (search_id, user["id"], query, now())); conn.commit(); conn.close()
        results, failures = [], []
        registry = default_registry()
        with ThreadPoolExecutor(max_workers=len(registry)) as pool:
            futures = {pool.submit(adapter.search, query): platform for platform, adapter in registry.items()}
            for future in as_completed(futures):
                platform = futures[future]
                try: results.extend(future.result())
                except Exception as exc: failures.append({"platform": platform, "error": str(exc)})
        conn = db()
        for result in results:
            source = conn.execute("SELECT id FROM sources WHERE platform=? AND url=?", (result.platform, result.url)).fetchone()
            source_id = source["id"] if source else conn.execute("INSERT INTO sources(platform,title,url,captured_at,rank,summary,status) VALUES(?,?,?,?,?,?,?)", (result.platform, result.title, result.url, result.captured_at, result.rank, result.summary, result.status)).lastrowid
            conn.execute("INSERT OR IGNORE INTO search_results(search_id,source_id) VALUES(?,?)", (search_id, source_id))
        status = "partial" if failures else "complete"
        conn.execute("UPDATE searches SET status=?,completed_at=? WHERE id=?", (status, now(), search_id)); conn.commit(); conn.close()
        self.send_json({"id": search_id, "status": status, "results": [result.__dict__ for result in results], "failures": failures}, 201)

    def get_search(self, search_id: str) -> None:
        user = self.require_user()
        if not user: return
        conn = db(); search = conn.execute("SELECT * FROM searches WHERE id=? AND user_id=?", (search_id, user["id"])).fetchone()
        if not search:
            conn.close(); self.send_json({"error": "查询不存在"}, 404); return
        rows = conn.execute("SELECT s.* FROM sources s JOIN search_results r ON r.source_id=s.id WHERE r.search_id=? ORDER BY s.captured_at DESC", (search_id,)).fetchall(); conn.close()
        self.send_json({"search": dict(search), "results": [dict(row) for row in rows]})

    def create_share(self) -> None:
        user = self.require_user()
        if not user: return
        search_id = self.read_json().get("search_id", "")
        conn = db()
        if not conn.execute("SELECT 1 FROM searches WHERE id=? AND user_id=?", (search_id, user["id"])).fetchone():
            conn.close(); self.send_json({"error": "查询不存在"}, 404); return
        token = secrets.token_urlsafe(18); conn.execute("INSERT INTO shares(token,search_id,user_id,created_at) VALUES(?,?,?,?)", (token, search_id, user["id"], now())); conn.commit(); conn.close()
        self.send_json({"token": token, "url": f"/api/shares/{token}"}, 201)

    def get_share(self, token: str) -> None:
        user = self.require_user()
        if not user: return
        conn = db(); rows = conn.execute("SELECT s.* FROM sources s JOIN search_results r ON r.source_id=s.id JOIN shares h ON h.search_id=r.search_id WHERE h.token=?", (token,)).fetchall(); conn.close()
        if not rows: self.send_json({"error": "分享不存在"}, 404); return
        self.send_json({"token": token, "results": [dict(row) for row in rows]})

    def recommend(self) -> None:
        user = self.require_user()
        if not user: return
        event_id = int(self.read_json().get("event_id", 0)); conn = db()
        event = conn.execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
        if not event: conn.close(); self.send_json({"error": "事件不存在"}, 404); return
        cur = conn.execute("INSERT OR IGNORE INTO recommendations(event_id,user_id,created_at) VALUES(?,?,?)", (event_id, user["id"], now()))
        if cur.rowcount:
            conn.execute("UPDATE events SET state='in_library', tracking_until=?, updated_at=? WHERE id=? AND state='candidate'", (now() + 48 * 60 * 60, now(), event_id))
            members = conn.execute("SELECT id FROM users WHERE id != ? AND active=1", (user["id"],)).fetchall()
            for member in members:
                conn.execute("INSERT OR IGNORE INTO notifications(event_id,user_id,kind,body,created_at) VALUES(?,?,?,?,?)", (event_id, member["id"], "recommendation", f"{user['username']} 推荐了「{event['title']}」", now()))
        count = conn.execute("SELECT COUNT(*) FROM recommendations WHERE event_id=?", (event_id,)).fetchone()[0]
        conn.commit(); conn.close(); self.send_json({"event_id": event_id, "added": bool(cur.rowcount), "recommend_count": count})

    def list_notifications(self, user_id: int) -> None:
        conn = db(); rows = conn.execute("SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC", (user_id,)).fetchall(); conn.close(); self.send_json({"notifications": [dict(row) for row in rows]})

    def read_notifications(self) -> None:
        user = self.require_user()
        if not user: return
        conn = db(); conn.execute("UPDATE notifications SET read_at=? WHERE user_id=? AND read_at IS NULL", (now(), user["id"])); conn.commit(); conn.close(); self.send_json({"ok": True})


INDEX_HTML = """<!doctype html>
<html lang=\"zh-CN\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>ledian 热点选题库</title>
<style>body{font-family:system-ui,sans-serif;max-width:1100px;margin:0 auto;padding:24px;background:#f6f7f9;color:#182230}header{display:flex;justify-content:space-between;align-items:center}h1{margin:0 0 4px}.muted{color:#6b7280}.toolbar{display:flex;gap:8px;margin:22px 0;flex-wrap:wrap}input,select,button{font:inherit;padding:9px 11px;border:1px solid #d6dbe3;border-radius:8px;background:#fff}button{cursor:pointer;background:#111827;color:#fff}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px}.card{background:#fff;border:1px solid #e4e7ec;border-radius:12px;padding:16px;box-shadow:0 2px 10px #1822300d}.tag{display:inline-block;font-size:12px;padding:3px 7px;border-radius:99px;background:#eef2ff;color:#3730a3}.source{font-size:13px;margin-top:10px}.source a{color:#2563eb}.notice{padding:12px;border-radius:8px;background:#fff7ed;color:#9a3412;margin:14px 0}.auth{display:flex;gap:8px;align-items:center}</style></head>
<body><header><div><h1>ledian</h1><div class=\"muted\">团队 AI 热点选题库 · 首版</div></div><div class=\"auth\"><span id=user class=\"muted\">未登录</span><button onclick=\"login()\">登录</button><button onclick=\"register()\">注册</button></div></header>
<div class=\"toolbar\"><input id=q placeholder=\"搜索产品、功能、事件\"><select id=category><option value=\"\">全部分类</option><option>关注产品</option><option>AI行业</option></select><select id=state><option value=\"\">全部状态</option><option value=\"candidate\">候选池</option><option value=\"in_library\">已入库</option></select><button onclick=\"load()\">查询</button><button onclick=\"createEvent()\">新增选题</button></div><div id=notice></div><main id=events class=\"grid\"></main>
<script>
const esc=s=>String(s??'').replace(/[&<>\"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',"'":'&#39;'}[c]));
async function api(url,opt={}){let r=await fetch(url,{headers:{'Content-Type':'application/json',...(opt.headers||{})},...opt});let d=await r.json();if(!r.ok)throw Error(d.error||'请求失败');return d}
async function load(){let p=new URLSearchParams({q:q.value,category:category.value,state:state.value});let d=await api('/api/events?'+p);events.innerHTML=d.events.map(e=>`<article class=card><span class=tag>${esc(e.category)}</span> <span class=tag>${esc(e.state)}</span><h3>${esc(e.title)}</h3><p>${esc(e.summary)}</p><div class=muted>推荐 ${e.recommend_count} 人 · ${e.confidence} 置信度</div><button onclick=\"recommend(${e.id})\">推</button>${e.sources.map(s=>`<div class=source>${esc(s.platform)} · <a href=\"${esc(s.url)}\" target=_blank rel=noopener>${esc(s.title)}</a></div>`).join('')}</article>`).join('')||'<div class=notice>暂无匹配事件</div>'}
async function me(){let d=await api('/api/me');user.textContent=d.user?d.user.username:'未登录'}
async function login(){let username=prompt('用户名'),password=prompt('密码');if(!username)return;try{await api('/api/login',{method:'POST',body:JSON.stringify({username,password})});await me();load()}catch(e){alert(e.message)}}
async function register(){let username=prompt('用户名'),password=prompt('密码（至少 8 位）'),invite=prompt('邀请码');if(!username)return;try{await api('/api/register',{method:'POST',body:JSON.stringify({username,password,invite})});await me();load()}catch(e){alert(e.message)}}
async function recommend(id){try{let d=await api('/api/recommend',{method:'POST',body:JSON.stringify({event_id:id})});notice.textContent=d.added?'已推荐并通知其他成员':'你已经推荐过此事件';load()}catch(e){alert(e.message)}}
async function createEvent(){let title=prompt('事件标题');if(!title)return;try{await api('/api/events',{method:'POST',body:JSON.stringify({title,category:'AI行业',confidence:'low'})});load()}catch(e){alert(e.message)}}
me();load();
</script></body></html>"""


def main() -> None:
    init_db()
    if os.environ.get("LEDIAN_SEED", "1") == "1": seed_demo()
    if os.environ.get("LEDIAN_WORKER", "0") == "1":
        from .jobs import run_forever
        threading.Thread(target=run_forever, name="ledian-collector", daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), App)
    print(f"ledian running at http://127.0.0.1:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
