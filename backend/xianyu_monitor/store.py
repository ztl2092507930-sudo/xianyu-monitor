import json
import sqlite3
import time
from typing import Optional

from xianyu_monitor.models import Task, Match, Health


def get_connection(path: str = "xianyu.db") -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    init_schema(conn)
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            keyword TEXT NOT NULL,
            price_min INTEGER,
            price_max INTEGER,
            exclude_words TEXT NOT NULL DEFAULT '[]',
            enabled INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS seen_items (
            item_id TEXT PRIMARY KEY,
            first_seen REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS matches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL,
            item_id TEXT NOT NULL,
            title TEXT NOT NULL,
            price INTEGER NOT NULL,
            url TEXT NOT NULL,
            image TEXT,
            created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS source_health (
            source_name TEXT PRIMARY KEY,
            state TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT '',
            fail_count INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL
        );
        """
    )
    conn.commit()


def _row_to_task(row: sqlite3.Row) -> Task:
    return Task(
        keyword=row["keyword"],
        price_min=row["price_min"],
        price_max=row["price_max"],
        exclude_words=json.loads(row["exclude_words"]),
        enabled=bool(row["enabled"]),
        id=row["id"],
    )


class TaskRepo:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def list_enabled(self) -> list[Task]:
        rows = self.conn.execute("SELECT * FROM tasks WHERE enabled = 1").fetchall()
        return [_row_to_task(r) for r in rows]

    def list_all(self) -> list[Task]:
        rows = self.conn.execute("SELECT * FROM tasks ORDER BY id ASC").fetchall()
        return [_row_to_task(r) for r in rows]

    def upsert(self, task: Task) -> int:
        words = json.dumps(task.exclude_words)
        if task.id is None:
            cur = self.conn.execute(
                "INSERT INTO tasks(keyword, price_min, price_max, exclude_words, enabled) "
                "VALUES(?,?,?,?,?)",
                (task.keyword, task.price_min, task.price_max, words, int(task.enabled)),
            )
            self.conn.commit()
            return cur.lastrowid
        self.conn.execute(
            "UPDATE tasks SET keyword=?, price_min=?, price_max=?, exclude_words=?, enabled=? "
            "WHERE id=?",
            (task.keyword, task.price_min, task.price_max, words, int(task.enabled), task.id),
        )
        self.conn.commit()
        return task.id

    def set_enabled(self, task_id: int, enabled: bool) -> None:
        self.conn.execute("UPDATE tasks SET enabled=? WHERE id=?", (int(enabled), task_id))
        self.conn.commit()

    def delete(self, task_id: int) -> None:
        self.conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        self.conn.commit()


class SeenRepo:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def is_new(self, item_id: str) -> bool:
        """原子地查+写：若 item_id 未见过则记录并返回 True，否则返回 False。"""
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO seen_items(item_id, first_seen) VALUES(?, ?)",
            (item_id, time.time()),
        )
        self.conn.commit()
        return cur.rowcount == 1

    def is_empty(self) -> bool:
        row = self.conn.execute("SELECT 1 FROM seen_items LIMIT 1").fetchone()
        return row is None


class MatchRepo:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def insert(self, m: Match) -> int:
        cur = self.conn.execute(
            "INSERT INTO matches(task_id, item_id, title, price, url, image, created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (m.task_id, m.item_id, m.title, m.price, m.url, m.image,
             m.created_at or time.time()),
        )
        self.conn.commit()
        return cur.lastrowid

    def list_since(self, after_id: int = 0, limit: int = 100) -> list[Match]:
        rows = self.conn.execute(
            "SELECT * FROM matches WHERE id > ? ORDER BY id ASC LIMIT ?",
            (after_id, limit),
        ).fetchall()
        return [
            Match(
                task_id=r["task_id"],
                item_id=r["item_id"],
                title=r["title"],
                price=r["price"],
                url=r["url"],
                image=r["image"],
                created_at=r["created_at"],
                id=r["id"],
            )
            for r in rows
        ]


class HealthRepo:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def get(self, source_name: str) -> Health:
        row = self.conn.execute(
            "SELECT state, detail FROM source_health WHERE source_name=?",
            (source_name,),
        ).fetchone()
        if row is None:
            return Health(state="ok")
        return Health(state=row["state"], detail=row["detail"])

    def record(self, source_name: str, health: Health, fail_count: int = 0) -> None:
        self.conn.execute(
            "INSERT INTO source_health(source_name, state, detail, fail_count, updated_at) "
            "VALUES(?,?,?,?,?) "
            "ON CONFLICT(source_name) DO UPDATE SET state=excluded.state, detail=excluded.detail, "
            "fail_count=excluded.fail_count, updated_at=excluded.updated_at",
            (source_name, health.state, health.detail, fail_count, time.time()),
        )
        self.conn.commit()

    def inc_fail(self, source_name: str, state: str, detail: str = "") -> int:
        self.conn.execute(
            "INSERT INTO source_health(source_name, state, detail, fail_count, updated_at) "
            "VALUES(?,?,?,?,?) "
            "ON CONFLICT(source_name) DO UPDATE SET state=excluded.state, detail=excluded.detail, "
            "fail_count=source_health.fail_count+1, updated_at=excluded.updated_at",
            (source_name, state, detail, 1, time.time()),
        )
        self.conn.commit()
        row = self.conn.execute(
            "SELECT fail_count FROM source_health WHERE source_name=?", (source_name,)
        ).fetchone()
        return row["fail_count"] if row else 0
