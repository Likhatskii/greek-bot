import sqlite3
import json
from datetime import datetime, date, timedelta
from srs import SRS

srs = SRS()


class Database:
    def __init__(self, path: str):
        self.path = path
        self._init()

    def _conn(self):
        return sqlite3.connect(self.path)

    def _init(self):
        with self._conn() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                uid INTEGER PRIMARY KEY,
                level TEXT,
                time_choice TEXT,
                words_per_day INTEGER,
                deadline_days INTEGER,
                streak INTEGER DEFAULT 0,
                last_active TEXT,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS user_words (
                uid INTEGER,
                greek TEXT,
                russian TEXT,
                category TEXT,
                status TEXT DEFAULT 'new',
                easiness REAL DEFAULT 2.5,
                interval INTEGER DEFAULT 1,
                repetitions INTEGER DEFAULT 0,
                next_review TEXT,
                PRIMARY KEY (uid, greek)
            );
            """)

    # ── Users ──────────────────────────────────

    def user_exists(self, uid: int) -> bool:
        with self._conn() as c:
            row = c.execute("SELECT 1 FROM users WHERE uid=?", (uid,)).fetchone()
            return row is not None

    def create_user(self, uid, level, time_choice, wpd, deadline_days):
        today = date.today().isoformat()
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO users VALUES (?,?,?,?,?,0,?,?)",
                (uid, level, time_choice, wpd, deadline_days, today, today)
            )

    def get_words_per_day(self, uid: int) -> int:
        with self._conn() as c:
            row = c.execute("SELECT words_per_day FROM users WHERE uid=?", (uid,)).fetchone()
            return row[0] if row else 10

    def get_user_settings(self, uid: int) -> dict:
        with self._conn() as c:
            row = c.execute(
                "SELECT level, time_choice, words_per_day FROM users WHERE uid=?", (uid,)
            ).fetchone()
            if row:
                return {"level": row[0], "time_choice": row[1], "words_per_day": row[2]}
            return {}

    def update_settings(self, uid: int, time_choice: str, wpd: int):
        with self._conn() as c:
            c.execute(
                "UPDATE users SET time_choice=?, words_per_day=? WHERE uid=?",
                (time_choice, wpd, uid)
            )

    # ── Words ──────────────────────────────────

    def init_user_words(self, uid: int, words: list):
        today = date.today().isoformat()
        with self._conn() as c:
            for w in words:
                c.execute(
                    """INSERT OR IGNORE INTO user_words
                    (uid, greek, russian, category, status, next_review)
                    VALUES (?,?,?,?,'new',?)""",
                    (uid, w["greek"], w["russian"], w.get("category", ""), today)
                )

    def get_new_words(self, uid: int, limit: int) -> list:
        with self._conn() as c:
            rows = c.execute(
                "SELECT greek, russian, category FROM user_words WHERE uid=? AND status='new' LIMIT ?",
                (uid, limit)
            ).fetchall()
            return [{"greek": r[0], "russian": r[1], "category": r[2]} for r in rows]

    def mark_words_learned(self, uid: int, greek_list: list):
        today = date.today().isoformat()
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        with self._conn() as c:
            for g in greek_list:
                c.execute(
                    "UPDATE user_words SET status='learning', next_review=? WHERE uid=? AND greek=?",
                    (today, uid, g)
                )

    def get_due_words(self, uid: int, limit: int = 20) -> list:
        today = date.today().isoformat()
        with self._conn() as c:
            rows = c.execute(
                """SELECT greek, russian, category FROM user_words
                WHERE uid=? AND status IN ('learning','review') AND next_review<=?
                ORDER BY next_review LIMIT ?""",
                (uid, today, limit)
            ).fetchall()
            return [{"greek": r[0], "russian": r[1], "category": r[2]} for r in rows]

    def get_learned_words(self, uid: int, limit: int = 100) -> list:
        with self._conn() as c:
            rows = c.execute(
                """SELECT greek, russian, category FROM user_words
                WHERE uid=? AND status IN ('learning','review','known')
                ORDER BY RANDOM() LIMIT ?""",
                (uid, limit)
            ).fetchall()
            return [{"greek": r[0], "russian": r[1], "category": r[2]} for r in rows]

    def update_srs(self, uid: int, greek: str, rating: int):
        with self._conn() as c:
            row = c.execute(
                "SELECT easiness, interval, repetitions FROM user_words WHERE uid=? AND greek=?",
                (uid, greek)
            ).fetchone()
            if not row:
                return
            ef, interval, reps = row
            new_ef, new_interval, new_reps = srs.update(ef, interval, reps, rating)
            next_review = (date.today() + timedelta(days=new_interval)).isoformat()
            status = "known" if new_reps >= 5 and rating >= 4 else "review"
            c.execute(
                """UPDATE user_words SET easiness=?, interval=?, repetitions=?,
                next_review=?, status=? WHERE uid=? AND greek=?""",
                (new_ef, new_interval, new_reps, next_review, status, uid, greek)
            )

    def get_stats(self, uid: int) -> dict:
        today = date.today().isoformat()
        with self._conn() as c:
            learned = c.execute(
                "SELECT COUNT(*) FROM user_words WHERE uid=? AND status!='new'", (uid,)
            ).fetchone()[0]
            due = c.execute(
                """SELECT COUNT(*) FROM user_words
                WHERE uid=? AND status IN ('learning','review') AND next_review<=?""",
                (uid, today)
            ).fetchone()[0]
            # streak
            row = c.execute("SELECT streak, last_active FROM users WHERE uid=?", (uid,)).fetchone()
            streak = 0
            if row:
                streak = row[0]
                last = row[1]
                if last != today:
                    yesterday = (date.today() - timedelta(days=1)).isoformat()
                    if last == yesterday:
                        streak += 1
                    else:
                        streak = 1
                    c.execute("UPDATE users SET streak=?, last_active=? WHERE uid=?", (streak, today, uid))
        return {"learned": learned, "due_today": due, "streak": streak}

    def reset_progress(self, uid: int, words: list):
        today = date.today().isoformat()
        with self._conn() as c:
            c.execute("DELETE FROM user_words WHERE uid=?", (uid,))
            for w in words:
                c.execute(
                    "INSERT INTO user_words (uid,greek,russian,category,status,next_review) VALUES (?,?,?,?,'new',?)",
                    (uid, w["greek"], w["russian"], w.get("category", ""), today)
                )
            c.execute("UPDATE users SET streak=0 WHERE uid=?", (uid,))
