from pathlib import Path
from typing import List

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None


_DEFAULT_KEYWORDS: List[str] = []


def get_unfriendly_keywords() -> List[str]:
    """
    从 config/moderation.yaml 读取不友善评论关键词。
    """
    if yaml is None:
        return _DEFAULT_KEYWORDS

    config_path = Path(__file__).resolve().parent.parent / "config" / "moderation.yaml"
    if not config_path.exists():
        return _DEFAULT_KEYWORDS

    try:
        content = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except Exception:
        return _DEFAULT_KEYWORDS

    words = ((content.get("moderation") or {}).get("unfriendly_keywords") or [])
    if not isinstance(words, list):
        return _DEFAULT_KEYWORDS

    cleaned = [str(w).strip().lower() for w in words if str(w).strip()]
    return cleaned or _DEFAULT_KEYWORDS
