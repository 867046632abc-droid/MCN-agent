"""
智能 MCN 会话助手（Bilibili）

能力：
1) 视频分析（自动拉视频+评论+创作者画像）
2) 评论治理（识别并删除不友善评论，删除前确认）
3) 情绪支持（低落场景下的对话式支持）
4) 会话记忆（最近一次视频上下文复用）
"""

import os
import re
import sys
import shutil
from datetime import datetime
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph

from agents import (
    aggregate_node,
    comment_insight_node,
    content_analyst_node,
    parse_intent_node,
)
from memory import load_account_memory, save_account_memory
from state import MCNAgentState
from tools import (
    add_comment,
    batch_delete_comments,
    get_comments,
    get_creator_profile,
    get_recent_videos,
    get_self_account_info,
    get_video_data,
    get_up_recent_videos,
    pick_hot_videos,
    search_up_candidates,
)
from tools.draw_png import draw_graph
from tools.moderation_config import get_unfriendly_keywords

load_dotenv()

_EMOTION_MODEL = os.getenv("ANALYST_MODEL", "gpt-4o")
_EMOTION_SYSTEM = (
    "你是创作者的运营搭档，擅长在情绪低落时给出有同理心且可执行的支持。"
    "要求：先共情，再给1-3条可执行的小步建议，不说空话，不说教。"
)
_COMPETITOR_SYSTEM = (
    "你是资深内容策略顾问。你会基于竞品UP主的爆款视频与评论，"
    "输出结构化洞察：单视频爆点、跨视频共性模板、以及“对方在做而我还没做”的选题空白。"
    "要求具体、可执行、避免空话。"
)
_UNFRIENDLY_KEYWORDS = get_unfriendly_keywords()
_YES = {"y", "yes", "确认", "同意", "删除", "是"}
_NO = {"n", "no", "取消", "否", "不"}


@dataclass
class SessionContext:
    account_id: str
    last_platform: Optional[str] = None
    last_video_input: Optional[str] = None
    last_video_data: Optional[Dict[str, Any]] = None
    last_comments: List[Dict[str, Any]] = field(default_factory=list)
    last_profile: Dict[str, Any] = field(default_factory=dict)
    last_recent_videos: List[Dict[str, Any]] = field(default_factory=list)
    pending_up_candidates: Optional[Dict[str, Any]] = None
    pending_delete: Optional[Dict[str, Any]] = None
    pending_brand_replies: Optional[List[Dict[str, Any]]] = None


