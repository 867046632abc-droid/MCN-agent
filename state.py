from typing import TypedDict, List, Optional, Dict, Any, Annotated
import operator
from langchain_core.messages import BaseMessage


class MCNAgentState(TypedDict):
    # 用户输入
    user_request: str
    account_id: str
    platform: str
    video_input: Optional[str]
    auto_delete_unfriendly: bool

    # 账号画像（从长期记忆加载）
    account_profile: Dict[str, Any]

    # 任务路由列表，由 parse_intent_node 填充
    # 可选值: "content_analysis" | "comment_insight"
    tasks: List[str]

    # 原始数据（由各子 Agent 按需调用平台 API 填充）
    video_data: Optional[Dict[str, Any]]
    comments_data: Optional[List[Dict[str, Any]]]

    # 子 Agent 输出
    content_result: Optional[Dict[str, Any]]
    comment_result: Optional[Dict[str, Any]]

    # 主 Agent 最终整合报告
    final_report: Optional[str]

    # 错误追踪（使用 operator.add 支持累加）
    errors: Annotated[List[str], operator.add]

    # 消息历史（使用 operator.add 支持累加）
    messages: Annotated[List[BaseMessage], operator.add]
