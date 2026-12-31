{#- ====================PARAMETER_CONTRACT==================== -#}
{#-
    Parameter resolution for the `streamlit` materialisation.
    Precedence: model-level `meta` (set in the .py stub or schema yml) beats
    project-level `vars`, which beats the built-in default.
-#}

{% macro streamlit__app_param(name, default=none) %}
    {%- set meta = config.get('meta', {}) or {} -%}
    {%- if name in meta and meta[name] is not none -%}
        {{ return(meta[name]) }}
    {%- endif -%}
    {%- set from_var = var(name, none) -%}
    {%- if from_var is not none -%}
        {{ return(from_var) }}
    {%- endif -%}
    {{ return(default) }}
{% endmacro %}


{% macro streamlit__resolve_params() %}
    {%- set model_name = model.name -%}
    {{ return({
        'model_name':           model_name,
        'app_name':             streamlit__app_param('app_name', model_name),
        'app_title':            streamlit__app_param('app_title', model_name),
        'app_main_file':        streamlit__app_param('app_main_file', model_name ~ '.py'),
        'app_stage_folder':     streamlit__app_param('app_stage_folder', model_name),
        'app_stage':            streamlit__app_param('app_stage'),
        'app_deploy_method':    streamlit__app_param('app_deploy_method',
                                    'procedure' if target.type == 'snowflake' else 'queue_only'),
        'app_deploy_table':     streamlit__app_param('app_deploy_table', 'dbt_streamlit_deploy'),
        'app_deploy_procedure': streamlit__app_param('app_deploy_procedure', 'sp_deploy_streamlit'),
        'app_query_warehouse':  streamlit__app_param('app_query_warehouse'),
        'app_runtime':          streamlit__app_param('app_runtime', 'warehouse'),
        'app_runtime_name':     streamlit__app_param('app_runtime_name', 'SYSTEM$ST_CONTAINER_RUNTIME_PY3_11'),
        'app_compute_pool':     streamlit__app_param('app_compute_pool'),
        'app_external_access':  streamlit__app_param('app_external_access'),
        'app_packages':         streamlit__app_param('app_packages',
                                    streamlit__default_packages(streamlit__app_param('app_runtime', 'warehouse'))),
        'app_schema_suffix':    streamlit__app_param('app_schema_suffix', '_STREAMLIT'),
        'app_render_mode':      streamlit__app_param('app_render_mode', 'none'),
        'force_deploy':         streamlit__app_param('force_deploy', false),
        'target_name':          target.name
    }) }}
{% endmacro %}


{#- Single-quote a text value for a SQL string literal. Snowflake also reads
    backslash escapes inside single quotes ('\n' becomes a newline), so double
    them there or app source containing "\n" would be altered on the way in. -#}
{% macro streamlit__sql_literal(text) %}
    {%- if text is none -%}
        {{ return('null') }}
    {%- endif -%}
    {%- set escaped = text | string -%}
    {%- if target.type in ['databricks', 'spark'] -%}
        {#- Spark SQL reads backslash escapes too, and '' is not an escaped quote
            there: adjacent literals are joined, so 'it''s' would arrive as "its".
            Escape both with a backslash instead. -#}
        {{ return("'" ~ (escaped | replace('\\', '\\\\') | replace("'", "\\'")) ~ "'") }}
    {%- endif -%}
    {%- if target.type == 'bigquery' -%}
        {#- BigQuery reads backslash escapes, has no '' escape, and allows no raw
            newline inside a quoted string, so escape all four. -#}
        {{ return("'" ~ (escaped | replace('\\', '\\\\') | replace("'", "\\'")
                              | replace('\n', '\\n') | replace('\r', '\\r')) ~ "'") }}
    {%- endif -%}
    {%- if target.type == 'snowflake' -%}
        {%- set escaped = escaped | replace('\\', '\\\\') -%}
    {%- endif -%}
    {{ return("'" ~ (escaped | replace("'", "''")) ~ "'") }}
{% endmacro %}


{% macro streamlit__deploy_table(params) %}
    {{ return(api.Relation.create(
        database=target.database,
        schema=target.schema,
        identifier=params['app_deploy_table']
    )) }}
{% endmacro %}


{#- Stage path the app source lands at, per the parameter contract. -#}
{% macro streamlit__stage_path(params) %}
    {%- set stage = params['app_stage'] or ('@' ~ target.schema ~ params['app_schema_suffix'] ~ '.DBT_REPO') -%}
    {{ return(stage ~ '/' ~ params['app_stage_folder'] ~ '/' ~ params['app_main_file']) }}
{% endmacro %}


{#- Standard package list per runtime, both found by running on Snowflake, 1 Dec 2026.
    Container runtime: installs from PyPI, so ranges are fine.
    Warehouse runtime: resolves against Snowflake's own Anaconda channel, which
      - stops at streamlit 1.52.2, so >=1.54.0 can never resolve
        (snowflake.information_schema.packages), and
      - accepts only `name` or `name=version`; a range such as pandas>=2.0.0 fails
        at app load with "Anaconda dependency names must be lowercase characters,
        numbers or one of [.-_] . pandas> does not match this spec."
    So the warehouse list is bare names: the newest the channel has.
    environment.yml carries no python line. python=3.11 fails at app load, twice
    (07:46 and 07:52 UTC), with "Packages not found: python==3.11": Snowflake reads it
    as exactly 3.11. python=3.11.* works but has caused issues elsewhere, so it is left out. The
    warehouse runtime's default is already python==3.11.* (DESCRIBE STREAMLIT
    default_packages), and pyproject.toml keeps requires-python >=3.11,<3.12. -#}
{% macro streamlit__default_packages(app_runtime) %}
    {% if app_runtime == 'container' %}
        {{ return(['streamlit>=1.54.0', 'pandas>=2.0.0', 'snowflake-snowpark-python>=1.20.0']) }}
    {% endif %}
    {{ return(['streamlit', 'pandas', 'snowflake-snowpark-python']) }}
{% endmacro %}


{#- Fail at dbt run, not at app load, when a warehouse-runtime package carries a
    version range the Snowflake channel cannot read. -#}
{% macro streamlit__check_packages(params, packages) %}
    {% if params['app_runtime'] != 'container' %}
        {% for p in packages %}
            {% if '>' in p or '<' in p or '!' in p or '~' in p %}
                {{ exceptions.raise_compiler_error(
                    "streamlit: package '" ~ p ~ "' for " ~ params['app_name'] ~ " uses a version range. "
                    ~ "The warehouse runtime's Snowflake channel accepts only 'name' or an exact version. "
                    ~ "Use a bare name, an exact '==' pin (written as '=' in environment.yml), "
                    ~ "or app_runtime 'container'.") }}
            {% endif %}
        {% endfor %}
    {% endif %}
{% endmacro %}


{#- ====================APP_FILES==================== -#}
{#- The manifests staged beside the main file, for both Snowflake runtimes. All three dependency manifests are generated from the one
    app_packages list, so they cannot drift apart. Paths are relative to the
    app's stage folder. -#}

{% macro streamlit__app_files(params) %}
    {%- set packages = params['app_packages'] -%}
    {%- if packages is string -%}
        {%- set packages = packages.split(',') | map('trim') | list -%}
    {%- endif -%}
    {%- do streamlit__check_packages(params, packages) -%}
    {%- set project_name = params['app_name'] | replace('_', '-') -%}

    {%- set config_toml -%}
[theme]
primaryColor = "#0E7490"
backgroundColor = "#FFFFFF"
secondaryBackgroundColor = "#F0F4F8"
textColor = "#1E293B"
font = "sans serif"

[client]
showErrorDetails = true

[runner]
magicEnabled = true
    {%- endset -%}

    {%- set requirements_txt -%}
{% for p in packages %}{{ p }}
{% endfor %}
    {%- endset -%}

    {%- set pyproject_toml -%}
[project]
name = "{{ project_name }}"
version = "0.1.0"
description = "{{ params['app_title'] }} - Streamlit in Snowflake app, deployed by dbt"
requires-python = ">=3.11,<3.12"
dependencies = [
{% for p in packages %}    "{{ p }}"{{ "," if not loop.last else "" }}
{% endfor %}]
    {%- endset -%}

    {%- set environment_yml -%}
name: {{ params['app_name'] }}_env
channels:
  - snowflake
dependencies:
{% for p in packages %}  - {{ p | replace('==', '=') }}
{% endfor %}
    {%- endset -%}

    {{ return({
        '.streamlit/config.toml': config_toml | trim ~ '\n',
        'requirements.txt':       requirements_txt | trim ~ '\n',
        'pyproject.toml':         pyproject_toml | trim ~ '\n',
        'environment.yml':        environment_yml | trim ~ '\n'
    }) }}
{% endmacro %}


{#- The deploy bundle as one deterministic text: main file first, then each
    manifest in path order. Hashing it means a dependency or theme change
    redeploys the app just as a code change does. -#}
{% macro streamlit__bundle_text(params, app_source, app_files) %}
    {%- set parts = [params['app_main_file'], app_source] -%}
    {%- for path in app_files.keys() | sort -%}
        {%- do parts.append(path) -%}
        {%- do parts.append(app_files[path]) -%}
    {%- endfor -%}
    {{ return(parts | join('\n--8<--\n')) }}
{% endmacro %}


{#- Hash of the deploy bundle. The main file is model.raw_code, the file exactly
    as written; model.compiled_code would carry dbt's python boilerplate. -#}
{% macro streamlit__source_hash(bundle_text) %}
    {{ return(local_md5(bundle_text)) }}
{% endmacro %}


{#- Hash currently recorded for this app, or none when never deployed. -#}
{% macro streamlit__existing_hash(params) %}
    {%- set deploy_table = streamlit__deploy_table(params) -%}
    {%- if not adapter.get_relation(
            database=deploy_table.database,
            schema=deploy_table.schema,
            identifier=deploy_table.identifier) -%}
        {{ return(none) }}
    {%- endif -%}
    {%- set rows = run_query(
        "select source_hash from " ~ deploy_table
        ~ " where app_name = " ~ streamlit__sql_literal(params['app_name'])
        ~ " and target_name = " ~ streamlit__sql_literal(params['target_name'])
        ~ " and status = 'DEPLOYED'"
    ) -%}
    {%- if rows and rows.rows | length > 0 -%}
        {{ return(rows.columns[0].values()[0]) }}
    {%- endif -%}
    {{ return(none) }}
{% endmacro %}
