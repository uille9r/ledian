"""SQLite storage for members, topic events, and per-member inboxes."""

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from . import migrations
from .sources import Entry
from .topics import DEFAULT_WATCH, RUMOR, classify, event_key, major_change, normalized, same_event


DAY = 86_400
TRACK_SECONDS = 2 * DAY
SESSION_SECONDS = 7 * DAY
AUTH_WINDOW = 15 * 60
RESET_SECONDS = 30 * 60
SEARCH_TTL = 120
PBKDF2_ROUNDS = 600_000
USER_NAME = re.compile(r"[\w.-]{2,40}")
QUALIFICATION_REASON = {
    "official": "官方一手来源确认，变化影响明确",
    "independent": "两个独立来源佐证同一变化",
    "rising": "同平台连续上榜且名次明显上升",
}



class Rejected(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def password_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)


def token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).digest()


def first(*values):
    return min((value for value in values if value is not None), default=None)


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute("PRAGMA journal_mode = WAL")
            migrations.run(db)
            db.execute("INSERT OR IGNORE INTO settings VALUES ('watch', ?)", (json.dumps(DEFAULT_WATCH),))

    def schema_version(self):
        with self.db() as db:
            return db.execute("PRAGMA user_version").fetchone()[0]

    @contextmanager
    def db(self, write=False):
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.create_function("fold", 1, normalized, deterministic=True)
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            if write:
                conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def register(self, username, password, now=None):
        now = int(time.time()) if now is None else now
        if not isinstance(username, str) or not USER_NAME.fullmatch(normalized(username.strip())):
            raise Rejected(400, "账号需为 2–40 个字母、数字、下划线、点或连字符")
        if not isinstance(password, str) or not 8 <= len(password) <= 128:
            raise Rejected(400, "密码需为 8–128 个字符")
        username = username.strip()
        member_id, salt = uuid.uuid4().hex, secrets.token_bytes(16)
        digest = password_hash(password, salt)
        try:
            with self.db(write=True) as db:
                first_member = db.execute("SELECT COUNT(*) FROM members").fetchone()[0] == 0
                db.execute(
                    "INSERT INTO members(id, username, name_key, salt, password_hash, role, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (member_id, username, normalized(username), salt, digest,
                     "admin" if first_member else "member", now),
                )
                if first_member:
                    self._audit(db, member_id, "member.bootstrap_admin", member_id, "首位成员成为管理员", now)
        except sqlite3.IntegrityError as exc:
            raise Rejected(409, "账号已存在") from exc
        return {"id": member_id, "username": username, "role": "admin" if first_member else "member"}

    def login(self, username, password, now):
        if not isinstance(username, str) or not isinstance(password, str) or len(password) > 128:
            raise Rejected(401, "账号或密码错误")
        with self.db() as db:
            member = db.execute(
                "SELECT * FROM members WHERE name_key = ?", (normalized(username.strip()),),
            ).fetchone()
        salt = member["salt"] if member else bytes(16)
        expected = member["password_hash"] if member else bytes(32)
        if not hmac.compare_digest(password_hash(password, salt), expected) or not member:
            raise Rejected(401, "账号或密码错误")
        if not member["active"]:
            raise Rejected(403, "账号已停用，请联系管理员")
        token = secrets.token_urlsafe(32)
        with self.db(write=True) as db:
            db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
            db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (token_hash(token), member["id"], now + SESSION_SECONDS))
        return {"id": member["id"], "username": member["username"], "role": member["role"]}, token

    def allow_auth(self, key, now, limit):
        with self.db(write=True) as db:
            db.execute("DELETE FROM auth_limits WHERE started_at <= ?", (now - AUTH_WINDOW,))
            row = db.execute("SELECT failures FROM auth_limits WHERE key = ?", (key,)).fetchone()
            if row and row["failures"] >= limit:
                raise Rejected(429, "尝试次数过多，请稍后重试")
            db.execute(
                """INSERT INTO auth_limits VALUES (?, ?, 1)
                   ON CONFLICT(key) DO UPDATE SET failures = failures + 1""", (key, now),
            )

    def reset_auth(self, key):
        with self.db(write=True) as db:
            db.execute("DELETE FROM auth_limits WHERE key = ?", (key,))

    def member_for(self, token, now):
        with self.db() as db:
            row = db.execute(
                """SELECT members.id, members.username, members.role FROM sessions
                   JOIN members ON members.id = member_id
                   WHERE token_hash = ? AND expires_at > ? AND members.active = 1""",
                (token_hash(token), now),
            ).fetchone()
        return dict(row) if row else None

    def logout(self, token):
        with self.db(write=True) as db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))

    # --- T03 邀请码、成员状态与管理员能力 ---------------------------------

    @staticmethod
    def _audit(db, actor_id, action, target, detail, now):
        db.execute(
            "INSERT INTO audit(actor_id, action, target, detail, created_at) VALUES (?, ?, ?, ?, ?)",
            (actor_id, action, target, detail, now),
        )

    def audit_log(self, limit=50):
        with self.db() as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,),
            )]

    def set_invite(self, code, actor_id, now):
        if not isinstance(code, str) or not 8 <= len(code) <= 128:
            raise Rejected(400, "邀请码需为 8–128 个字符")
        digest = hashlib.sha256(code.encode("utf-8")).digest()
        with self.db(write=True) as db:
            db.execute("INSERT INTO settings(key, value) VALUES ('invite', ?) "
                       "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (digest.hex(),))
            self._audit(db, actor_id, "invite.rotate", "team", "邀请码已轮换", now)
        return {"rotated_at": now}

    def invite_matches(self, code, fallback):
        """Stored hash wins, so rotating the invite code survives a restart."""
        if not isinstance(code, str):
            return False
        with self.db() as db:
            row = db.execute("SELECT value FROM settings WHERE key = 'invite'").fetchone()
        candidate = hashlib.sha256(code.encode("utf-8")).hexdigest().encode()
        if row:
            return hmac.compare_digest(candidate, row["value"].encode())
        return hmac.compare_digest(code.encode("utf-8"), fallback)

    def members(self):
        with self.db() as db:
            return [dict(row) for row in db.execute(
                "SELECT id, username, role, active, disabled_at, created_at FROM members ORDER BY created_at, username",
            )]

    def _member(self, db, member_id):
        row = db.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
        if not row:
            raise Rejected(404, "找不到成员")
        return row

    def set_member_active(self, member_id, active, actor_id, now):
        with self.db(write=True) as db:
            member = self._member(db, member_id)
            if member["id"] == actor_id and not active:
                raise Rejected(400, "不能停用自己的账号")
            if member["role"] == "admin" and not active:
                admins = db.execute(
                    "SELECT COUNT(*) FROM members WHERE role = 'admin' AND active = 1",
                ).fetchone()[0]
                if admins <= 1:
                    raise Rejected(400, "至少保留一名启用状态的管理员")
            db.execute(
                "UPDATE members SET active = ?, disabled_at = ? WHERE id = ?",
                (1 if active else 0, None if active else now, member_id),
            )
            if not active:
                db.execute("DELETE FROM sessions WHERE member_id = ?", (member_id,))
            self._audit(db, actor_id, "member.enable" if active else "member.disable",
                        member_id, member["username"], now)
        return {"id": member_id, "active": bool(active)}

    def issue_reset(self, member_id, actor_id, now):
        token = secrets.token_urlsafe(16)
        with self.db(write=True) as db:
            member = self._member(db, member_id)
            db.execute(
                "UPDATE members SET reset_hash = ?, reset_expires = ? WHERE id = ?",
                (token_hash(token), now + RESET_SECONDS, member_id),
            )
            self._audit(db, actor_id, "member.reset_token", member_id, "发放一次性重置口令", now)
        return {"username": member["username"], "token": token, "expires_at": now + RESET_SECONDS}

    def reset_password(self, username, token, password, now):
        if not isinstance(password, str) or not 8 <= len(password) <= 128:
            raise Rejected(400, "密码需为 8–128 个字符")
        if not isinstance(username, str) or not isinstance(token, str):
            raise Rejected(400, "账号或口令无效")
        with self.db(write=True) as db:
            member = db.execute(
                "SELECT * FROM members WHERE name_key = ?", (normalized(username.strip()),),
            ).fetchone()
            if not member or not member["reset_hash"] or not member["reset_expires"] \
                    or member["reset_expires"] < now:
                raise Rejected(400, "重置口令无效或已过期")
            if not hmac.compare_digest(token_hash(token), member["reset_hash"]):
                raise Rejected(400, "重置口令无效或已过期")
            salt = secrets.token_bytes(16)
            db.execute(
                "UPDATE members SET salt = ?, password_hash = ?, reset_hash = NULL, reset_expires = NULL "
                "WHERE id = ?", (salt, password_hash(password, salt), member["id"]),
            )
            db.execute("DELETE FROM sessions WHERE member_id = ?", (member["id"],))
            self._audit(db, member["id"], "member.password_reset", member["id"], "成员自助重置密码", now)
        return {"id": member["id"], "username": member["username"], "role": member["role"]}

    def promote(self, username, now):
        with self.db(write=True) as db:
            member = db.execute(
                "SELECT id FROM members WHERE name_key = ?", (normalized(username.strip()),),
            ).fetchone()
            if not member:
                raise Rejected(404, "找不到成员")
            db.execute("UPDATE members SET role = 'admin', active = 1 WHERE id = ?", (member["id"],))
            self._audit(db, member["id"], "member.promote", member["id"], username, now)
        return {"id": member["id"], "role": "admin"}

    def configure_sources(self, sources):
        with self.db(write=True) as db:
            for source in sources:
                db.execute(
                    """INSERT INTO sources (id, name, official) VALUES (?, ?, ?)
                       ON CONFLICT(id) DO UPDATE SET name = excluded.name, official = excluded.official""",
                    (source.id, source.name, source.official),
                )

    def source_status(self):
        with self.db() as db:
            return [dict(row) for row in db.execute(
                "SELECT id, name, official, attempted_at, succeeded_at, error FROM sources ORDER BY id",
            )]

    def source_failed(self, source, now, error):
        with self.db(write=True) as db:
            db.execute(
                "UPDATE sources SET attempted_at = ?, error = ? WHERE id = ?", (now, error, source.id),
            )

    @staticmethod
    def _watch(db):
        return json.loads(db.execute("SELECT value FROM settings WHERE key = 'watch'").fetchone()[0])

    def watch(self):
        with self.db() as db:
            return self._watch(db)

    def get_setting(self, key):
        with self.db() as db:
            row = db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_setting(self, key, value):
        with self.db(write=True) as db:
            if value is None:
                db.execute("DELETE FROM settings WHERE key = ?", (key,))
            else:
                db.execute("INSERT INTO settings(key, value) VALUES (?, ?) "
                           "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, str(value)))

    def set_watch(self, watch):
        if not isinstance(watch, dict) or len(watch) > 50:
            raise Rejected(400, "关注列表需为产品到别名的映射，最多 50 个产品")
        for name, aliases in watch.items():
            if not name.strip() or len(name) > 48 or not isinstance(aliases, list) or len(aliases) > 20:
                raise Rejected(400, "产品名或别名数量无效")
            if any(not isinstance(alias, str) or not alias.strip() or len(alias) > 48 for alias in aliases):
                raise Rejected(400, "别名需为 1–48 个字符")
        watch = {name.strip(): [alias.strip() for alias in aliases] for name, aliases in watch.items()}
        with self.db(write=True) as db:
            db.execute("UPDATE settings SET value = ? WHERE key = 'watch'", (json.dumps(watch),))
            for row in db.execute("SELECT id FROM events").fetchall():
                self._categorize(db, row["id"], watch)
        return watch

    @staticmethod
    def _categorize(db, event_id, watch):
        products, industry = set(), set()
        for row in db.execute("SELECT title, description FROM entries WHERE event_id = ?", (event_id,)):
            names, categories = classify(row["title"], row["description"], watch)
            products.update(names)
            industry.update(categories)
        db.execute(
            "UPDATE events SET products = ?, industry = ? WHERE id = ?",
            (json.dumps(sorted(products)), json.dumps(sorted(industry)), event_id),
        )
        return sorted(products), sorted(industry)

    @staticmethod
    def _notify(db, event_id, kind, title, impact, url, now, actor=None):
        notice = db.execute(
            """INSERT INTO notices(event_id, kind, title, impact, url, created_at) VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(event_id, kind) DO NOTHING RETURNING id""",
            (event_id, kind, title, impact, url, now),
        ).fetchone()
        if notice:
            db.execute(
                "INSERT INTO inbox(member_id, notice_id) SELECT id, ? FROM members WHERE id != ?",
                (notice["id"], actor or ""),
            )

    @staticmethod
    def _matching_event(db, entry, now):
        duplicate = db.execute(
            """SELECT e.id FROM entries x JOIN events e ON e.id = x.event_id
               WHERE x.url = ? AND (e.pushed_at IS NULL OR e.pushed_at > ?) ORDER BY e.id LIMIT 1""",
            (entry.url, now - TRACK_SECONDS),
        ).fetchone()
        if duplicate:
            return duplicate["id"]
        candidates = db.execute(
            """SELECT e.id, x.title FROM events e JOIN entries x ON e.id = x.event_id
               WHERE (e.pushed_at > ? OR (e.pushed_at IS NULL AND e.last_seen > ?))
               ORDER BY (x.title_key = ?) DESC, e.pushed_at IS NOT NULL DESC, e.last_seen DESC LIMIT 1000""",
            (now - TRACK_SECONDS, now - 3 * DAY, event_key(entry.title)),
        )
        matches = {row["id"] for row in candidates if same_event(entry.title, row["title"])}
        return matches.pop() if len(matches) == 1 else None

    @staticmethod
    def _qualify(db, event_id, source, entry, products, industry, now):
        event = db.execute("SELECT qualified_at, pushed_at FROM events WHERE id = ?", (event_id,)).fetchone()
        if event["pushed_at"] is not None and now >= event["pushed_at"] + TRACK_SECONDS:
            return
        if not (products or industry):
            return
        official_host = urlsplit(source.url).hostname
        official_link = urlsplit(entry.url).hostname
        action = major_change(entry.title, products, industry)
        if source.official and official_link == official_host and action and (
            entry.published is not None and now - TRACK_SECONDS <= entry.published <= now + 600
        ):
            db.execute(
                """UPDATE events SET qualified_at = COALESCE(qualified_at, ?), qualification = 'official'
                   WHERE id = ?""", (now, event_id),
            )
            affected = "、".join(products or industry)
            Store._notify(db, event_id, "official", entry.title, f"{affected}：{action}", entry.url, now)
            return
        if event["qualified_at"] is not None or RUMOR.search(entry.title):
            return
        reports = [row for row in db.execute(
            "SELECT * FROM entries WHERE event_id = ? AND last_seen >= ?", (event_id, now - 3 * DAY),
        ) if not RUMOR.search(row["title"])]
        independent = any(
            left["source_id"] != right["source_id"] and left["origin"] != right["origin"]
            and left["title_key"] != right["title_key"]
            for index, left in enumerate(reports) for right in reports[index + 1:]
        )
        reason = "independent" if independent else "rising" if any(row["rise"] >= 2 for row in reports) else None
        if reason:
            db.execute(
                "UPDATE events SET qualified_at = ?, qualification = ? WHERE id = ?", (now, reason, event_id),
            )

    def ingest(self, source, entries, now):
        with self.db(write=True) as db:
            state = db.execute("SELECT run, error FROM sources WHERE id = ?", (source.id,)).fetchone()
            run = state["run"] + 1
            watch = self._watch(db)
            seen = set()
            for entry in entries:
                if entry.url in seen:
                    continue
                seen.add(entry.url)
                prior = db.execute(
                    "SELECT * FROM entries WHERE source_id = ? AND url = ?", (source.id, entry.url),
                ).fetchone()
                if prior:
                    event_id = prior["event_id"]
                    rise = prior["rise"] + 1 if (
                        not state["error"] and prior["run"] == run - 1
                        and entry.rank is not None and prior["rank"] is not None
                        and prior["rank"] - entry.rank >= 3
                    ) else 0
                else:
                    event_id, rise = self._matching_event(db, entry, now), 0
                    if event_id is None:
                        event_id = db.execute(
                            "INSERT INTO events(title, first_seen, last_seen) VALUES (?, ?, ?)",
                            (entry.title, now, now),
                        ).lastrowid
                origin = urlsplit(entry.origin or entry.url).hostname or entry.url
                db.execute(
                    """INSERT INTO entries(event_id, source_id, url, title, title_key, description, origin,
                            published, first_seen, last_seen, rank, run, rise) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(source_id, url) DO UPDATE SET last_seen = excluded.last_seen,
                           rank = excluded.rank, run = excluded.run, rise = excluded.rise,
                           title = excluded.title, title_key = excluded.title_key, description = excluded.description,
                           origin = excluded.origin, published = COALESCE(excluded.published, entries.published)""",
                    (event_id, source.id, entry.url, entry.title, event_key(entry.title), entry.description,
                     origin.lower().removeprefix("www."), entry.published, now, now, entry.rank, run, rise),
                )
                db.execute("UPDATE events SET last_seen = ? WHERE id = ?", (now, event_id))
                products, industry = self._categorize(db, event_id, watch)
                self._qualify(db, event_id, source, entry, products, industry, now)
            db.execute(
                "UPDATE sources SET attempted_at = ?, succeeded_at = ?, error = NULL, run = ? WHERE id = ?",
                (now, now, run, source.id),
            )

    @staticmethod
    def _event(db, event_id):
        row = db.execute(
            "SELECT * FROM events WHERE id = COALESCE((SELECT event_id FROM event_aliases WHERE old_id = ?), ?)",
            (event_id, event_id),
        ).fetchone()
        if not row:
            raise Rejected(404, "找不到热点")
        return row

    @staticmethod
    def _card(db, event, member_id, now):
        card = dict(event)
        event_id, pushed_at = card["id"], card["pushed_at"]
        card["products"] = json.loads(card["products"])
        card["industry"] = json.loads(card["industry"])
        card["tracking_until"] = pushed_at + TRACK_SECONDS if pushed_at is not None else None
        card["tracking_status"] = (
            None if pushed_at is None else "active" if now < card["tracking_until"] else "ended"
        )
        card["sources"] = [dict(row) for row in db.execute(
            """SELECT x.source_id, s.name, s.official, x.title, x.description, x.url, x.published,
               x.first_seen, x.last_seen, x.rank FROM entries x JOIN sources s ON s.id = x.source_id
               WHERE x.event_id = ? ORDER BY x.first_seen DESC, x.id DESC""", (event_id,),
        )]
        pushes = db.execute(
            "SELECT COUNT(*) AS total, MAX(member_id = ?) AS mine FROM pushes WHERE event_id = ?",
            (member_id, event_id),
        ).fetchone()
        card["push_count"], card["pushed_by_me"] = pushes["total"], bool(pushes["mine"])
        card["qualification_reason"] = QUALIFICATION_REASON.get(card["qualification"])
        merged = []
        for row in db.execute(
            "SELECT id, source_id, created_at, snapshot FROM merges "
            "WHERE target_id = ? AND undone_at IS NULL ORDER BY id", (event_id,),
        ):
            merged.append({
                "merge_id": row["id"], "event_id": row["source_id"],
                "title": json.loads(row["snapshot"])["event"]["title"],
                "created_at": row["created_at"],
            })
        card["merged_from"] = merged
        return card

    def events(self, member_id, now, scope, category, terms, source, since, until, tracking, limit, offset):
        conditions, args = [], []
        if scope == "saved":
            conditions.append("e.pushed_at IS NOT NULL")
        if scope == "qualified":
            conditions.append("e.qualified_at IS NOT NULL")
        time_field = {"saved": "pushed_at", "qualified": "qualified_at", "recent": "last_seen"}[scope]
        if since is not None:
            conditions.append(f"e.{time_field} >= ?")
            args.append(since)
        if until is not None:
            conditions.append(f"e.{time_field} < ?")
            args.append(until)
        if category != "all":
            field = "products" if category == "product" else "industry"
            conditions.append(f"e.{field} != '[]'")
        if tracking:
            operator = ">" if tracking == "active" else "<="
            conditions.append(f"e.pushed_at {operator} ?")
            args.append(now - TRACK_SECONDS)
        if source:
            conditions.append("EXISTS (SELECT 1 FROM entries WHERE event_id = e.id AND source_id = ?)")
            args.append(source)
        for word in terms:
            conditions.append(
                """(instr(fold(e.title || ' ' || e.products || ' ' || e.industry), ?) > 0
                   OR EXISTS (SELECT 1 FROM entries WHERE event_id = e.id
                       AND instr(fold(title || ' ' || description), ?) > 0))""",
            )
            args.extend([word, word])
        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        with self.db() as db:
            total = db.execute(f"SELECT COUNT(*) FROM events e {where}", args).fetchone()[0]
            rows = db.execute(
                f"""SELECT e.* FROM events e {where}
                    ORDER BY e.{time_field} DESC, e.id DESC LIMIT ? OFFSET ?""", (*args, limit + 1, offset),
            ).fetchall()
            return {
                "items": [self._card(db, row, member_id, now) for row in rows[:limit]],
                "next_offset": offset + limit if len(rows) > limit else None,
                "total": total,
            }

    def event(self, event_id, member_id, now):
        with self.db() as db:
            return self._card(db, self._event(db, event_id), member_id, now)

    def push(self, event_id, member_id, now):
        with self.db(write=True) as db:
            event = self._event(db, event_id)
            event_id = event["id"]
            db.execute("INSERT OR IGNORE INTO pushes VALUES (?, ?, ?)", (event_id, member_id, now))
            if event["pushed_at"] is None:
                db.execute("UPDATE events SET pushed_at = ? WHERE id = ?", (now, event_id))
                db.execute(
                    "INSERT OR REPLACE INTO trackings(event_id, started_at, deadline, last_run, status, runs) "
                    "VALUES (?, ?, ?, NULL, 'active', 0)",
                    (event_id, now, now + TRACK_SECONDS),
                )
                entry = db.execute(
                    "SELECT url FROM entries WHERE event_id = ? ORDER BY first_seen, id LIMIT 1", (event_id,),
                ).fetchone()
                self._notify(db, event_id, "push", event["title"], "团队首次推荐，开始 48 小时追踪",
                             entry["url"], now, actor=member_id)
            return self._card(db, self._event(db, event_id), member_id, now)

    def merge(self, target_id, other_id, member_id, now):
        with self.db(write=True) as db:
            target = self._event(db, target_id)
            other = self._event(db, other_id)
            target_id, other_id = target["id"], other["id"]
            if target_id == other_id:
                return self._card(db, target, member_id, now)
            snapshot = {
                "event": dict(other),
                "entry_ids": [row["id"] for row in db.execute(
                    "SELECT id FROM entries WHERE event_id = ?", (other_id,))],
                "pushes": [dict(row) for row in db.execute(
                    "SELECT member_id, created_at FROM pushes WHERE event_id = ?", (other_id,))],
                "aliases": [row["old_id"] for row in db.execute(
                    "SELECT old_id FROM event_aliases WHERE event_id = ?", (other_id,))],
                "merged_by": member_id,
            }
            db.execute(
                "INSERT INTO merges(target_id, source_id, member_id, created_at, snapshot) VALUES (?, ?, ?, ?, ?)",
                (target_id, other_id, member_id, now, json.dumps(snapshot, ensure_ascii=False)),
            )
            db.execute("UPDATE entries SET event_id = ? WHERE event_id = ?", (target_id, other_id))
            db.execute(
                """INSERT INTO pushes SELECT ?, member_id, created_at FROM pushes WHERE event_id = ?
                   ON CONFLICT(event_id, member_id) DO UPDATE SET created_at = MIN(created_at, excluded.created_at)""",
                (target_id, other_id),
            )
            db.execute("DELETE FROM pushes WHERE event_id = ?", (other_id,))
            for notice in db.execute("SELECT id, kind FROM notices WHERE event_id = ?", (other_id,)).fetchall():
                twin = db.execute(
                    "SELECT id FROM notices WHERE event_id = ? AND kind = ?", (target_id, notice["kind"]),
                ).fetchone()
                if not twin:
                    db.execute("UPDATE notices SET event_id = ? WHERE id = ?", (target_id, notice["id"]))
                    continue
                db.execute(
                    """INSERT INTO inbox SELECT member_id, ?, read_at FROM inbox WHERE notice_id = ?
                       ON CONFLICT(member_id, notice_id) DO UPDATE SET
                       read_at = COALESCE(inbox.read_at, excluded.read_at)""", (twin["id"], notice["id"]),
                )
                db.execute("DELETE FROM inbox WHERE notice_id = ?", (notice["id"],))
                db.execute("DELETE FROM notices WHERE id = ?", (notice["id"],))
            db.execute("UPDATE event_aliases SET event_id = ? WHERE event_id = ?", (target_id, other_id))
            db.execute("INSERT INTO event_aliases VALUES (?, ?)", (other_id, target_id))
            first_qualified = first(target["qualified_at"], other["qualified_at"])
            reason = "official" if "official" in (target["qualification"], other["qualification"]) else (
                target["qualification"] if target["qualified_at"] == first_qualified else other["qualification"]
            )
            db.execute(
                """UPDATE events SET first_seen = ?, last_seen = ?, pushed_at = ?, qualified_at = ?, qualification = ?
                   WHERE id = ?""",
                (min(target["first_seen"], other["first_seen"]), max(target["last_seen"], other["last_seen"]),
                 first(target["pushed_at"], other["pushed_at"]), first_qualified, reason, target_id),
            )
            # 被并方若在 48 小时追踪中，追踪要跟着并过去，否则合并会把追踪丢掉
            other_tracking = db.execute(
                "SELECT started_at, deadline, last_run, status, runs FROM trackings WHERE event_id = ?",
                (other_id,),
            ).fetchone()
            if other_tracking:
                if db.execute("SELECT 1 FROM trackings WHERE event_id = ?", (target_id,)).fetchone():
                    db.execute(
                        """UPDATE trackings SET deadline = MAX(deadline, ?),
                               status = CASE WHEN ? = 'active' THEN 'active' ELSE status END
                           WHERE event_id = ?""",
                        (other_tracking["deadline"], other_tracking["status"], target_id),
                    )
                else:
                    db.execute(
                        """INSERT INTO trackings(event_id, started_at, deadline, last_run, status, runs)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (target_id, other_tracking["started_at"], other_tracking["deadline"],
                         other_tracking["last_run"], other_tracking["status"], other_tracking["runs"]),
                    )
            db.execute("DELETE FROM trackings WHERE event_id = ?", (other_id,))
            db.execute("DELETE FROM events WHERE id = ?", (other_id,))
            self._categorize(db, target_id, self._watch(db))
            return self._card(db, self._event(db, target_id), member_id, now)

    def unmerge(self, target_id, merge_id, member_id, now):
        """T05 撤销关联：被并入的条目重新独立成卡，原文一条不丢。"""
        with self.db(write=True) as db:
            target = self._event(db, target_id)
            row = db.execute(
                "SELECT * FROM merges WHERE id = ? AND target_id = ? AND undone_at IS NULL",
                (merge_id, target["id"]),
            ).fetchone()
            if not row:
                raise Rejected(404, "找不到可撤销的关联")
            snapshot = json.loads(row["snapshot"])
            event, source_id = snapshot["event"], row["source_id"]
            if db.execute("SELECT 1 FROM events WHERE id = ?", (source_id,)).fetchone():
                raise Rejected(409, "原条目已存在，无法撤销")
            db.execute(
                """INSERT INTO events(id, title, first_seen, last_seen, products, industry,
                       qualified_at, qualification, pushed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (source_id, event["title"], event["first_seen"], event["last_seen"],
                 event["products"], event["industry"], event["qualified_at"],
                 event["qualification"], event["pushed_at"]),
            )
            moved = 0
            for entry_id in snapshot["entry_ids"]:
                moved += db.execute(
                    "UPDATE entries SET event_id = ? WHERE id = ? AND event_id = ?",
                    (source_id, entry_id, target["id"]),
                ).rowcount
            for push in snapshot["pushes"]:
                db.execute(
                    "INSERT OR IGNORE INTO pushes(event_id, member_id, created_at) VALUES (?, ?, ?)",
                    (source_id, push["member_id"], push["created_at"]),
                )
            for old_id in snapshot["aliases"]:
                db.execute("UPDATE event_aliases SET event_id = ? WHERE old_id = ?", (source_id, old_id))
            db.execute("DELETE FROM event_aliases WHERE old_id = ?", (source_id,))
            db.execute("UPDATE merges SET undone_at = ? WHERE id = ?", (now, merge_id))
            if event["pushed_at"] is not None:
                db.execute(
                    "INSERT OR REPLACE INTO trackings(event_id, started_at, deadline, last_run, status, runs) "
                    "VALUES (?, ?, ?, NULL, ?, 0)",
                    (source_id, event["pushed_at"], event["pushed_at"] + TRACK_SECONDS,
                     "active" if now < event["pushed_at"] + TRACK_SECONDS else "ended"),
                )
            self._categorize(db, target["id"], self._watch(db))
            self._categorize(db, source_id, self._watch(db))
            self._audit(db, member_id, "event.unmerge", str(target["id"]),
                        f"撤销关联 #{merge_id}，拆分出事件 {source_id}，搬回 {moved} 条原文", now)
            empty = not any(db.execute(f"SELECT 1 FROM {table} WHERE event_id = ?", (target["id"],)).fetchone()
                            for table in ("entries", "pushes", "notices"))
            if empty:
                db.execute("DELETE FROM events WHERE id = ?", (target["id"],))
            return {"event_id": source_id, "target_id": target["id"], "moved": moved}

    def inbox(self, member_id, after=0, unread=False):
        with self.db() as db:
            rows = db.execute(
                """SELECT n.*, i.read_at FROM inbox i JOIN notices n ON n.id = i.notice_id
                   WHERE i.member_id = ? AND n.id > ? AND (? = 0 OR i.read_at IS NULL)
                   ORDER BY n.id ASC LIMIT 100""", (member_id, after, unread),
            ).fetchall()
            unread_count = db.execute(
                "SELECT COUNT(*) FROM inbox WHERE member_id = ? AND read_at IS NULL", (member_id,),
            ).fetchone()[0]
        return {"items": [dict(row) for row in rows], "unread_count": unread_count}

    def mark_read(self, member_id, notice_id, now):
        with self.db(write=True) as db:
            count = db.execute(
                "UPDATE inbox SET read_at = COALESCE(read_at, ?) WHERE member_id = ? AND notice_id = ?",
                (now, member_id, notice_id),
            ).rowcount
            if not count:
                raise Rejected(404, "找不到通知")

    # --- T07 「帮我找」临时查询与分享 -------------------------------------

    def create_search(self, member_id, query, source_ids, now):
        search_id = uuid.uuid4().hex
        with self.db(write=True) as db:
            db.execute(
                "INSERT INTO searches(id, member_id, query, created_at, status) VALUES (?, ?, ?, ?, 'running')",
                (search_id, member_id, query, now),
            )
            for source_id in source_ids:
                db.execute(
                    "INSERT OR IGNORE INTO search_sources(search_id, source_id, status) VALUES (?, ?, 'pending')",
                    (search_id, source_id),
                )
        return search_id

    def search_source_done(self, search_id, source_id, status, error, items, now):
        """Store one platform's outcome and attach clearly matching items to cards."""
        with self.db(write=True) as db:
            db.execute(
                "UPDATE search_sources SET status = ?, error = ?, count = ?, fetched_at = ? "
                "WHERE search_id = ? AND source_id = ?",
                (status, error[:220], len(items), now, search_id, source_id),
            )
            for item in items:
                entry = Entry(item["title"], item["url"], item.get("description", ""),
                              item.get("published"), item.get("rank"), item.get("origin"))
                event_id = self._matching_event(db, entry, now)
                if event_id is not None:
                    self._attach(db, event_id, source_id, entry, now)
                db.execute(
                    """INSERT INTO search_items(search_id, source_id, title, url, description, rank,
                           published, origin, event_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(search_id, url) DO UPDATE SET event_id = COALESCE(excluded.event_id, event_id)""",
                    (search_id, source_id, entry.title, entry.url, entry.description, entry.rank,
                     entry.published, urlsplit(entry.origin or entry.url).hostname or "", event_id),
                )
            pending = db.execute(
                "SELECT COUNT(*) FROM search_sources WHERE search_id = ? AND status = 'pending'", (search_id,),
            ).fetchone()[0]
            if not pending:
                db.execute("UPDATE searches SET finished_at = ?, status = ? WHERE id = ?",
                           (now, "done", search_id))

    def _attach(self, db, event_id, source_id, entry, now):
        """Add one found report to an existing card without touching 采集状态."""
        origin = urlsplit(entry.origin or entry.url).hostname or entry.url
        db.execute(
            """INSERT INTO entries(event_id, source_id, url, title, title_key, description, origin,
                   published, first_seen, last_seen, rank, run, rise)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, -1, 0)
               ON CONFLICT(source_id, url) DO UPDATE SET last_seen = excluded.last_seen""",
            (event_id, source_id, entry.url, entry.title, event_key(entry.title), entry.description,
             origin.lower().removeprefix("www."), entry.published, now, now, entry.rank),
        )
        db.execute("UPDATE events SET last_seen = ? WHERE id = ?", (now, event_id))
        self._categorize(db, event_id, self._watch(db))
        return event_id

    def tracking_hits(self, event_id, source_id, items, now):
        """T09: only reports of the same event join the card; others stay separate."""
        with self.db() as db:
            title = db.execute("SELECT title FROM events WHERE id = ?", (event_id,)).fetchone()
        if not title:
            return 0
        attached = 0
        with self.db(write=True) as db:
            for item in items:
                if not same_event(item["title"], title["title"]):
                    continue
                self._attach(db, event_id, source_id, Entry(
                    item["title"], item["url"], item.get("description", ""),
                    item.get("published"), item.get("rank"), item.get("origin"),
                ), now)
                attached += 1
        return attached

    def recent_searches(self, member_id, since):
        with self.db() as db:
            return db.execute(
                "SELECT COUNT(*) FROM searches WHERE member_id = ? AND created_at >= ?",
                (member_id, since),
            ).fetchone()[0]

    def expire_searches(self, now):
        with self.db(write=True) as db:
            db.execute(
                "UPDATE searches SET status = 'timeout', finished_at = ? "
                "WHERE status = 'running' AND created_at < ?", (now, now - SEARCH_TTL),
            )

    def search(self, search_id, now):
        with self.db() as db:
            row = db.execute(
                "SELECT s.*, m.username FROM searches s JOIN members m ON m.id = s.member_id WHERE s.id = ?",
                (search_id,),
            ).fetchone()
            if not row:
                raise Rejected(404, "找不到这次查询")
            sources = [dict(source) for source in db.execute(
                """SELECT ss.source_id, COALESCE(s.name, ss.source_id) AS name, ss.status, ss.error,
                       ss.count, ss.fetched_at FROM search_sources ss
                   LEFT JOIN sources s ON s.id = ss.source_id
                   WHERE ss.search_id = ? ORDER BY ss.rowid""", (search_id,),
            )]
            items = [dict(item) for item in db.execute(
                """SELECT i.title, i.url, i.description, i.rank, i.published, i.event_id,
                       i.source_id, COALESCE(s.name, i.source_id) AS source_name
                   FROM search_items i LEFT JOIN sources s ON s.id = i.source_id
                   WHERE i.search_id = ? ORDER BY i.id""", (search_id,),
            )]
            status = row["status"]
            if status == "running" and row["created_at"] < now - SEARCH_TTL:
                status = "timeout"
        return {
            "id": row["id"], "query": row["query"], "status": status, "member": row["username"],
            "member_id": row["member_id"],
            "created_at": row["created_at"], "finished_at": row["finished_at"],
            "sources": sources, "items": items,
        }

    def create_share(self, member_id, now, search_id=None, event_id=None):
        token = secrets.token_urlsafe(12)
        with self.db(write=True) as db:
            if search_id is not None:
                row = db.execute("SELECT member_id FROM searches WHERE id = ?", (search_id,)).fetchone()
                if not row:
                    raise Rejected(404, "找不到这次查询")
                if row["member_id"] != member_id:
                    raise Rejected(403, "只能分享自己发起的查询")
            if event_id is not None:
                self._event(db, event_id)
            db.execute(
                "INSERT INTO shares(token, member_id, search_id, event_id, created_at) VALUES (?, ?, ?, ?, ?)",
                (token, member_id, search_id, event_id, now),
            )
        return {"token": token, "path": f"/s/{token}"}

    def share(self, token, now):
        with self.db() as db:
            row = db.execute(
                """SELECT s.*, m.username FROM shares s JOIN members m ON m.id = s.member_id
                   WHERE s.token = ?""", (token,),
            ).fetchone()
        if not row:
            raise Rejected(404, "分享链接不存在或已失效")
        if row["search_id"]:
            return {"kind": "search", "shared_by": row["username"],
                    "search": self.search(row["search_id"], now)}
        with self.db() as db:
            event = self._card(db, self._event(db, row["event_id"]), row["member_id"], now)
        return {"kind": "event", "shared_by": row["username"], "event": event}

    # --- T09 48 小时主动追踪 ---------------------------------------------

    def start_tracking(self, event_id, now):
        with self.db(write=True) as db:
            db.execute(
                "INSERT OR REPLACE INTO trackings(event_id, started_at, deadline, last_run, status, runs) "
                "VALUES (?, ?, ?, NULL, 'active', 0)", (event_id, now, now + TRACK_SECONDS),
            )

    def resume_trackings(self, now):
        with self.db(write=True) as db:
            ended = db.execute(
                "UPDATE trackings SET status = 'ended' WHERE status = 'active' AND deadline <= ?", (now,),
            ).rowcount
            active = db.execute("SELECT COUNT(*) FROM trackings WHERE status = 'active'").fetchone()[0]
        return {"ended": ended, "active": active}

    def due_trackings(self, now, interval=900):
        with self.db() as db:
            return [dict(row) for row in db.execute(
                """SELECT t.event_id, t.deadline, e.title FROM trackings t JOIN events e ON e.id = t.event_id
                   WHERE t.status = 'active' AND t.deadline > ?
                     AND (t.last_run IS NULL OR t.last_run <= ?)
                   ORDER BY t.deadline LIMIT 20""", (now, now - interval),
            )]

    def mark_tracking_run(self, event_id, now, status="active"):
        with self.db(write=True) as db:
            return db.execute(
                "UPDATE trackings SET last_run = ?, runs = runs + 1, status = ? WHERE event_id = ?",
                (now, status, event_id),
            ).rowcount

    def tracking_state(self):
        with self.db() as db:
            return [dict(row) for row in db.execute(
                "SELECT event_id, started_at, deadline, last_run, status, runs FROM trackings ORDER BY deadline",
            )]
