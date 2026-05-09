import logging
import os
from contextlib import contextmanager
from typing import Any

import psycopg2
import psycopg2.pool
from psycopg2.extras import Json, RealDictCursor

logger = logging.getLogger(__name__)

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://mcn_user:mcn_pass@localhost:5432/mcn_db",
)


class PostgresStore:
    _pool: psycopg2.pool.ThreadedConnectionPool = None

    @classmethod
    def _get_pool(cls) -> psycopg2.pool.ThreadedConnectionPool:
        if cls._pool is None:
            cls._pool = psycopg2.pool.ThreadedConnectionPool(
                minconn=2, maxconn=10, dsn=DATABASE_URL
            )
        return cls._pool

    @contextmanager
    def _conn(self):
        pool = self._get_pool()
        conn = pool.getconn()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            pool.putconn(conn)

    # ── account_profiles ──────────────────────────────────────────────────

    def upsert_profile(self, account_id: str, data: dict[str, Any]) -> None:
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO account_profiles
                        (account_id, platform, category, positioning,
                         fans_count, avg_completion_rate, avg_like_rate,
                         user_preferences, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
                    ON CONFLICT (account_id) DO UPDATE SET
                        platform            = EXCLUDED.platform,
                        category            = EXCLUDED.category,
                        positioning         = EXCLUDED.positioning,
                        fans_count          = EXCLUDED.fans_count,
                        avg_completion_rate = EXCLUDED.avg_completion_rate,
                        avg_like_rate       = EXCLUDED.avg_like_rate,
                        user_preferences    = EXCLUDED.user_preferences,
                        updated_at          = NOW()
                    """,
                    (
                        account_id,
                        data.get("platform", "bilibili"),
                        data.get("category", ""),
                        data.get("positioning", ""),
                        data.get("fans_count"),
                        data.get("avg_completion_rate", 0.0),
                        data.get("avg_like_rate", 0.0),
                        Json(data.get("user_preferences", {})),
                    ),
                )

    def load_profile(self, account_id: str) -> dict[str, Any] | None:
        with self._conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    "SELECT * FROM account_profiles WHERE account_id = %s",
                    (account_id,),
                )
                row = cur.fetchone()
                return dict(row) if row else None

    # ── account_highlights ────────────────────────────────────────────────

    def insert_highlights(self, account_id: str, highlights: list[str]) -> None:
        if not highlights:
            return
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO account_highlights (account_id, highlight_text) VALUES (%s, %s)",
                    [(account_id, h) for h in highlights],
                )

    def get_highlights(self, account_id: str, limit: int = 20) -> list[str]:
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT highlight_text FROM account_highlights
                    WHERE account_id = %s ORDER BY recorded_at DESC LIMIT %s
                    """,
                    (account_id, limit),
                )
                return [row[0] for row in cur.fetchall()]

    # ── video_analyses ────────────────────────────────────────────────────

    def insert_video_analyses(self, account_id: str, videos: list[dict]) -> None:
        if not videos:
            return
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO video_analyses
                        (account_id, video_id, video_title, completion_rate,
                         like_rate, fan_growth, play_count, suggestions, raw_metrics)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (account_id, video_id) DO NOTHING
                    """,
                    [
                        (
                            account_id,
                            v.get("video_id", ""),
                            v.get("video_title", v.get("title", "")),
                            v.get("completion_rate", 0.0),
                            v.get("like_rate", 0.0),
                            v.get("fan_growth", 0),
                            v.get("play_count", 0),
                            Json(v.get("suggestions", {})),
                            Json({k: val for k, val in v.items() if k != "suggestions"}),
                        )
                        for v in videos
                    ],
                )

    def get_recent_videos(self, account_id: str, limit: int = 20) -> list[dict]:
        with self._conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT video_id, video_title, completion_rate, like_rate,
                           fan_growth, play_count, suggestions, analyzed_at
                    FROM video_analyses
                    WHERE account_id = %s ORDER BY analyzed_at DESC LIMIT %s
                    """,
                    (account_id, limit),
                )
                return [dict(row) for row in cur.fetchall()]

    # ── brand_cooperations ────────────────────────────────────────────────

    def insert_brand_deals(self, account_id: str, deals: list[dict]) -> None:
        if not deals:
            return
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO brand_cooperations
                        (account_id, brand_name, cooperation_type, status, quoted_price, extra_data)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    [
                        (
                            account_id,
                            d.get("brand_name", ""),
                            d.get("cooperation_type", ""),
                            d.get("status", "unknown"),
                            d.get("quoted_price"),
                            Json({k: v for k, v in d.items()
                                  if k not in ("brand_name", "cooperation_type",
                                               "status", "quoted_price")}),
                        )
                        for d in deals
                    ],
                )

    def get_brand_deals(self, account_id: str, limit: int = 20) -> list[dict]:
        with self._conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT brand_name, cooperation_type, status, quoted_price, recorded_at
                    FROM brand_cooperations
                    WHERE account_id = %s ORDER BY recorded_at DESC LIMIT %s
                    """,
                    (account_id, limit),
                )
                return [dict(row) for row in cur.fetchall()]
