"""Phase 3 vector recall: SQLite-backed bag-of-words cosine over lessons.

We're sandbox-loopback only for LLMs and EC2 has no GPU, so true sentence
embeddings are out of reach. This module gives semantic-ish retrieval beyond
strict tag overlap using a hashing TF-IDF vector built from a lesson's tags,
failure_reasons, takeaway, and direction.

Trade-off: deterministic, pure stdlib, zero install, decent precision against
the tag-overlap baseline; will not capture true paraphrase / cross-lingual
similarity. Swap to real embeddings (e.g. fastembed) when EC2 grows that.

Schema (one SQLite file at data/lesson_index.sqlite3):

  lessons(
    id TEXT PRIMARY KEY,
    symbol TEXT, direction TEXT, horizon TEXT,
    agent_id TEXT, verdict TEXT,
    created_at TEXT, pnl_pct REAL,
    text TEXT,          -- normalised bag-of-words source
    norm REAL,          -- precomputed L2 norm
    payload TEXT        -- full lesson JSON, for hydration
  )
  lesson_tokens(
    lesson_id TEXT, bucket INTEGER, tf REAL,
    PRIMARY KEY(lesson_id, bucket)
  )

Cosine score = sum(tf_query[b] * tf_lesson[b]) / (norm_query * norm_lesson).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
from collections import Counter

_DATA_DIR = os.path.normpath(
    os.path.join(os.path.dirname(__file__), "..", "..", "..", "data")
)
_DEFAULT_DB = os.path.join(_DATA_DIR, "lesson_index.sqlite3")
_DEFAULT_LESSONS = os.path.join(_DATA_DIR, "lessons.jsonl")

_VOCAB_BUCKETS = 2 ** 14
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _bucket(token: str) -> int:
    h = hashlib.blake2s(token.encode("utf-8"), digest_size=4).digest()
    return int.from_bytes(h, "big") % _VOCAB_BUCKETS


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall((text or "").lower())


def _lesson_text(lesson: dict) -> str:
    """Flatten a lesson into the bag-of-words source."""
    parts: list[str] = []
    parts.append(str(lesson.get("symbol") or ""))
    parts.append(str(lesson.get("direction") or ""))
    parts.append(str(lesson.get("horizon") or ""))
    parts.append(str(lesson.get("verdict") or ""))
    parts.extend(lesson.get("tags") or [])
    parts.extend(lesson.get("failure_reasons") or [])
    parts.append(str(lesson.get("takeaway") or ""))
    return " ".join(parts)


def _vectorise(text: str) -> tuple[dict[int, float], float]:
    """Return (bucket -> tf, l2_norm). Uses raw term frequency; cheap and stable."""
    counts = Counter(_tokens(text))
    if not counts:
        return {}, 0.0
    vec: dict[int, float] = {}
    for token, count in counts.items():
        b = _bucket(token)
        vec[b] = vec.get(b, 0.0) + float(count)
    norm = math.sqrt(sum(v * v for v in vec.values()))
    return vec, norm


def _connect(db_path: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS lessons(
            id TEXT PRIMARY KEY,
            symbol TEXT,
            direction TEXT,
            horizon TEXT,
            agent_id TEXT,
            verdict TEXT,
            created_at TEXT,
            pnl_pct REAL,
            text TEXT,
            norm REAL,
            payload TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS lesson_tokens(
            lesson_id TEXT,
            bucket INTEGER,
            tf REAL,
            PRIMARY KEY(lesson_id, bucket)
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_lesson_tokens_bucket "
        "ON lesson_tokens(bucket)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_lessons_symbol_agent "
        "ON lessons(symbol, agent_id)"
    )
    return conn


def upsert_lesson(lesson: dict, db_path: str = _DEFAULT_DB) -> None:
    """Insert or replace a single lesson's row + token vectors."""
    if not lesson.get("id"):
        return
    text = _lesson_text(lesson)
    vec, norm = _vectorise(text)
    conn = _connect(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO lessons "
                "(id, symbol, direction, horizon, agent_id, verdict, "
                " created_at, pnl_pct, text, norm, payload) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    lesson["id"],
                    lesson.get("symbol"),
                    lesson.get("direction"),
                    lesson.get("horizon"),
                    lesson.get("agent_id"),
                    lesson.get("verdict"),
                    lesson.get("created_at"),
                    lesson.get("pnl_pct"),
                    text,
                    norm,
                    json.dumps(lesson, ensure_ascii=False),
                ),
            )
            conn.execute(
                "DELETE FROM lesson_tokens WHERE lesson_id = ?",
                (lesson["id"],),
            )
            conn.executemany(
                "INSERT INTO lesson_tokens(lesson_id, bucket, tf) "
                "VALUES (?,?,?)",
                [(lesson["id"], b, tf) for b, tf in vec.items()],
            )
    finally:
        conn.close()


