"""T11 运维命令：健康检查、备份与恢复。

    python -m ledian.ops check            # 进程内检查数据库与表结构
    python -m ledian.ops backup           # 备份到 data/backups
    python -m ledian.ops restore <文件>    # 恢复前自动保留一份当前库
"""

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

from .store import Store

REQUIRED = ("members", "events", "entries", "pushes", "notices", "inbox", "searches", "shares", "trackings")


def backup(db_path, out_dir="data/backups"):
    source = Path(db_path)
    if not source.is_file():
        raise SystemExit(f"找不到数据库：{source}")
    target = Path(out_dir) / f"ledian-{time.strftime('%Y%m%d-%H%M%S')}.sqlite3"
    target.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
    return target


def restore(archive, db_path):
    source, target = Path(archive), Path(db_path)
    if not source.is_file():
        raise SystemExit(f"找不到备份文件：{source}")
    check_source = sqlite3.connect(source)
    result = check_source.execute("PRAGMA integrity_check").fetchone()[0]
    tables = {row[0] for row in check_source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    check_source.close()
    if result != "ok":
        raise SystemExit(f"备份文件损坏：{result}")
    if not set(REQUIRED) <= tables:
        raise SystemExit(f"备份缺少必需的表：{sorted(set(REQUIRED) - tables)}")
    keep = None
    if target.is_file():
        # Windows 上服务可能仍持有文件句柄，改用 SQLite 自己的备份接口就地保留
        keep = target.with_name(f"{target.stem}.before-restore-{time.strftime('%Y%m%d-%H%M%S')}{target.suffix}")
        with sqlite3.connect(target) as src, sqlite3.connect(keep) as dst:
            src.backup(dst)
    target.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
    return {"restored": str(target), "previous": str(keep) if keep else None}


def check(db_path):
    store = Store(db_path)
    store.expire_searches(int(time.time()))
    with store.db() as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
    return {
        "ok": integrity == "ok" and set(REQUIRED) <= tables,
        "schema_version": store.schema_version(),
        "integrity": integrity,
        "missing_tables": sorted(set(REQUIRED) - tables),
        "members": len(store.members()),
        "tracking_active": store.resume_trackings(int(time.time()))["active"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="data/ledian.sqlite3")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    backup_parser = sub.add_parser("backup")
    backup_parser.add_argument("--out", default="data/backups")
    restore_parser = sub.add_parser("restore")
    restore_parser.add_argument("archive")
    args = parser.parse_args(argv)
    if args.command == "check":
        report = check(args.db)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    if args.command == "backup":
        print(json.dumps({"backup": str(backup(args.db, args.out))}, ensure_ascii=False))
        return 0
    print(json.dumps(restore(args.archive, args.db), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
