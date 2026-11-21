"""Manual review queue for uncertain player matches, stored in SQLite.

Why SQLite and not DuckDB: reviewers (you + interns, via the CLI or the Streamlit Review page)
write decisions while the pipeline may be running. DuckDB allows one writer process; SQLite in
WAL mode handles several small concurrent writers safely. The pipeline reads the decisions on
its next run:
  approved -> identity accepted (method 'manual', confidence 1.0)
  rejected -> that candidate is never auto-accepted again for that player
"""

from __future__ import annotations

import csv
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

VALID_STATUS = {"pending", "approved", "rejected"}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class ReviewQueue:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with closing(self._connect()) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS review_items (
                    player_key      TEXT NOT NULL,
                    wikidata_qid    TEXT NOT NULL,
                    player_name     TEXT,
                    candidate_label TEXT,
                    score           REAL,
                    evidence        TEXT,
                    status          TEXT NOT NULL DEFAULT 'pending',
                    decided_by      TEXT,
                    decided_at      TEXT,
                    note            TEXT,
                    created_at      TEXT NOT NULL,
                    updated_at      TEXT NOT NULL,
                    PRIMARY KEY (player_key, wikidata_qid)
                )""")
            db.execute("CREATE INDEX IF NOT EXISTS ix_review_status ON review_items(status, score)")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=30000")
        db.row_factory = sqlite3.Row
        return db

    # --- pipeline side ------------------------------------------------------------------------
    def add_pending(self, player_key: str, qid: str, *, player_name: str, label: str | None,
                    score: float, evidence: dict) -> None:
        """Insert, or refresh score/evidence, but NEVER overwrite a human decision."""
        now = _now()
        with closing(self._connect()) as db, db:
            db.execute("""
                INSERT INTO review_items (player_key, wikidata_qid, player_name, candidate_label,
                                          score, evidence, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?)
                ON CONFLICT (player_key, wikidata_qid) DO UPDATE SET
                    score = excluded.score, evidence = excluded.evidence,
                    candidate_label = excluded.candidate_label, updated_at = excluded.updated_at
                WHERE review_items.status = 'pending'
            """, [player_key, qid, player_name, label, score, json.dumps(evidence), now, now])

    def decisions(self) -> dict[tuple[str, str], str]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT player_key, wikidata_qid, status FROM review_items WHERE status <> 'pending'"
            ).fetchall()
        return {(r["player_key"], r["wikidata_qid"]): r["status"] for r in rows}

    # --- reviewer side ------------------------------------------------------------------------
    def decide(self, player_key: str, qid: str, status: str, *, by: str, note: str | None = None) -> None:
        if status not in {"approved", "rejected"}:
            raise ValueError(f"status must be approved/rejected, got {status!r}")
        now = _now()
        with closing(self._connect()) as db, db:
            db.execute("""
                INSERT INTO review_items (player_key, wikidata_qid, status, decided_by, decided_at,
                                          note, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (player_key, wikidata_qid) DO UPDATE SET
                    status = excluded.status, decided_by = excluded.decided_by,
                    decided_at = excluded.decided_at, note = excluded.note,
                    updated_at = excluded.updated_at
            """, [player_key, qid, status, by, now, note, now, now])
            if status == "approved":  # one identity per player: close the other open candidates
                db.execute("""
                    UPDATE review_items SET status = 'rejected', decided_by = ?, decided_at = ?,
                           note = 'auto: another candidate approved', updated_at = ?
                    WHERE player_key = ? AND wikidata_qid <> ? AND status = 'pending'
                """, [by, now, now, player_key, qid])

    def list(self, status: str = "pending", limit: int = 50) -> list[dict]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT * FROM review_items WHERE status = ? ORDER BY score DESC, player_name LIMIT ?",
                [status, limit],
            ).fetchall()
        return [dict(r) for r in rows]

    def counts(self) -> dict[str, int]:
        with closing(self._connect()) as db:
            return {r[0]: r[1] for r in db.execute(
                "SELECT status, count(*) FROM review_items GROUP BY status").fetchall()}

    def export_csv(self, path: Path, status: str = "pending") -> int:
        rows = self.list(status, limit=1_000_000)
        cols = ["player_key", "player_name", "wikidata_qid", "candidate_label", "score",
                "status", "note"]
        with path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        return len(rows)

    def import_csv(self, path: Path, *, by: str) -> int:
        """Apply rows whose status column was edited to approved/rejected (e.g. in Excel)."""
        n = 0
        with path.open(newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                st = (row.get("status") or "").strip().lower()
                if st in {"approved", "rejected"}:
                    self.decide(row["player_key"], row["wikidata_qid"], st, by=by,
                                note=row.get("note") or None)
                    n += 1
        return n
