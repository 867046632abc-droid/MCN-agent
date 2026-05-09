"""
Tests for tools/bilibili_unofficial_api.py.
All network calls are mocked with unittest.mock.
"""

import sys
import os
import types
import importlib.util
import unittest
from unittest.mock import patch, MagicMock

_ROOT = os.path.join(os.path.dirname(__file__), "..")
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

# Ensure the real tools package (not the MagicMock stub from test_routing) is loaded
# before importing bilibili_unofficial_api.
_tools_path = os.path.join(_ROOT, "tools")

def _ensure_real_tools_package():
    """Replace any MagicMock stub for 'tools' with the real package."""
    # Build a real package module pointing at tools/
    pkg = types.ModuleType("tools")
    pkg.__path__ = [_tools_path]
    pkg.__package__ = "tools"
    pkg.__spec__ = importlib.util.spec_from_file_location(
        "tools", os.path.join(_tools_path, "__init__.py"),
        submodule_search_locations=[_tools_path],
    )
    sys.modules["tools"] = pkg

    # Stub benchmark_data to avoid side effects
    bd_stub = types.ModuleType("tools.benchmark_data")
    bd_stub.get_benchmark_videos = lambda category, n=3: []
    sys.modules["tools.benchmark_data"] = bd_stub

_ensure_real_tools_package()

from tools.bilibili_unofficial_api import (
    _clean_cookie_value,
    _extract_bvid_or_aid,
    get_video_data,
    get_comments,
)


def _make_resp(json_data=None, status=200, raises_json=False):
    """Helper: build a mock requests.Response."""
    resp = MagicMock()
    resp.status_code = status
    if raises_json:
        resp.json.side_effect = ValueError("not json")
    else:
        resp.json.return_value = json_data or {}
    return resp


# ---------------------------------------------------------------------------
# _clean_cookie_value
# ---------------------------------------------------------------------------

class TestCleanCookieValue(unittest.TestCase):

    def test_strips_whitespace(self):
        self.assertEqual(_clean_cookie_value("  abc  "), "abc")

    def test_strips_single_quotes(self):
        self.assertEqual(_clean_cookie_value("'abc'"), "abc")

    def test_strips_double_quotes(self):
        self.assertEqual(_clean_cookie_value('"abc"'), "abc")

    def test_removes_inline_comment(self):
        self.assertEqual(_clean_cookie_value("mytoken #注释"), "mytoken")

    def test_removes_non_ascii(self):
        # Chinese chars are non-ASCII, should be stripped
        result = _clean_cookie_value("abc中文def")
        self.assertEqual(result, "abcdef")

    def test_empty_string(self):
        self.assertEqual(_clean_cookie_value(""), "")

    def test_none_like_empty(self):
        self.assertEqual(_clean_cookie_value(None), "")

    def test_valid_sessdata_unchanged(self):
        token = "abc123%2Cdef456%2C789"
        self.assertEqual(_clean_cookie_value(token), token)

    def test_url_encoded_value_preserved(self):
        val = "ba3c77f6%2C1793107826%2C44289"
        self.assertEqual(_clean_cookie_value(val), val)


# ---------------------------------------------------------------------------
# _extract_bvid_or_aid
# ---------------------------------------------------------------------------

class TestExtractBvIdOrAid(unittest.TestCase):

    def test_bv_id_bare(self):
        result = _extract_bvid_or_aid("BV13h4y1y7kG")
        self.assertEqual(result, {"bvid": "BV13h4y1y7kG"})

    def test_bv_id_in_url(self):
        result = _extract_bvid_or_aid("https://www.bilibili.com/video/BV13h4y1y7kG")
        self.assertEqual(result, {"bvid": "BV13h4y1y7kG"})

    def test_av_lowercase(self):
        result = _extract_bvid_or_aid("av123456")
        self.assertEqual(result, {"aid": 123456})

    def test_av_uppercase(self):
        result = _extract_bvid_or_aid("AV789")
        self.assertEqual(result, {"aid": 789})

    def test_pure_digit_string(self):
        result = _extract_bvid_or_aid("12345678")
        self.assertEqual(result, {"aid": 12345678})

    def test_fallback_unknown_string(self):
        # unknown strings fall back to bvid pass-through
        result = _extract_bvid_or_aid("some_random_text")
        self.assertIn("bvid", result)

    def test_empty_string_fallback(self):
        result = _extract_bvid_or_aid("")
        self.assertIn("bvid", result)


# ---------------------------------------------------------------------------
# get_video_data (mocked network)
# ---------------------------------------------------------------------------

_FAKE_VIEW_RESPONSE = {
    "code": 0,
    "data": {
        "bvid": "BV13h4y1y7kG",
        "aid": 111111111,
        "title": "测试视频标题",
        "desc": "这是视频简介",
        "tname": "生活",
        "pubdate": 1700000000,
        "owner": {"mid": 999, "name": "测试UP主"},
        "stat": {
            "view": 50000,
            "like": 2500,
            "reply": 300,
            "share": 100,
        },
    },
}


