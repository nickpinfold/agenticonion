{#- ====================GENERATE_SCHEMA_NAME==================== -#}
{#- dbt_project.yml names two layers, `raw` (seeds) and `staging` (views). Where
    they land depends on the adapter:

      databricks   workspace.poc_raw, workspace.poc_staging; everything else in
                   the target schema (workspace.poc)
      bigquery     datasets `raw` and `dp_staging`; everything else in the target
                   dataset (`dp`), so the app's service account reads `dp` only
      fabric       schemas `raw` and `dp_staging` in the Warehouse; everything else
                   in the target schema (`dp`)
      others       every layer in the target schema (DuckDB, Snowflake): the
                   layer name is ignored -#}

{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- set layer = (custom_schema_name or '') | trim -%}
    {%- set by_adapter = {
        'databricks': {'raw': 'poc_raw', 'staging': 'poc_staging'},
        'bigquery':   {'raw': 'raw', 'staging': 'dp_staging'},
        'fabric':     {'raw': 'raw', 'staging': 'dp_staging'},
    } -%}
    {%- set mapping = by_adapter.get(target.type, {}) -%}
    {%- if layer and layer in mapping -%}
        {{ mapping[layer] }}
    {%- else -%}
        {{ target.schema }}
    {%- endif -%}
{%- endmacro %}
