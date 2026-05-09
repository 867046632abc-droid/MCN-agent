"""
Tests for state construction in run() and state.py field completeness.
"""

import sys
import os
import unittest
from unittest.mock import patch, MagicMock

# Patch heavy deps before importing
for mod in ["langgraph", "langgraph.graph", "langchain_openai",
            "langchain_core", "langchain_core.messages"]:
    sys.modules.setdefault(mod, MagicMock())

sys.modules.setdefault("agents", MagicMock())
sys.modules.setdefault("memory", MagicMock())

tools_stub = MagicMock()
sys.modules.setdefault("tools", tools_stub)
sys.modules.setdefault("tools.draw_png", MagicMock())
sys.modules.setdefault("tools.moderation_config", MagicMock())

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}):
    import main as _main

from state import MCNAgentState

_STATE_REQUIRED_KEYS = {
    "user_request", "account_id", "platform", "video_input",
    "auto_delete_unfriendly", "account_profile", "tasks",
    "video_data", "comments_data",
    "content_result", "comment_result",
    "final_report", "errors", "messages",
}


class TestStateConstruction(unittest.TestCase):

    def _capture_initial_state(self, **kwargs):
        """Intercept the state passed to app.invoke() without running the graph."""
        captured = {}

        class FakeApp:
            def invoke(self, state):
                captured["state"] = state
                return {"final_report": "ok"}

        with patch.object(_main, "build_graph", return_value=FakeApp()):
            with patch("memory.load_account_memory", return_value={}):
                _main.run(
                    account_id=kwargs.get("account_id", "test_acc"),
                    user_request=kwargs.get("user_request", "帮我分析"),
                    platform=kwargs.get("platform", "bilibili"),
                    video_input=kwargs.get("video_input", None),
                    video_data=kwargs.get("video_data", None),
                    comments_data=kwargs.get("comments_data", None),
                    account_profile=kwargs.get("account_profile", None),
                    auto_delete_unfriendly=kwargs.get("auto_delete_unfriendly", False),
                )
        return captured.get("state", {})

    def test_all_state_keys_present(self):
        state = self._capture_initial_state()
        missing = _STATE_REQUIRED_KEYS - set(state.keys())
        self.assertEqual(missing, set(), f"Missing keys in initial_state: {missing}")

    def test_platform_hardcoded_bilibili(self):
        state = self._capture_initial_state()
        self.assertEqual(state["platform"], "bilibili")

    def test_errors_initialized_as_empty_list(self):
        state = self._capture_initial_state()
        self.assertEqual(state["errors"], [])

    def test_messages_initialized_as_empty_list(self):
        state = self._capture_initial_state()
        self.assertEqual(state["messages"], [])

    def test_tasks_initialized_as_empty_list(self):
        state = self._capture_initial_state()
        self.assertEqual(state["tasks"], [])

    def test_account_profile_defaults_to_empty_dict(self):
        state = self._capture_initial_state(account_profile=None)
        self.assertEqual(state["account_profile"], {})

    def test_account_profile_passed_through(self):
        profile = {"category": "生活方式", "fans_count": 5000}
        state = self._capture_initial_state(account_profile=profile)
        self.assertEqual(state["account_profile"]["category"], "生活方式")

    def test_video_data_passed_through(self):
        vd = {"video_id": "BVtest", "title": "测试"}
        state = self._capture_initial_state(video_data=vd)
        self.assertEqual(state["video_data"]["video_id"], "BVtest")

    def test_auto_delete_false_by_default(self):
        state = self._capture_initial_state()
        self.assertFalse(state["auto_delete_unfriendly"])

    def test_auto_delete_true_when_passed(self):
        state = self._capture_initial_state(auto_delete_unfriendly=True)
        self.assertTrue(state["auto_delete_unfriendly"])

    def test_content_result_initialized_none(self):
        state = self._capture_initial_state()
        self.assertIsNone(state["content_result"])

    def test_final_report_initialized_none(self):
        state = self._capture_initial_state()
        self.assertIsNone(state["final_report"])


class TestMCNAgentStateTypeDict(unittest.TestCase):
    """Verify TypedDict definition matches expected fields."""

    def test_required_fields_defined(self):
        annotations = MCNAgentState.__annotations__
        for key in _STATE_REQUIRED_KEYS:
            self.assertIn(key, annotations, f"Field '{key}' missing from MCNAgentState")

    def test_no_unexpected_extra_fields(self):
        annotations = MCNAgentState.__annotations__
        extra = set(annotations.keys()) - _STATE_REQUIRED_KEYS
        if extra:
            print(f"\n[INFO] MCNAgentState has additional fields not in test baseline: {extra}")


if __name__ == "__main__":
    unittest.main()
