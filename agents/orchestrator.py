"""
主 Agent（Orchestrator）— 包含两个节点：
  1. parse_intent_node：解析用户意图，确定任务路由
  2. aggregate_node：整合所有子 Agent 输出，生成最终报告
"""

import json
import os
from typing import Dict, Any
from datetime import date

from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage

from state import MCNAgentState
from prompts import ORCHESTRATOR_SYSTEM, ORCHESTRATOR_HUMAN, AGGREGATOR_SYSTEM, AGGREGATOR_HUMAN

_MODEL_ROUTER = os.getenv("ROUTER_MODEL", "gpt-4o-mini")
_MODEL_AGGREGATOR = os.getenv("AGGREGATOR_MODEL", "gpt-4o")


def _summarize_profile(profile: Dict[str, Any]) -> str:
    """将账号 profile 压缩为简短描述，注入 Prompt。"""
    highlights = profile.get("historical_highlights", [])
    highlight_text = ""
    if highlights:
        latest = highlights[-1]
        highlight_text = f"\n- 历史亮点：{latest.get('note', '')}"

    return (
        f"平台：{profile.get('platform', '未知')} | "
        f"领域：{profile.get('category', '未知')} | "
        f"定位：{profile.get('positioning', '未知')} | "
        f"粉丝：{profile.get('fans_count', 0)} | "
        f"均完播率：{profile.get('avg_completion_rate', 0):.0%}"
        f"{highlight_text}"
    )


def parse_intent_node(state: MCNAgentState) -> Dict[str, Any]:
    """解析用户意图，返回 tasks 列表和执行模式。"""
    print("\n[Orchestrator] 解析用户意图...")

    llm = ChatOpenAI(model=_MODEL_ROUTER, temperature=0, max_tokens=256)

    profile_summary = _summarize_profile(state.get("account_profile", {}))
    human_text = ORCHESTRATOR_HUMAN.format(
        account_profile_summary=profile_summary,
        user_request=state["user_request"],
    )

    response = llm.invoke(
        [SystemMessage(content=ORCHESTRATOR_SYSTEM), HumanMessage(content=human_text)],
    )

    raw = response.content.strip()
    # 尝试提取 JSON（模型有时会在 JSON 前后加说明文字）
    try:
        start = raw.find("{")
        end = raw.rfind("}") + 1
        parsed = json.loads(raw[start:end])
        tasks = parsed.get("tasks", ["content_analysis"])
        reasoning = parsed.get("reasoning", "")
    except (json.JSONDecodeError, ValueError):
        # 兜底：所有任务都运行
        tasks = ["content_analysis", "comment_insight"]
        reasoning = "JSON 解析失败，默认全量任务"

    print(f"  → 任务路由：{tasks}（{reasoning}）")

    return {
        "tasks": tasks,
        "messages": [
            HumanMessage(content=human_text),
            AIMessage(content=raw),
        ],
    }


def aggregate_node(state: MCNAgentState) -> Dict[str, Any]:
    """整合所有子 Agent 的输出，生成最终 Markdown 报告。"""
    print("\n[Orchestrator] 整合分析结果...")

    llm = ChatOpenAI(model=_MODEL_AGGREGATOR, temperature=0.3, max_tokens=1024)

    def fmt(result: Any) -> str:
        if result is None:
            return "（未运行）"
        if isinstance(result, dict):
            return json.dumps(result, ensure_ascii=False, indent=2)
        return str(result)

    profile_summary = _summarize_profile(state.get("account_profile", {}))
    human_text = AGGREGATOR_HUMAN.format(
        account_profile_summary=profile_summary,
        user_request=state["user_request"],
        content_result=fmt(state.get("content_result")),
        comment_result=fmt(state.get("comment_result")),
    )

    response = llm.invoke(
        [SystemMessage(content=AGGREGATOR_SYSTEM), HumanMessage(content=human_text)],
    )

    final_report = response.content.strip()

    # 构建记忆更新（本次分析的关键结论）
    memory_updates: Dict[str, Any] = {}
    content_result = state.get("content_result")
    if content_result and isinstance(content_result, dict) and "error" not in content_result:
        video_data = state.get("video_data") or {}
        memory_updates["recent_video_history"] = [
            {
                "date": date.today().isoformat(),
                "video_title": video_data.get("title", "未知视频"),
                "completion_rate": video_data.get("completion_rate"),
                "fan_growth": video_data.get("fan_growth"),
                "suggestions_given": [
                    content_result.get("fan_growth", {}).get("suggestion", ""),
                    content_result.get("conversion", {}).get("suggestion", ""),
                    content_result.get("persona", {}).get("suggestion", ""),
                ],
            }
        ]

    return {
        "final_report": final_report,
        "messages": [AIMessage(content=final_report)],
        # memory_updates 由 save_memory_node 消费
        **({"account_profile": {**state.get("account_profile", {}), "_pending_updates": memory_updates}}
           if memory_updates else {}),
    }
