"""
当平台 API 无法直接提供“同类爆款参考”时使用的补充数据。
"""

from typing import Dict, List, Any

_BENCHMARK_DB: Dict[str, List[Dict[str, Any]]] = {
    "生活方式": [
        {
            "title": "月薪8千在上海的真实生活",
            "completion_rate": 0.58,
            "like_rate": 0.065,
            "hook_type": "直接亮出账单数字",
            "key_feature": "开头3秒展示冲突性数据，结尾CTA明确",
        },
        {
            "title": "北漂5年了，我攒了多少钱",
            "completion_rate": 0.54,
            "like_rate": 0.072,
            "hook_type": "悬念式提问",
            "key_feature": "强共鸣标题，配合个人经历叙事",
        },
        {
            "title": "打工人必知的10个省钱技巧",
            "completion_rate": 0.62,
            "like_rate": 0.058,
            "hook_type": "数字列举型",
            "key_feature": "条目清晰，每条有截图证据，评论区互动率高",
        },
    ],
}


def get_benchmark_videos(category: str, n: int = 3) -> List[Dict[str, Any]]:
    return _BENCHMARK_DB.get(category, [])[:n]