def rebuild_from_jsonl(jsonl_path: str = _DEFAULT_LESSONS,
                        db_path: str = _DEFAULT_DB) -> int:
    """Wipe the index and re-ingest lessons.jsonl. Returns row count."""
    if os.path.exists(db_path):
        os.remove(db_path)
    if not os.path.exists(jsonl_path):
        return 0
    n = 0
    with open(jsonl_path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                lesson = json.loads(line)
            except json.JSONDecodeError:
                continue
            upsert_lesson(lesson, db_path=db_path)
            n += 1
    return n


def search(query_text: str, symbol: str | None = None,
           agent_id: str | None = None, k: int = 5,
           db_path: str = _DEFAULT_DB) -> list[dict]:
    """Top-k cosine matches. Each result: {score, lesson}.

    Strict coin filter when symbol is set. Optional agent_id filter.
    """
    qvec, qnorm = _vectorise(query_text)
    if qnorm == 0 or not qvec:
        return []
    if not os.path.exists(db_path):
        return []

    buckets = list(qvec.keys())
    placeholders = ",".join("?" for _ in buckets)
    where = []
    params: list = list(buckets)
    if symbol:
        where.append("l.symbol = ?")
        params.append(symbol)
    if agent_id is not None:
        where.append("l.agent_id = ?")
        params.append(agent_id)
    where_sql = (" AND " + " AND ".join(where)) if where else ""

    sql = (
        "SELECT lt.lesson_id, lt.bucket, lt.tf, l.norm "
        "FROM lesson_tokens lt "
        "JOIN lessons l ON l.id = lt.lesson_id "
        "WHERE lt.bucket IN ({})".format(placeholders) + where_sql
    )

    conn = _connect(db_path)
    try:
        rows = conn.execute(sql, params).fetchall()
        if not rows:
            return []

        dot: dict[str, float] = {}
        norms: dict[str, float] = {}
        for lesson_id, bucket, tf, norm in rows:
            dot[lesson_id] = dot.get(lesson_id, 0.0) + qvec[bucket] * tf
            norms[lesson_id] = norm

        scored = []
        for lesson_id, raw in dot.items():
            ln = norms.get(lesson_id) or 0.0
            if ln <= 0:
                continue
            cosine = raw / (qnorm * ln)
            scored.append((cosine, lesson_id))
        scored.sort(reverse=True)
        top = scored[:k]
        if not top:
            return []

        ids = [lid for _, lid in top]
        placeholders2 = ",".join("?" for _ in ids)
        payload_rows = conn.execute(
            "SELECT id, payload FROM lessons WHERE id IN ({})".format(placeholders2),
            ids,
        ).fetchall()
        by_id = {rid: payload for rid, payload in payload_rows}

        out = []
        for cosine, lesson_id in top:
            raw_payload = by_id.get(lesson_id)
            if not raw_payload:
                continue
            try:
                lesson = json.loads(raw_payload)
            except json.JSONDecodeError:
                continue
            out.append({"score": round(cosine, 6), "lesson": lesson})
        return out
    finally:
        conn.close()


def stats(db_path: str = _DEFAULT_DB) -> dict:
    """Counts for diagnostics / dashboard."""
    if not os.path.exists(db_path):
        return {"lessons": 0, "tokens": 0, "db_path": db_path, "exists": False}
    conn = _connect(db_path)
    try:
        total = conn.execute("SELECT COUNT(*) FROM lessons").fetchone()[0]
        tokens = conn.execute("SELECT COUNT(*) FROM lesson_tokens").fetchone()[0]
        per_agent = conn.execute(
            "SELECT agent_id, COUNT(*) FROM lessons "
            "GROUP BY agent_id ORDER BY 2 DESC"
        ).fetchall()
    finally:
        conn.close()
    return {
        "lessons": total,
        "tokens": tokens,
        "per_agent": [{"agent_id": a, "count": n} for a, n in per_agent],
        "db_path": db_path,
        "exists": True,
    }
