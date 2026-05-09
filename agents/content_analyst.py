"""
内容分析子 Agent — 分析视频流量数据，输出 3 类建议（涨粉/转化/人设）。
"""

import json
import os
from typing import Dict, Any

from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage

from state import MCNAgentState
from prompts import CONTENT_ANALYST_SYSTEM, CONTENT_ANALYST_HUMAN
from tools import get_video_data, get_benchmark_videos

_MODEL = os.getenv("ANALYST_MODEL", "gpt-4o")


def _format_benchmarks(benchmarks: list) -> str:
    lines = []
    for i, b in enumerate(benchmarks, 1):
        lines.append(
            f"{i}. 《{b['title']}》完播率{b['completion_rate']:.0%} / "
            f"点赞率{b['like_rate']:.1%} / Hook类型：{b.get('hook_type', '-')} / "
            f"亮点：{b.get('key_feature', '-')}"
        )
    return "\n".join(lines) if lines else "暂无爆款参考数据"


def content_analyst_node(state: MCNAgentState) -> Dict[str, Any]:
    """视频内容分析节点。若 content_analysis 不在 tasks 中则跳过。"""
    if "content_analysis" not in state.get("tasks", []):
        print("\n[ContentAnalyst] 跳过（不在本次任务列表中）")
        return {}

    print("\n[ContentAnalyst] 开始视频分析...")

    # 优先使用 state 中已有的视频数据；无数据时尝试用 video_input 拉取
    video_data = state.get("video_data")
    if not video_data:
        video_input = state.get("video_input")
        if video_input:
            video_data = get_video_data(video_input)
            print(f"  → 已根据输入链接自动拉取视频：{video_data.get('title', '未知')}")

    if not video_data:
        return {
            "content_result": {"error": "无视频数据"},
            "errors": ["ContentAnalyst: 缺少视频数据，无法分析"],
        }

    if "error" in video_data:
        return {
            "content_result": {"error": video_data["error"]},
            "errors": [f"ContentAnalyst: {video_data['error']}"],
        }

    category = state.get("account_profile", {}).get("category", "生活方式")
    benchmarks = get_benchmark_videos(category, n=3)

    profile = state.get("account_profile", {})

    # completion_rate / fan_growth 为非公开字段，Bilibili 公开接口暂不提供
    cr = video_data.get("completion_rate")
    fg = video_data.get("fan_growth")
    completion_rate_str = f"{cr:.0%}" if cr is not None else "暂无数据"
    fan_growth_str      = str(fg)     if fg is not None else "暂无数据"

    # 附加数据说明（如有）
    data_note = video_data.get("_data_note", "")
    note_line = f"\n数据说明：{data_note}" if data_note else ""

    human_text = CONTENT_ANALYST_HUMAN.format(
        category=profile.get("category", "未知"),
        positioning=profile.get("positioning", "未知"),
        avg_completion_rate=f"{profile.get('avg_completion_rate', 0):.0%}",
        avg_like_rate=f"{profile.get('avg_like_rate', 0):.1%}",
        fans_count=profile.get("fans_count", 0),
        title=video_data.get("title", "未知"),
        cover_desc=video_data.get("cover_desc", "未知"),
        play_count=f"{video_data.get('play_count', 0):,}",
        completion_rate=completion_rate_str,
        benchmark_completion_rate=f"{video_data.get('benchmark_completion_rate', 0.35):.0%}",
        like_rate=f"{video_data.get('like_rate', 0):.1%}",
        benchmark_like_rate=f"{video_data.get('benchmark_like_rate', 0.04):.1%}",
        fan_growth=fan_growth_str,
        benchmark_summary=_format_benchmarks(benchmarks),
    ) + note_line

    llm = ChatOpenAI(model=_MODEL, temperature=0.2, max_tokens=512)
    response = llm.invoke(
        [SystemMessage(content=CONTENT_ANALYST_SYSTEM), HumanMessage(content=human_text)],
    )

    raw = response.content.strip()
    try:
        start = raw.find("{")
        end = raw.rfind("}") + 1
        result = json.loads(raw[start:end])
    except (json.JSONDecodeError, ValueError):
        result = {"raw_output": raw, "parse_error": "JSON 解析失败，已保留原始输出"}

    print("  → 视频分析完成")
    return {
        "video_data": video_data,
        "content_result": result,
        "messages": [HumanMessage(content=human_text), AIMessage(content=raw)],
    }
