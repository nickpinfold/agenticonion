{#- ====================DUCKDB_DEPLOY==================== -#}
{#-
    DuckDB has no stored procedures, so the deploy routine is a DuckDB table
    MACRO standing in for the Snowflake procedure. It is a real, parameterised,
    database-side routine returning a result set, which is what lets the whole
    dbt-side contract be executed without a warehouse:

        .py source -> row in deploy table -> call routine(name, hash, target)
                   -> result returned to dbt -> result recorded

    What DuckDB cannot stand in for is the side-effecting work (writing the stage
    file, CREATE STREAMLIT, grants). That is Snowflake-only and lives in
    deploy_snowflake.sql.
-#}

{% macro duckdb__streamlit_deploy_routine_ddl(params) %}
    create or replace macro {{ target.schema }}.{{ params['app_deploy_procedure'] }}(
        p_app_name, p_source_hash, p_target_name
    ) as table
    select
        p_app_name                                                      as app_name,
        p_source_hash                                                   as source_hash,
        p_target_name                                                   as target_name,
        'DEPLOYED'                                                      as status,
        'streamlit app ' || p_app_name || ' created or replaced from hash '
            || p_source_hash                                            as message,
        'duckdb://streamlit/' || p_target_name || '/' || p_app_name      as app_url
{% endmacro %}


{% macro duckdb__streamlit_deploy(params, source_hash, stage_path) %}

    {%- set method = params['app_deploy_method'] -%}

    {% if method == 'queue_only' %}
        {{ log("streamlit: method 'queue_only' - row left in deploy table for an external deployer.", info=True) }}
        {{ return({'status': 'QUEUED',
                   'message': 'row queued for external deployer',
                   'app_url': none}) }}
    {% endif %}

    {% if method not in ['procedure', 'native'] %}
        {{ exceptions.raise_compiler_error(
            "Unknown app_deploy_method '" ~ method ~ "'. Expected procedure, native, queue_only or none.") }}
    {% endif %}

    {#- On Snowflake the procedure pre-exists and is owned by the platform team.
        Here the PoC bootstraps it so the project is self-contained. -#}
    {% do run_query(duckdb__streamlit_deploy_routine_ddl(params)) %}

    {%- set call_sql -%}
        select app_name, source_hash, target_name, status, message, app_url
        from {{ target.schema }}.{{ params['app_deploy_procedure'] }}(
            {{ streamlit__sql_literal(params['app_name']) }},
            {{ streamlit__sql_literal(source_hash) }},
            {{ streamlit__sql_literal(params['target_name']) }}
        )
    {%- endset -%}

    {{ log("streamlit: calling deploy routine " ~ target.schema ~ "." ~ params['app_deploy_procedure']
           ~ "(" ~ params['app_name'] ~ ", " ~ source_hash ~ ", " ~ params['target_name'] ~ ")", info=True) }}

    {%- set rows = run_query(call_sql) -%}

    {% if not rows or rows.rows | length == 0 %}
        {{ exceptions.raise_compiler_error("Deploy routine returned no rows for " ~ params['app_name']) }}
    {% endif %}

    {{ return({
        'status':  rows.columns[3].values()[0],
        'message': rows.columns[4].values()[0],
        'app_url': rows.columns[5].values()[0]
    }) }}

{% endmacro %}
