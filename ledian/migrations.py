"""Versioned, repeatable SQLite migrations.

Every step runs inside a single transaction, so a failure leaves the database on
the previous version instead of a half-built schema (T01 验收).
"""

BASE = """
CREATE TABLE IF NOT EXISTS members (
    id TEXT PRIMARY KEY, username TEXT NOT NULL, name_key TEXT UNIQUE NOT NULL,
    salt BLOB NOT NULL, password_hash BLOB NOT NULL,
    role TEXT NOT NULL DEFAULT 'member', active INTEGER NOT NULL DEFAULT 1,
    disabled_at INTEGER, reset_hash BLOB, reset_expires INTEGER, created_at INTEGER
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash BLOB PRIMARY KEY, member_id TEXT NOT NULL REFERENCES members(id),
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_limits (
    key TEXT PRIMARY KEY, started_at INTEGER NOT NULL, failures INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, official INTEGER NOT NULL,
    attempted_at INTEGER, succeeded_at INTEGER, error TEXT, run INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, first_seen INTEGER NOT NULL,
    last_seen INTEGER NOT NULL, products TEXT NOT NULL DEFAULT '[]', industry TEXT NOT NULL DEFAULT '[]',
    qualified_at INTEGER, qualification TEXT, pushed_at INTEGER
);
CREATE TABLE IF NOT EXISTS event_aliases (
    old_id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL REFERENCES events(id)
);
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL REFERENCES events(id),
    source_id TEXT NOT NULL REFERENCES sources(id), url TEXT NOT NULL, title TEXT NOT NULL,
    title_key TEXT NOT NULL, description TEXT NOT NULL, origin TEXT NOT NULL, published INTEGER,
    first_seen INTEGER NOT NULL, last_seen INTEGER NOT NULL, rank INTEGER, run INTEGER NOT NULL,
    rise INTEGER NOT NULL, UNIQUE(source_id, url)
);
CREATE TABLE IF NOT EXISTS pushes (
    event_id INTEGER NOT NULL REFERENCES events(id), member_id TEXT NOT NULL REFERENCES members(id),
    created_at INTEGER NOT NULL, PRIMARY KEY(event_id, member_id)
);
CREATE TABLE IF NOT EXISTS notices (
    id INTEGER PRIMARY KEY AUTOINCREMENT, event_id INTEGER NOT NULL REFERENCES events(id),
    kind TEXT NOT NULL, title TEXT NOT NULL, impact TEXT NOT NULL, url TEXT NOT NULL,
    created_at INTEGER NOT NULL, UNIQUE(event_id, kind)
);
CREATE TABLE IF NOT EXISTS inbox (
    member_id TEXT NOT NULL REFERENCES members(id), notice_id INTEGER NOT NULL REFERENCES notices(id),
    read_at INTEGER, PRIMARY KEY(member_id, notice_id)
);
CREATE INDEX IF NOT EXISTS entries_event ON entries(event_id, first_seen);
CREATE INDEX IF NOT EXISTS entries_title ON entries(title_key);
CREATE INDEX IF NOT EXISTS entries_url ON entries(url);
CREATE INDEX IF NOT EXISTS events_recent ON events(last_seen);
CREATE INDEX IF NOT EXISTS sessions_expiration ON sessions(expires_at);
CREATE INDEX IF NOT EXISTS inbox_notice ON inbox(notice_id);
"""

# T03 管理员能力 / T05 撤销关联 / T07 帮我找与分享 / T09 追踪任务
STEP2 = """
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT, actor_id TEXT, action TEXT NOT NULL,
    target TEXT, detail TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS merges (
    id INTEGER PRIMARY KEY AUTOINCREMENT, target_id INTEGER NOT NULL, source_id INTEGER NOT NULL,
    member_id TEXT, created_at INTEGER NOT NULL, undone_at INTEGER, snapshot TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS searches (
    id TEXT PRIMARY KEY, member_id TEXT NOT NULL REFERENCES members(id), query TEXT NOT NULL,
    created_at INTEGER NOT NULL, finished_at INTEGER, status TEXT NOT NULL DEFAULT 'running'
);
CREATE TABLE IF NOT EXISTS search_sources (
    search_id TEXT NOT NULL REFERENCES searches(id), source_id TEXT NOT NULL,
    status TEXT NOT NULL, error TEXT NOT NULL DEFAULT '', count INTEGER NOT NULL DEFAULT 0,
    fetched_at INTEGER, PRIMARY KEY(search_id, source_id)
);
CREATE TABLE IF NOT EXISTS search_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT, search_id TEXT NOT NULL REFERENCES searches(id),
    source_id TEXT NOT NULL, title TEXT NOT NULL, url TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
    rank INTEGER, published INTEGER, origin TEXT NOT NULL DEFAULT '', event_id INTEGER,
    UNIQUE(search_id, url)
);
CREATE TABLE IF NOT EXISTS shares (
    token TEXT PRIMARY KEY, member_id TEXT NOT NULL REFERENCES members(id),
    search_id TEXT REFERENCES searches(id), event_id INTEGER REFERENCES events(id),
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS trackings (
    event_id INTEGER PRIMARY KEY REFERENCES events(id), started_at INTEGER NOT NULL,
    deadline INTEGER NOT NULL, last_run INTEGER, status TEXT NOT NULL DEFAULT 'active',
    runs INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS search_items_search ON search_items(search_id);
CREATE INDEX IF NOT EXISTS trackings_due ON trackings(status, deadline);
"""


def columns(conn, table):
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def run(conn):
    """Apply every pending step atomically and return the resulting version."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version >= 2:
        return version
    statements, target = [], 2
    if version < 1:
        statements.append(BASE)
    missing = columns(conn, "members") if version >= 1 else set()
    if version >= 1:
        for name, ddl in (
            ("role", "TEXT NOT NULL DEFAULT 'member'"),
            ("active", "INTEGER NOT NULL DEFAULT 1"),
            ("disabled_at", "INTEGER"),
            ("reset_hash", "BLOB"),
            ("reset_expires", "INTEGER"),
            ("created_at", "INTEGER"),
        ):
            if name not in missing:
                statements.append(f"ALTER TABLE members ADD COLUMN {name} {ddl}")
    statements.append(STEP2)
    if statements:
        conn.executescript("BEGIN;" + ";\n".join(statements) + f";\nPRAGMA user_version={target};\nCOMMIT;")
    return target
