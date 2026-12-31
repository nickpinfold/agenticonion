{#- ====================SNOWFLAKE_DEPLOY==================== -#}
{#-
    STATUS: EXECUTED on a Snowflake trial account, 1 Dec 2026, on dbt 1.12.7 and
    the patched v2 engine. procedure and native both stage the main file plus
    .streamlit/config.toml, requirements.txt, pyproject.toml and environment.yml,
    create the app on the container runtime and add its live version; every
    staged file was downloaded and compared byte for byte. queue_only is not
    Snowflake-specific and is proven on DuckDB.

    Three methods:
      procedure   Default. CALL the deploy procedure, which owns every side
                  effect. No staging, object or grant SQL here.
      native      No deploy procedure available. The macro writes the stage file
                  with COPY INTO (a query-to-stage write, so no client-side PUT
                  is needed) and creates the app itself.
      queue_only  Leave the row for an external deployer. Used where SQL cannot
                  create the app at all.
-#}

{% macro snowflake__streamlit_deploy(params, source_hash, stage_path) %}

    {%- set method = params['app_deploy_method'] -%}

    {% if method == 'queue_only' %}
        {{ return({'status': 'QUEUED',
                   'message': 'row queued in the deploy table for an external deployer',
                   'app_url': none}) }}
    {% elif method == 'procedure' %}
        {{ return(snowflake__streamlit_deploy_procedure(params, source_hash)) }}
    {% elif method == 'native' %}
        {{ return(snowflake__streamlit_deploy_native(params, source_hash, stage_path)) }}
    {% else %}
        {{ exceptions.raise_compiler_error(
            "Unknown app_deploy_method '" ~ method ~ "'. Expected procedure, native, queue_only or none.") }}
    {% endif %}

{% endmacro %}


{#- ====================METHOD_PROCEDURE==================== -#}
{% macro snowflake__streamlit_deploy_procedure(params, source_hash) %}

    {%- set proc = params['app_deploy_procedure'] -%}
    {% if not proc %}
        {{ exceptions.raise_compiler_error(
            "app_deploy_method 'procedure' needs var app_deploy_procedure set to the fully qualified procedure.") }}
    {% endif %}

    {%- set call_sql -%}
        call {{ proc }}(
            {{ streamlit__sql_literal(params['app_name']) }},
            {{ streamlit__sql_literal(source_hash) }},
            {{ streamlit__sql_literal(params['target_name']) }}
        )
    {%- endset -%}

    {{ log("streamlit: calling " ~ proc ~ "(" ~ params['app_name'] ~ ", " ~ source_hash
           ~ ", " ~ params['target_name'] ~ ")", info=True) }}

    {%- set rows = run_query(call_sql) -%}

    {% if not rows or rows.rows | length == 0 %}
        {{ exceptions.raise_compiler_error("Deploy procedure " ~ proc ~ " returned no rows.") }}
    {% endif %}

    {#- The procedure returns a VARIANT: {status, message, app_url}. -#}
    {%- set payload = fromjson(rows.columns[0].values()[0] | string) -%}
    {{ return({
        'status':  payload.get('status', 'UNKNOWN'),
        'message': payload.get('message'),
        'app_url': payload.get('app_url')
    }) }}

{% endmacro %}


{#- ====================METHOD_NATIVE==================== -#}
{% macro snowflake__streamlit_deploy_native(params, source_hash, stage_path) %}

    {%- set deploy_table = streamlit__deploy_table(params) -%}
    {%- set root_location = stage_path.rsplit('/', 1)[0] -%}
    {%- set main_file = params['app_main_file'] -%}
    {%- set file_exprs = {main_file: 'APP_SOURCE'} -%}
    {%- for path in streamlit__app_files(params).keys() | sort -%}
        {%- do file_exprs.update({path: "parse_json(APP_FILES):" ~ tojson(path) ~ "::varchar"}) -%}
    {%- endfor -%}

    {#- Write each file to the stage folder straight from the deploy table. A single
        uncompressed, unquoted, undelimited file is a verbatim text write. -#}
    {% for path, expr in file_exprs.items() %}
    {% call statement('stage_app_file_' ~ loop.index, language='sql') -%}
        copy into {{ root_location }}/{{ path }}
        from (
            select {{ expr }}
            from {{ deploy_table }}
            where APP_NAME = {{ streamlit__sql_literal(params['app_name']) }}
              and TARGET_NAME = {{ streamlit__sql_literal(params['target_name']) }}
        )
        file_format = (
            type = CSV
            field_delimiter = NONE
            record_delimiter = NONE
            escape_unenclosed_field = NONE
            field_optionally_enclosed_by = NONE
            compression = NONE
        )
        single = TRUE
        overwrite = TRUE
        header = FALSE
        max_file_size = 536870912
    {%- endcall %}
    {% endfor %}

    {%- set external_access = params['app_external_access'] -%}
    {%- if external_access is string -%}
        {%- set external_access = external_access.split(',') | map('trim') | list -%}
    {%- endif -%}

    {% call statement('create_app', language='sql') -%}
        create or replace streamlit {{ params['app_name'] }}
            from '{{ root_location }}'
            main_file = '{{ main_file }}'
            {#- Always name the runtime: left out, a new app lands on the container
                runtime and the account's default compute pool. -#}
            {% if params['app_runtime'] == 'container' -%}
            runtime_name = '{{ params['app_runtime_name'] }}'
            compute_pool = {{ params['app_compute_pool'] }}
            {%- else -%}
            runtime_name = 'SYSTEM$WAREHOUSE_RUNTIME'
            {%- endif %}
            {% if params['app_query_warehouse'] -%}
            query_warehouse = {{ params['app_query_warehouse'] }}
            {%- endif %}
            {% if external_access -%}
            external_access_integrations = ({{ external_access | join(', ') }})
            {%- endif %}
            {% if params['app_title'] -%}
            title = {{ streamlit__sql_literal(params['app_title']) }}
            {%- endif %}
    {%- endcall %}

    {% call statement('publish_app', language='sql') -%}
        alter streamlit {{ params['app_name'] }} add live version from last
    {%- endcall %}

    {#- Object-level grants only, never schema-level FUTURE grants. -#}
    {%- set grant_config = config.get('grants', {}) or {} -%}
    {% for privilege, roles in grant_config.items() %}
        {% for role in roles %}
            {% call statement('grant_' ~ privilege ~ '_' ~ role, language='sql') -%}
                grant {{ privilege }} on streamlit {{ params['app_name'] }} to role {{ role }}
            {%- endcall %}
        {% endfor %}
    {% endfor %}

    {{ return({
        'status': 'DEPLOYED',
        'message': 'streamlit ' ~ params['app_name'] ~ ' created or replaced natively from hash ' ~ source_hash,
        'app_url': none
    }) }}

{% endmacro %}


{#- Databricks and BigQuery queue the row for an external deployer: see
    deploy_databricks.sql and deploy_bigquery.sql. -#}
