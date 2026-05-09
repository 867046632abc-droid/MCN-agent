from typing import Any

from .memory_manager import MemoryManager

_manager = MemoryManager()


def load_account_memory(account_id: str) -> dict[str, Any]:
    """Load account memory from local JSON file."""
    return _manager.load(account_id)


def save_account_memory(account_id: str, updates: dict[str, Any]) -> None:
    """Save account memory to local JSON file."""
    _manager.save(account_id, updates)


def get_account_highlights(account_id: str) -> list[str]:
    """Get historical highlights from local JSON memory."""
    return _manager.get_highlights(account_id)