def _merge_profile(memory_profile: Dict[str, Any], runtime_profile: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(memory_profile)
    for key, value in runtime_profile.items():
        if value is not None and value != "":
            merged[key] = value
    return merged


def load_memory_node(state: MCNAgentState) -> Dict[str, Any]:
    account_id = state.get("account_id", "default_account")
    memory_profile = load_account_memory(account_id)
    runtime_profile = state.get("account_profile", {})
    merged = _merge_profile(memory_profile, runtime_profile)
    return {"account_profile": merged}


def save_memory_node(state: MCNAgentState) -> Dict[str, Any]:
    account_id = state.get("account_id", "default_account")
    profile = state.get("account_profile", {})
    pending = profile.pop("_pending_updates", None)
    if pending:
        save_account_memory(account_id, pending)
    return {}


def build_graph() -> Any:
    builder = StateGraph(MCNAgentState)
    builder.add_node("load_memory", load_memory_node)
    builder.add_node("parse_intent", parse_intent_node)
    builder.add_node("content_analyst", content_analyst_node)
    builder.add_node("comment_insight", comment_insight_node)
    builder.add_node("aggregate", aggregate_node)
    builder.add_node("save_memory", save_memory_node)
    builder.add_edge(START, "load_memory")
    builder.add_edge("load_memory", "parse_intent")
    builder.add_edge("parse_intent", "content_analyst")
    builder.add_edge("content_analyst", "comment_insight")
    builder.add_edge("comment_insight", "aggregate")
    builder.add_edge("aggregate", "save_memory")
    builder.add_edge("save_memory", END)
    return builder.compile()

graph= build_graph()


def run(
    account_id: str,
    user_request: str,
    platform: str = "bilibili",
    video_input: Optional[str] = None,
    video_data: Optional[Dict[str, Any]] = None,
    comments_data: Optional[list] = None,
    account_profile: Optional[Dict[str, Any]] = None,
    auto_delete_unfriendly: bool = False,
) -> MCNAgentState:
    app = build_graph()
    initial_state: MCNAgentState = {
        "user_request": user_request,
        "account_id": account_id,
        "platform": platform,
        "video_input": video_input,
        "auto_delete_unfriendly": auto_delete_unfriendly,
        "account_profile": account_profile or {},
        "tasks": [],
        "video_data": video_data,
        "comments_data": comments_data,
        "content_result": None,
        "comment_result": None,
        "final_report": None,
        "errors": [],
        "messages": [],
    }
    return app.invoke(initial_state)


def _input(prompt: str, default: str = "") -> str:
    suffix = f"（默认: {default}）" if default else ""
    raw = input(f"{prompt}{suffix}: ").strip()
    return raw if raw else default


def _extract_video_input(text: str) -> Optional[str]:
    s = text.strip()
    url_match = re.search(r"https?://[^\s]+", s)
    if url_match:
        return url_match.group(0)
    bv_match = re.search(r"(BV[0-9A-Za-z]{10})", s)
    if bv_match:
        return bv_match.group(1)
    av_match = re.search(r"((?:av|AV)\d+)", s)
    if av_match:
        return av_match.group(1)
    return None


_INTENT_SYSTEM = """你是智能 MCN 助手的意图分类器。根据用户输入和当前上下文，只输出以下标签之一：

analysis   — 想分析某个视频的流量/数据（可能含 BV号或链接）
comment    — 想了解当前视频的评论内容、粉丝留言、评论区反馈
delete     — 想删除评论（不友善/攻击性评论等）
recent     — 想查看自己最近发布了哪些视频
competitor — 想分析某个UP主（关键词/主页链接/mid），找爆款并拆解
status     — 想查看当前分析上下文（账号/视频信息等）
emotion    — 表达负面情绪（焦虑/低落/想放弃等）
other      — 以上都不符合

只输出标签本身，不加任何解释或标点。"""


def _classify_intent(user_text: str, ctx: SessionContext) -> str:
    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0, max_tokens=10)
    ctx_summary = ""
    if ctx.last_video_data:
        ctx_summary = (
            f"当前视频：《{ctx.last_video_data.get('title', '')}》，"
            f"评论缓存 {len(ctx.last_comments)} 条。"
        )
    human = f"上下文：{ctx_summary or '无视频上下文'}\n用户输入：{user_text}"
    resp = llm.invoke([SystemMessage(content=_INTENT_SYSTEM), HumanMessage(content=human)])
    intent = resp.content.strip().lower().split()[0]
    return intent if intent in {"analysis", "comment", "delete", "recent", "competitor", "status", "emotion"} else "other"


def _chitchat_reply(user_text: str) -> str:
    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.5, max_tokens=120)
    system = (
        "你是一个 Bilibili MCN 助手，可以帮创作者做以下事情：\n"
        "1. 分析视频流量数据\n"
        "2. 查看评论区内容与粉丝反馈\n"
        "3. 删除不友善评论\n"
        "4. 竞品UP主分析（找爆款+拆解打法）\n"
        "5. 提供情绪支持\n"
        "如果请求不在范围内，友好说明你能做什么。回复不超过60字。"
    )
    resp = llm.invoke([SystemMessage(content=system), HumanMessage(content=user_text)])
    return resp.content.strip()


def _extract_mid_from_text(text: str) -> Optional[int]:
    s = text.strip()
    url_match = re.search(r"space\.bilibili\.com/(\d+)", s)
    if url_match:
        return int(url_match.group(1))
    mid_match = re.search(r"\bmid\s*[:=]?\s*(\d+)\b", s, flags=re.IGNORECASE)
    if mid_match:
        return int(mid_match.group(1))
    if s.isdigit() and len(s) >= 6:
        return int(s)
    return None


