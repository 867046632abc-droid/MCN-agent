# 智能 MCN 管家 Agent — LangGraph 实现

面向 Bilibili 创作者的会话式运营助理，基于 **LangGraph + OpenAI API** 构建。
提供视频数据分析、评论洞察、不友善评论治理、商单识别与竞品 UP 拆解等能力，
支持多轮对话与会话上下文复用。

---

## 1. 核心能力

| 模块 | 功能 |
| ---- | ---- |
| 视频分析 | 自动拉视频 + 评论 + 创作者画像，输出涨粉/转化/人设三类建议 |
| 评论洞察 | 批量分析评论 → 需求洞察 / 选题灵感 / 不友善识别 / 商单意向识别 |
| 评论治理 | 关键词 + LLM 审核识别不友善评论，**先预览后确认**再删除 |
| 商单识别 | 评论中识别合作意向 → 自动生成回复草稿，确认后回复 |
| 竞品分析 | 关键词搜 UP → 你确认目标 → 拉近期视频 → 选爆款 Top3 → 拆解打法 |
| 情绪支持 | 在创作者表达低落/焦虑时切换到共情对话 |
| 会话记忆 | JSON 文件持久化账号画像；支持 PostgreSQL / Redis 后端可选 |

---

## 2. 架构概览

```
用户输入
    ↓
[load_memory]       读取账号 JSON 记忆，与运行时画像合并
    ↓
[parse_intent]      主 Agent 解析意图，路由到对应子 Agent
    ↓
[content_analyst]   视频数据分析 → 涨粉/转化/人设建议
    ↓
[comment_insight]   评论批量分析 → 需求/选题/不友善/商单
    ↓
[aggregate]         主 Agent 整合输出 → Markdown 报告
    ↓
[save_memory]       将本轮亮点写回账号 JSON 记忆
```

会话主循环（`main.py`）在图之外做意图分层：
`emotion / delete / status / recent / competitor / analysis / comment / other`，
每个意图各自走最短路径，仅 `analysis / comment` 进入完整图流程。

---

## 3. 技术栈

- LLM 编排：`langchain-core`, `langchain-openai`, `langgraph`
- 模型分工：
  - 意图路由（Orchestrator）：`gpt-4o-mini`（速度优先）
  - 内容分析 / 评论 / 商单 / 竞品：`gpt-4o`（推理质量优先）
  - 可由 `ROUTER_MODEL` / `ANALYST_MODEL` / `AGGREGATOR_MODEL` 环境变量覆盖
- 数据源：
  - Bilibili 非官方接口（`bilibili_unofficial_api.py`）
  - 业务补充数据：`benchmark_data.py`（行业基线）
- 持久化：
  - 默认：JSON 文件（`memory/accounts/*.json`）
  - 可选：PostgreSQL（账号画像）+ Redis（会话短期记忆），通过 `docker-compose` 起服务

---

## 4. 快速开始

### 4.1 安装依赖

```bash
pip install -r requirements.txt
```

### 4.2 配置环境变量

复制示例 `.env` 并填入：

```ini
# 必填
OPENAI_API_KEY=sk-...

# Bilibili 非官方接口（推荐）
BILI_SESSDATA=...
BILI_BILI_JCT=...      # 开启“删除评论 / 回复评论”时必填
BILI_BUVID3=...        # 可选

# 模型覆盖（可选）
# ROUTER_MODEL=gpt-4o-mini
# ANALYST_MODEL=gpt-4o
# AGGREGATOR_MODEL=gpt-4o

# 持久化后端（可选，留空则用 JSON 文件）
# DATABASE_URL=postgresql://mcn_user:mcn_pass@localhost:5432/mcn_db
# REDIS_URL=redis://localhost:6379/0
```

### 4.3 启动 PostgreSQL / Redis（可选）

```bash
docker-compose up -d
```

### 4.4 进入对话模式

```bash
python main.py
```

启动后输入示例：

- `我最近有哪些视频`
- `分析第 1 个视频`
- `这个视频流量怎么样：https://www.bilibili.com/video/BVxxxx`
- `帮我删掉不友善评论`（先预览，再回复「确认」执行）
- `分析老番茄的视频火爆原因`（关键词找 UP → 选序号 → 拆解爆款）
- `我的账号状态如何`
- `最近有点坚持不下去`（进入情绪支持分支）

---

## 5. 目录结构

```
smart_mcn_agent/
├── main.py                       # 会话主循环 + LangGraph 装配 + CLI 入口
├── state.py                      # 共享状态 MCNAgentState（TypedDict）
├── docker-compose.yml            # PostgreSQL + Redis 服务编排
├── requirements.txt
│
├── agents/
│   ├── orchestrator.py           # parse_intent / aggregate 节点
│   ├── content_analyst.py        # 视频分析子 Agent
│   └── comment_insight.py        # 评论洞察 + 商单识别子 Agent
│
├── tools/
│   ├── bilibili_unofficial_api.py   # 视频 / 评论 / UP 搜索 / 删除评论 / 回复评论
│   ├── benchmark_data.py            # 行业基线补充数据
│   ├── moderation_config.py         # 不友善关键词配置
│   └── draw_png.py                  # 图结构可视化
│
├── memory/
│   ├── memory_manager.py         # 账号画像 JSON 读写（默认后端）
│   ├── account_memory.py         # 兼容入口
│   ├── postgres_store.py         # PostgreSQL 后端（可选）
│   ├── redis_store.py            # Redis 短期记忆（可选）
│   └── accounts/                 # JSON 持久化目录
│
├── prompts/
│   └── templates.py              # 全部 Agent 的 Prompt 模板
│
├── db/
│   └── init_db.sql               # PostgreSQL 建表脚本
│
├── config/                       # 配置（关键词、阈值等）
├── tests/                        # 单元 / 集成测试
└── graph_agent.png               # LangGraph 流程图（运行时由 draw_png 生成）
```

---

## 6. 设计要点

### 6.1 会话上下文 vs 长期记忆

- **会话上下文**（`SessionContext`）：当前视频、评论缓存、待确认的删除/回复/UP 选择，进程级
- **长期记忆**（JSON / PostgreSQL）：账号画像、历史亮点，跨会话持久化
- 每次分析优先使用实时平台数据，再叠加历史结论，避免“记忆主导事实”

### 6.2 双重确认的危险动作

- 删除评论：先列出命中条目预览 → 用户回复 `确认 / 取消` → 才真正调用接口
- 商单回复：列出待发送草稿 → 用户回复 `确认回复 / 取消` → 才真正发送
- 竞品 UP：搜索后先列候选 → 用户回复序号 → 才进入数据拉取与拆解

### 6.3 安全边界

- 不友善评论：只输出脱敏摘要，不在任何节点回放原文
- 商单：Agent 仅生成草稿，不替用户承诺合作条件
- Bilibili 路径为非官方接口，仅建议个人创作者实验使用

---

## 7. 后续规划

1. 加入 `emotional_coach` 独立子 Agent（替换当前主循环里的简单回复）
2. 串行子 Agent 改为 LangGraph `Send` API 真正并行
3. 将 JSON 记忆主链路替换为 PostgreSQL + 向量检索
4. 接入抖音 / 小红书创作者 API
5. 暴露 FastAPI 服务，对接前端 Dashboard
