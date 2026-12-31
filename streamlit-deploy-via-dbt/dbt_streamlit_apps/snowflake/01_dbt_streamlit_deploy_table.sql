-- ====================DBT_STREAMLIT_DEPLOY====================
-- Deploy table for Streamlit apps built as dbt models.
--
-- DEPLOYED_AT must be TIMESTAMP_TZ to match dbt.current_timestamp() on Snowflake.
--
-- The dbt `streamlit` materialisation writes one row per app per target, then
-- calls SP_DEPLOY_STREAMLIT. The procedure reads the row and does the work, so
-- the dbt macro holds no staging, object or grant SQL when the method is
-- `procedure`.

create table if not exists DBT_STREAMLIT_DEPLOY (
    APP_NAME            varchar(255)    not null,
    MODEL_NAME          varchar(255)    not null,
    APP_SOURCE          varchar         not null,   -- raw .py source, model.raw_code
    SOURCE_HASH         varchar(64)     not null,   -- md5 of APP_SOURCE, drives the no-op
    TARGET_NAME         varchar(64)     not null,   -- dbt target.name, so DEV/UAT/PRD coexist
    STAGE_PATH          varchar(1024)   not null,   -- @stage/folder/main_file.py
    APP_TITLE           varchar(255),
    MAIN_FILE           varchar(255),
    QUERY_WAREHOUSE     varchar(255),
    APP_RUNTIME         varchar(32),                -- warehouse | container
    RUNTIME_NAME        varchar(255),               -- e.g. SYSTEM$ST_CONTAINER_RUNTIME_PY3_11
    COMPUTE_POOL        varchar(255),
    EXTERNAL_ACCESS     varchar(1024),              -- comma-separated integration names
    APP_FILES           varchar,                    -- JSON {path: content}: config.toml, requirements, pyproject, environment
    APP_GRANTS          variant,                    -- from the standard dbt grants config
    STATUS              varchar(32)     not null,   -- PENDING | DEPLOYED | QUEUED | FAILED | NO_OP
    MESSAGE             varchar,
    APP_URL             varchar(1024),
    DEPLOYED_AT         timestamp_tz,               -- tz, not ltz: dbt.current_timestamp() on Snowflake is TIMESTAMP_TZ
    constraint PK_DBT_STREAMLIT_DEPLOY primary key (APP_NAME, TARGET_NAME)
);

comment on table DBT_STREAMLIT_DEPLOY is
    'One row per Streamlit app per dbt target. Written by the dbt streamlit materialisation; read by SP_DEPLOY_STREAMLIT.';