def _extract_competitor_keyword(text: str) -> str:
    s = text.strip()
    s = re.sub(r"^(请|麻烦|帮我|给我|我想|想让你|来|做)\s*", "", s)
    s = re.sub(r"^(分析一下|分析下|分析|研究一下|研究下|研究)\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(
        r"(竞品分析|对标分析|分析up主|分析UP主|分析up|分析UP|研究up主|研究UP主|研究up|研究UP)",
        "",
        s,
        flags=re.IGNORECASE,
    )
    # 常见问法：老番茄的/xxx的视频火爆原因 -> 提取“老番茄/xxx”
    m = re.search(r"(.+?)的(?:视频|作品|内容)", s)
    if m and m.group(1).strip():
        s = m.group(1).strip()
    s = re.sub(r"(视频火爆原因|火爆原因|为什么火|为啥火|打法拆解|流量分析)$", "", s)
    s = s.strip(" ：:，,。.")
    return s


def _format_up_candidates(candidates: List[Dict[str, Any]]) -> str:
    if not candidates:
        return "没有找到候选UP主。"
    lines = ["我找到以下候选 UP（按粉丝量+相关度排序）："]
    for i, c in enumerate(candidates, 1):
        lines.append(f"{i}. {c.get('uname','未知')} | mid={c.get('mid')} | 粉丝={c.get('fans',0):,} | 视频数={c.get('videos',0)}")
    lines.append("回复序号（1/2/3）确认目标UP。")
    return "\n".join(lines)


_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _pick_recent_video_from_text(text: str, recent_videos: List[Dict[str, Any]]) -> Optional[str]:
    if not recent_videos:
        return None

    # 阿拉伯数字：第1个 / 第 2 条
    m = re.search(r"第\s*(\d+)\s*(?:个|条|个视频)?", text)
    if m:
        idx = int(m.group(1))
        if 1 <= idx <= len(recent_videos):
            return recent_videos[idx - 1].get("video_id")

    # 中文数字：第一个 / 第二条
    m = re.search(r"第([一二三四五六七八九十])", text)
    if m:
        idx = _CN_NUM.get(m.group(1), 0)
        if 1 <= idx <= len(recent_videos):
            return recent_videos[idx - 1].get("video_id")

    for v in recent_videos:
        title = v.get("title", "")
        if title and title in text:
            return v.get("video_id")
    return None


def _recent_videos_reply(ctx: SessionContext) -> str:
    if not os.getenv("BILI_SESSDATA"):
        return "当前没有可用平台凭证。请先在 .env 中配置 BILI_SESSDATA。"

    result = get_recent_videos(limit=8)
    if "error" in result:
        return f"拉取最近视频失败：{result['error']}"

    videos = result.get("videos", [])
    if not videos:
        return "没有拿到最近视频列表。"

    ctx.last_recent_videos = videos
    ctx.last_platform = "bilibili"

    lines = ["你最近的视频（Bilibili）："]
    for i, v in enumerate(videos, 1):
        vid = v.get("video_id", "")
        title = v.get("title", "未知标题")
        play = v.get("play_count")
        play_text = f" | 播放 {play:,}" if isinstance(play, int) else ""
        lines.append(f"{i}. {title} ({vid}){play_text}")
    lines.append("你可以说：分析第2个视频，或者删除第3个视频里的不友善评论。")
    return "\n".join(lines)


