{#- ====================WEEK_START==================== -#}
{#- The Monday a date's ISO week starts on. dbt-fabric's date_trunc('week') counts
    week boundaries with DATEDIFF, which always breaks weeks at Sunday, so a
    Sunday would start the following week. 1900-01-01 was a Monday, so the days
    since it, modulo 7, are the days since the latest Monday. -#}
{% macro week_start(date_expr) %}
    {{ return(adapter.dispatch('week_start', 'dbt_streamlit_apps')(date_expr)) }}
{% endmacro %}
{% macro default__week_start(date_expr) -%}
    {{ dbt.date_trunc('week', date_expr) }}
{%- endmacro %}
{% macro fabric__week_start(date_expr) -%}
    cast(dateadd(day, -(datediff(day, cast('19000101' as date), {{ date_expr }}) % 7), {{ date_expr }}) as date)
{%- endmacro %}
