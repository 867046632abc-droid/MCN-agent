"""
评论洞察子 Agent — 批量分析评论，输出粉丝需求、高频问题、选题机会和人设反馈。
"""

import json
import os
from typing import Dict, Any, List

from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage

from state import MCNAgentState
from prompts import COMMENT_INSIGHT_SYSTEM, COMMENT_INSIGHT_HUMAN
from tools import batch_delete_comments, get_comments
from tools.moderation_config import get_unfriendly_keywords

_MODEL = os.getenv("ANALYST_MODEL", "gpt-4o")
_MAX_COMMENTS = 50  # Demo 规模限制，生产环境可调整至 500

_UNFRIENDLY_KEYWORDS = get_unfriendly_keywords()


def _is_unfriendly(content: str) -> bool:
    text = (content or "").lower()
    return any(k in text for k in _UNFRIENDLY_KEYWORDS)


def _pick_unfriendly_comment_ids(comments: List[Dict[str, Any]]) -> List[int]:
    ids: List[int] = []
    for c in comments:
        if not _is_unfriendly(c.get("content", "")):
            continue
        cid = str(c.get("comment_id", "")).strip()
        if cid.isdigit():
            ids.append(int(cid))
    return ids


def comment_insight_node(state: MCNAgentState) -> Dict[str, Any]:
    """评论洞察节点。若 comment_insight 不在 tasks 中则跳过。"""
    if "comment_insight" not in state.get("tasks", []):
        print("\n[CommentInsight] 跳过（不在本次任务列表中）")
        return {}

    print("\n[CommentInsight] 开始评论分析...")

    # 优先使用 state 中已有的评论数据
    comments = state.get("comments_data")
    if not comments:
        video_data = state.get("video_data") or {}
        video_id = video_data.get("video_id")
        if video_id:
            comments = get_comments(video_id, limit=_MAX_COMMENTS)
            print(f"  → 拉取视频 {video_id} 的评论：{len(comments)} 条")

    if not comments:
        return {
            "comment_result": {"error": "无评论数据"},
            "errors": ["CommentInsight: 无评论数据可分析"],
        }

    moderation_result: Dict[str, Any] = {
        "unfriendly_detected": [],
        "auto_delete_enabled": bool(state.get("auto_delete_unfriendly")),
        "deleted": [],
        "delete_failed": [],
    }

    # 仅 Bilibili 支持删除评论
    if state.get("platform") == "bilibili":
        unfriendly_ids = _pick_unfriendly_comment_ids(comments)
        moderation_result["unfriendly_detected"] = unfriendly_ids
        if unfriendly_ids:
            print(f"  → 检测到不友善评论：{len(unfriendly_ids)} 条")

        if state.get("auto_delete_unfriendly") and unfriendly_ids:
            video_data = state.get("video_data") or {}
            aid = video_data.get("aid")
            if aid:
                delete_result = batch_delete_comments(int(aid), unfriendly_ids)
                moderation_result["deleted"] = delete_result.get("deleted", [])
                moderation_result["delete_failed"] = delete_result.get("failed", [])
                print(
                    f"  → 自动删除完成：成功 {len(moderation_result['deleted'])} / "
                    f"失败 {len(moderation_result['delete_failed'])}"
                )
            else:
                moderation_result["delete_failed"] = [
                    {"rpid": rpid, "error": "缺少视频 aid，无法调用删除接口"} for rpid in unfriendly_ids
                ]

    profile = state.get("account_profile", {})
    human_text = COMMENT_INSIGHT_HUMAN.format(
        category=profile.get("category", "未知"),
        positioning=profile.get("positioning", "未知"),
        comment_count=len(comments),
        comments_json=json.dumps(comments, ensure_ascii=False, indent=2),
    )

    llm = ChatOpenAI(model=_MODEL, temperature=0.2, max_tokens=768)
    response = llm.invoke(
        [SystemMessage(content=COMMENT_INSIGHT_SYSTEM), HumanMessage(content=human_text)],
    )

    raw = response.content.strip()
    try:
        start = raw.find("{")
        end = raw.rfind("}") + 1
        result = json.loads(raw[start:end])
    except (json.JSONDecodeError, ValueError):
        result = {"raw_output": raw, "parse_error": "JSON 解析失败，已保留原始输出"}

    result["moderation"] = moderation_result

    print("  → 评论洞察完成")
    brand_comments = result.get("brand_comments", [])
    if brand_comments:
        print(f"  → 检测到商业合作意向评论：{len(brand_comments)} 条")

    return {
        "comments_data": comments,
        "comment_result": result,
        "messages": [HumanMessage(content=human_text), AIMessage(content=raw)],
    }
