import json
import sqlite3
import time
from dataclasses import dataclass
from typing import Optional

from xianyu_monitor.models import Task, Match, MatchedEvent, Health, User


class LastAdminError(Exception):
    """Cannot demote or delete the last admin user."""


@dataclass
class Account:
    """闲鱼登录账号：一个账号对应一个独立 cookie 文件 + 一个 ItemSource 实例。"""
    name: str
    storage_state: str  # storage-state.json 路径（xianyu-cli 格式）
    enabled: int = 1
    source_type: str = "mtop-http"
    created_at: float = 0.0
    id: Optional[int] = None


_VALID_SOURCE_TYPES = {"mtop-http", "xianyu-cli"}
_VALID_ROLES = {"admin", "user"}
_VALID_SCAN_TIERS = {"eco", "normal", "fast"}

# ── Global settings KV 常量 keys (存 settings_kv 表) ─────────────────────────
KEY_PUSH_SERVERCHAN_SENDKEY = "push.serverchan_sendkey"
KEY_CPOLAR_LAST_URL = "cpolar.last_url"
KEY_CPOLAR_LAST_PUSH_AT = "cpolar.last_push_at"


def _validate_role(role: str) -> str:
    if not isinstance(role, str):
        raise ValueError("role must be a string")
    r = role.strip().lower()
    if r not in _VALID_ROLES:
        raise ValueError(f"invalid role: {role!r}, expected one of {sorted(_VALID_ROLES)}")
    return r


def _validate_scan_tier(tier: str) -> str:
    if not isinstance(tier, str):
        raise ValueError("scan_tier must be a string")
    t = tier.strip().lower()
    if t not in _VALID_SCAN_TIERS:
        raise ValueError(
            f"invalid scan_tier: {tier!r}, expected one of {sorted(_VALID_SCAN_TIERS)}"
        )
    return t


def get_connection(path: str = "xianyu.db") -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    init_schema(conn)
    return conn


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {r["name"] for r in rows}


