import json
import logging
import os

import redis

logger = logging.getLogger(__name__)

REDIS_URL      = os.getenv("REDIS_URL", "redis://localhost:6379/0")
PROFILE_TTL    = 7 * 24 * 3600
HIGHLIGHTS_TTL = 7 * 24 * 3600
VIDEOS_TTL     = 3 * 24 * 3600
DEALS_TTL      = 7 * 24 * 3600
MAX_LIST       = 20


class RedisStore:
    _pool: redis.ConnectionPool = None

    @classmethod
    def _client(cls) -> redis.Redis:
        if cls._pool is None:
            cls._pool = redis.ConnectionPool.from_url(
                REDIS_URL, decode_responses=True, max_connections=20
            )
        return redis.Redis(connection_pool=cls._pool)

    @staticmethod
    def _k(account_id: str, field: str) -> str:
        return f"account:{account_id}:{field}"

    def get_profile(self, account_id: str) -> dict | None:
        try:
            raw = self._client().get(self._k(account_id, "profile"))
            return json.loads(raw) if raw else None
        except Exception as e:
            logger.warning("[Redis] get_profile: %s", e)
            return None

    def set_profile(self, account_id: str, data: dict) -> None:
        try:
            self._client().setex(
                self._k(account_id, "profile"),
                PROFILE_TTL,
                json.dumps(data, ensure_ascii=False),
            )
        except Exception as e:
            logger.warning("[Redis] set_profile: %s", e)

    def get_highlights(self, account_id: str) -> list[str]:
        try:
            return self._client().lrange(self._k(account_id, "highlights"), 0, MAX_LIST - 1)
        except Exception as e:
            logger.warning("[Redis] get_highlights: %s", e)
            return []

    def lpush_highlights(self, account_id: str, items: list[str]) -> None:
        if not items:
            return
        try:
            key  = self._k(account_id, "highlights")
            pipe = self._client().pipeline()
            for item in reversed(items):
                pipe.lpush(key, item)
            pipe.ltrim(key, 0, MAX_LIST - 1)
            pipe.expire(key, HIGHLIGHTS_TTL)
            pipe.execute()
        except Exception as e:
            logger.warning("[Redis] lpush_highlights: %s", e)

    def get_recent_videos(self, account_id: str) -> list[dict]:
        try:
            items = self._client().lrange(self._k(account_id, "recent_videos"), 0, MAX_LIST - 1)
            return [json.loads(i) for i in items]
        except Exception as e:
            logger.warning("[Redis] get_recent_videos: %s", e)
            return []

    def lpush_videos(self, account_id: str, items: list[dict]) -> None:
        if not items:
            return
        try:
            key  = self._k(account_id, "recent_videos")
            pipe = self._client().pipeline()
            for item in reversed(items):
                pipe.lpush(key, json.dumps(item, ensure_ascii=False))
            pipe.ltrim(key, 0, MAX_LIST - 1)
            pipe.expire(key, VIDEOS_TTL)
            pipe.execute()
        except Exception as e:
            logger.warning("[Redis] lpush_videos: %s", e)

    def get_brand_deals(self, account_id: str) -> list[dict]:
        try:
            items = self._client().lrange(self._k(account_id, "brand_deals"), 0, MAX_LIST - 1)
            return [json.loads(i) for i in items]
        except Exception as e:
            logger.warning("[Redis] get_brand_deals: %s", e)
            return []

    def lpush_brand_deals(self, account_id: str, items: list[dict]) -> None:
        if not items:
            return
        try:
            key  = self._k(account_id, "brand_deals")
            pipe = self._client().pipeline()
            for item in reversed(items):
                pipe.lpush(key, json.dumps(item, ensure_ascii=False))
            pipe.ltrim(key, 0, MAX_LIST - 1)
            pipe.expire(key, DEALS_TTL)
            pipe.execute()
        except Exception as e:
            logger.warning("[Redis] lpush_brand_deals: %s", e)

    def invalidate(self, account_id: str) -> None:
        try:
            self._client().delete(
                self._k(account_id, "profile"),
                self._k(account_id, "highlights"),
                self._k(account_id, "recent_videos"),
                self._k(account_id, "brand_deals"),
            )
        except Exception as e:
            logger.warning("[Redis] invalidate: %s", e)
