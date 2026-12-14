"""SQLite database layer for users, monthly/total quotas, usage logs, and login logs."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from app.auth import hash_password

TOTAL_QUOTA_PERIOD = "TOTAL"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def current_year_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def normalize_quota_type(quota_type: Optional[str]) -> str:
    if quota_type in ("monthly", "total"):
        return quota_type
    return "monthly"


def quota_period_key(quota_type: str, year_month: Optional[str] = None) -> str:
    if quota_type == "total":
        return TOTAL_QUOTA_PERIOD
    return year_month or current_year_month()


class Database:
    """Thread-safe SQLite wrapper for users, quotas, usage logs, and login logs."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL DEFAULT '',
                    password_hash TEXT NOT NULL,
                    quota_type TEXT NOT NULL DEFAULT 'monthly',
                    quota_limit REAL NOT NULL DEFAULT 10.0,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_quotas (
                    user_id INTEGER NOT NULL,
                    period_key TEXT NOT NULL,
                    used_amount REAL NOT NULL DEFAULT 0.0,
                    PRIMARY KEY (user_id, period_key),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS usage_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    username TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    file_type TEXT NOT NULL,
                    source_language TEXT NOT NULL DEFAULT '',
                    target_language TEXT NOT NULL DEFAULT '',
                    translate_images INTEGER NOT NULL DEFAULT 0,
                    characters_charged INTEGER NOT NULL DEFAULT 0,
                    estimated_cost REAL NOT NULL DEFAULT 0.0,
                    ip_address TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    error_message TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
                );

                CREATE INDEX IF NOT EXISTS idx_usage_logs_created_at ON usage_logs(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_usage_logs_user_id ON usage_logs(user_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS login_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    username TEXT NOT NULL,
                    ip_address TEXT NOT NULL,
                    user_agent TEXT NOT NULL DEFAULT '',
                    success INTEGER NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
                );

                CREATE INDEX IF NOT EXISTS idx_login_logs_created_at ON login_logs(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_login_logs_user_id ON login_logs(user_id, created_at DESC);
                """
            )

    def create_user(
        self,
        username: str,
        password: str,
        display_name: str = "",
        quota_type: str = "monthly",
        quota_limit: float = 10.0,
        is_active: bool = True,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        qtype = normalize_quota_type(quota_type)
        limit_val = max(0.0, float(quota_limit))
        pw_hash = hash_password(password)
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO users (username, display_name, password_hash, quota_type, quota_limit, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (username.strip(), display_name.strip(), pw_hash, qtype, limit_val, 1 if is_active else 0, now, now),
            )
            user_id = cur.lastrowid
        return self.get_user_by_id(user_id)  # type: ignore[return-value]

    def get_user_by_id(self, user_id: int) -> Optional[dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return dict(row) if row else None

    def get_user_by_username(self, username: str) -> Optional[dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (username.strip(),)).fetchone()
            return dict(row) if row else None

    def update_user(
        self,
        user_id: int,
        display_name: Optional[str] = None,
        password: Optional[str] = None,
        quota_type: Optional[str] = None,
        quota_limit: Optional[float] = None,
        is_active: Optional[bool] = None,
    ) -> Optional[dict[str, Any]]:
        user = self.get_user_by_id(user_id)
        if not user:
            return None
        new_display = user["display_name"] if display_name is None else display_name.strip()
        new_pw = user["password_hash"] if not password else hash_password(password)
        new_qtype = user["quota_type"] if quota_type is None else normalize_quota_type(quota_type)
        new_limit = user["quota_limit"] if quota_limit is None else max(0.0, float(quota_limit))
        new_active = user["is_active"] if is_active is None else (1 if is_active else 0)
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE users
                SET display_name = ?, password_hash = ?, quota_type = ?, quota_limit = ?, is_active = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_display, new_pw, new_qtype, new_limit, new_active, now, user_id),
            )
        return self.get_user_by_id(user_id)

    def delete_user(self, user_id: int) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            return cur.rowcount > 0

    def get_user_quota_summary(self, user_id: int) -> Optional[dict[str, Any]]:
        user = self.get_user_by_id(user_id)
        if not user:
            return None
        qtype = normalize_quota_type(user["quota_type"])
        period = quota_period_key(qtype)
        with self.connect() as conn:
            row = conn.execute(
                "SELECT used_amount FROM user_quotas WHERE user_id = ? AND period_key = ?",
                (user_id, period),
            ).fetchone()
            used = float(row["used_amount"]) if row else 0.0
        limit_val = float(user["quota_limit"])
        remaining = max(0.0, round(limit_val - used, 6))
        return {
            "quota_type": qtype,
            "period_key": period,
            "quota_limit": round(limit_val, 6),
            "used_amount": round(used, 6),
            "remaining_amount": remaining,
        }

    def list_users_with_usage(self) -> list[dict[str, Any]]:
        ym = current_year_month()
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    u.id, u.username, u.display_name, u.quota_type, u.quota_limit,
                    u.is_active, u.created_at, u.updated_at,
                    COALESCE(q.used_amount, 0.0) AS used_amount,
                    (SELECT COUNT(*) FROM usage_logs l WHERE l.user_id = u.id AND l.status = 'Succeeded') AS success_count,
                    (SELECT COALESCE(SUM(l.characters_charged), 0) FROM usage_logs l WHERE l.user_id = u.id AND l.status = 'Succeeded') AS total_characters
                FROM users u
                LEFT JOIN user_quotas q
                    ON q.user_id = u.id
                    AND q.period_key = CASE WHEN u.quota_type = 'total' THEN ? ELSE ? END
                ORDER BY u.id DESC
                """,
                (TOTAL_QUOTA_PERIOD, ym),
            ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["remaining_amount"] = max(0.0, round(float(d["quota_limit"]) - float(d["used_amount"]), 6))
            result.append(d)
        return result

    def record_usage_and_deduct(
        self,
        user_id: int,
        username: str,
        filename: str,
        file_type: str,
        source_language: str,
        target_language: str,
        translate_images: bool,
        characters_charged: int,
        estimated_cost: float,
        ip_address: str,
        status: str,
        error_message: str = "",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        cost = max(0.0, round(float(estimated_cost), 6))
        chars = max(0, int(characters_charged))
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                user_row = conn.execute("SELECT quota_type FROM users WHERE id = ?", (user_id,)).fetchone()
                if user_row and status == "Succeeded" and cost > 0:
                    period = quota_period_key(normalize_quota_type(user_row["quota_type"]))
                    conn.execute(
                        """
                        INSERT INTO user_quotas (user_id, period_key, used_amount)
                        VALUES (?, ?, ?)
                        ON CONFLICT(user_id, period_key)
                        DO UPDATE SET used_amount = used_amount + excluded.used_amount
                        """,
                        (user_id, period, cost),
                    )
                conn.execute(
                    """
                    INSERT INTO usage_logs (
                        user_id, username, filename, file_type, source_language, target_language,
                        translate_images, characters_charged, estimated_cost, ip_address,
                        status, error_message, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        username,
                        filename,
                        file_type,
                        source_language,
                        target_language,
                        1 if translate_images else 0,
                        chars,
                        cost,
                        ip_address,
                        status,
                        error_message[:1000],
                        now,
                    ),
                )
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise
        return self.get_user_quota_summary(user_id) or {}

    def list_usage_logs(
        self,
        username: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if username:
            clauses.append("username LIKE ?")
            params.append(f"%{username.strip()}%")
        if status:
            clauses.append("status = ?")
            params.append(status.strip())
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(min(max(1, int(limit)), 1000))
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM usage_logs {where_sql} ORDER BY id DESC LIMIT ?",
                params,
            ).fetchall()
        return [dict(r) for r in rows]

    def log_login(
        self,
        username: str,
        ip_address: str,
        user_agent: str,
        success: bool,
        reason: str = "",
        user_id: Optional[int] = None,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO login_logs (user_id, username, ip_address, user_agent, success, reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, username, ip_address, user_agent[:300], 1 if success else 0, reason, utc_now_iso()),
            )

    def list_login_logs(self, limit: int = 200) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM login_logs ORDER BY id DESC LIMIT ?",
                (min(max(1, int(limit)), 1000),),
            ).fetchall()
        return [dict(r) for r in rows]

    def cleanup_old_logs(self, retention_days: int) -> dict[str, int]:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=max(1, retention_days))).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self.connect() as conn:
            u_cur = conn.execute("DELETE FROM usage_logs WHERE created_at < ?", (cutoff,))
            l_cur = conn.execute("DELETE FROM login_logs WHERE created_at < ?", (cutoff,))
        return {"deleted_usage_logs": u_cur.rowcount, "deleted_login_logs": l_cur.rowcount}