class TestGetVideoData(unittest.TestCase):

    @patch("tools.bilibili_unofficial_api.requests.get")
    def test_success_returns_expected_fields(self, mock_get):
        mock_get.return_value = _make_resp(_FAKE_VIEW_RESPONSE)
        result = get_video_data("BV13h4y1y7kG")

        self.assertNotIn("error", result)
        self.assertEqual(result["video_id"], "BV13h4y1y7kG")
        self.assertEqual(result["aid"], 111111111)
        self.assertEqual(result["title"], "测试视频标题")
        self.assertEqual(result["play_count"], 50000)
        self.assertEqual(result["like_count"], 2500)
        self.assertEqual(result["comment_count"], 300)
        self.assertAlmostEqual(result["like_rate"], 0.05, places=3)
        self.assertIsNone(result["completion_rate"])
        self.assertIsNone(result["fan_growth"])
        self.assertIn("_data_note", result)

    @patch("tools.bilibili_unofficial_api.requests.get")
    def test_api_error_code_propagated(self, mock_get):
        mock_get.return_value = _make_resp({"code": -404, "message": "啥也没有", "data": None})
        result = get_video_data("BV_not_exist")
        self.assertIn("error", result)
        self.assertIn("-404", result["error"])

    @patch("tools.bilibili_unofficial_api.requests.get")
    def test_non_json_response_returns_error(self, mock_get):
        mock_get.return_value = _make_resp(raises_json=True, status=412)
        result = get_video_data("BVxxxx")
        self.assertIn("error", result)
        self.assertIn("412", result["error"])

    @patch("tools.bilibili_unofficial_api.requests.get")
    def test_zero_play_count_no_division_error(self, mock_get):
        resp_data = {
            "code": 0,
            "data": {
                "bvid": "BVtest",
                "aid": 1,
                "title": "零播放",
                "desc": "",
                "tname": "未知",
                "pubdate": 0,
                "owner": {"mid": 1, "name": "x"},
                "stat": {"view": 0, "like": 0, "reply": 0, "share": 0},
            },
        }
        mock_get.return_value = _make_resp(resp_data)
        result = get_video_data("BVtest")
        self.assertEqual(result["like_rate"], 0.0)

    @patch("tools.bilibili_unofficial_api.requests.get")
    def test_network_exception_returns_error(self, mock_get):
        import requests as req_lib
        mock_get.side_effect = req_lib.ConnectionError("timeout")
        result = get_video_data("BV13h4y1y7kG")
        self.assertIn("error", result)


# ---------------------------------------------------------------------------
# get_comments (mocked network, pagination)
# ---------------------------------------------------------------------------

def _comment_reply_page(count=5, pn=1, total=5):
    replies = [
        {
            "rpid": pn * 100 + i,
            "content": {"message": f"评论{pn}-{i}"},
            "like": i,
            "ctime": 1700000000 + i,
        }
        for i in range(count)
    ]
    return {
        "code": 0,
        "data": {
            "replies": replies,
            "page": {"count": total, "num": pn, "size": 20},
        },
    }


class TestGetComments(unittest.TestCase):

    @patch("tools.bilibili_unofficial_api.requests.get")
    def test_returns_list_of_comments(self, mock_get):
        # First call: resolve aid (view API)
        view_resp = _make_resp(_FAKE_VIEW_RESPONSE)
        # Second call: comment page
        comment_resp = _make_resp(_comment_reply_page(count=3, total=3))
        mock_get.side_effect = [view_resp, comment_resp]

        result = get_comments("BV13h4y1y7kG", limit=10)
        self.assertEqual(len(result), 3)
        self.assertIn("comment_id", result[0])
        self.assertIn("content", result[0])
        self.assertIn("likes", result[0])

    @patch("tools.bilibili_unofficial_api.requests.get")
    def test_returns_empty_on_aid_resolution_failure(self, mock_get):
        mock_get.return_value = _make_resp({"code": -404, "message": "not found", "data": None})
        result = get_comments("BV_bad", limit=10)
        self.assertEqual(result, [])

    @patch("tools.bilibili_unofficial_api.requests.get")
    def test_limit_respected(self, mock_get):
        view_resp = _make_resp(_FAKE_VIEW_RESPONSE)
        # Page 1: 20 comments, total 100
        page1 = _comment_reply_page(count=20, pn=1, total=100)
        # Page 2: 5 comments (only 5 more needed to reach limit=25)
        page2 = _comment_reply_page(count=20, pn=2, total=100)
        mock_get.side_effect = [view_resp, _make_resp(page1), _make_resp(page2)]
        result = get_comments("BV13h4y1y7kG", limit=25)
        self.assertLessEqual(len(result), 25)


if __name__ == "__main__":
    unittest.main()
