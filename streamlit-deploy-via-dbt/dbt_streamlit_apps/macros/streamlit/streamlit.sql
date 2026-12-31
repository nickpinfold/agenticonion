{#- ====================STREAMLIT_MATERIALISATION==================== -#}
{#-
    A Streamlit app as a first-class dbt model.

    The app is a .py model. This materialisation never submits the python to a
    compute engine; it treats the file as an artefact. It writes the raw app
    source into a deploy table in the database, then calls an adapter-dispatched
    deploy routine (a stored procedure on Snowflake) to create or replace the
    app object. Deployment SQL lives in the adapter macro, not here.
-#}

{% materialization streamlit, default, supported_languages=['python'] %}

    {%- set params = streamlit__resolve_params() -%}

    {#- raw_code is the file as written. compiled_code would carry dbt's appended
        python boilerplate (def ref(), config_dict, dbtObj...), which Streamlit
        must never see. dbt strips the file's trailing newline from raw_code, so
        put exactly one back for a faithful stage file. -#}
    {%- set app_source = model.raw_code.rstrip('\n') ~ '\n' -%}
    {#- requirements.txt, pyproject.toml, environment.yml and .streamlit/config.toml,
        generated from the model's settings and staged beside the main file. -#}
    {%- set app_files = streamlit__app_files(params) -%}
    {%- set source_hash = streamlit__source_hash(streamlit__bundle_text(params, app_source, app_files)) -%}
    {%- set stage_path = streamlit__stage_path(params) -%}

    {%- set method = params['app_deploy_method'] -%}

    {#- ====================NO_OP_SHORT_CIRCUIT==================== -#}
    {%- set existing_hash = streamlit__existing_hash(params) -%}
    {%- set unchanged = (existing_hash is not none and existing_hash == source_hash) -%}

    {% if unchanged and not params['force_deploy'] %}
        {{ log("streamlit: " ~ params['app_name'] ~ " source unchanged (" ~ source_hash
               ~ "), skipping deploy. Set meta.force_deploy to override.", info=True) }}
        {% call statement('main', language='sql') -%}
            select {{ streamlit__sql_literal(params['app_name']) }} as app_name,
                   'NO_OP' as status
        {%- endcall %}
        {{ return({'relations': []}) }}
    {% endif %}

    {% if method == 'none' %}
        {{ log("streamlit: deploy method 'none' for " ~ params['app_name'] ~ ", nothing done.", info=True) }}
        {% call statement('main', language='sql') -%}
            select {{ streamlit__sql_literal(params['app_name']) }} as app_name, 'SKIPPED' as status
        {%- endcall %}
        {{ return({'relations': []}) }}
    {% endif %}

    {#- ====================RECORD_APP_SOURCE==================== -#}
    {%- set deploy_table = streamlit__deploy_table(params) -%}

    {% call statement('ensure_deploy_table', language='sql') -%}
        {{ streamlit__create_deploy_table(deploy_table) }}
    {%- endcall %}

    {% call statement('clear_app_row', language='sql') -%}
        delete from {{ deploy_table }}
        where app_name = {{ streamlit__sql_literal(params['app_name']) }}
          and target_name = {{ streamlit__sql_literal(params['target_name']) }}
    {%- endcall %}

    {% call statement('write_app_source', language='sql') -%}
        {{ streamlit__insert_deploy_row(deploy_table, params, app_source, app_files, source_hash, stage_path) }}
    {%- endcall %}

    {#- The deploy procedure reads this row in its own session, so the write must be
        committed before the call, not merely at the end of the materialisation. -#}
    {% do adapter.commit() %}

    {{ log("streamlit: wrote " ~ app_source | length ~ " bytes of app source for "
           ~ params['app_name'] ~ " (hash " ~ source_hash ~ ") to " ~ deploy_table, info=True) }}
    {{ log("streamlit: with " ~ (app_files.keys() | sort | join(', ')) ~ " from "
           ~ (params['app_packages'] | length) ~ " packages", info=True) }}

    {#- ====================CALL_THE_DEPLOY_ROUTINE==================== -#}
    {#- Adapter-dispatched. On Snowflake with method 'procedure' this is a CALL of
        the deploy procedure, which reads the row, writes the stage file, creates
        or replaces the app and applies grants. -#}
    {%- set deploy_result = streamlit__deploy(params, source_hash, stage_path) -%}

    {{ log("streamlit: deploy routine returned " ~ deploy_result, info=True) }}

    {#- ====================RECORD_THE_RESULT==================== -#}
    {% call statement('main', language='sql') -%}
        update {{ deploy_table }}
        set status      = {{ streamlit__sql_literal(deploy_result['status']) }},
            message     = {{ streamlit__sql_literal(deploy_result['message']) }},
            app_url     = {{ streamlit__sql_literal(deploy_result['app_url']) }},
            deployed_at = {{ dbt.current_timestamp() }}
        where app_name = {{ streamlit__sql_literal(params['app_name']) }}
          and target_name = {{ streamlit__sql_literal(params['target_name']) }}
    {%- endcall %}

    {% do adapter.commit() %}

    {#- A Streamlit app is not a relation. Nothing to add to the dbt cache. -#}
    {{ return({'relations': []}) }}

{% endmaterialization %}


{#- ====================DISPATCH==================== -#}

{% macro streamlit__deploy(params, source_hash, stage_path) %}
    {{ return(adapter.dispatch('streamlit_deploy', 'dbt_streamlit_apps')(params, source_hash, stage_path)) }}
{% endmacro %}

{% macro streamlit__create_deploy_table(deploy_table) %}
    {{ return(adapter.dispatch('streamlit_create_deploy_table', 'dbt_streamlit_apps')(deploy_table)) }}
{% endmacro %}

{% macro streamlit__insert_deploy_row(deploy_table, params, app_source, app_files, source_hash, stage_path) %}
    {{ return(adapter.dispatch('streamlit_insert_deploy_row', 'dbt_streamlit_apps')(
        deploy_table, params, app_source, app_files, source_hash, stage_path)) }}
{% endmacro %}


{#- ====================DEFAULT_IMPLEMENTATIONS==================== -#}

{% macro default__streamlit_create_deploy_table(deploy_table) %}
    create table if not exists {{ deploy_table }} (
        app_name        varchar,
        model_name      varchar,
        app_source      varchar,
        source_hash     varchar,
        target_name     varchar,
        stage_path      varchar,
        app_title       varchar,
        main_file       varchar,
        query_warehouse varchar,
        app_runtime     varchar,
        runtime_name    varchar,
        compute_pool    varchar,
        external_access varchar,
        app_files       varchar,
        status          varchar,
        message         varchar,
        app_url         varchar,
        deployed_at     timestamp
    )
{% endmacro %}

{% macro default__streamlit_insert_deploy_row(deploy_table, params, app_source, app_files, source_hash, stage_path) %}
    {%- set external_access = params['app_external_access'] -%}
    {%- if external_access is not none and external_access is not string -%}
        {%- set external_access = external_access | join(',') -%}
    {%- endif -%}
    insert into {{ deploy_table }} (
        app_name, model_name, app_source, source_hash, target_name, stage_path,
        app_title, main_file, query_warehouse, app_runtime,
        runtime_name, compute_pool, external_access, app_files,
        status, message, app_url, deployed_at
    )
    select
        {{ streamlit__sql_literal(params['app_name']) }},
        {{ streamlit__sql_literal(params['model_name']) }},
        {{ streamlit__sql_literal(app_source) }},
        {{ streamlit__sql_literal(source_hash) }},
        {{ streamlit__sql_literal(params['target_name']) }},
        {{ streamlit__sql_literal(stage_path) }},
        {{ streamlit__sql_literal(params['app_title']) }},
        {{ streamlit__sql_literal(params['app_main_file']) }},
        {{ streamlit__sql_literal(params['app_query_warehouse']) }},
        {{ streamlit__sql_literal(params['app_runtime']) }},
        {{ streamlit__sql_literal(params['app_runtime_name']) }},
        {{ streamlit__sql_literal(params['app_compute_pool']) }},
        {{ streamlit__sql_literal(external_access) }},
        {{ streamlit__sql_literal(tojson(app_files)) }},
        'PENDING',
        null,
        null,
        {{ dbt.current_timestamp() }}
{% endmacro %}

{% macro default__streamlit_deploy(params, source_hash, stage_path) %}
    {#- Any adapter with no app host (Redshift, Postgres...) can still queue the
        row for an external deployer. -#}
    {% if params['app_deploy_method'] == 'queue_only' %}
        {{ return({'status': 'QUEUED',
                   'message': 'row queued in the deploy table for an external deployer',
                   'app_url': none}) }}
    {% endif %}
    {{ exceptions.raise_compiler_error(
        "No streamlit deploy implementation for adapter '" ~ target.type
        ~ "'. Implement " ~ target.type ~ "__streamlit_deploy, or set app_deploy_method to 'none'.") }}
{% endmacro %}
