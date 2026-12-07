"""SQLite queue and OS-released worker lock; no automatic retries for uncertain POSTs."""

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3


@contextmanager
def worker_lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            import fcntl
        except ImportError:
            import msvcrt
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise ValueError("Another worker is already using this state directory") from exc
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("Another worker is already using this state directory") from exc
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS days (day TEXT PRIMARY KEY, signature TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs (
                day TEXT NOT NULL, slot INTEGER NOT NULL, scheduled_at REAL NOT NULL,
                payload TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                error TEXT, updated_at REAL,
                PRIMARY KEY(day, slot)
            );
            CREATE INDEX IF NOT EXISTS jobs_due ON jobs(status, scheduled_at);
        """)

    def close(self):
        self.db.close()

    def recover(self, now):
        with self.db:
            self.db.execute("UPDATE jobs SET status='uncertain', error='Worker stopped during submission', updated_at=? WHERE status='sending'", (now,))

    def day_signature(self, day):
        result = self.db.execute("SELECT signature FROM days WHERE day=?", (day,)).fetchone()
        return result[0] if result else None

    def plan(self, day, signature, jobs):
        existing = self.day_signature(day)
        if existing is not None:
            if existing != signature:
                raise ValueError("Today's schedule/config changed. Restore it or start the new settings tomorrow; the daily plan cannot be reset")
            return
        with self.db:
            self.db.execute("INSERT INTO days(day, signature) VALUES (?, ?)", (day, signature))
            self.db.executemany("INSERT INTO jobs(day, slot, scheduled_at, payload) VALUES (?, ?, ?, ?)",
                                [(day, slot, at, json.dumps(payload)) for slot, at, payload in jobs])

    def expire(self, now, lateness):
        with self.db:
            self.db.execute("UPDATE jobs SET status='skipped', error='Missed scheduled slot', updated_at=? WHERE status='pending' AND scheduled_at < ?", (now, now - lateness))
            self.db.execute("""UPDATE jobs SET status='skipped', error='Superseded missed slot; no catch-up burst', updated_at=?
                WHERE status='pending' AND scheduled_at <
                (SELECT MAX(scheduled_at) FROM jobs WHERE status='pending' AND scheduled_at<=?)""", (now, now))

    def due(self, now):
        return self.db.execute("SELECT * FROM jobs WHERE status='pending' AND scheduled_at<=? ORDER BY scheduled_at LIMIT 1", (now,)).fetchone()

    def next_time(self):
        row = self.db.execute("SELECT MIN(scheduled_at) FROM jobs WHERE status='pending'").fetchone()
        return row[0]

    def mark(self, job, status, now, error=None):
        with self.db:
            self.db.execute("UPDATE jobs SET status=?, error=?, updated_at=? WHERE day=? AND slot=?", (status, error, now, job["day"], job["slot"]))

    def problems(self):
        return self.db.execute("SELECT day, slot, status, error FROM jobs WHERE status IN ('uncertain', 'rejected') ORDER BY scheduled_at").fetchall()

    def summary(self):
        return [dict(row) for row in self.db.execute("SELECT day, status, COUNT(*) AS count FROM jobs GROUP BY day, status ORDER BY day, status")]

    def export(self):
        return [dict(row) | {"payload": json.loads(row["payload"])} for row in self.db.execute("SELECT * FROM jobs ORDER BY scheduled_at")]

    def resolve(self, day, slot, status, now):
        with self.db:
            cursor = self.db.execute("UPDATE jobs SET status=?, error='Manually reconciled by operator', updated_at=? WHERE day=? AND slot=? AND status IN ('uncertain', 'rejected')", (status, now, day, slot))
            if cursor.rowcount != 1:
                raise ValueError("No uncertain/rejected job matches that day and slot")
