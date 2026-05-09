"""
Simple JSON-file memory store.

Storage path:
    memory/accounts/<account_id>.json
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_LIST_FIELDS = {"historical_highlights", "recent_video_history", "past_brand_deals"}
_MAX_LIST = 20

_DEFAULT_PROFILE: dict[str, Any] = {
    "platform": "bilibili",
    "category": "未知",
    "positioning": "创作者",
    "fans_count": None,
    "avg_completion_rate": 0.0,
    "avg_like_rate": 0.0,
    "historical_highlights": [],
    "recent_video_history": [],
    "past_brand_deals": [],
    "user_preferences": {"suggestion_style": "direct"},
    "last_updated": "",
}


class MemoryManager:
    def __init__(self) -> None:
        self._base_dir = Path(__file__).resolve().parent / "accounts"
        self._base_dir.mkdir(parents=True, exist_ok=True)

    def load(self, account_id: str) -> dict[str, Any]:
        account_id = self._normalize_account_id(account_id)
        path = self._account_file(account_id)
        data: dict[str, Any] = {}

        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    logger.warning("[Memory] invalid json root for %s, reset to default", path.name)
                    data = {}
            except Exception as e:
                logger.warning("[Memory] load failed for %s: %s", path.name, e)
                data = {}

        merged = {**_DEFAULT_PROFILE, **data, "account_id": account_id}
        merged["historical_highlights"] = self._coerce_list(merged.get("historical_highlights"), str)
        merged["recent_video_history"] = self._coerce_dict_list(merged.get("recent_video_history"))
        merged["past_brand_deals"] = self._coerce_dict_list(merged.get("past_brand_deals"))
        merged["user_preferences"] = (
            merged["user_preferences"] if isinstance(merged.get("user_preferences"), dict) else {}
        )
        return merged

    def save(self, account_id: str, updates: dict[str, Any]) -> None:
        account_id = self._normalize_account_id(account_id)
        current = self.load(account_id)

        scalars = {k: v for k, v in updates.items() if k not in _LIST_FIELDS}
        if scalars:
            current.update(scalars)

        highlights = self._coerce_list(updates.get("historical_highlights"), str)
        videos = self._coerce_dict_list(updates.get("recent_video_history"))
        deals = self._coerce_dict_list(updates.get("past_brand_deals"))

        if highlights:
            current["historical_highlights"] = (current.get("historical_highlights", []) + highlights)[-_MAX_LIST:]
        if videos:
            current["recent_video_history"] = (current.get("recent_video_history", []) + videos)[-_MAX_LIST:]
        if deals:
            current["past_brand_deals"] = (current.get("past_brand_deals", []) + deals)[-_MAX_LIST:]

        current["account_id"] = account_id
        current["last_updated"] = datetime.now().isoformat(timespec="seconds")

        try:
            path = self._account_file(account_id)
            payload = self._json_safe(current)
            path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as e:
            logger.error("[Memory] save failed for %s: %s", account_id, e)

    def get_highlights(self, account_id: str) -> list[str]:
        memory = self.load(account_id)
        return self._coerce_list(memory.get("historical_highlights"), str)

    def _account_file(self, account_id: str) -> Path:
        return self._base_dir / f"{account_id}.json"

    @staticmethod
    def _normalize_account_id(account_id: str) -> str:
        raw = (account_id or "").strip()
        if not raw:
            return "my_account"
        raw = re.sub(r'[<>:"/\\|?*\x00-\x1F]', "_", raw)
        raw = re.sub(r"\s+", "_", raw)
        return raw[:64] or "my_account"

    @staticmethod
    def _coerce_list(value: Any, item_type: type) -> list:
        if not isinstance(value, list):
            return []
        return [item for item in value if isinstance(item, item_type)]

    @staticmethod
    def _coerce_dict_list(value: Any) -> list[dict[str, Any]]:
        if not isinstance(value, list):
            return []
        return [item for item in value if isinstance(item, dict)]

    @classmethod
    def _json_safe(cls, value: Any) -> Any:
        if isinstance(value, bytes):
            try:
                return value.decode("utf-8")
            except UnicodeDecodeError:
                return value.decode("utf-8", errors="replace")
        if isinstance(value, dict):
            return {str(k): cls._json_safe(v) for k, v in value.items()}
        if isinstance(value, list):
            return [cls._json_safe(v) for v in value]
        if isinstance(value, tuple):
            return [cls._json_safe(v) for v in value]
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        return str(value)
