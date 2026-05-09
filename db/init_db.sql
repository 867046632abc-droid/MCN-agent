-- 智能 MCN Agent — 记忆持久化表结构初始化
-- 由 docker-compose 在 postgres 首次启动时自动执行

-- ── 账号画像（标量字段，每账号一行，UPSERT 维护） ─────────────────────────

CREATE TABLE IF NOT EXISTS account_profiles (
    account_id          VARCHAR(64)   PRIMARY KEY,
    platform            VARCHAR(32)   NOT NULL DEFAULT 'bilibili',
    category            VARCHAR(64),
    positioning         TEXT,
    fans_count          INT,
    avg_completion_rate FLOAT         DEFAULT 0.0,
    avg_like_rate       FLOAT         DEFAULT 0.0,
    user_preferences    JSONB         NOT NULL DEFAULT '{}',
    created_at          TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

-- ── 视频分析历史（每次分析一行，按时间倒序查询） ─────────────────────────

CREATE TABLE IF NOT EXISTS video_analyses (
    id              BIGSERIAL     PRIMARY KEY,
    account_id      VARCHAR(64)   NOT NULL
                        REFERENCES account_profiles(account_id) ON DELETE CASCADE,
    video_id        VARCHAR(128)  NOT NULL DEFAULT '',
    video_title     VARCHAR(512),
    completion_rate FLOAT,
    like_rate       FLOAT,
    fan_growth      INT,
    play_count      BIGINT,
    suggestions     JSONB         NOT NULL DEFAULT '{}',
    raw_metrics     JSONB         NOT NULL DEFAULT '{}',
    analyzed_at     TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    UNIQUE (account_id, video_id)
);

CREATE INDEX IF NOT EXISTS idx_video_analyses_account_time
    ON video_analyses (account_id, analyzed_at DESC);

-- ── 账号历史亮点（EmotionalCoach Agent 跨轮注入） ────────────────────────

CREATE TABLE IF NOT EXISTS account_highlights (
    id              BIGSERIAL     PRIMARY KEY,
    account_id      VARCHAR(64)   NOT NULL
                        REFERENCES account_profiles(account_id) ON DELETE CASCADE,
    highlight_text  TEXT          NOT NULL,
    highlight_type  VARCHAR(32)   DEFAULT 'general',
    recorded_at     TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_account_highlights_account_time
    ON account_highlights (account_id, recorded_at DESC);

-- ── 商单合作记录 ─────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS brand_cooperations (
    id               BIGSERIAL     PRIMARY KEY,
    account_id       VARCHAR(64)   NOT NULL
                         REFERENCES account_profiles(account_id) ON DELETE CASCADE,
    brand_name       VARCHAR(128),
    cooperation_type VARCHAR(64),
    status           VARCHAR(32)   DEFAULT 'unknown',
    quoted_price     FLOAT,
    extra_data       JSONB         NOT NULL DEFAULT '{}',
    recorded_at      TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_brand_cooperations_account
    ON brand_cooperations (account_id, recorded_at DESC);