def _finalize_competitor_analysis(ctx: SessionContext, target_mid: int, target_name: str) -> str:
    recent_result = get_up_recent_videos(target_mid, limit=10)
    if "error" in recent_result:
        return f"拉取目标UP近期视频失败：{recent_result['error']}"

    recent_videos = recent_result.get("videos", [])
    if not recent_videos:
        return "该UP近期没有可分析的视频数据。"

    hot_videos = pick_hot_videos(recent_videos, topk=3)
    if not hot_videos:
        return "未选出可用的爆款候选视频。"

    single_reports: List[Dict[str, Any]] = []
    for hv in hot_videos:
        detail = get_video_data(hv.get("video_id", ""))
        if "error" in detail:
            continue
        comments = get_comments(detail.get("video_id", ""), limit=50)
        creator_profile = get_creator_profile(detail)
        final_state = run(
            account_id=ctx.account_id,
            user_request=f"分析这条视频为什么表现好，并给出可复用打法：{detail.get('title','')}",
            platform="bilibili",
            video_input=detail.get("video_id"),
            video_data=detail,
            comments_data=comments,
            account_profile={
                "account_id": ctx.account_id,
                "platform": "bilibili",
                "creator_name": creator_profile.get("creator_name"),
                "category": creator_profile.get("category", "未知"),
                "positioning": creator_profile.get("positioning", "创作者"),
                "fans_count": creator_profile.get("fans_count"),
                "avg_completion_rate": 0.0,
                "avg_like_rate": 0.0,
            },
            auto_delete_unfriendly=False,
        )
        single_reports.append(
            {
                "video_id": detail.get("video_id"),
                "title": detail.get("title"),
                "play_count": detail.get("play_count"),
                "comment_count": detail.get("comment_count"),
                "report": final_state.get("final_report", ""),
            }
        )

    if not single_reports:
        return "爆款视频分析失败，建议稍后重试。"

    my_recent = get_recent_videos(limit=8)
    my_recent_titles = []
    if "error" not in my_recent:
        my_recent_titles = [v.get("title", "") for v in (my_recent.get("videos") or [])]

    llm = ChatOpenAI(model=_EMOTION_MODEL, temperature=0.2, max_tokens=1400)
    human_payload = {
        "target_up": {"mid": target_mid, "uname": target_name},
        "target_recent_videos": recent_videos,
        "target_hot_videos": hot_videos,
        "single_video_reports": single_reports,
        "my_recent_titles": my_recent_titles,
    }
    human_text = (
        "请基于以下数据输出：\n"
        "1) 单视频为什么火（逐条）\n"
        "2) 跨视频共性爆点模板（3-5条）\n"
        "3) 对方在做而我还没做的选题空白（按优先级给5条，含证据视频）\n"
        "4) 我下周可执行拍摄清单（3条）\n\n"
        f"数据：{human_payload}"
    )
    summary = llm.invoke([SystemMessage(content=_COMPETITOR_SYSTEM), HumanMessage(content=human_text)]).content.strip()

    lines = [
        f"目标UP：{target_name}（mid={target_mid}）",
        "近期样本视频（10条）已拉取，候选爆款Top3：",
    ]
    for i, hv in enumerate(hot_videos, 1):
        lines.append(
            f"{i}. {hv.get('title','未知')} | 播放 {int(hv.get('play_count',0)):,} | 评论 {int(hv.get('comment_count',0)):,} | 热度分 {hv.get('hot_score')}"
        )
    lines.append("")
    lines.append(summary)
    return "\n".join(lines)


def _competitor_reply(ctx: SessionContext, user_text: str) -> str:
    mid = _extract_mid_from_text(user_text)
    if mid:
        return _finalize_competitor_analysis(ctx, mid, f"mid_{mid}")

    keyword = _extract_competitor_keyword(user_text)
    if not keyword:
        return "请给我一个UP昵称关键词、主页链接或mid。"

    search_result = search_up_candidates(keyword, topn=3)
    if "error" in search_result:
        return f"搜索UP失败：{search_result['error']}"

    candidates = search_result.get("candidates", [])
    if not candidates:
        return "没有找到候选UP主，换个关键词试试。"

    ctx.pending_up_candidates = {"keyword": keyword, "candidates": candidates}
    return _format_up_candidates(candidates)


def _handle_pending_up_candidates(ctx: SessionContext, user_text: str) -> Optional[str]:
    pending = ctx.pending_up_candidates
    if not pending:
        return None

    text = user_text.strip().lower()
    if text in _NO:
        ctx.pending_up_candidates = None
        return "已取消本次竞品分析。"

    candidates = pending.get("candidates", [])
    idx_match = re.search(r"\b([1-3])\b", text)
    if not idx_match:
        return "请回复候选序号（1/2/3）进行确认，或回复“取消”。"

    idx = int(idx_match.group(1)) - 1
    if idx < 0 or idx >= len(candidates):
        return "序号超出范围，请回复 1/2/3。"

    target = candidates[idx]
    ctx.pending_up_candidates = None
    return _finalize_competitor_analysis(ctx, int(target.get("mid")), str(target.get("uname", "")))


