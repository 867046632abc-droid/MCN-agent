"""
Tests for helper functions in main.py.
_classify_intent uses LLM so it is NOT tested here.
Pure Python helpers (_extract_video_input, _pick_recent_video_from_text) are tested.
"""

import sys
import os
import unittest
from unittest.mock import patch, MagicMock

# Patch heavy imports before importing main
_mock_modules = {
    "langgraph": MagicMock(),
    "langgraph.graph": MagicMock(),
    "langchain_openai": MagicMock(),
    "langchain_core": MagicMock(),
    "langchain_core.messages": MagicMock(),
}
for mod, mock in _mock_modules.items():
    sys.modules.setdefault(mod, mock)

# Stub agents / memory / tools so main.py can be imported
sys.modules.setdefault("agents", MagicMock())
sys.modules.setdefault("memory", MagicMock())

# Minimal tools stub
tools_stub = MagicMock()
tools_stub.batch_delete_comments = MagicMock()
tools_stub.get_comments = MagicMock(return_value=[])
tools_stub.get_creator_profile = MagicMock(return_value={})
tools_stub.get_recent_videos = MagicMock(return_value={"videos": []})
tools_stub.get_self_account_info = MagicMock(return_value={})
tools_stub.get_video_data = MagicMock(return_value={"error": "stub"})
tools_stub.add_comment = MagicMock(return_value={"ok": True})
sys.modules.setdefault("tools", tools_stub)
sys.modules.setdefault("tools.draw_png", MagicMock())
sys.modules.setdefault("tools.moderation_config", MagicMock())

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}):
    import importlib
    import main as _main

_extract_video_input = _main._extract_video_input
_pick_recent_video_from_text = _main._pick_recent_video_from_text


SAMPLE_VIDEOS = [
    {"video_id": "BV13h4y1y7kG", "title": "for ya"},
    {"video_id": "BV1ie411F7dX", "title": "幼儿源混剪"},
    {"video_id": "BV1xx4y1z7AB", "title": "第三个视频"},
]


class TestExtractVideoInput(unittest.TestCase):

    def test_full_url(self):
        result = _extract_video_input("https://www.bilibili.com/video/BV13h4y1y7kG")
        self.assertEqual(result, "https://www.bilibili.com/video/BV13h4y1y7kG")

    def test_bare_bv(self):
        result = _extract_video_input("BV13h4y1y7kG")
        self.assertEqual(result, "BV13h4y1y7kG")

    def test_bv_in_sentence(self):
        result = _extract_video_input("帮我分析 BV13h4y1y7kG 这个视频")
        self.assertEqual(result, "BV13h4y1y7kG")

    def test_av_lowercase(self):
        result = _extract_video_input("av123456789")
        self.assertEqual(result, "av123456789")

    def test_av_uppercase(self):
        result = _extract_video_input("AV987654321")
        self.assertEqual(result, "AV987654321")

    def test_url_takes_precedence_over_bv(self):
        text = "https://www.bilibili.com/video/BV13h4y1y7kG"
        result = _extract_video_input(text)
        self.assertTrue(result.startswith("https://"))

    def test_empty_string(self):
        self.assertIsNone(_extract_video_input(""))

    def test_no_match(self):
        self.assertIsNone(_extract_video_input("帮我分析视频"))

    def test_short_bv_no_match(self):
        self.assertIsNone(_extract_video_input("BV123"))


class TestPickRecentVideoFromText(unittest.TestCase):

    def test_arabic_numeral_first(self):
        result = _pick_recent_video_from_text("分析第1个视频", SAMPLE_VIDEOS)
        self.assertEqual(result, "BV13h4y1y7kG")

    def test_arabic_numeral_second(self):
        result = _pick_recent_video_from_text("第2个视频", SAMPLE_VIDEOS)
        self.assertEqual(result, "BV1ie411F7dX")

    def test_chinese_numeral_first(self):
        result = _pick_recent_video_from_text("删除第一个视频的不友善评论", SAMPLE_VIDEOS)
        self.assertEqual(result, "BV13h4y1y7kG")

    def test_chinese_numeral_second(self):
        result = _pick_recent_video_from_text("第二个", SAMPLE_VIDEOS)
        self.assertEqual(result, "BV1ie411F7dX")

    def test_chinese_numeral_third(self):
        result = _pick_recent_video_from_text("第三个视频", SAMPLE_VIDEOS)
        self.assertEqual(result, "BV1xx4y1z7AB")

    def test_title_match(self):
        result = _pick_recent_video_from_text("帮我分析 for ya", SAMPLE_VIDEOS)
        self.assertEqual(result, "BV13h4y1y7kG")

    def test_out_of_range_returns_none(self):
        result = _pick_recent_video_from_text("第10个视频", SAMPLE_VIDEOS)
        self.assertIsNone(result)

    def test_empty_videos_returns_none(self):
        result = _pick_recent_video_from_text("第1个", [])
        self.assertIsNone(result)

    def test_no_match_returns_none(self):
        result = _pick_recent_video_from_text("随便说说", SAMPLE_VIDEOS)
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