def _index_exists(conn: sqlite3.Connection, idx_name: str) -> bool:
    row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name=?",
                       (idx_name,)).fetchone()
    return row is not None


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            keyword TEXT NOT NULL,
            price_min INTEGER,
            price_max INTEGER,
            exclude_words TEXT NOT NULL DEFAULT '[]',
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS seen_items (
            item_id TEXT PRIMARY KEY,
            first_seen REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS matches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            item_id TEXT NOT NULL,
            title TEXT NOT NULL,
            price INTEGER NOT NULL,
            url TEXT NOT NULL,
            image TEXT,
            created_at REAL NOT NULL,
            archived INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS source_health (
            source_name TEXT PRIMARY KEY,
            state TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT '',
            fail_count INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            source_type TEXT NOT NULL DEFAULT 'mtop-http',
            storage_state TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS settings_kv (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )

    # ── Idempotent migrations for existing DBs ──

    # --- users table: add role column ---
    users_cols = _table_columns(conn, "users")
    if "role" not in users_cols:
        conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'")
        # Backfill: make first user an admin, others remain 'user'
        first = conn.execute(
            "SELECT id FROM users ORDER BY id ASC LIMIT 1"
        ).fetchone()
        if first is not None:
            conn.execute("UPDATE users SET role='admin' WHERE id=?", (first["id"],))

    # --- users table: add last_login_at column（活跃度过滤扫描用）---
    if "last_login_at" not in _table_columns(conn, "users"):
        conn.execute("ALTER TABLE users ADD COLUMN last_login_at REAL")
        # 回填：从历史 sessions 取每个用户最近一次登录时间
        conn.execute(
            """
            UPDATE users SET last_login_at = (
                SELECT MAX(s.created_at) FROM sessions s WHERE s.user_id = users.id
            )
            """
        )

    # --- users table: 自有闲鱼号绑定（事2：用户选择用自己的闲鱼号扫描）---
    if "xianyu_storage_state" not in _table_columns(conn, "users"):
        conn.execute("ALTER TABLE users ADD COLUMN xianyu_storage_state TEXT")

    # --- users table: 扫描档位（事3：eco/normal/fast，任务优先级语义）---
    if "scan_tier" not in _table_columns(conn, "users"):
        conn.execute(
            "ALTER TABLE users ADD COLUMN scan_tier TEXT NOT NULL DEFAULT 'normal'"
        )
    conn.commit()

    # --- tasks table: add owner_id/created_at/updated_at columns + FK ---
    tasks_cols = _table_columns(conn, "tasks")
    now = time.time()
    if "owner_id" not in tasks_cols:
        # Pick first existing user (or create one) to own pre-existing tasks
        first_user = conn.execute("SELECT id FROM users ORDER BY id ASC LIMIT 1").fetchone()
        if first_user is None:
            cur = conn.execute(
                "INSERT INTO users(username, role, created_at) VALUES(?,?,?)",
                ("legacy_owner", "admin", now),
            )
            fallback_user_id = cur.lastrowid
        else:
            fallback_user_id = first_user["id"]
        _fb_uid = int(fallback_user_id)
        conn.execute(
            f"ALTER TABLE tasks ADD COLUMN owner_id INTEGER NOT NULL DEFAULT {_fb_uid}"
        )
    if "created_at" not in tasks_cols:
        conn.execute(f"ALTER TABLE tasks ADD COLUMN created_at REAL NOT NULL DEFAULT {float(now)}")
    if "updated_at" not in tasks_cols:
        conn.execute(f"ALTER TABLE tasks ADD COLUMN updated_at REAL NOT NULL DEFAULT {float(now)}")
    if "max_age_days" not in tasks_cols:
        conn.execute("ALTER TABLE tasks ADD COLUMN max_age_days INTEGER")

    # --- matches table: add owner_id column + FK ---
    matches_cols = _table_columns(conn, "matches")
    if "owner_id" not in matches_cols:
        # Backfill: for each match, pick owner_id from its task if possible
        tasks_has_owner = "owner_id" in _table_columns(conn, "tasks")
        first_user_row = conn.execute("SELECT id FROM users ORDER BY id ASC LIMIT 1").fetchone()
        fallback_uid = int(first_user_row["id"] if first_user_row is not None else 0)
        conn.execute(
            f"ALTER TABLE matches ADD COLUMN owner_id INTEGER NOT NULL DEFAULT {fallback_uid}"
        )
        if tasks_has_owner:
            conn.execute(
                "UPDATE matches SET owner_id = "
                "COALESCE((SELECT t.owner_id FROM tasks t WHERE t.id = matches.task_id), ?)",
                (fallback_uid,),
            )

    # --- matches table: add archived column ---
    if "archived" not in matches_cols:
        conn.execute(
            "ALTER TABLE matches ADD COLUMN archived INTEGER NOT NULL DEFAULT 0"
        )

    # --- indexes ---
    if not _index_exists(conn, "idx_tasks_owner_id"):
        conn.execute("CREATE INDEX idx_tasks_owner_id ON tasks(owner_id)")
    if not _index_exists(conn, "idx_tasks_enabled"):
        conn.execute("CREATE INDEX idx_tasks_enabled ON tasks(enabled)")
    if not _index_exists(conn, "idx_matches_task_id"):
        conn.execute("CREATE INDEX idx_matches_task_id ON matches(task_id)")
    if not _index_exists(conn, "idx_matches_owner_id"):
        conn.execute("CREATE INDEX idx_matches_owner_id ON matches(owner_id)")
    if not _index_exists(conn, "idx_matches_created_at"):
        conn.execute("CREATE INDEX idx_matches_created_at ON matches(created_at)")
    if not _index_exists(conn, "idx_sessions_user_id"):
        conn.execute("CREATE INDEX idx_sessions_user_id ON sessions(user_id)")
    if not _index_exists(conn, "idx_sessions_expires_at"):
        conn.execute("CREATE INDEX idx_sessions_expires_at ON sessions(expires_at)")
    if not _index_exists(conn, "idx_users_username"):
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username ON users(username)")
    if not _index_exists(conn, "idx_users_role"):
        conn.execute("CREATE INDEX idx_users_role ON users(role)")

    conn.commit()


# ──────────────────────────────────────────────────────────────────────────────
# Row helpers
# ──────────────────────────────────────────────────────────────────────────────

def _row_to_user(row: sqlite3.Row, task_count: Optional[int] = None) -> User:
    keys = row.keys()
    return User(
        id=row["id"],
        username=row["username"],
        role=row["role"],
        created_at=row["created_at"],
        task_count=task_count,
        last_login_at=row["last_login_at"] if "last_login_at" in keys else None,
        xianyu_storage_state=(
            row["xianyu_storage_state"] if "xianyu_storage_state" in keys else None
        ),
        scan_tier=row["scan_tier"] if "scan_tier" in keys else "normal",
    )


def _row_to_task(row: sqlite3.Row) -> Task:
    return Task(
        id=row["id"],
        owner_id=row["owner_id"],
        keyword=row["keyword"],
        price_min=row["price_min"],
        price_max=row["price_max"],
        exclude_words=json.loads(row["exclude_words"]),
        enabled=bool(row["enabled"]),
        max_age_days=row["max_age_days"] if "max_age_days" in row.keys() else None,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        owner_username=row["owner_username"] if "owner_username" in row.keys() else None,
    )


def _row_to_matched_event(row: sqlite3.Row) -> MatchedEvent:
    return MatchedEvent(
        id=row["id"],
        event_id=row["id"],
        task_id=row["task_id"],
        owner_id=row["owner_id"],
        item_id=row["item_id"],
        title=row["title"],
        price=row["price"],
        url=row["url"],
        image=row["image"],
        created_at=row["created_at"],
        owner_username=row["owner_username"] if "owner_username" in row.keys() else None,
    )


# ──────────────────────────────────────────────────────────────────────────────
# UsersRepo
# ──────────────────────────────────────────────────────────────────────────────

class UsersRepo:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def _fetch_task_count(self, user_id: int) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS c FROM tasks WHERE owner_id = ?", (user_id,)
        ).fetchone()
        return row["c"] if row else 0

    def add(self, username: str, role: str = "user") -> User:
        r = _validate_role(role)
        now = time.time()
        try:
            cur = self.conn.execute(
                "INSERT INTO users(username, role, created_at) VALUES(?,?,?)",
                (username, r, now),
            )
            self.conn.commit()
            return User(
                id=cur.lastrowid,
                username=username,
                role=r,
                created_at=now,
            )
        except sqlite3.IntegrityError:
            existing = self.get_by_username(username)
            if existing is None:
                raise
            return existing

    def get(self, user_id: int, task_count: bool = False) -> Optional[User]:
        row = self.conn.execute(
            "SELECT id, username, role, created_at, last_login_at, "
            "xianyu_storage_state, scan_tier FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if row is None:
            return None
        tc = self._fetch_task_count(user_id) if task_count else None
        return _row_to_user(row, task_count=tc)

    def get_by_username(self, username: str, task_count: bool = False) -> Optional[User]:
        row = self.conn.execute(
            "SELECT id, username, role, created_at, last_login_at, "
            "xianyu_storage_state, scan_tier FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if row is None:
            return None
        tc = self._fetch_task_count(row["id"]) if task_count else None
        return _row_to_user(row, task_count=tc)

    def exists(self, username: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM users WHERE username = ?", (username,)
        ).fetchone()
        return row is not None

    def count_admins(self) -> int:
        row = self.conn.execute(
            "SELECT COUNT(*) AS c FROM users WHERE role = 'admin'"
        ).fetchone()
        return row["c"] if row else 0

    def is_last_admin(self, user_id: int) -> bool:
        row = self.conn.execute(
            "SELECT role FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if row is None or row["role"] != "admin":
            return False
        return self.count_admins() <= 1

    def set_role(self, user_id: int, role: str) -> User:
        r = _validate_role(role)
        if r != "admin" and self.is_last_admin(user_id):
            raise LastAdminError(f"cannot demote last admin user id={user_id}")
        self.conn.execute("UPDATE users SET role = ? WHERE id = ?", (r, user_id))
        self.conn.commit()
        updated = self.get(user_id)
        if updated is None:
            raise KeyError(f"user id={user_id} not found")
        return updated

    def update_username(self, user_id: int, new_username: str) -> User:
        try:
            self.conn.execute(
                "UPDATE users SET username = ? WHERE id = ?", (new_username, user_id)
            )
            self.conn.commit()
        except sqlite3.IntegrityError as e:
            raise ValueError(f"username {new_username!r} already exists") from e
        updated = self.get(user_id)
        if updated is None:
            raise KeyError(f"user id={user_id} not found")
        return updated

    def delete(self, user_id: int) -> bool:
        if self.is_last_admin(user_id):
            raise LastAdminError(f"cannot delete last admin user id={user_id}")
        cur = self.conn.execute("DELETE FROM users WHERE id=?", (user_id,))
        self.conn.commit()
        return cur.rowcount == 1

    def list(self, task_count: bool = False) -> list[User]:
        rows = self.conn.execute(
            "SELECT id, username, role, created_at, last_login_at, "
            "xianyu_storage_state, scan_tier FROM users ORDER BY id ASC"
        ).fetchall()
        result: list[User] = []
        for r in rows:
            tc = self._fetch_task_count(r["id"]) if task_count else None
            result.append(_row_to_user(r, task_count=tc))
        return result

    def touch_last_login(self, user_id: int) -> None:
        """登录成功时更新最近登录时间（活跃度过滤扫描依据）。"""
        self.conn.execute(
            "UPDATE users SET last_login_at = ? WHERE id = ?",
            (time.time(), user_id),
        )
        self.conn.commit()

    def set_xianyu_storage_state(self, user_id: int, path: Optional[str]) -> User:
        """绑定/解绑用户自有闲鱼号（path=None 解绑）。"""
        self.conn.execute(
            "UPDATE users SET xianyu_storage_state = ? WHERE id = ?",
            (path, user_id),
        )
        self.conn.commit()
        updated = self.get(user_id)
        if updated is None:
            raise KeyError(f"user id={user_id} not found")
        return updated

    def set_scan_tier(self, user_id: int, tier: str) -> User:
        """设置扫描档位（eco/normal/fast）。"""
        t = _validate_scan_tier(tier)
        self.conn.execute(
            "UPDATE users SET scan_tier = ? WHERE id = ?", (t, user_id)
        )
        self.conn.commit()
        updated = self.get(user_id)
        if updated is None:
            raise KeyError(f"user id={user_id} not found")
        return updated

    def count_tasks(self, user_id: int) -> int:
        return self._fetch_task_count(user_id)

    def list_all(self) -> list[tuple[int, str, float]]:
        rows = self.conn.execute(
            "SELECT id, username, created_at FROM users ORDER BY id ASC"
        ).fetchall()
        return [(r["id"], r["username"], r["created_at"]) for r in rows]


# ──────────────────────────────────────────────────────────────────────────────
# TasksRepo (kept as TaskRepo for backwards compatibility; aliased below)
# ──────────────────────────────────────────────────────────────────────────────

class TasksRepo:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def add(self, owner_id: int, keyword: str, *, price_min: Optional[int] = None,
            price_max: Optional[int] = None, exclude_words: Optional[list[str]] = None,
            enabled: bool = True, max_age_days: Optional[int] = None) -> Task:
        now = time.time()
        words = json.dumps(exclude_words or [])
        cur = self.conn.execute(
            "INSERT INTO tasks(owner_id, keyword, price_min, price_max, exclude_words, "
            "enabled, max_age_days, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (owner_id, keyword, price_min, price_max, words, int(enabled), max_age_days, now, now),
        )
        self.conn.commit()
        return Task(
            id=cur.lastrowid,
            owner_id=owner_id,
            keyword=keyword,
            price_min=price_min,
            price_max=price_max,
            exclude_words=exclude_words or [],
            enabled=enabled,
            max_age_days=max_age_days,
            created_at=now,
            updated_at=now,
        )

    def update(self, task_id: int, **kwargs) -> Task:
        valid_keys = {"keyword", "owner_id", "price_min", "price_max",
                      "exclude_words", "enabled", "max_age_days"}
        nullable_keys = {"price_min", "price_max", "exclude_words", "max_age_days"}
        updates = {}
        for k, v in kwargs.items():
            if k not in valid_keys:
                continue
            if v is None and k not in nullable_keys:
                continue
            updates[k] = v
        if not updates:
            t = self.get(task_id)
            if t is None:
                raise KeyError(f"task id={task_id} not found")
            return t
        if "exclude_words" in updates:
            if updates["exclude_words"] is None:
                updates["exclude_words"] = json.dumps([])
            else:
                updates["exclude_words"] = json.dumps(updates["exclude_words"])
        if "enabled" in updates:
            updates["enabled"] = int(updates["enabled"])
        updates["updated_at"] = time.time()
        sets = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [task_id]
        self.conn.execute(f"UPDATE tasks SET {sets} WHERE id = ?", values)
        self.conn.commit()
        t = self.get(task_id)
        if t is None:
            raise KeyError(f"task id={task_id} not found")
        return t

    def get(self, task_id: int) -> Optional[Task]:
        row = self.conn.execute(
            "SELECT t.*, u.username AS owner_username FROM tasks t "
            "LEFT JOIN users u ON u.id = t.owner_id WHERE t.id = ?",
            (task_id,),
        ).fetchone()
        if row is None:
            return None
        return _row_to_task(row)

    def list_all(self, owner_id: Optional[int] = None) -> list[Task]:
        if owner_id is None:
            rows = self.conn.execute(
                "SELECT t.*, u.username AS owner_username FROM tasks t "
                "LEFT JOIN users u ON u.id = t.owner_id ORDER BY t.id ASC"
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT t.*, u.username AS owner_username FROM tasks t "
                "LEFT JOIN users u ON u.id = t.owner_id WHERE t.owner_id = ? "
                "ORDER BY t.id ASC",
                (owner_id,),
            ).fetchall()
        return [_row_to_task(r) for r in rows]

    def list_enabled(self, active_cutoff: float | None = None) -> list[Task]:
        """返回启用的任务；active_cutoff 传时间戳时，跳过最近登录早于该值的用户任务。

        用于活跃度过滤：长时间未登录用户的任务暂停扫描（登录后自动恢复）。
        last_login_at 为 NULL 的用户视为活跃（老数据兜底，避免误停）。
        """
        sql = (
            "SELECT t.*, u.username AS owner_username FROM tasks t "
            "LEFT JOIN users u ON u.id = t.owner_id "
            "WHERE t.enabled = 1"
        )
        params: list = []
        if active_cutoff is not None:
            sql += " AND (u.last_login_at IS NULL OR u.last_login_at >= ?)"
            params.append(active_cutoff)
        rows = self.conn.execute(sql, params).fetchall()
        return [_row_to_task(r) for r in rows]

    def upsert(self, task: Task) -> int:
        """Backwards-compatible alias: creates or updates task. Returns task id."""
        if task.id is None:
            created = self.add(
                owner_id=task.owner_id,
                keyword=task.keyword,
                price_min=task.price_min,
                price_max=task.price_max,
                exclude_words=task.exclude_words,
                enabled=task.enabled,
            )
            return created.id if created.id is not None else 0
        self.update(
            task.id,
            keyword=task.keyword,
            owner_id=task.owner_id,
            price_min=task.price_min,
            price_max=task.price_max,
            exclude_words=task.exclude_words,
            enabled=task.enabled,
        )
        return task.id

    def set_enabled(self, task_id: int, enabled: bool) -> None:
        self.conn.execute(
            "UPDATE tasks SET enabled=?, updated_at=? WHERE id=?",
            (int(enabled), time.time(), task_id),
        )
        self.conn.commit()

    def delete(self, task_id: int) -> bool:
        cur = self.conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        self.conn.commit()
        return cur.rowcount == 1


TaskRepo = TasksRepo


# ──────────────────────────────────────────────────────────────────────────────
# SeenRepo
# ──────────────────────────────────────────────────────────────────────────────

class SeenRepo:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def is_new(self, item_id: str) -> bool:
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO seen_items(item_id, first_seen) VALUES(?, ?)",
            (item_id, time.time()),
        )
        self.conn.commit()
        return cur.rowcount == 1

    def peek(self, item_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM seen_items WHERE item_id = ?",
            (item_id,),
        ).fetchone()
        return row is None

    def first_seen_at(self, item_id: str) -> Optional[float]:
        """返回 item 首次被标记的时间戳；未见过返回 None。

        用于区分「本轮刚被其他账号 unit 处理过的商品」与「历史旧商品」：
        同一轮内跨账号重复扫描同关键词时，仍要对各自成员做匹配。
        """
        row = self.conn.execute(
            "SELECT first_seen FROM seen_items WHERE item_id = ?",
            (item_id,),
        ).fetchone()
        return row["first_seen"] if row else None

    def mark(self, item_id: str) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO seen_items(item_id, first_seen) VALUES(?, ?)",
            (item_id, time.time()),
        )
        self.conn.commit()

    def mark_many(self, item_ids: list[str]) -> None:
        if not item_ids:
            return
        now = time.time()
        self.conn.executemany(
            "INSERT OR IGNORE INTO seen_items(item_id, first_seen) VALUES(?, ?)",
            [(i, now) for i in item_ids],
        )
        self.conn.commit()

    def is_empty(self) -> bool:
        row = self.conn.execute("SELECT 1 FROM seen_items LIMIT 1").fetchone()
        return row is None


# ──────────────────────────────────────────────────────────────────────────────
# MatchRepo (kept as MatchRepo, not MatchesRepo)
# ──────────────────────────────────────────────────────────────────────────────

class MatchRepo:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def record(self, owner_id: int, task_id: int, item_id: str, title: str,
               price: int, url: str, image: Optional[str] = None) -> Optional[MatchedEvent]:
        now = time.time()
        try:
            cur = self.conn.execute(
                "INSERT INTO matches(task_id, owner_id, item_id, title, price, url, "
                "image, created_at) VALUES(?,?,?,?,?,?,?,?)",
                (task_id, owner_id, item_id, title, price, url, image, now),
            )
            self.conn.commit()
        except sqlite3.IntegrityError:
            return None
        return MatchedEvent(
            id=cur.lastrowid,
            event_id=cur.lastrowid,
            task_id=task_id,
            owner_id=owner_id,
            item_id=item_id,
            title=title,
            price=price,
            url=url,
            image=image,
            created_at=now,
        )

    def clear(self, owner_id: Optional[int] = None) -> int:
        if owner_id is None:
            cur = self.conn.execute("DELETE FROM matches")
        else:
            cur = self.conn.execute("DELETE FROM matches WHERE owner_id = ?", (owner_id,))
        self.conn.commit()
        return cur.rowcount or 0

    def archive_missing(self, task_id: int, active_ids: list[str]) -> None:
        """根据最新搜索结果刷新匹配商品的上下架状态。

        active_ids = 本轮搜索到的 item_id 列表（都是在售的）。
        - active_ids 里的匹配恢复 archived=0（重新上架）
        - 不在 active_ids 里的匹配标记 archived=1（已售/下架）
        """
        if active_ids:
            placeholders = ",".join("?" * len(active_ids))
            self.conn.execute(
                f"UPDATE matches SET archived = 0 WHERE task_id = ? "
                f"AND item_id IN ({placeholders})",
                [task_id, *active_ids],
            )
            self.conn.execute(
                f"UPDATE matches SET archived = 1 WHERE task_id = ? "
                f"AND archived = 0 AND item_id NOT IN ({placeholders})",
                [task_id, *active_ids],
            )
        else:
            self.conn.execute(
                "UPDATE matches SET archived = 1 WHERE task_id = ? AND archived = 0",
                (task_id,),
            )
        self.conn.commit()

    def list(self, since: int = 0, limit: int = 100,
             owner_id: Optional[int] = None,
             task_id: Optional[int] = None) -> list[MatchedEvent]:
        sql = (
            "SELECT m.*, u.username AS owner_username FROM matches m "
            "LEFT JOIN users u ON u.id = m.owner_id WHERE m.id > ? AND m.archived = 0"
        )
        params: list = [since]
        if owner_id is not None:
            sql += " AND m.owner_id = ?"
            params.append(owner_id)
        if task_id is not None:
            sql += " AND m.task_id = ?"
            params.append(task_id)
        sql += " ORDER BY m.id ASC LIMIT ?"
        params.append(limit)
        rows = self.conn.execute(sql, params).fetchall()
        return [_row_to_matched_event(r) for r in rows]

    def insert(self, m: Match) -> int:
        """Backwards-compatible alias for record(). Returns match id or 0."""
        owner_id = getattr(m, "owner_id", 0) or 0
        created = self.record(
            owner_id=owner_id,
            task_id=m.task_id,
            item_id=m.item_id,
            title=m.title,
            price=m.price,
            url=m.url,
            image=m.image,
        )
        if created is None or created.id is None:
            ts = m.created_at or time.time()
            cur = self.conn.execute(
                "INSERT INTO matches(task_id, owner_id, item_id, title, price, url, "
                "image, created_at) VALUES(?,?,?,?,?,?,?,?)",
                (m.task_id, owner_id, m.item_id, m.title, m.price, m.url, m.image, ts),
            )
            self.conn.commit()
            return cur.lastrowid or 0
        return created.id or 0

    def list_since(self, after_id: int = 0, limit: int = 100) -> list[Match]:
        """Backwards-compatible alias for list(). Returns list of MatchedEvent (Match)."""
        return self.list(since=after_id, limit=limit)


# ──────────────────────────────────────────────────────────────────────────────
# HealthRepo
# ──────────────────────────────────────────────────────────────────────────────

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

    def list(self) -> list[tuple[str, Health, int, float]]:
        """列出所有账号的健康记录：[(source_name, Health, fail_count, updated_at), ...]。"""
        rows = self.conn.execute(
            "SELECT source_name, state, detail, fail_count, updated_at FROM source_health "
            "ORDER BY updated_at DESC"
        ).fetchall()
        out: list[tuple[str, Health, int, float]] = []
        for r in rows:
            out.append(
                (
                    r["source_name"],
                    Health(state=r["state"], detail=r["detail"]),
                    r["fail_count"] or 0,
                    r["updated_at"] or 0.0,
                )
            )
        return out

    def aggregate(self) -> tuple[str, str, list[dict]]:
        """聚合所有账号的健康状态 → 总体 state、总体 detail、分账号明细。

        聚合规则：
        - 任何账号 state="captcha" → 总体 = captcha（最严重）
        - 否则有任何账号 state="down" → 总体 = down
        - 否则 = ok
        """
        rows = self.list()
        if not rows:
            return "ok", "no health records yet", []
        worst = "ok"
        details: list[str] = []
        details_list: list[dict] = []
        for name, h, fc, updated in rows:
            details_list.append(
                {"name": name, "state": h.state, "detail": h.detail,
                 "fail_count": fc, "updated_at": updated}
            )
            if h.state != "ok":
                details.append(f"[{name}] {h.state}: {h.detail}")
            if worst != "captcha":
                if h.state == "captcha":
                    worst = "captcha"
                elif worst != "down" and h.state == "down":
                    worst = "down"
        detail = "; ".join(details) if details else "all sources healthy"
        return worst, detail, details_list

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


# ──────────────────────────────────────────────────────────────────────────────
# SessionsRepo
# ──────────────────────────────────────────────────────────────────────────────

class SessionsRepo:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def insert(self, token: str, user_id: int, ttl_seconds: int) -> None:
        now = time.time()
        self.conn.execute(
            "INSERT INTO sessions(token, user_id, created_at, expires_at) VALUES(?,?,?,?)",
            (token, user_id, now, now + ttl_seconds),
        )
        self.conn.commit()

    def user_id_for_valid_token(self, token: str) -> Optional[int]:
        row = self.conn.execute(
            "SELECT user_id, expires_at FROM sessions WHERE token=?", (token,)
        ).fetchone()
        if row is None:
            return None
        if row["expires_at"] < time.time():
            return None
        return row["user_id"]

    def user_id_for_token(self, token: str) -> Optional[int]:
        """Wrapper around user_id_for_valid_token()."""
        return self.user_id_for_valid_token(token)

    def username_for_token(self, token: str) -> Optional[str]:
        row = self.conn.execute(
            """
            SELECT u.username, s.expires_at
            FROM sessions s JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
        if row is None:
            return None
        if row["expires_at"] < time.time():
            return None
        return row["username"]

    def revoke(self, token: str) -> None:
        self.conn.execute("DELETE FROM sessions WHERE token=?", (token,))
        self.conn.commit()

    def purge_expired(self) -> int:
        cur = self.conn.execute(
            "DELETE FROM sessions WHERE expires_at < ?", (time.time(),)
        )
        self.conn.commit()
        return cur.rowcount


# ──────────────────────────────────────────────────────────────────────────────
# AccountsRepo（闲鱼账号池）
# ──────────────────────────────────────────────────────────────────────────────

def _row_to_account(row: sqlite3.Row) -> Account:
    return Account(
        id=row["id"],
        name=row["name"],
        source_type=row["source_type"],
        storage_state=row["storage_state"],
        enabled=bool(row["enabled"]),
        created_at=row["created_at"],
    )


class AccountsRepo:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def add(self, name: str, storage_state: str, source_type: str = "mtop-http") -> Account:
        if source_type not in _VALID_SOURCE_TYPES:
            raise ValueError(
                f"invalid source_type: {source_type!r}, expected one of {sorted(_VALID_SOURCE_TYPES)}"
            )
        now = time.time()
        try:
            cur = self.conn.execute(
                "INSERT INTO accounts(name, source_type, storage_state, enabled, created_at) "
                "VALUES(?,?,?,?,?)",
                (name.strip(), source_type, storage_state, 1, now),
            )
            self.conn.commit()
            return Account(
                id=cur.lastrowid,
                name=name.strip(),
                source_type=source_type,
                storage_state=storage_state,
                enabled=1,
                created_at=now,
            )
        except sqlite3.IntegrityError as e:
            raise ValueError(f"账号名 {name!r} 已存在") from e

    def list(self, only_enabled: bool = False) -> list[Account]:
        sql = "SELECT * FROM accounts"
        params: list = []
        if only_enabled:
            sql += " WHERE enabled = 1"
        sql += " ORDER BY id ASC"
        rows = self.conn.execute(sql, params).fetchall()
        return [_row_to_account(r) for r in rows]

    def get(self, account_id: int) -> Optional[Account]:
        row = self.conn.execute(
            "SELECT * FROM accounts WHERE id = ?", (account_id,)
        ).fetchone()
        return _row_to_account(row) if row else None

    def get_by_name(self, name: str) -> Optional[Account]:
        row = self.conn.execute(
            "SELECT * FROM accounts WHERE name = ?", (name,)
        ).fetchone()
        return _row_to_account(row) if row else None

    def set_enabled(self, account_id: int, enabled: bool) -> None:
        self.conn.execute(
            "UPDATE accounts SET enabled = ? WHERE id = ?",
            (1 if enabled else 0, account_id),
        )
        self.conn.commit()

    def delete(self, account_id: int) -> bool:
        cur = self.conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
        self.conn.commit()
        return cur.rowcount == 1

    def count(self) -> int:
        row = self.conn.execute("SELECT COUNT(*) AS c FROM accounts").fetchone()
        return row["c"] if row else 0


# ──────────────────────────────────────────────────────────────────────────────
# Settings KV Repo (全局配置 key-value，存 settings_kv 表)
# ──────────────────────────────────────────────────────────────────────────────


class SettingsKVRepo:
    """简单全局 KV 存储：key 唯一 + value 任意字符串。"""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    # ── 基础 CRUD ────────────────────────────────────────────────────────────
    def get_str(self, key: str, default: Optional[str] = None) -> Optional[str]:
        row = self.conn.execute(
            "SELECT value FROM settings_kv WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default

    def set_str(self, key: str, value: str) -> None:
        if not isinstance(value, str):
            raise ValueError(f"value must be str, got {type(value).__name__}")
        self.conn.execute(
            "INSERT INTO settings_kv(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self.conn.commit()

    def delete(self, key: str) -> bool:
        cur = self.conn.execute("DELETE FROM settings_kv WHERE key = ?", (key,))
        self.conn.commit()
        return (cur.rowcount or 0) > 0

    # ── 类型助手（float） ─────────────────────────────────────────────────────
    def get_float(self, key: str, default: Optional[float] = None) -> Optional[float]:
        raw = self.get_str(key)
        if raw is None:
            return default
        try:
            return float(raw)
        except (TypeError, ValueError):
            return default

    def set_float(self, key: str, value: float) -> None:
        self.set_str(key, repr(float(value)))