def _emotion_reply(user_text: str, ctx: SessionContext) -> str:
    llm = ChatOpenAI(model=_EMOTION_MODEL, temperature=0.5, max_tokens=380)
    context_line = ""
    if ctx.last_video_data:
        context_line = (
            f"最近一次视频：{ctx.last_video_data.get('title', '未知')}，"
            f"播放 {ctx.last_video_data.get('play_count', 0)}，"
            f"点赞 {ctx.last_video_data.get('like_count', 0)}。"
        )
    human = f"{context_line}\n用户当前表达：{user_text}\n请给出支持与行动建议。"
    resp = llm.invoke([SystemMessage(content=_EMOTION_SYSTEM), HumanMessage(content=human)])
    return resp.content.strip()


def _find_unfriendly_comments(comments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    hits: List[Dict[str, Any]] = []
    for c in comments:
        content = (c.get("content") or "").lower()
        if any(k in content for k in _UNFRIENDLY_KEYWORDS):
            hits.append(c)
    return hits


def _prepare_delete(ctx: SessionContext, user_text: str) -> str:
    if not ctx.last_video_data:
        selected = _pick_recent_video_from_text(user_text, ctx.last_recent_videos)
        if selected:
            video_data = get_video_data(selected)
            if "error" in video_data:
                return f"读取目标视频失败：{video_data['error']}"
            ctx.last_video_input = selected
            ctx.last_video_data = video_data
            ctx.last_comments = get_comments(video_data.get("video_id", ""), limit=50)
        else:
            return "没有可用视频上下文。先说「我最近有哪几个视频」，再让我删指定视频评论。"

    aid = ctx.last_video_data.get("aid")
    if not aid:
        return "当前视频缺少 aid，无法执行删除。请重新贴一次视频链接。"

    if not ctx.last_comments:
        ctx.last_comments = get_comments(ctx.last_video_data.get("video_id", ""), limit=50)
        if not ctx.last_comments:
            return "这条视频没有拉到评论，无法删除。"

    explicit_ids = [int(x) for x in re.findall(r"\b(\d{6,})\b", user_text)]
    if explicit_ids:
        targets = [c for c in ctx.last_comments if str(c.get("comment_id", "")).isdigit() and int(c["comment_id"]) in explicit_ids]
        if not targets:
            return "你给的评论ID不在当前上下文里，请先让我展示可删评论。"
    else:
        targets = _find_unfriendly_comments(ctx.last_comments)
        if not targets:
            return "当前评论里没识别到明显不友善内容。你可以直接给我要删的评论ID。"

    rpids = [int(t["comment_id"]) for t in targets if str(t.get("comment_id", "")).isdigit()]
    preview_lines = [f"- {t['comment_id']}: {t.get('content', '')[:40]}" for t in targets[:8]]
    ctx.pending_delete = {"aid": int(aid), "rpids": rpids}
    return (
        "已锁定待删除评论：\n"
        + "\n".join(preview_lines)
        + f"\n共 {len(rpids)} 条。回复「确认」执行删除，回复「取消」放弃。"
    )


def _handle_pending_delete(ctx: SessionContext, user_text: str) -> Optional[str]:
    if not ctx.pending_delete:
        return None

    text = user_text.strip().lower()
    if text in _NO:
        ctx.pending_delete = None
        return "已取消删除。"
    if text not in _YES:
        return "你有一个待执行删除任务。回复「确认」执行，或回复「取消」。"

    payload = ctx.pending_delete
    ctx.pending_delete = None
    result = batch_delete_comments(payload["aid"], payload["rpids"])
    deleted = result.get("deleted", [])
    failed = result.get("failed", [])
    msg = [f"删除完成：成功 {len(deleted)} 条，失败 {len(failed)} 条。"]
    if failed:
        msg.append("失败明细：")
        for f in failed[:5]:
            msg.append(f"- {f.get('rpid')}: {f.get('error')}")
    return "\n".join(msg)


def _handle_pending_brand_reply(ctx: SessionContext, user_text: str) -> Optional[str]:
    if not ctx.pending_brand_replies:
        return None

    text = user_text.strip().lower()
    if text in _NO or "取消" in text:
        ctx.pending_brand_replies = None
        return "已取消自动回复。"
    if text not in _YES and "确认" not in text and "回复" not in text:
        return (
            "检测到待回复的商业合作评论。\n"
            "回复「确认回复」自动发送草稿回复，或回复「取消」跳过。"
        )

    pending = ctx.pending_brand_replies
    ctx.pending_brand_replies = None

    success, fail = 0, 0
    for bc in pending:
        aid = bc.get("aid")
        rpid = bc.get("comment_id")
        message = bc.get("reply_draft", "感谢关注！合作意向欢迎私信我详细聊~")
        if not aid or not rpid:
            fail += 1
            continue
        result = add_comment(int(aid), int(rpid), message)
        if "error" in result:
            fail += 1
        else:
            success += 1

    return f"商业合作回复已发送：成功 {success} 条，失败 {fail} 条。"


def _analysis_reply(ctx: SessionContext, user_text: str) -> str:
    video_input = _extract_video_input(user_text)
    if not video_input:
        video_input = _pick_recent_video_from_text(user_text, ctx.last_recent_videos) or ctx.last_video_input
    if not video_input:
        recent_msg = _recent_videos_reply(ctx)
        if recent_msg.startswith("拉取最近视频失败") or recent_msg.startswith("当前没有可用平台凭证"):
            return "请先给我一个 Bilibili 视频链接或 BV号，我再帮你分析。"
        return recent_msg + "\n你可以直接说：分析第1个视频。"

    video_data = get_video_data(video_input)
    if "error" in video_data:
        return f"拉取视频失败：{video_data['error']}"

    comments = get_comments(video_data.get("video_id", ""), limit=50)
    creator_profile = get_creator_profile(video_data)

    profile_payload = {
        "account_id": ctx.account_id,
        "platform": "bilibili",
        "creator_name": creator_profile.get("creator_name"),
        "category": creator_profile.get("category", "未知"),
        "positioning": creator_profile.get("positioning", "创作者"),
        "fans_count": creator_profile.get("fans_count"),
        "avg_completion_rate": creator_profile.get("avg_completion_rate", 0.0),
        "avg_like_rate": creator_profile.get("avg_like_rate", 0.0),
    }

    final_state = run(
        account_id=ctx.account_id,
        user_request=user_text if "分析" in user_text else f"帮我分析视频并看评论区：{user_text}",
        platform="bilibili",
        video_input=video_input,
        video_data=video_data,
        comments_data=comments,
        account_profile=profile_payload,
        auto_delete_unfriendly=False,
    )

    ctx.last_platform = "bilibili"
    ctx.last_video_input = video_input
    ctx.last_video_data = video_data
    ctx.last_comments = comments
    ctx.last_profile = profile_payload

    report = final_state.get("final_report", "（未生成报告）")

    # 检查是否有商业合作意向评论
    comment_result = final_state.get("comment_result") or {}
    brand_comments = comment_result.get("brand_comments", [])
    if brand_comments:
        aid = video_data.get("aid")
        if aid:
            ctx.pending_brand_replies = [
                {**bc, "aid": int(aid)} for bc in brand_comments
                if bc.get("comment_id", "").isdigit()
            ]

    head = (
        f"已拉取：{video_data.get('title', '未知')} | "
        f"播放 {video_data.get('play_count', 0):,} | "
        f"点赞 {video_data.get('like_count', 0):,} | "
        f"评论 {video_data.get('comment_count', 0):,}\n"
    )

    result_text = head + "\n" + report

    if ctx.pending_brand_replies:
        result_text += "\n\n---\n**检测到商业合作意向评论：**\n"
        for i, bc in enumerate(ctx.pending_brand_replies, 1):
            result_text += f"{i}. [{bc['comment_id']}] {bc.get('content_summary', '')}\n   回复草稿：{bc.get('reply_draft', '')}\n"
        result_text += "\n回复「确认回复」自动发送以上草稿，或回复「取消」跳过。"

    return result_text


def _status_reply(ctx: SessionContext) -> str:
    if not ctx.last_video_data:
        return "当前还没有视频上下文。发我一个链接后我就能持续跟进。"
    return (
        f"当前上下文：\n"
        f"- 平台：{ctx.last_platform}\n"
        f"- 视频：{ctx.last_video_data.get('title', '未知')}\n"
        f"- 播放：{ctx.last_video_data.get('play_count', 0):,}\n"
        f"- 点赞：{ctx.last_video_data.get('like_count', 0):,}\n"
        f"- 评论缓存：{len(ctx.last_comments)} 条\n"
        f"- 创作者：{ctx.last_profile.get('creator_name', '未知')} / 粉丝 {ctx.last_profile.get('fans_count', '未知')}"
    )


def _fit(text: str, width: int) -> str:
    return text if len(text) <= width else text[: max(0, width - 1)] + "…"


def _row(left: str, right: str, col_w: int) -> str:
    left = _fit(left, col_w)
    right = _fit(right, col_w)
    return f"│ {left.ljust(col_w)} │ {right.ljust(col_w)} │"


def _print_startup_banner() -> None:
    total_w = min(shutil.get_terminal_size((120, 30)).columns, 120)
    inner_w = total_w - 4
    col_w = (inner_w - 3) // 2

    cwd = os.getcwd()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    top = f"╭─── 智能MCN管家 v1.0 {'─' * max(0, total_w - 19)}╮"
    mid = "├" + "─" * (total_w - 2) + "┤"
    bot = "╰" + "─" * (total_w - 2) + "╯"

    lines = [
        top,
        _row("欢迎回来", "快速开始", col_w),
        _row("主题：智能MCN管家", "1) 我最近有哪些视频", col_w),
        _row("", "2) 分析第1个视频", col_w),
        _row("            ▐▛███▜▌", "3) 删除不友善评论", col_w),
        _row("           ▝▜█████▛▘", "4) 分析老番茄的视频火爆原因", col_w),
        _row("             ▘▘ ▝▝", "输入 exit 退出", col_w),
        mid,
        _row(f"当前目录: {cwd}", "已接入能力", col_w),
        _row(f"启动时间: {now}", "视频分析 / 评论洞察 / 评论治理 / 竞品分析", col_w),
        bot,
    ]
    print("\n".join(lines))


def _run_chat() -> None:
    _print_startup_banner()

    account_id = _input("账号 ID（用于记忆归档）", "my_account")
    ctx = SessionContext(account_id=account_id)

    try:
        while True:
            user_text = input("\n你: ").strip()
            if not user_text:
                continue
            if user_text.lower() in {"exit", "quit", "退出"}:
                print("助手: 会话已结束。")
                break

            pending_msg = _handle_pending_delete(ctx, user_text)
            if pending_msg is not None:
                print(f"助手: {pending_msg}")
                continue

            pending_brand_msg = _handle_pending_brand_reply(ctx, user_text)
            if pending_brand_msg is not None:
                print(f"助手: {pending_brand_msg}")
                continue

            pending_up_msg = _handle_pending_up_candidates(ctx, user_text)
            if pending_up_msg is not None:
                print(f"助手: {pending_up_msg}")
                continue

            intent = _classify_intent(user_text, ctx)

            if intent == "emotion":
                print("助手: " + _emotion_reply(user_text, ctx))
            elif intent == "delete":
                print("助手: " + _prepare_delete(ctx, user_text))
            elif intent == "status":
                print("助手: " + _status_reply(ctx))
            elif intent == "recent":
                print("助手: " + _recent_videos_reply(ctx))
            elif intent == "competitor":
                print("助手: " + _competitor_reply(ctx, user_text))
            elif intent in ("analysis", "comment"):
                print("助手: " + _analysis_reply(ctx, user_text))
            else:
                print("助手: " + _chitchat_reply(user_text))
    except KeyboardInterrupt:
        print("\n助手: 已退出会话。")


if __name__ == "__main__":
    draw_graph(graph, "graph_agent.png")
    if not os.getenv("OPENAI_API_KEY"):
        print("错误：请先设置 OPENAI_API_KEY")
        sys.exit(1)
    _run_chat()
