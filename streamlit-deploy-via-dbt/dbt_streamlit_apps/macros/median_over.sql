{#- ====================MEDIAN_OVER==================== -#}
{#- Exact median over a window, interpolating between the two middle values for
    an even count. DuckDB, Snowflake and Databricks call it median(); BigQuery has
    no MEDIAN and offers an exact median only as the window function
    percentile_cont(x, 0.5). Models take the window value into their aggregate. -#}

{% macro median_over(expr, partition_by) %}
    {{ return(adapter.dispatch('median_over', 'dbt_streamlit_apps')(expr, partition_by)) }}
{% endmacro %}

{% macro default__median_over(expr, partition_by) -%}
    median({{ expr }}) over (partition by {{ partition_by }})
{%- endmacro %}

{% macro bigquery__median_over(expr, partition_by) -%}
    percentile_cont({{ expr }}, 0.5) over (partition by {{ partition_by }})
{%- endmacro %}
