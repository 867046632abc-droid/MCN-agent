"""
非官方 Bilibili API 封装（仅用于快速验证/个人实验）。

能力范围：
1) 读取当前登录用户信息（nav）
2) 读取视频公开流量数据（view）
3) 读取视频评论（reply）

限制说明：
- 私信列表暂无稳定公开接口，此处返回空列表
- completion_rate / fan_growth 无公开稳定字段，返回 None
"""

import os
import re
import time
import hashlib
import urllib.parse
from datetime import datetime
from typing import Any, Dict, List, Optional

import requests
from .benchmark_data import get_benchmark_videos as _fallback_benchmarks

_BASE = "https://api.bilibili.com"
_TIMEOUT = 10
_MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
]


def _strip_html(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text or "")


def _to_int(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    s = str(value).strip().lower().replace(",", "")
    if not s:
        return default
    try:
        return int(float(s))
    except ValueError:
        pass
    # 兼容“1.2万”
    m = re.match(r"^(\d+(?:\.\d+)?)\s*万$", s)
    if m:
        return int(float(m.group(1)) * 10000)
    return default


def _clean_cookie_value(value: str) -> str:
    """
    清洗 .env 中的 cookie 值：
    1) 去除首尾空白和引号
    2) 去掉内联注释残留
    3) 仅保留请求头可安全发送的 ASCII 字符
    """
    v = (value or "").strip().strip("'").strip('"')
    if " #" in v:
        v = v.split(" #", 1)[0].strip()
    v = re.sub(r"[^\x20-\x7E]", "", v)
    return v


def _build_cookies() -> Dict[str, str]:
    cookies = {
        "SESSDATA":  _clean_cookie_value(os.getenv("BILI_SESSDATA", "")),
        "bili_jct":  _clean_cookie_value(os.getenv("BILI_BILI_JCT", "")),
        "buvid3":    _clean_cookie_value(os.getenv("BILI_BUVID3", "")),
        "buvid_fp":  _clean_cookie_value(os.getenv("BILI_BUVID_FP", "")),
        "_uuid":     _clean_cookie_value(os.getenv("BILI_UUID", "")),
        "b_nut":     _clean_cookie_value(os.getenv("BILI_B_NUT", "")),
    }
    return {k: v for k, v in cookies.items() if v}


def _headers() -> Dict[str, str]:
    return {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Referer": "https://www.bilibili.com/",
        "Origin": "https://www.bilibili.com",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Connection": "keep-alive",
    }


def _api_get(path: str, params: Optional[Dict[str, Any]] = None, _retry: bool = True) -> Dict[str, Any]:
    try:
        resp = requests.get(
            f"{_BASE}{path}",
            params=params or {},
            cookies=_build_cookies(),
            headers=_headers(),
            timeout=_TIMEOUT,
        )
    except UnicodeEncodeError:
        return {
            "error": (
                "Cookie 中包含非法字符，无法发送请求。"
                "请检查 .env 的 BILI_SESSDATA/BILI_BILI_JCT/BILI_BUVID3 是否为原始 cookie 值，"
                "不要包含中文注释或多余字符。"
            )
        }
    except requests.RequestException as e:
        return {"error": f"网络请求失败：{e}"}

    try:
        data = resp.json()
    except ValueError:
        # 412 是 Bilibili 的反爬限流，自动等待重试一次
        if resp.status_code == 412 and _retry:
            time.sleep(1.5)
            return _api_get(path, params, _retry=False)
        return {"error": f"接口返回非 JSON（HTTP {resp.status_code}）"}

    if resp.status_code != 200:
        return {"error": f"接口请求失败 HTTP {resp.status_code}：{str(data)[:200]}"}

    if data.get("code") != 0:
        return {"error": f"Bilibili 接口错误 code={data.get('code')} msg={data.get('message', '')}"}

    return data.get("data", {})


def _is_rate_limited_error(error: str) -> bool:
    text = (error or "").lower()
    return any(
        marker in text
        for marker in (
            "http 412",
            "http 429",
            "code=-412",
            "code=-799",
            "request was banned",
            "request is blocked",
            "precondition failed",
        )
    )


def _api_get_with_retry(
    path: str,
    params: Optional[Dict[str, Any]] = None,
    retries: int = 3,
    base_sleep: float = 1.5,
) -> Dict[str, Any]:
    last: Dict[str, Any] = {}
    for i in range(max(1, retries)):
        result = _api_get(path, params, _retry=False)
        if "error" not in result:
            return result
        last = result
        if not _is_rate_limited_error(result["error"]) or i >= retries - 1:
            return result
        time.sleep(base_sleep * (i + 1))
    return last or {"error": "请求失败"}


def _api_post(path: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        resp = requests.post(
            f"{_BASE}{path}",
            data=data or {},
            cookies=_build_cookies(),
            headers=_headers(),
            timeout=_TIMEOUT,
        )
    except UnicodeEncodeError:
        return {
            "error": (
                "Cookie 中包含非法字符，无法发送请求。"
                "请检查 .env 的 BILI_SESSDATA/BILI_BILI_JCT/BILI_BUVID3 是否为原始 cookie 值。"
            )
        }
    except requests.RequestException as e:
        return {"error": f"网络请求失败：{e}"}

    try:
        body = resp.json()
    except ValueError:
        return {"error": f"接口返回非 JSON（HTTP {resp.status_code}）"}

    if resp.status_code != 200:
        return {"error": f"接口请求失败 HTTP {resp.status_code}：{str(body)[:200]}"}

    code = body.get("code")
    if code != 0:
        return {"error": f"Bilibili 接口错误 code={code} msg={body.get('message', '')}"}
    return body.get("data", {}) or {"ok": True}


def _build_wbi_params(base_params: Dict[str, Any]) -> Dict[str, Any]:
    nav = _api_get_with_retry("/x/web-interface/nav", retries=3)
    if "error" in nav:
        return {"error": nav["error"]}

    wbi = nav.get("wbi_img", {}) or {}
    img = (wbi.get("img_url", "").rsplit("/", 1)[-1].split(".")[0])
    sub = (wbi.get("sub_url", "").rsplit("/", 1)[-1].split(".")[0])
    if not img or not sub:
        return {"error": "无法获取 wbi 签名参数"}

    origin_key = img + sub
    mixin_key = "".join(origin_key[i] for i in _MIXIN_KEY_ENC_TAB)[:32]

    params: Dict[str, Any] = dict(base_params)
    params["wts"] = int(time.time())
    params = {k: re.sub(r"[!'()*]", "", str(v)) for k, v in sorted(params.items())}
    query = urllib.parse.urlencode(params)
    params["w_rid"] = hashlib.md5((query + mixin_key).encode()).hexdigest()
    return params


def _extract_bvid_or_aid(url_or_id: str) -> Dict[str, Any]:
    text = (url_or_id or "").strip()

    bvid_match = re.search(r"(BV[0-9A-Za-z]{10})", text)
    if bvid_match:
        return {"bvid": bvid_match.group(1)}

    av_match = re.search(r"(?:av|AV)(\d+)", text)
    if av_match:
        return {"aid": int(av_match.group(1))}

    if text.isdigit():
        return {"aid": int(text)}

    # 兜底：按 bvid 传入，失败由接口报错
    return {"bvid": text}


def _get_video_view(url_or_id: str) -> Dict[str, Any]:
    identity = _extract_bvid_or_aid(url_or_id)
    return _api_get("/x/web-interface/view", identity)


def get_self_account_info() -> Dict[str, Any]:
    """
    读取当前登录用户信息（仅验证 Cookie 是否可用）。
    """
    data = _api_get("/x/web-interface/nav")
    if "error" in data:
        return data

    return {
        "mid": data.get("mid"),
        "uname": data.get("uname"),
        "level": data.get("level_info", {}).get("current_level"),
        "vip_type": data.get("vipType"),
        "money": data.get("money"),
        "is_login": data.get("isLogin"),
    }


def get_video_data(url_or_id: str) -> Dict[str, Any]:
    """
    读取单条视频基础数据与公开统计。
    输入支持：BV号 / av号 / 视频URL。
    """
    view = _get_video_view(url_or_id)
    if "error" in view:
        return view

    stat = view.get("stat", {})
    desc = view.get("desc", "") or ""
    cover_desc = desc[:80].replace("\n", " ") if desc else view.get("title", "")
    play_count = int(stat.get("view", 0))
    like_count = int(stat.get("like", 0))
    like_rate = round(like_count / play_count, 4) if play_count > 0 else 0.0

    category = (view.get("tname") or "").strip() or "未知"

    return {
        "video_id": view.get("bvid") or str(view.get("aid", "")),
        "aid": view.get("aid"),
        "title": view.get("title", ""),
        "cover_desc": cover_desc,
        "creator_mid": view.get("owner", {}).get("mid"),
        "channel_title": view.get("owner", {}).get("name", ""),
        "published_at": datetime.fromtimestamp(view.get("pubdate", 0)).isoformat()
        if view.get("pubdate")
        else "",
        "play_count": play_count,
        "like_count": like_count,
        "comment_count": int(stat.get("reply", 0)),
        "share_count": int(stat.get("share", 0)),
        "completion_rate": None,  # 非公开稳定字段
        "like_rate": like_rate,
        "fan_growth": None,  # 非公开稳定字段
        "category": category,
        "benchmark_completion_rate": 0.35,
        "benchmark_like_rate": 0.040,
        "_data_note": (
            "⚠ 当前为 Bilibili 非官方接口：completion_rate / fan_growth "
            "暂无稳定公开字段，仅返回公开视频统计"
        ),
    }


def _resolve_aid(video_id_or_url: str) -> Optional[int]:
    identity = _extract_bvid_or_aid(video_id_or_url)
    if "aid" in identity:
        return identity["aid"]

    view = _api_get("/x/web-interface/view", identity)
    if "error" in view:
        return None
    return view.get("aid")


def get_comments(video_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    """
    读取视频评论（一级评论）。
    """
    aid = _resolve_aid(video_id)
    if not aid:
        return []

    comments: List[Dict[str, Any]] = []
    pn = 1
    ps = 20

    while len(comments) < limit:
        data = _api_get(
            "/x/v2/reply",
            {
                "type": 1,      # 视频
                "oid": aid,     # 视频 aid
                "sort": 2,      # 按热度
                "nohot": 1,
                "pn": pn,
                "ps": ps,
            },
        )
        if "error" in data:
            break

        replies = data.get("replies") or []
        if not replies:
            break

        for r in replies:
            comments.append(
                {
                    "comment_id": str(r.get("rpid", "")),
                    "content": (r.get("content") or {}).get("message", ""),
                    "likes": int(r.get("like", 0)),
                    "timestamp": datetime.fromtimestamp(r.get("ctime", 0)).strftime("%Y-%m-%d %H:%M:%S")
                    if r.get("ctime")
                    else "",
                }
            )
            if len(comments) >= limit:
                break

        page = data.get("page") or {}
        count = int(page.get("count", 0))
        if pn * ps >= count:
            break
        pn += 1

    return comments[:limit]


def get_benchmark_videos(category: str, n: int = 3) -> List[Dict[str, Any]]:
    """爆款参考使用补充数据。"""
    return _fallback_benchmarks(category, n)


def get_dms(account_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    """
    Bilibili 暂无稳定公开私信列表接口。
    保持空列表，建议在 CLI 里手动粘贴私信。
    """
    return []


def get_creator_profile(video_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    基于视频 owner mid 拉取 UP 主基础画像（昵称、粉丝数）。
    """
    mid = video_data.get("creator_mid")
    creator_name = video_data.get("channel_title", "未知")
    fans_count = None

    if mid:
        stat = _api_get("/x/relation/stat", {"vmid": mid})
        if "error" not in stat:
            try:
                fans_count = int(stat.get("follower")) if stat.get("follower") is not None else None
            except (TypeError, ValueError):
                fans_count = None

        # 尝试补充更准确昵称
        info = _api_get("/x/space/acc/info", {"mid": mid})
        if "error" not in info:
            creator_name = info.get("name") or creator_name

    return {
        "platform": "bilibili",
        "creator_name": creator_name,
        "fans_count": fans_count,
        "category": (video_data.get("category") or "未知"),
        "positioning": f"Bilibili UP主（{video_data.get('category') or '未知'}）",
        "avg_completion_rate": 0.0,
        "avg_like_rate": 0.0,
    }


def get_recent_videos(limit: int = 5) -> Dict[str, Any]:
    """
    获取当前登录账号最近发布的视频列表。
    """
    _IS_RATE_LIMIT = _is_rate_limited_error

    mid = None
    for attempt in range(3):
        nav = _api_get("/x/web-interface/nav")
        if "error" not in nav:
            mid = nav.get("mid")
            break
        if _IS_RATE_LIMIT(nav["error"]) and attempt < 2:
            time.sleep(1.5 * (attempt + 1))
            continue
        return nav
    if not mid:
        return {"error": "无法获取当前账号 mid"}

    for attempt in range(3):
        params = _build_wbi_params(
            {"mid": int(mid), "pn": 1, "ps": max(1, min(limit, 20)), "order": "pubdate"}
        )
        if "error" in params:
            if _IS_RATE_LIMIT(params["error"]) and attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                continue
            return params

        result = _api_get("/x/space/wbi/arc/search", params)
        if "error" not in result:
            vlist = (((result.get("list") or {}).get("vlist")) or [])
            videos = []
            for v in vlist[:limit]:
                videos.append(
                    {
                        "video_id": v.get("bvid") or str(v.get("aid", "")),
                        "bvid": v.get("bvid"),
                        "aid": v.get("aid"),
                        "title": v.get("title", ""),
                        "play_count": int(v.get("play", 0) or 0),
                        "comment_count": int(v.get("comment", 0) or 0),
                        "created": v.get("created"),
                    }
                )
            return {"platform": "bilibili", "mid": mid, "videos": videos}

        if _IS_RATE_LIMIT(result.get("error", "")) and attempt < 2:
            time.sleep(1.5 * (attempt + 1))
            continue
        return result

    return {"error": "获取最近视频失败（多次重试后仍被限流）"}


def search_up_candidates(keyword: str, topn: int = 3) -> Dict[str, Any]:
    """
    根据昵称关键词搜索 UP 主候选，并按“粉丝数 + 名称相关度”排序返回 TopN。
    """
    kw = (keyword or "").strip()
    if not kw:
        return {"error": "关键词不能为空"}

    def _parse_candidates(raw: Any, q: str) -> List[Dict[str, Any]]:
        if not isinstance(raw, list) or not raw:
            return []
        parsed: List[Dict[str, Any]] = []
        low_kw = q.lower()
        for item in raw:
            uname = _strip_html(str(item.get("uname", "")))
            mid = _to_int(item.get("mid"))
            fans = _to_int(item.get("fans"))
            videos = _to_int(item.get("videos"))
            sign = _strip_html(str(item.get("usign", "")))
            if not mid:
                continue

            relevance = 0
            low_name = uname.lower()
            if low_name == low_kw:
                relevance = 3
            elif low_kw in low_name:
                relevance = 2
            elif low_kw in sign.lower():
                relevance = 1

            parsed.append(
                {
                    "mid": mid,
                    "uname": uname,
                    "fans": fans,
                    "videos": videos,
                    "sign": sign,
                    "relevance": relevance,
                }
            )
        parsed.sort(key=lambda x: (x["relevance"], x["fans"]), reverse=True)
        return parsed[: max(1, min(topn, 10))]

    query_candidates: List[str] = [kw]
    if "的" in kw:
        prefix = kw.split("的", 1)[0].strip()
        if len(prefix) >= 2 and prefix not in query_candidates:
            query_candidates.append(prefix)

    last_error: Optional[str] = None
    for query_kw in query_candidates:
        base = {
            "search_type": "bili_user",
            "keyword": query_kw,
            "page": 1,
            "order": "fans",
            "order_sort": 0,
            "user_type": 0,
        }

        params = _build_wbi_params(base)
        if "error" not in params:
            data = _api_get_with_retry("/x/web-interface/wbi/search/type", params, retries=3)
            if "error" not in data:
                candidates = _parse_candidates(data.get("result") or [], query_kw)
                if candidates:
                    return {"keyword": query_kw, "candidates": candidates}
            else:
                last_error = data["error"]
        else:
            last_error = params["error"]

        # 兜底：不走 wbi 的老搜索接口，有时比 wbi 更稳
        legacy = _api_get_with_retry("/x/web-interface/search/type", base, retries=2)
        if "error" not in legacy:
            candidates = _parse_candidates(legacy.get("result") or [], query_kw)
            if candidates:
                return {"keyword": query_kw, "candidates": candidates}
        else:
            last_error = legacy["error"]

    if last_error and _is_rate_limited_error(last_error):
        return {"error": f"搜索接口触发限流：{last_error}"}
    return {"keyword": kw, "candidates": []}


def get_up_recent_videos(mid: int, limit: int = 10) -> Dict[str, Any]:
    """
    拉取任意 UP 主近期视频（按发布时间）。
    """
    if not mid:
        return {"error": "mid 不能为空"}

    params = _build_wbi_params(
        {"mid": int(mid), "pn": 1, "ps": max(1, min(limit, 50)), "order": "pubdate"}
    )
    if "error" in params:
        return params

    result = _api_get_with_retry("/x/space/wbi/arc/search", params, retries=3)
    if "error" in result:
        # 兜底：尝试老接口（有时风控命中率更低）
        legacy_params = {"mid": int(mid), "pn": 1, "ps": max(1, min(limit, 50)), "order": "pubdate"}
        legacy = _api_get_with_retry("/x/space/arc/search", legacy_params, retries=2)
        if "error" in legacy:
            return result
        result = legacy

    vlist = (((result.get("list") or {}).get("vlist")) or [])
    videos: List[Dict[str, Any]] = []
    for v in vlist[:limit]:
        videos.append(
            {
                "video_id": v.get("bvid") or str(v.get("aid", "")),
                "bvid": v.get("bvid"),
                "aid": _to_int(v.get("aid")),
                "title": _strip_html(str(v.get("title", ""))),
                "description": _strip_html(str(v.get("description", ""))),
                "play_count": _to_int(v.get("play")),
                "comment_count": _to_int(v.get("comment")),
                "created": _to_int(v.get("created")),
            }
        )
    return {"mid": int(mid), "videos": videos}


def pick_hot_videos(videos: List[Dict[str, Any]], topk: int = 3) -> List[Dict[str, Any]]:
    """
    从近期视频中按混合热度选 TopK：
    score = 0.7 * 播放归一化 + 0.3 * 评论归一化
    """
    if not videos:
        return []

    max_play = max(_to_int(v.get("play_count")) for v in videos) or 1
    max_comment = max(_to_int(v.get("comment_count")) for v in videos) or 1

    scored = []
    for v in videos:
        play = _to_int(v.get("play_count"))
        comment = _to_int(v.get("comment_count"))
        score = 0.7 * (play / max_play) + 0.3 * (comment / max_comment)
        scored.append({**v, "hot_score": round(score, 4)})

    scored.sort(key=lambda x: x.get("hot_score", 0), reverse=True)
    return scored[: max(1, min(topk, len(scored)))]


def delete_comment(aid: int, rpid: int) -> Dict[str, Any]:
    """
    删除 Bilibili 视频评论。
    要求：
    - Cookie 中有有效 SESSDATA
    - 提供 bili_jct（csrf）
    - 对应评论需具备删除权限（自己的评论或自己评论区内评论）
    """
    csrf = _clean_cookie_value(os.getenv("BILI_BILI_JCT", ""))
    if not csrf:
        return {"error": "未设置 BILI_BILI_JCT，无法执行删除评论"}

    payload = {
        "type": 1,  # 视频评论区
        "oid": int(aid),
        "rpid": int(rpid),
        "csrf": csrf,
    }
    return _api_post("/x/v2/reply/del", payload)


def batch_delete_comments(aid: int, rpids: List[int]) -> Dict[str, Any]:
    deleted: List[int] = []
    failed: List[Dict[str, Any]] = []
    for rpid in rpids:
        result = delete_comment(aid, rpid)
        if "error" in result:
            failed.append({"rpid": rpid, "error": result["error"]})
        else:
            deleted.append(rpid)
    return {"deleted": deleted, "failed": failed}


def add_comment(aid: int, rpid: int, message: str) -> Dict[str, Any]:
    """
    回复 Bilibili 视频评论区某条评论。
    要求：
    - Cookie 中有有效 SESSDATA
    - 提供 bili_jct（csrf）
    """
    csrf = _clean_cookie_value(os.getenv("BILI_BILI_JCT", ""))
    if not csrf:
        return {"error": "未设置 BILI_BILI_JCT，无法发送评论回复"}

    payload = {
        "type": 1,       # 视频评论区
        "oid": int(aid),
        "root": int(rpid),
        "parent": int(rpid),
        "message": message,
        "csrf": csrf,
    }
    return _api_post("/x/v2/reply/add", payload)
